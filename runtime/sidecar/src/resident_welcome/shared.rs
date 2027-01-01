//! Private host-only ledger for the shared card service. The authenticated Profile is
//! supplied by its gateway host, never by the model. No image bytes enter PostgreSQL.
use super::{
    delivery::check_eligibility,
    digest, foundation,
    state::evaluate_tx,
    store::{audit, create_profile_work},
};
use anyhow::{anyhow, ensure, Result};
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::{
    postgres::{PgPoolOptions, PgRow},
    PgPool, Postgres, Row, Transaction,
};
use std::io::{self, Read as _};
use uuid::Uuid;

mod internal;
mod manual;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    operation: String,
    record: String,
    profile: String,
    authorization: Option<ApplicationAuthorization>,
    #[serde(default)]
    material: String,
    #[serde(default)]
    resource: String,
    #[serde(default)]
    field_hash: String,
    #[serde(default)]
    template: String,
    work: Option<Uuid>,
    digest: Option<String>,
    attachment: Option<String>,
    artifact: Option<Uuid>,
    target: Option<String>,
    namespace: Option<String>,
    conversation: Option<String>,
    part: Option<String>,
    attempt: Option<Uuid>,
    outcome: Option<String>,
    receipt: Option<String>,
    manual: Option<manual::Turn>,
    evidence: Option<Uuid>,
    evidence_hash: Option<String>,
    content_hash: Option<String>,
    delivery_work: Option<Uuid>,
    #[serde(default)]
    internal_only: bool,
    #[serde(default)]
    receipt_only: bool,
}

#[derive(Deserialize)]
#[serde(tag = "scope", rename_all = "snake_case", deny_unknown_fields)]
enum ApplicationAuthorization {
    AssignedWork { owner: String },
    RegisteredApplications { record: String },
}

struct Scope {
    tenant: String,
    binding: Uuid,
    alias: String,
}

fn sha(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
}

fn storage_ref(app: Uuid, artifact: Uuid, token: &str) -> Result<String> {
    ensure!(
        !token.is_empty()
            && token.len() <= 256
            && token
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b)),
        "artifact_conflict"
    );
    Ok(format!(
        "feishu-base://resident-welcome/{app}/{artifact}/{}",
        digest(token.as_bytes())
    ))
}

pub async fn run() -> Result<()> {
    let output = match request_from_host().await {
        Ok(v) => json!({"ok":true,"result":v}),
        Err(e) => {
            let code = match e.to_string().as_str() {
                "permission_denied" => "permission_denied",
                "scope_unavailable" => "scope_unavailable",
                "case_not_ready" => "case_not_ready",
                "source_changed" => "source_changed",
                "artifact_conflict" => "artifact_conflict",
                "approval_required" => "approval_required",
                "invalid_request" => "invalid_request",
                _ => "ledger_unavailable",
            };
            json!({"ok":false,"error":code})
        }
    };
    println!("{output}");
    Ok(())
}

async fn request_from_host() -> Result<Value> {
    ensure!(
        std::env::var("QINTOPIA_WELCOME_SHARED_ENABLE").as_deref() == Ok("1"),
        "scope_unavailable"
    );
    let config = Scope {
        tenant: std::env::var("QINTOPIA_WELCOME_TENANT")?,
        binding: std::env::var("QINTOPIA_WELCOME_BINDING_ID")?.parse()?,
        alias: std::env::var("QINTOPIA_WELCOME_RESOURCE_ALIAS")?,
    };
    let mut bytes = Vec::new();
    io::stdin().take(8193).read_to_end(&mut bytes)?;
    ensure!(bytes.len() <= 8192, "invalid_request");
    let request: Request = serde_json::from_slice(&bytes)?;
    let database = std::env::var("QINTOPIA_WELCOME_DATABASE_URL")?;
    let url = url::Url::parse(&database)?;
    ensure!(
        matches!(url.scheme(), "postgres" | "postgresql")
            && url.host_str().is_some()
            && !matches!(url.path(), "" | "/" | "/qintopia_test")
            && url.fragment().is_none(),
        "scope_unavailable"
    );
    let pool = PgPoolOptions::new()
        .max_connections(3)
        .connect(&database)
        .await?;
    handle(&pool, &config, &request).await
}

async fn assigned_application(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    record: &str,
    owner: &str,
    require_consent: bool,
) -> Result<bool> {
    // The source intake stores two distinct work references. A record allowlist by
    // itself cannot give a Profile somebody else's active application assignment.
    let rule = match owner {
        "anan" => ("business_operation", "anan.pms"),
        "silaoshi" => ("application_review", "silaoshi.application_review"),
        _ => return Ok(false),
    };
    let row = sqlx::query("SELECT b.scope_id, a.id
        FROM qintopia_agent_os.business_property_bindings b
        JOIN qintopia_agent_os.collaboration_tenants ten ON ten.tenant_key=b.tenant_key AND ten.initialized AND ten.mode='live'
        JOIN qintopia_agent_os.collaboration_scopes sc ON sc.tenant_key=b.tenant_key AND sc.id=b.scope_id AND sc.status='active'
        JOIN qintopia_agent_os.application_intake_states i ON i.binding_id=b.id AND i.tenant_key=b.tenant_key AND i.binding_version=b.version AND i.source_instance=b.source_instance AND i.property_id=b.property_id
        JOIN qintopia_agent_os.welcome_applications a ON a.id=i.application_id AND a.resource_ref=i.resource_alias AND a.record_ref=i.record_ref AND a.source_instance=i.source_instance
        JOIN qintopia_agent_os.work_items w ON w.id=CASE WHEN $5='anan' THEN i.anan_work_id ELSE i.silaoshi_work_id END
        WHERE b.tenant_key=$1 AND b.id=$2 AND b.active AND i.resource_alias=$3 AND i.record_ref=$4
          AND i.completed_token IS NOT NULL AND a.valid AND (NOT $8 OR a.consent_active) AND w.target_agent=$5
          AND w.work_item_type=$6 AND w.capability_key=$7 AND w.source_type='application_readback'
          AND w.purpose='application_review' AND w.metadata->'local_only'='false'::jsonb
          AND w.status IN ('queued','processing','awaiting_review','awaiting_publish')
          AND (w.status<>'processing' OR w.claim_expires_at IS NULL OR w.claim_expires_at>clock_timestamp())
          AND w.payload @> jsonb_build_object('tenant_key',b.tenant_key,'binding',b.id,'application_ref',a.id,'application_revision',a.revision,'application_hash',a.field_hash,'valid',true)
        FOR SHARE OF b,sc,i,a,w")
        .bind(&scope.tenant).bind(scope.binding).bind(&scope.alias).bind(record).bind(owner)
        .bind(rule.0).bind(rule.1).bind(require_consent).fetch_optional(&mut **tx).await?;
    let Some(row) = row else {
        return Ok(false);
    };
    let basis = crate::person_collaboration::Store::current_application_identity_basis(
        tx,
        &scope.tenant,
        row.get("scope_id"),
        row.get("id"),
    )
    .await?;
    Ok(basis.is_some())
}

async fn authorized_application(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    req: &Request,
    require_consent: bool,
) -> Result<bool> {
    let personal_assignment = matches!(req.profile.as_str(), "anan" | "silaoshi");
    Ok(match &req.authorization {
        Some(ApplicationAuthorization::AssignedWork { owner })
            if !personal_assignment || owner == &req.profile =>
        {
            assigned_application(tx, scope, &req.record, owner, require_consent).await?
        }
        Some(ApplicationAuthorization::RegisteredApplications { record }) => {
            !personal_assignment && record == &req.record
        }
        _ => false,
    })
}

// Manual media deliveries predate stage-specific receipts. A prior send
// cannot be attributed to one of the two phases. Do not infer that it was
// unsent, even when the original property binding has since been retired.
pub(super) async fn check_manual_history(
    tx: &mut Transaction<'_, Postgres>,
    tenant: &str,
    application: Uuid,
    target: Uuid,
    case: Uuid,
) -> Result<()> {
    // Manual sends required exactly one case in the property. When more
    // stays have since been linked, use the original image binding only
    // if it distinguishes this stay. Retired building targets still count.
    let conflict: bool = sqlx::query_scalar(
        "WITH history AS (
           SELECT t.id AS target, p.part, w.metadata->'manual_welcome' AS claim
           FROM qintopia_agent_os.welcome_targets current
           JOIN qintopia_agent_os.business_property_bindings b
             ON b.source_instance=current.source_instance AND b.property_id=current.property_id
           JOIN qintopia_agent_os.welcome_targets t
             ON t.source_instance=b.source_instance AND t.property_id=b.property_id AND t.kind='building'
           CROSS JOIN (VALUES ('image'),('text')) p(part)
           JOIN qintopia_agent_os.work_items w ON w.idempotency_key=
             concat('manual-welcome/',b.id,'/',
               CASE WHEN w.metadata->'manual_welcome' ? 'case_ref'
                 THEN split_part(w.idempotency_key,'/',3) ELSE $2::uuid::text END,
               '/',t.id,'/',p.part)
           WHERE b.tenant_key=$1 AND current.id=$3 AND w.metadata ? 'manual_welcome'
        ), stays AS (
           SELECT c.id FROM qintopia_agent_os.welcome_cases c
           JOIN qintopia_agent_os.welcome_targets t
             ON c.source_instance=t.source_instance AND c.property_id=t.property_id
           WHERE t.id=$3 AND c.application_id=$2
        )
        SELECT EXISTS(SELECT 1 FROM history h
          WHERE h.claim->>'status' IS DISTINCT FROM 'not_sent'
          AND CASE WHEN h.claim ? 'case_ref' THEN h.claim->>'case_ref'=$4::uuid::text
              -- Text never had an artifact binding. With no case reference
              -- a different building cannot prove it belonged to another stay.
              ELSE h.part='text' OR h.target=$3 OR NOT EXISTS (SELECT 1 FROM stays WHERE id<>$4)
                OR (h.part='image' AND (
                    SELECT bool_and(ab.case_id=$4) FROM qintopia_agent_os.welcome_artifact_bindings ab
                    JOIN qintopia_agent_os.artifacts a ON a.id=ab.artifact_id
                    JOIN stays ON stays.id=ab.case_id
                    WHERE ab.application_id=$2 AND a.artifact_type='welcome_card'
                      AND a.content_hash=h.claim->>'digest'))
              END)",
    )
    .bind(tenant)
    .bind(application)
    .bind(target)
    .bind(case)
    .fetch_one(&mut **tx)
    .await?;
    ensure!(!conflict, "arrival_phase_conflict");
    Ok(())
}

// Both archive paths hold the tenant lock before checking the same Feishu
// cell. A changed template, material or stay key must never conceal a pending
// upload. The owning work can still reconcile its original token and digest.
async fn check_pending_upload(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    application: Uuid,
    r: &Request,
    key: &str,
) -> Result<()> {
    if !matches!(r.operation.as_str(), "open" | "register" | "begin_upload") {
        return Ok(());
    }
    let other: bool = sqlx::query_scalar(
        "SELECT EXISTS(
          SELECT 1 FROM qintopia_agent_os.work_items w
          WHERE w.work_item_type='welcome_card' AND w.idempotency_key<>$1
            AND w.metadata->'internal_card' @> $2
            AND w.metadata->'internal_card'->>'status' IN ('uploading','unknown')
          UNION ALL
          SELECT 1 FROM qintopia_agent_os.welcome_upload_intents u
          JOIN qintopia_agent_os.welcome_artifact_bindings b ON b.artifact_id=u.artifact_id
          JOIN qintopia_agent_os.artifacts ar ON ar.id=u.artifact_id
          JOIN qintopia_agent_os.work_items w ON w.id=ar.work_item_id
          WHERE b.application_id=$3 AND ar.metadata->>'shared_archive_resource'=$4
            AND u.status IN ('uploading','unknown') AND w.idempotency_key<>$1
            AND coalesce(w.metadata->'shared_upload_claim'->>'binding',$5)=$5)",
    )
    .bind(key)
    .bind(json!({"binding":scope.binding,"application":application,"resource":r.resource}))
    .bind(application)
    .bind(&r.resource)
    .bind(scope.binding.to_string())
    .fetch_one(&mut **tx)
    .await?;
    ensure!(!other, "source_changed");
    Ok(())
}

async fn known_attachments(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    application: Uuid,
    resource: &str,
) -> Result<Vec<String>> {
    sqlx::query_scalar("SELECT DISTINCT right(u.storage_ref,64)
            FROM qintopia_agent_os.welcome_artifact_bindings prior
            JOIN qintopia_agent_os.artifacts ar ON ar.id=prior.artifact_id AND ar.artifact_type='welcome_card'
            JOIN qintopia_agent_os.welcome_upload_intents u ON u.artifact_id=ar.id AND u.status='registered' AND u.content_hash=ar.content_hash AND u.storage_ref=ar.artifact_uri
            WHERE prior.application_id=$1 AND ar.metadata->>'shared_archive_resource'=$2
              AND right(u.storage_ref,64) ~ '^[a-f0-9]{64}$'
              AND u.storage_ref=concat('feishu-base://resident-welcome/',prior.application_id,'/',ar.id,'/',right(u.storage_ref,64))
            UNION SELECT metadata->'internal_card'->>'token_hash' FROM qintopia_agent_os.work_items
            WHERE work_item_type='welcome_card' AND status='completed' AND metadata->'internal_card' @> $3")
            .bind(application).bind(resource)
            .bind(json!({"binding":scope.binding,"application":application,"resource":resource,"status":"registered"}))
            .fetch_all(&mut **tx).await.map_err(Into::into)
}

// A receipt-only settlement permanently retires its work key. Derive
// the successor from that immutable work ID, keeping ordinary reopens
// idempotent even when the resident restores the exact previous photo.
async fn current_card_key(tx: &mut Transaction<'_, Postgres>, base: String) -> Result<String> {
    let mut key = base.clone();
    while let Some(previous) = sqlx::query_scalar::<_,Uuid>(
        "SELECT id FROM qintopia_agent_os.work_items
         WHERE idempotency_key=$1 AND work_item_type='welcome_card'
           AND capability_key='resident_welcome.coordinate' AND status='completed'
           AND (metadata->'internal_card' @> jsonb_build_object('receipt_only',true,'status','registered')
             OR metadata ? 'shared_upload_receipt') FOR SHARE",
    ).bind(&key).fetch_optional(&mut **tx).await? {
        key=format!("{base}~{previous}");
    }
    Ok(key)
}

fn matches_card_key(key: &str, base: &str) -> bool {
    key == base
        || key
            .strip_prefix(base)
            .and_then(|rest| rest.strip_prefix('~'))
            .is_some_and(|id| Uuid::parse_str(id).is_ok())
}

async fn register_attachment(
    tx: &mut Transaction<'_, Postgres>,
    work: Uuid,
    artifact: Uuid,
    uri: &str,
) -> Result<()> {
    let updated = sqlx::query(
        "UPDATE qintopia_agent_os.welcome_upload_intents
         SET status='registered',storage_ref=$2,updated_at=now()
         WHERE artifact_id=$1 AND (storage_ref IS NULL OR storage_ref=$2)",
    )
    .bind(artifact)
    .bind(uri)
    .execute(&mut **tx)
    .await?;
    ensure!(updated.rows_affected() == 1, "artifact_conflict");
    let updated = sqlx::query(
        "UPDATE qintopia_agent_os.artifacts SET artifact_uri=$2
         WHERE id=$1 AND (artifact_uri IS NULL OR artifact_uri=$2)",
    )
    .bind(artifact)
    .bind(uri)
    .execute(&mut **tx)
    .await?;
    ensure!(updated.rows_affected() == 1, "artifact_conflict");
    sqlx::query(
        "UPDATE qintopia_agent_os.work_items
         SET status='completed',metadata=metadata-'shared_upload_claim' WHERE id=$1",
    )
    .bind(work)
    .execute(&mut **tx)
    .await?;
    Ok(())
}

// Reconcile the old upload without reopening its card for this stay. A
// changed key must not hide the original attempt from its issuing host.
async fn shared_receipt(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    req: &Request,
    basis: &PgRow,
    current: &str,
) -> Result<Option<Value>> {
    let open = req.operation == "open";
    if !open && !req.receipt_only {
        return Ok(None);
    }
    ensure!(
        open || (req.operation == "finish_upload" && req.work.is_some() && req.attempt.is_some()),
        "invalid_request"
    );
    let app: Uuid = basis.get("application_id");
    let owner = json!({"tenant":scope.tenant,"binding":scope.binding,"profile":req.profile});
    let row = sqlx::query(
        "SELECT w.id,w.idempotency_key,b.case_id,ar.id AS artifact,ar.content_hash,
              b.template_version, b.case_version,b.application_revision,
              split_part(w.idempotency_key,'/',-2) AS material,
              coalesce(w.metadata->'shared_upload_claim',w.metadata->'shared_upload_receipt') AS claim,
              u.status,u.storage_ref
         FROM qintopia_agent_os.welcome_artifact_bindings b
         JOIN qintopia_agent_os.artifacts ar ON ar.id=b.artifact_id AND ar.artifact_type='welcome_card'
         JOIN qintopia_agent_os.welcome_upload_intents u ON u.artifact_id=ar.id AND u.content_hash=ar.content_hash
         JOIN qintopia_agent_os.work_items w ON w.id=ar.work_item_id AND w.work_item_type='welcome_card'
              AND w.capability_key='resident_welcome.coordinate'
         JOIN qintopia_agent_os.welcome_cases original ON original.id=b.case_id
         WHERE original.source_instance=$1 AND original.property_id=$8
           AND b.application_id=$2 AND ar.metadata->>'shared_archive_resource'=$3
           AND (($4 AND w.idempotency_key<>$5) OR (NOT $4 AND w.id=$6))
           AND ((u.status='uploading' AND w.metadata->'shared_upload_claim' @> $7)
             OR (NOT $4 AND u.status='registered' AND b.revoked_at IS NOT NULL
                 AND w.metadata->'shared_upload_receipt' @> $7))
         LIMIT 1 FOR UPDATE OF b,ar,u,w")
        .bind(basis.get::<&str,_>("source_instance")).bind(app).bind(&req.resource).bind(open).bind(current).bind(req.work).bind(owner)
        .bind(basis.get::<&str,_>("property_id"))
        .fetch_optional(&mut **tx).await?;
    let Some(row) = row else {
        ensure!(open, "artifact_conflict");
        return Ok(None);
    };
    let work: Uuid = row.get("id");
    let case: Uuid = row.get("case_id");
    let old: &str = row.get("idempotency_key");
    let template: &str = row.get("template_version");
    let material: &str = row.get("material");
    let hash: &str = row.get("content_hash");
    let claim: Value = row.get("claim");
    let attempt = claim["attempt"]
        .as_str()
        .and_then(|v| Uuid::parse_str(v).ok())
        .ok_or_else(|| anyhow!("artifact_conflict"))?;
    let version: i64 = row.get("case_version");
    let revision: i64 = row.get("application_revision");
    ensure!(
        sha(material)
            && sha(hash)
            && matches_card_key(
                old,
                &format!(
                    "shared-welcome-card/{case}/{version}/{revision}/{template}/{material}/{}",
                    req.resource
                )
            ),
        "artifact_conflict"
    );
    if open {
        check_pending_upload(tx, scope, app, req, old).await?;
        return Ok(Some(
            json!({"work":work,"attempt":attempt,"digest":hash,"upload_status":"uploading",
            "receipt_only":true,"receipt_material":material,"receipt_template_hash":digest(template.as_bytes())}),
        ));
    }
    ensure!(
        req.attempt == Some(attempt)
            && req.material == material
            && req.template == template
            && req.digest.as_deref() == Some(hash),
        "artifact_conflict"
    );
    let artifact: Uuid = row.get("artifact");
    let uri = storage_ref(
        app,
        artifact,
        req.attachment
            .as_deref()
            .ok_or_else(|| anyhow!("artifact_conflict"))?,
    )?;
    if row.get::<&str, _>("status") == "registered" {
        ensure!(
            row.get::<Option<&str>, _>("storage_ref") == Some(&uri),
            "artifact_conflict"
        );
    } else {
        sqlx::query("UPDATE qintopia_agent_os.welcome_artifact_bindings SET revoked_at=coalesce(revoked_at,now()) WHERE artifact_id=$1")
            .bind(artifact).execute(&mut **tx).await?;
        sqlx::query("UPDATE qintopia_agent_os.work_items SET metadata=jsonb_set(metadata,'{shared_upload_receipt}',$2) WHERE id=$1")
            .bind(work).bind(claim).execute(&mut **tx).await?;
        register_attachment(tx, work, artifact, &uri).await?;
        audit(
            tx,
            Some(work),
            "shared_card_attachment_verified",
            None,
            json!({"artifact_ref":artifact,"profile":req.profile,"historical":true}),
        )
        .await?;
    }
    Ok(Some(json!({"artifact":artifact,"historical":true})))
}

async fn handle(pool: &PgPool, scope: &Scope, req: &Request) -> Result<Value> {
    ensure!(
        req.record.starts_with("rec")
            && (4..=103).contains(&req.record.len())
            && req.record.bytes().all(|b| b.is_ascii_alphanumeric())
            && !req.profile.is_empty()
            && req.profile.len() <= 64
            && req
                .profile
                .bytes()
                .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b"_-".contains(&b)),
        "invalid_request"
    );
    let mut tx = pool.begin().await?;
    if matches!(
        req.operation.as_str(),
        "profile_assignment" | "notice_assignment"
    ) {
        let assigned = assigned_application(
            &mut tx,
            scope,
            &req.record,
            &req.profile,
            req.operation == "profile_assignment",
        )
        .await?;
        tx.commit().await?;
        return Ok(json!({"assigned":assigned}));
    }
    ensure!(
        !req.template.is_empty()
            && req.template.len() <= 80
            && sha(&req.field_hash)
            && sha(&req.material)
            && sha(&req.resource),
        "invalid_request"
    );
    // A post-send receipt must survive changes in consent, scope or approvals while the
    // provider was handling the already-authorized attempt. It cannot initiate an effect.
    if req.operation == "finish_send" {
        let output = finish_send(&mut tx, scope, req).await?;
        tx.commit().await?;
        return Ok(output);
    }
    if req.operation == "finish_manual" {
        let output = manual::finish(&mut tx, scope, req).await?;
        tx.commit().await?;
        return Ok(output);
    }
    if req.operation == "cancel_unstarted_upload" {
        // The caller lost authorization before calling the provider. Only the same
        // host attempt can release its own untouched intent, even after revocation.
        let attempt = req.attempt.ok_or_else(|| anyhow!("invalid_request"))?;
        if req.internal_only {
            internal::check(req)?;
            let cleared=sqlx::query("UPDATE qintopia_agent_os.work_items SET metadata=jsonb_set(metadata,'{internal_card,status}',to_jsonb('prepared'::text)) WHERE id=$1 AND metadata->'internal_card' @> $2")
                .bind(req.work).bind(json!({"binding":scope.binding,"attempt":attempt,"profile":req.profile,"status":"uploading"})).execute(&mut *tx).await?;
            ensure!(cleared.rows_affected() == 1, "artifact_conflict");
            tx.commit().await?;
            return Ok(json!({"released":true}));
        }
        let claim = json!({"attempt":attempt,"profile":req.profile,"tenant":scope.tenant,"binding":scope.binding});
        let cleared = sqlx::query("UPDATE qintopia_agent_os.work_items SET metadata=metadata-'shared_upload_claim' WHERE id=$1 AND metadata->'shared_upload_claim'=$2")
            .bind(req.work).bind(claim).execute(&mut *tx).await?;
        ensure!(cleared.rows_affected() == 1, "artifact_conflict");
        sqlx::query("UPDATE qintopia_agent_os.welcome_upload_intents u SET status='prepared',updated_at=now() FROM qintopia_agent_os.artifacts ar WHERE ar.work_item_id=$1 AND u.artifact_id=ar.id AND u.status='uploading' AND u.storage_ref IS NULL")
            .bind(req.work).execute(&mut *tx).await?;
        tx.commit().await?;
        return Ok(json!({"released":true}));
    }
    // Governance writers and target decisions take this lock before case rows.
    let live_tenant = sqlx::query("SELECT 1 FROM qintopia_agent_os.collaboration_tenants WHERE tenant_key=$1 AND initialized AND mode='live' FOR UPDATE")
        .bind(&scope.tenant).fetch_optional(&mut *tx).await?;
    ensure!(live_tenant.is_some(), "scope_unavailable");
    if matches!(req.operation.as_str(), "manual_context" | "begin_manual") {
        let output = manual::start(&mut tx, scope, req).await?;
        tx.commit().await?;
        return Ok(output);
    }
    // Read the represented owner's assignment under the same locks as the write.
    // The actual caller remains the principal for audit, claims and recovery.
    ensure!(
        authorized_application(&mut tx, scope, req, true).await?,
        "permission_denied"
    );
    if req.internal_only {
        let output = internal::archive(&mut tx, scope, req).await?;
        tx.commit().await?;
        return Ok(output);
    }
    let rows=sqlx::query("SELECT c.id AS case_id,c.version,a.id AS application_id,a.revision,a.consent_version,s.execution_epoch,c.source_instance,c.property_id,b.scope_id
        FROM qintopia_agent_os.business_property_bindings b
        JOIN qintopia_agent_os.collaboration_scopes sc ON sc.tenant_key=b.tenant_key AND sc.id=b.scope_id AND sc.status='active'
        JOIN qintopia_agent_os.application_intake_states i ON i.tenant_key=b.tenant_key AND i.binding_id=b.id AND i.binding_version=b.version AND i.source_instance=b.source_instance AND i.property_id=b.property_id
        JOIN qintopia_agent_os.welcome_applications a ON a.id=i.application_id AND a.source_instance=i.source_instance AND a.resource_ref=i.resource_alias AND a.record_ref=i.record_ref
        JOIN qintopia_agent_os.welcome_cases c ON c.application_id=a.id AND c.source_instance=b.source_instance AND c.property_id=b.property_id AND c.person_id=a.person_id
        JOIN qintopia_identity.source_identity_links l ON l.id=c.identity_link_id AND l.subject_type='pms_occupant' AND l.source_ref=c.occupant_id AND l.status='confirmed' AND l.version=c.identity_version AND l.person_id=c.person_id
        JOIN qintopia_agent_os.welcome_identity_scopes ids ON ids.namespace=l.namespace AND ids.source_instance=c.source_instance AND ids.property_id=c.property_id
        JOIN qintopia_agent_os.welcome_sources s ON s.source_instance=c.source_instance AND s.property_id=c.property_id
        WHERE b.tenant_key=$1 AND b.id=$2 AND b.active AND i.resource_alias=$3 AND i.record_ref=$4 AND i.completed_token IS NOT NULL
          AND a.field_hash=$5 AND a.valid AND a.consent_active AND s.mode='live' AND s.enabled AND NOT s.rebuilding AND s.execution_epoch>0 AND s.admission_after IS NOT NULL
        ORDER BY c.id LIMIT 2 FOR UPDATE OF c FOR SHARE OF b,sc,i,a,l,ids,s")
        .bind(&scope.tenant).bind(scope.binding).bind(&scope.alias).bind(&req.record).bind(&req.field_hash)
        .fetch_all(&mut *tx).await?;
    ensure!(rows.len() == 1, "case_not_ready");
    let basis = &rows[0];
    let current_identity = crate::person_collaboration::Store::current_application_identity_basis(
        &mut tx,
        &scope.tenant,
        basis.get("scope_id"),
        basis.get("application_id"),
    )
    .await?;
    ensure!(current_identity.is_some(), "case_not_ready");
    let case: Uuid = basis.get("case_id");
    require_card_readiness(&mut tx, &scope.tenant, case, &req.operation).await?;
    let version: i64 = basis.get("version");
    let revision: i64 = basis.get("revision");
    let key = format!(
        "shared-welcome-card/{case}/{version}/{revision}/{}/{}/{}",
        req.template, req.material, req.resource
    );
    let key = current_card_key(&mut tx, key).await?;
    if let Some(result) = shared_receipt(&mut tx, scope, req, basis, &key).await? {
        tx.commit().await?;
        return Ok(result);
    }
    check_pending_upload(&mut tx, scope, basis.get("application_id"), req, &key).await?;
    let work: Uuid = if req.operation == "open" {
        create_profile_work(
            &mut tx,
            &key,
            "welcome_card",
            &req.profile,
            &req.profile,
            "processing",
        )
        .await?
    } else {
        sqlx::query_scalar("SELECT id FROM qintopia_agent_os.work_items WHERE id=$1 AND idempotency_key=$2 AND work_item_type='welcome_card' FOR UPDATE")
            .bind(req.work).bind(&key).fetch_optional(&mut *tx).await?.ok_or_else(||anyhow!("source_changed"))?
    };
    let existing=sqlx::query("SELECT ar.id,ar.content_hash,u.status AS upload_status,right(u.storage_ref,64) AS token_hash FROM qintopia_agent_os.artifacts ar
        JOIN qintopia_agent_os.welcome_artifact_bindings b ON b.artifact_id=ar.id
        JOIN qintopia_agent_os.welcome_upload_intents u ON u.artifact_id=ar.id
        WHERE ar.work_item_id=$1 AND b.case_id=$2 AND b.revoked_at IS NULL AND ar.artifact_type='welcome_card' ORDER BY ar.created_at LIMIT 2")
        .bind(work).bind(case).fetch_all(&mut *tx).await?;
    ensure!(existing.len() <= 1, "artifact_conflict");
    let item = existing.first();
    if item.is_none() {
        let stale: bool = sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM qintopia_agent_os.artifacts WHERE work_item_id=$1 AND artifact_type='welcome_card')")
            .bind(work).fetch_one(&mut *tx).await?;
        ensure!(!stale, "artifact_conflict");
    }
    // An older accepted revision in this exact cell may coexist with a new card.
    // Its token hash only identifies known content; it grants no access or send.
    let known: Vec<String> = if req.operation == "open" && item.is_none() {
        known_attachments(&mut tx, scope, basis.get("application_id"), &req.resource).await?
    } else {
        Vec::new()
    };
    let output = match req.operation.as_str() {
        "open" => json!({"work":work,"digest":item.map(|r|r.get::<String,_>("content_hash")),
                          "upload_status":item.map(|r|r.get::<String,_>("upload_status")),
                          "token_hash":item.and_then(|r|r.get::<Option<String>,_>("token_hash")),"known_attachments":known}),
        "register" => {
            let hash = req
                .digest
                .as_deref()
                .filter(|d| sha(d))
                .ok_or_else(|| anyhow!("invalid_request"))?;
            if let Some(row) = item {
                ensure!(
                    row.get::<String, _>("content_hash") == hash,
                    "artifact_conflict"
                );
                json!({"artifact":row.get::<Uuid,_>("id"),"upload_status":row.get::<String,_>("upload_status")})
            } else {
                let artifact:Uuid=sqlx::query_scalar("INSERT INTO qintopia_agent_os.artifacts(work_item_id,artifact_type,created_by_agent,content_hash,review_status,metadata) VALUES($1,'welcome_card',$2,$3,'pending',$4) RETURNING id")
                    .bind(work).bind(&req.profile).bind(hash).bind(json!({"shared_archive_resource":req.resource})).fetch_one(&mut *tx).await?;
                sqlx::query("INSERT INTO qintopia_agent_os.welcome_artifact_bindings(artifact_id,case_id,application_id,application_revision,case_version,consent_version,template_version) VALUES($1,$2,$3,$4,$5,$6,$7)")
                    .bind(artifact).bind(case).bind(basis.get::<Uuid,_>("application_id")).bind(revision).bind(version).bind(basis.get::<i64,_>("consent_version")).bind(&req.template).execute(&mut *tx).await?;
                let pinned = req
                    .attachment
                    .as_deref()
                    .map(|t| storage_ref(basis.get("application_id"), artifact, t))
                    .transpose()?;
                let status = if pinned.is_some() {
                    "uploading"
                } else {
                    "prepared"
                };
                sqlx::query("INSERT INTO qintopia_agent_os.welcome_upload_intents(artifact_id,content_hash,storage_ref,status) VALUES($1,$2,$3,$4)")
                    .bind(artifact).bind(hash).bind(pinned).bind(status).execute(&mut *tx).await?;
                audit(
                    &mut tx,
                    Some(work),
                    "shared_card_generated",
                    None,
                    json!({"artifact_ref":artifact,"profile":req.profile}),
                )
                .await?;
                json!({"artifact":artifact,"upload_status":status})
            }
        }
        "begin_upload" | "finish_upload" => {
            let row = item.ok_or_else(|| anyhow!("artifact_conflict"))?;
            let artifact: Uuid = row.get("id");
            ensure!(
                req.digest.as_deref() == Some(row.get::<&str, _>("content_hash")),
                "artifact_conflict"
            );
            if req.operation == "begin_upload" {
                let r=sqlx::query("UPDATE qintopia_agent_os.welcome_upload_intents SET status='uploading',updated_at=now() WHERE artifact_id=$1 AND status='prepared'")
                    .bind(artifact).execute(&mut *tx).await?;
                if r.rows_affected() == 1 {
                    let attempt = Uuid::new_v4();
                    let claim = json!({"shared_upload_claim":{"attempt":attempt,"profile":req.profile,"tenant":scope.tenant,"binding":scope.binding}});
                    sqlx::query(
                        "UPDATE qintopia_agent_os.work_items SET metadata=metadata||$2 WHERE id=$1",
                    )
                    .bind(work)
                    .bind(claim)
                    .execute(&mut *tx)
                    .await?;
                    json!({"started":true,"attempt":attempt})
                } else {
                    json!({"started":false})
                }
            } else {
                let token = req
                    .attachment
                    .as_deref()
                    .ok_or_else(|| anyhow!("artifact_conflict"))?;
                let uri = storage_ref(basis.get("application_id"), artifact, token)?;
                register_attachment(&mut tx, work, artifact, &uri).await?;
                if row.get::<&str, _>("upload_status") != "registered" {
                    audit(
                        &mut tx,
                        Some(work),
                        "shared_card_attachment_verified",
                        None,
                        json!({"artifact_ref":artifact,"profile":req.profile}),
                    )
                    .await?;
                }
                json!({"artifact":artifact})
            }
        }
        "begin_send" => {
            let row = item.ok_or_else(|| anyhow!("artifact_conflict"))?;
            ensure!(
                row.get::<&str, _>("upload_status") == "registered"
                    && req.artifact == Some(row.get("id")),
                "artifact_conflict"
            );
            begin_send(pool, &mut tx, scope, req, basis, work).await?
        }
        _ => anyhow::bail!("invalid_request"),
    };
    tx.commit().await?;
    Ok(output)
}

pub(super) async fn require_card_readiness(
    tx: &mut Transaction<'_, Postgres>,
    tenant: &str,
    case: Uuid,
    operation: &str,
) -> Result<()> {
    let readiness = evaluate_tx(tx, case).await?;
    if readiness.card_ready {
        return Ok(());
    }
    ensure!(
        readiness.reasons == ["not_admitted"]
            && matches!(
                operation,
                "open" | "register" | "begin_upload" | "finish_upload"
            ),
        "case_not_ready"
    );
    super::arrival::require_archive_basis(tx, tenant, case).await
}

async fn begin_send(
    pool: &PgPool,
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    r: &Request,
    b: &PgRow,
    card_work: Uuid,
) -> Result<Value> {
    let part = r
        .part
        .as_deref()
        .ok_or_else(|| anyhow!("invalid_request"))?;
    ensure!(
        matches!(part, "image" | "text")
            && r.target
                .as_ref()
                .is_some_and(|s| !s.is_empty() && s.len() <= 80),
        "invalid_request"
    );
    let case: Uuid = b.get("case_id");
    let target_row=sqlx::query("SELECT t.*,f.tenant_key FROM qintopia_agent_os.welcome_targets t LEFT JOIN qintopia_agent_os.welcome_foundation_targets f ON f.target_id=t.id
        WHERE t.source_instance=$1 AND t.property_id=$2 AND t.namespace=$3 AND t.conversation_ref=$4 AND t.enabled FOR SHARE OF t")
        .bind(b.get::<&str,_>("source_instance")).bind(b.get::<&str,_>("property_id")).bind(r.namespace.as_deref()).bind(r.conversation.as_deref())
        .fetch_optional(&mut **tx).await?.ok_or_else(||anyhow!("approval_required"))?;
    let target: Uuid = target_row.get("id");
    ensure!(
        !super::arrival::owns_building(tx, case, target).await?,
        "approval_required"
    );
    if let Some(status) =
        manual::existing(tx, scope.binding, b.get("application_id"), target, part).await?
    {
        // A manual receipt belongs to the same original destination even after reconfiguration.
        return Ok(
            json!({"status":if status == "sending" || status == "unknown" {"unknown"} else {"needs_review"}}),
        );
    }
    let tenant: Option<String> = target_row.get("tenant_key");
    ensure!(
        tenant.as_ref().is_none_or(|t| t == &scope.tenant),
        "scope_unavailable"
    );
    let phase = if target_row.get::<&str, _>("kind") == "internal" {
        "internal"
    } else {
        "formal"
    };
    let existing=sqlx::query("SELECT a.status,a.execution_epoch,coalesce(a.artifact_id,ap.artifact_id) AS sent_artifact FROM qintopia_agent_os.welcome_actions a LEFT JOIN qintopia_agent_os.welcome_approvals ap ON ap.id=a.approval_id WHERE a.case_id=$1 AND a.target_id=$2 AND a.phase=$3 AND a.part=$4 FOR UPDATE OF a")
        .bind(case).bind(target).bind(phase).bind(part).fetch_optional(&mut **tx).await?;
    if let Some(ref row) = existing {
        match row.get::<&str, _>("status") {
            "sending" | "unknown" | "claimed" => return Ok(json!({"status":"unknown"})),
            "failed" => return Ok(json!({"status":"failed"})),
            "succeeded" => {}
            _ if row.get::<i64, _>("execution_epoch") != b.get::<i64, _>("execution_epoch") => {
                return Ok(json!({"status":"needs_review"}))
            }
            _ => {}
        }
    }
    let artifact = if part == "image" {
        r.artifact.ok_or_else(|| anyhow!("artifact_conflict"))?
    } else if tenant.is_some() && phase == "formal" {
        foundation::shared_template_text(tx, case, target, &r.profile)
            .await
            .map_err(|_| anyhow!("approval_required"))?
    } else {
        // Only explicitly targeted text is admissible. No arbitrary model-authored text.
        let text:Option<Uuid>=sqlx::query_scalar("SELECT a.id FROM qintopia_agent_os.artifacts a JOIN qintopia_agent_os.welcome_artifact_bindings ab ON ab.artifact_id=a.id WHERE ab.case_id=$1 AND ab.target_id=$2 AND ab.revoked_at IS NULL AND ab.case_version=$3 AND ab.application_revision=$4 AND a.artifact_type='welcome_text' ORDER BY a.created_at DESC,a.id DESC LIMIT 1")
            .bind(case).bind(target).bind(b.get::<i64,_>("version")).bind(b.get::<i64,_>("revision")).fetch_optional(&mut **tx).await?;
        let Some(text) = text else {
            return Ok(json!({"status":"awaiting_approval"}));
        };
        text
    };
    if let Some(row) = existing
        .as_ref()
        .filter(|row| row.get::<&str, _>("status") == "succeeded")
    {
        let same = row.get::<Option<Uuid>, _>("sent_artifact") == Some(artifact);
        return Ok(json!({"status":if same {"sent"} else {"needs_review"}}));
    }
    let (approval, publish, publish_version, authority) = if tenant.is_some() {
        // The building/community rule, approved artifact version and live memberships
        // are re-evaluated together by the existing foundation consumer. Its rules do
        // not grant automatic internal publication.
        let proof =
            match foundation::decision(pool, tx, case, target, phase, artifact, "live").await {
                Ok(p) => p,
                Err(e) if e.downcast_ref::<sqlx::Error>().is_some() => return Err(e),
                Err(_) => return Ok(json!({"status":"awaiting_approval"})),
            };
        (
            proof["approval_ref"]
                .as_str()
                .map(Uuid::parse_str)
                .transpose()?,
            None,
            None,
            Some(proof),
        )
    } else {
        // Legacy/independent target requires its own exact human approval and publish grant.
        let pair=sqlx::query("SELECT ap.id AS approval,pg.id AS publish,pg.version FROM qintopia_agent_os.welcome_approvals ap JOIN qintopia_agent_os.welcome_grants pg ON pg.target_id=ap.target_id AND pg.action='publish' AND pg.revoked_at IS NULL AND pg.valid_from<=now() AND pg.expires_at>now()
            WHERE ap.target_id=$1 AND ap.phase=$2 AND ap.artifact_id=$3 AND ap.revoked_at IS NULL AND ap.foundation_basis IS NULL ORDER BY ap.created_at DESC,pg.expires_at DESC LIMIT 1")
            .bind(target).bind(phase).bind(artifact).fetch_optional(&mut **tx).await?;
        let Some(pair) = pair else {
            return Ok(json!({"status":"awaiting_approval"}));
        };
        let approval: Uuid = pair.get("approval");
        let publish: Uuid = pair.get("publish");
        let checked = async {
            crate::person_collaboration::assert_welcome_operations_review(
                pool,
                tx,
                &scope.tenant,
                b.get("scope_id"),
                case,
                artifact,
            )
            .await?;
            check_eligibility(tx, case, approval, publish).await
        }
        .await;
        if let Err(e) = checked {
            if e.downcast_ref::<sqlx::Error>().is_some() {
                return Err(e);
            }
            return Ok(json!({"status":"awaiting_approval"}));
        }
        (
            Some(approval),
            Some(publish),
            Some(pair.get::<i64, _>("version")),
            None,
        )
    };
    // Do not send an obsolete approved version if a newer image/text has been created.
    let current:Option<Uuid>=sqlx::query_scalar("SELECT a.id FROM qintopia_agent_os.artifacts a JOIN qintopia_agent_os.welcome_artifact_bindings ab ON ab.artifact_id=a.id WHERE ab.case_id=$1 AND ab.case_version=$2 AND ab.revoked_at IS NULL AND ab.application_revision=$3 AND ab.consent_version=$4 AND a.artifact_type=$5 AND (ab.target_id=$6 OR (ab.target_id IS NULL AND a.artifact_type='welcome_card')) ORDER BY a.created_at DESC,a.id DESC LIMIT 1")
        .bind(case).bind(b.get::<i64,_>("version")).bind(b.get::<i64,_>("revision")).bind(b.get::<i64,_>("consent_version")).bind(if part=="image"{"welcome_card"}else{"welcome_text"}).bind(target).fetch_optional(&mut **tx).await?;
    if current != Some(artifact) {
        return Ok(json!({"status":"awaiting_approval"}));
    }
    let key = format!("welcome-v1/{case}/{phase}/{target}/{part}");
    let send_work = create_profile_work(
        tx,
        &key,
        "welcome_delivery",
        &r.profile,
        &r.profile,
        "awaiting_publish",
    )
    .await?;
    let attempt = Uuid::new_v4();
    let action:Option<Uuid>=sqlx::query_scalar("INSERT INTO qintopia_agent_os.welcome_actions(case_id,target_id,phase,part,work_item_id,approval_id,publish_grant_id,publish_grant_version,target_version,execution_epoch,status,fence,attempt_id,artifact_id,foundation_basis)
        VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,'sending',1,$11,$12,$13)
        ON CONFLICT(case_id,phase,target_id,part) DO UPDATE SET approval_id=EXCLUDED.approval_id,publish_grant_id=EXCLUDED.publish_grant_id,publish_grant_version=EXCLUDED.publish_grant_version,target_version=EXCLUDED.target_version,execution_epoch=EXCLUDED.execution_epoch,status='sending',fence=welcome_actions.fence+1,attempt_id=EXCLUDED.attempt_id,artifact_id=EXCLUDED.artifact_id,foundation_basis=EXCLUDED.foundation_basis,version=welcome_actions.version+1
        WHERE welcome_actions.status IN ('prepared','cancelled','retryable') AND welcome_actions.work_item_id=EXCLUDED.work_item_id RETURNING id")
        .bind(case).bind(target).bind(phase).bind(part).bind(send_work).bind(approval).bind(publish).bind(publish_version).bind(target_row.get::<i64,_>("version")).bind(b.get::<i64,_>("execution_epoch")).bind(attempt).bind(artifact).bind(authority).fetch_optional(&mut **tx).await?;
    ensure!(action.is_some(), "scope_unavailable");
    sqlx::query("UPDATE qintopia_agent_os.work_items SET status='processing',metadata=metadata||$2,claimed_by=$3,locked_at=now(),claim_expires_at=now()+interval '1 minute' WHERE id=$1")
        .bind(send_work).bind(json!({"shared_card_work":card_work,"shared_profile":r.profile,"shared_binding":scope.binding,"shared_tenant":scope.tenant})).bind(attempt.to_string()).execute(&mut **tx).await?;
    audit(
        tx,
        Some(send_work),
        "shared_welcome_attempt_started",
        None,
        json!({"attempt_ref":attempt,"profile":r.profile,"artifact_ref":artifact}),
    )
    .await?;
    let content: Option<String> = if part == "text" {
        let body = sqlx::query(
            "SELECT content_text,content_hash FROM qintopia_agent_os.artifacts WHERE id=$1",
        )
        .bind(artifact)
        .fetch_one(&mut **tx)
        .await?;
        let text: Option<String> = body.get("content_text");
        ensure!(
            text.as_ref().is_some_and(|s| !s.is_empty()
                && s.len() <= 8192
                && Some(digest(s.as_bytes())) == body.get::<Option<String>, _>("content_hash")),
            "artifact_conflict"
        );
        text
    } else {
        None
    };
    Ok(json!({"status":"started","attempt":attempt,"text":content}))
}

async fn finish_send(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    r: &Request,
) -> Result<Value> {
    let state = match r.outcome.as_deref() {
        Some("sent") => {
            ensure!(r.receipt.as_deref().is_some_and(sha), "invalid_request");
            "succeeded"
        }
        Some("not_sent") => "retryable",
        Some("unknown") => "unknown",
        _ => anyhow::bail!("invalid_request"),
    };
    let found=sqlx::query("SELECT a.id,a.work_item_id,a.status,a.receipt_hash FROM qintopia_agent_os.welcome_actions a JOIN qintopia_agent_os.work_items w ON w.id=a.work_item_id WHERE a.attempt_id=$1 AND a.part=$2 AND w.metadata->>'shared_card_work'=$3 AND w.metadata->>'shared_profile'=$4 AND w.metadata->>'shared_binding'=$5 AND w.metadata->>'shared_tenant'=$6 FOR UPDATE OF a,w")
        .bind(r.attempt).bind(r.part.as_deref()).bind(r.work.map(|id|id.to_string())).bind(&r.profile).bind(scope.binding.to_string()).bind(&scope.tenant).fetch_optional(&mut **tx).await?.ok_or_else(||anyhow!("artifact_conflict"))?;
    let old = found.get::<&str, _>("status");
    if old == state {
        ensure!(
            found.get::<Option<String>, _>("receipt_hash") == r.receipt,
            "artifact_conflict"
        );
        return Ok(json!({"status":state}));
    }
    ensure!(
        old == "sending" || (old == "unknown" && state == "succeeded"),
        "artifact_conflict"
    );
    let work: Uuid = found.get("work_item_id");
    sqlx::query("UPDATE qintopia_agent_os.welcome_actions SET status=$2,receipt_hash=$3,version=version+1 WHERE id=$1")
        .bind(found.get::<Uuid,_>("id")).bind(state).bind(&r.receipt).execute(&mut **tx).await?;
    sqlx::query("UPDATE qintopia_agent_os.work_items SET status=$2,claimed_by=NULL,locked_at=NULL,claim_expires_at=NULL WHERE id=$1")
        .bind(work).bind(match state{"succeeded"=>"completed","retryable"=>"awaiting_publish",_=>"awaiting_review"}).execute(&mut **tx).await?;
    audit(
        tx,
        Some(work),
        "shared_welcome_attempt_result",
        None,
        json!({"attempt_ref":r.attempt,"outcome":state,"profile":r.profile}),
    )
    .await?;
    Ok(json!({"status":state}))
}

#[cfg(all(test, feature = "postgres-integration-tests"))]
pub(super) async fn fixture_step(
    pool: &PgPool,
    tenant: &str,
    binding: Uuid,
    input: Value,
) -> Result<Value> {
    let scope = Scope {
        tenant: tenant.to_owned(),
        binding,
        alias: "resident-application".into(),
    };
    handle(pool, &scope, &serde_json::from_value(input)?).await
}
