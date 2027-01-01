use super::{context, Request, Scope};
use crate::resident_welcome::store::{audit, create_profile_work};
use anyhow::{ensure, Result};
use serde_json::{json, Value};
use sqlx::{postgres::PgRow, Postgres, Row, Transaction};
use uuid::Uuid;

// Sent only on a second read by the private host. The model cannot
// provide a material digest, choose an attachment or select a phase.
#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Selection {
    material: String,
    attachments: Vec<String>,
}

pub(super) async fn current(
    tx: &mut Transaction<'_, Postgres>,
    case: Uuid,
    row: &PgRow,
    scope: &Scope,
    req: &Request,
) -> Result<Value> {
    let proof = req.archive_selection.as_ref();
    if let Some(selection) = proof {
        let ids = &selection.attachments;
        ensure!(
            super::sha(&selection.material)
                && !ids.is_empty()
                && ids.iter().all(|id| super::sha(id))
                && ids.iter().collect::<std::collections::HashSet<_>>().len() == ids.len(),
            "card_version_ambiguous"
        );
    }
    let material = proof.map(|s| &s.material);
    let attachments = proof.map(|s| &s.attachments);
    let cards = sqlx::query("SELECT ar.id,ar.content_hash,ar.metadata,right(u.storage_ref,64) AS token_hash,
        CASE WHEN w.idempotency_key LIKE 'shared-welcome-card/%' THEN split_part(w.idempotency_key,'/',-2) END AS material
        FROM qintopia_agent_os.welcome_artifact_bindings b
        JOIN qintopia_agent_os.artifacts ar ON ar.id=b.artifact_id AND ar.artifact_type='welcome_card'
        JOIN qintopia_agent_os.work_items w ON w.id=ar.work_item_id
        JOIN qintopia_agent_os.welcome_upload_intents u ON u.artifact_id=ar.id AND u.status='registered' AND u.storage_ref=ar.artifact_uri AND u.content_hash=ar.content_hash
        WHERE (b.target_id IS NULL OR b.target_id=$7) AND b.case_id=$1 AND b.application_id=$2 AND b.case_version=$3 AND b.application_revision=$4 AND b.consent_version=$5 AND b.revoked_at IS NULL
          AND ar.metadata->>'shared_archive_resource'=$6
          AND right(u.storage_ref,64) ~ '^[a-f0-9]{64}$'
          AND u.storage_ref=concat('feishu-base://resident-welcome/',b.application_id,'/',ar.id,'/',right(u.storage_ref,64))
          AND ($8::text IS NULL OR (
            CASE WHEN w.idempotency_key LIKE 'shared-welcome-card/%' THEN split_part(w.idempotency_key,'/',-2)
                 ELSE ar.metadata->>'arrival_material' END=$8 AND right(u.storage_ref,64)=ANY($9::text[])))
        ORDER BY ar.created_at DESC,ar.id DESC LIMIT 2 FOR SHARE OF b,ar,u")
        .bind(case).bind(row.get::<Uuid,_>("application_id")).bind(row.get::<i64,_>("version"))
        .bind(row.get::<i64,_>("application_revision")).bind(row.get::<i64,_>("consent_version"))
        .bind(row.get::<String,_>("resource_sha256")).bind(row.get::<Uuid,_>("target"))
        .bind(material).bind(attachments).fetch_all(&mut **tx).await?;
    // A producer may have archived before the stay and resident were linked.
    // Read only completed, recorded uploads from the same application binding.
    let app: Uuid = row.get("application_id");
    let resource: String = row.get("resource_sha256");
    let originals = sqlx::query("SELECT w.id,w.metadata->'internal_card' AS card,split_part(w.idempotency_key,'/',5) AS material,
        split_part(w.idempotency_key,'/',6) AS template_hash
        FROM qintopia_agent_os.application_intake_states i
        JOIN qintopia_agent_os.business_property_bindings b ON b.tenant_key=i.tenant_key AND b.id=i.binding_id AND b.version=i.binding_version
            AND b.source_instance=i.source_instance AND b.property_id=i.property_id AND b.active
        JOIN qintopia_agent_os.collaboration_scopes sc ON sc.id=b.scope_id AND sc.tenant_key=b.tenant_key AND sc.status='active'
        JOIN qintopia_agent_os.welcome_applications a ON a.id=i.application_id AND a.resource_ref=i.resource_alias AND a.record_ref=i.record_ref AND a.source_instance=i.source_instance
        JOIN qintopia_agent_os.work_items w ON w.metadata->'internal_card' @> jsonb_build_object('application',a.id,'binding',b.id,'resource',$3::text,'status','registered')
        WHERE i.tenant_key=$1 AND a.id=$2 AND i.property_id=$4 AND i.completed_token=i.read_token
            AND w.status='completed' AND w.work_item_type='welcome_card' AND w.capability_key='resident_welcome.coordinate'
            AND NOT (w.metadata->'internal_card' ? 'receipt_only')
            AND w.idempotency_key LIKE concat('internal-card/',b.id,'/',a.id,'/',$3::text,'/%')
            AND ((w.metadata->'internal_card'->'source' @> jsonb_build_object('revision',a.revision,'consent_version',a.consent_version,'field_hash',a.field_hash))
                OR (w.metadata->'internal_card'->'source' IS NULL AND a.revision=1 AND a.consent_version=1))
            AND ($5::text IS NULL OR (split_part(w.idempotency_key,'/',5)=$5
                AND w.metadata->'internal_card'->>'token_hash'=ANY($6::text[])))
        LIMIT 2 FOR SHARE OF w,i,b,sc,a")
        .bind(&scope.tenant).bind(app).bind(&resource).bind(row.get::<String,_>("property_id"))
        .bind(material).bind(attachments).fetch_all(&mut **tx).await?;
    // Two rows are enough to detect ambiguity. Apply the current row's
    // material and attachment evidence *before* that limit on the next read.
    // A conflict is never an empty card or authorization to send text.
    let mismatch = cards.first().zip(originals.first()).is_some_and(|(c, w)| {
        let state: Value = w.get("card");
        state["token_hash"] != c.get::<&str, _>("token_hash")
            || state["digest"] != c.get::<&str, _>("content_hash")
    });
    if cards.len() > 1 || originals.len() > 1 || mismatch {
        ensure!(
            proof.is_none() && matches!(req.operation.as_str(), "context" | "refresh"),
            "card_version_ambiguous"
        );
        return Ok(json!({"selection_required":true}));
    }
    ensure!(
        proof.is_none() || !cards.is_empty() || !originals.is_empty(),
        "card_version_ambiguous"
    );
    if let Some(c) = cards.first() {
        let metadata: Value = c.get("metadata");
        let material = c
            .get::<Option<String>, _>("material")
            .or_else(|| metadata["arrival_material"].as_str().map(str::to_owned));
        ensure!(material.as_deref().is_none_or(super::sha), "source_changed");
        let token: String = c.get("token_hash");
        let hash: String = c.get("content_hash");
        if !metadata["arrival_archive"].is_null() {
            ensure!(
                originals
                    .first()
                    .is_some_and(|w| metadata["arrival_archive"] == json!(w.get::<Uuid, _>("id"))),
                "source_changed"
            );
        }
        return Ok(
            json!({"artifact":c.get::<Uuid,_>("id"),"digest":hash,"token_hash":token,"material":material}),
        );
    }
    let Some(w) = originals.first() else {
        return Ok(Value::Null);
    };
    let state: Value = w.get("card");
    let material: String = w.get("material");
    let template: String = w.get("template_hash");
    ensure!(
        super::sha(&material)
            && super::sha(&template)
            && state["token_hash"].as_str().is_some_and(super::sha)
            && state["digest"].as_str().is_some_and(super::sha)
            && (state["source"].is_null()
                || (state["source"]["material"] == material
                    && state["source"]["template"].as_str().is_some_and(|t| {
                        crate::resident_welcome::digest(t.as_bytes()) == template
                    }))),
        "source_changed"
    );
    Ok(
        json!({"archive_work":w.get::<Uuid,_>("id"),"digest":state["digest"],"token_hash":state["token_hash"],
        "material":material,"template_hash":template,"case_version":row.get::<i64,_>("version")}),
    )
}

// The authenticated host has read back the exact original attachment. Register
// its reference for this stay only. No renderer, upload, or new send occurs here.
pub(super) async fn associate(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    req: &Request,
) -> Result<Value> {
    let current = context::current(tx, scope, req).await?;
    let case = req.case_ref.unwrap();
    let card = &current["card"];
    ensure!(
        req.basis_hash.as_deref() == current["basis_hash"].as_str()
            && req
                .content_hash
                .as_deref()
                .is_some_and(|h| card["digest"] == h)
            && req
                .proof_hash
                .as_deref()
                .is_some_and(|h| card["token_hash"] == h)
            && card["archive_work"].is_string()
            && !current["parts"]
                .as_object()
                .unwrap()
                .values()
                .any(|v| v == "sending" || v == "unknown"),
        "source_changed"
    );
    let original: Uuid = serde_json::from_value(card["archive_work"].clone())?;
    let app: Uuid = serde_json::from_value(current["destination"]["application"].clone())?;
    // Bind each verified stay version separately. The original upload and
    // the receipts pointing to the old artifact remain immutable.
    let version: i64 = serde_json::from_value(card["case_version"].clone())?;
    let key = format!("arrival-original/{case}/{original}/{version}");
    let work = create_profile_work(tx, &key, "welcome_card", "erhua", "erhua", "completed").await?;
    let artifact = Uuid::new_v4();
    let storage = format!(
        "feishu-base://resident-welcome/{app}/{artifact}/{}",
        req.proof_hash.as_deref().unwrap()
    );
    let metadata = json!({"shared_archive_resource":current["resource_sha256"],"arrival_archive":original,"arrival_material":card["material"]});
    let created=sqlx::query("INSERT INTO qintopia_agent_os.artifacts(id,work_item_id,artifact_type,created_by_agent,content_hash,artifact_uri,metadata)
        VALUES($1,$2,'welcome_card','erhua',$3,$4,$5) ON CONFLICT DO NOTHING")
        .bind(artifact).bind(work).bind(&req.content_hash).bind(&storage).bind(metadata).execute(&mut **tx).await?;
    ensure!(created.rows_affected() == 1, "source_changed");
    sqlx::query("INSERT INTO qintopia_agent_os.welcome_artifact_bindings(artifact_id,case_id,application_id,application_revision,case_version,consent_version,template_version)
        SELECT $1,c.id,a.id,a.revision,c.version,a.consent_version,$3 FROM qintopia_agent_os.welcome_cases c JOIN qintopia_agent_os.welcome_applications a ON a.id=c.application_id WHERE c.id=$2")
        .bind(artifact).bind(case).bind(card["template_hash"].as_str()).execute(&mut **tx).await?;
    sqlx::query("INSERT INTO qintopia_agent_os.welcome_upload_intents(artifact_id,status,storage_ref,content_hash) VALUES($1,'registered',$2,$3)")
        .bind(artifact).bind(storage).bind(&req.content_hash).execute(&mut **tx).await?;
    audit(
        tx,
        Some(work),
        "arrival_original_verified",
        None,
        json!({"case_ref":case,"original_work":original,"artifact_ref":artifact}),
    )
    .await?;
    Ok(json!({"artifact":artifact}))
}
