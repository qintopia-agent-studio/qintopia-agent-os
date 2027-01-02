use super::{Request, Scope};
use crate::{
    person_collaboration::authorize_current,
    resident_welcome::{
        digest,
        state::{Snapshot, StayState},
    },
};
use anyhow::{anyhow, ensure, Result};
use chrono::{Duration, Utc};
use serde_json::{json, Value};
use sqlx::{Postgres, Row, Transaction};
use uuid::Uuid;

// Bounded scan and locked decision use the same admission evidence.
// A pre-upgrade receipt can finish only its own already announced stay.
// A newer order notice blocks the old target until PMS readback catches up.
pub(super) const PREVIEW_EVENT: &str = "EXISTS(SELECT 1
    FROM qintopia_agent_os.welcome_inbox i
    JOIN qintopia_agent_os.work_items w ON w.id=i.work_item_id
      AND ((w.requester_agent='erhua' AND w.target_agent='erhua'
        AND w.metadata->>'arrival_mode'=s.mode AND w.metadata->>'arrival_epoch'=s.execution_epoch::text) OR (
        NOT (w.metadata ? 'arrival_epoch') AND NOT (w.metadata ? 'arrival_mode') AND w.work_item_type='welcome_event'
        AND w.capability_key='resident_welcome.coordinate'
        AND i.received_at>=s.admission_after AND i.received_at>=r.activated_at
        AND EXISTS (
          SELECT 1 FROM qintopia_agent_os.resident_arrival_runs run
          JOIN qintopia_agent_os.resident_arrival_parts p USING(case_id)
          WHERE run.case_id=c.id AND run.route_id=r.id AND p.profile=r.profile
            AND run.destination_basis->>'epoch'=s.execution_epoch::text
            AND run.destination_basis->>'target'=t.id::text
            AND run.destination_basis->>'route_version'=r.version::text
            AND run.destination_basis->>'target_version'=t.version::text
            AND p.part='text' AND p.status='sent' AND p.receipt_hash IS NOT NULL
            AND i.received_at<=p.updated_at)))
    WHERE i.source_instance=c.source_instance AND i.property_id=c.property_id
        AND i.envelope->>'aggregate_type'='order' AND i.envelope->>'aggregate_id'=c.order_id
    HAVING max((i.envelope->>'aggregate_revision')::numeric)<=v.revision
        AND bool_or(i.status='completed' AND i.envelope->>'origin'='live'
            AND i.envelope->>'event_type' IN ('pms.order.created','pms.stay.arrangement_changed')
            AND i.envelope->'refs'->>'order_id'=c.order_id AND i.envelope->'refs'->>'stay_id'=c.stay_id
            AND (i.envelope->>'recorded_at')::timestamptz>=r.activated_at
            AND (i.envelope->>'recorded_at')::timestamptz>=s.admission_after)
    )";

pub(super) async fn current(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    req: &Request,
) -> Result<Value> {
    resolve(tx, scope, req, false).await
}

pub(super) async fn resolve(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    req: &Request,
    read_basis: bool,
) -> Result<Value> {
    let case = req.case_ref.ok_or_else(|| anyhow!("invalid_request"))?;
    let rows = sqlx::query(&format!("SELECT c.*,a.revision AS application_revision,a.consent_version,a.field_hash,a.record_ref,
        v.projection,v.projection_hash,s.execution_epoch,t.id AS target,t.version AS target_version,t.building_code,t.namespace,t.conversation_ref,
        r.id AS route,r.version AS route_version,r.authority_person,r.authority_grant,r.resource_sha256,f.scope_id
        FROM qintopia_agent_os.welcome_cases c
        JOIN qintopia_agent_os.welcome_applications a ON a.id=c.application_id AND a.source_instance=c.source_instance AND a.person_id=c.person_id AND a.valid AND a.consent_active
        JOIN qintopia_identity.persons p ON p.id=c.person_id AND p.status='active'
        JOIN qintopia_identity.source_identity_links l ON l.id=c.identity_link_id AND l.person_id=c.person_id AND l.status='confirmed' AND l.version=c.identity_version AND l.subject_type='pms_occupant' AND l.source_ref=c.occupant_id
        JOIN qintopia_agent_os.welcome_identity_scopes ids ON ids.namespace=l.namespace AND ids.source_instance=c.source_instance AND ids.property_id=c.property_id
        JOIN qintopia_agent_os.welcome_source_versions v ON v.source_instance=c.source_instance AND v.property_id=c.property_id AND v.aggregate_type='order' AND v.aggregate_id=c.order_id AND NOT v.invalidated AND NOT v.conflicted
        JOIN qintopia_agent_os.welcome_sources s ON s.source_instance=c.source_instance AND s.property_id=c.property_id AND s.enabled AND NOT s.rebuilding AND s.execution_epoch>0 AND s.mode=$4
        JOIN qintopia_agent_os.welcome_targets t ON t.source_instance=c.source_instance AND t.property_id=c.property_id AND t.kind='building' AND t.building_code=v.projection->>'building' AND t.enabled
        JOIN qintopia_agent_os.resident_arrival_routes r ON r.target_id=t.id AND r.enabled AND r.tenant_key=$2 AND r.resource_ref=a.resource_ref
        JOIN qintopia_agent_os.welcome_foundation_targets f ON f.target_id=t.id AND f.tenant_key=r.tenant_key
        JOIN qintopia_agent_os.collaboration_scopes sc ON sc.id=f.scope_id AND sc.tenant_key=f.tenant_key AND sc.status='active'
        JOIN qintopia_agent_os.collaboration_tenants ten ON ten.tenant_key=r.tenant_key AND ten.initialized AND ten.mode=$4
        WHERE c.id=$1 AND NOT c.manual_hold AND {PREVIEW_EVENT}
        AND EXISTS(SELECT 1 FROM qintopia_agent_os.capabilities cap WHERE cap.capability_key='resident_arrival.forward' AND cap.enabled AND $3=ANY(cap.allowed_callers))
        ORDER BY r.id LIMIT 2 FOR SHARE OF c,a,l,p,ids,v,s,t,r,f,sc,ten"))
        .bind(case).bind(&scope.tenant).bind(&req.profile).bind(&scope.mode).fetch_all(&mut **tx).await?;
    ensure!(rows.len() == 1, "case_or_route_not_ready");
    let row = &rows[0];
    let route: Uuid = row.get("route");
    let profile: String = sqlx::query_scalar(
        "SELECT profile FROM qintopia_agent_os.resident_arrival_routes WHERE id=$1",
    )
    .bind(route)
    .fetch_one(&mut **tx)
    .await?;
    ensure!(profile == req.profile, "permission_denied");
    let snapshot: Snapshot = serde_json::from_value(row.get("projection"))?;
    ensure!(
        snapshot.current_arrangement
            && snapshot.inventory_reserved
            && snapshot.state != StayState::Terminated
            && snapshot.stay == row.get::<String, _>("stay_id")
            && snapshot
                .occupants
                .iter()
                .any(|o| o.active && o.id == row.get::<String, _>("occupant_id")),
        "stay_not_applicable"
    );
    ensure!(
        (read_basis || snapshot.observed_at >= Utc::now() - Duration::seconds(60))
            && snapshot.observed_at <= Utc::now() + Duration::seconds(5),
        "pms_refresh_required"
    );
    let arrival = snapshot
        .arrival_date
        .ok_or_else(|| anyhow!("arrival_date_required"))?;
    let destination = json!({"route":route,"route_version":row.get::<i64,_>("route_version"),
        "target":row.get::<Uuid,_>("target"),"target_version":row.get::<i64,_>("target_version"),
        "building":row.get::<String,_>("building_code"),"namespace":row.get::<String,_>("namespace"),
        "conversation":row.get::<String,_>("conversation_ref"),"arrival_date":arrival,
        "application":row.get::<Uuid,_>("application_id"),"person":row.get::<Uuid,_>("person_id"),
        "identity_link":row.get::<Uuid,_>("identity_link_id"),"identity_version":row.get::<i64,_>("identity_version"),
        "epoch":row.get::<i64,_>("execution_epoch")});
    let existing = sqlx::query(
        "SELECT destination_basis FROM qintopia_agent_os.resident_arrival_runs WHERE case_id=$1",
    )
    .bind(case)
    .fetch_optional(&mut **tx)
    .await?;
    let parts = states(tx, case).await?;
    let effect = parts.as_object().unwrap().values().any(|v| v != "prepared");
    if effect {
        ensure!(
            existing
                .as_ref()
                .is_some_and(|r| r.get::<Value, _>("destination_basis") == destination),
            "changed_stay_requires_review"
        );
    }
    ensure!(
        (snapshot.state == StayState::Reserved && arrival >= snapshot.business_date)
            || (effect
                && parts.get("text") == Some(&json!("sent"))
                && snapshot.state == StayState::InHouse),
        "reservation_required"
    );
    let author: Uuid = row.get("authority_person");
    let target_scope: Uuid = row.get("scope_id");
    let rule = authorize_current(
        tx,
        &scope.tenant,
        author,
        target_scope,
        &req.profile,
        "community_service",
        "change_rules",
    )
    .await?;
    let publish = authorize_current(
        tx,
        &scope.tenant,
        author,
        target_scope,
        &req.profile,
        "community_service",
        "publish",
    )
    .await?;
    ensure!(
        rule.status == "autonomous"
            && rule.grant_id == Some(row.get("authority_grant"))
            && publish.status == "autonomous",
        "direct_authority_required"
    );
    if read_basis {
        ensure!(
            !parts
                .as_object()
                .unwrap()
                .values()
                .any(|v| v == "unknown" || v == "sending"),
            "pms_refresh_required"
        );
        return Ok(
            json!({"snapshot": snapshot, "destination":destination,"parts":parts,"field_hash":row.get::<String,_>("field_hash"),"consent_version":row.get::<i64,_>("consent_version"),"version":row.get::<i64,_>("version")}),
        );
    }
    let cards = sqlx::query("SELECT ar.id,ar.content_hash,right(u.storage_ref,64) AS token_hash
        FROM qintopia_agent_os.welcome_artifact_bindings b
        JOIN qintopia_agent_os.artifacts ar ON ar.id=b.artifact_id AND ar.artifact_type='welcome_card'
        JOIN qintopia_agent_os.welcome_upload_intents u ON u.artifact_id=ar.id AND u.status='registered' AND u.storage_ref=ar.artifact_uri AND u.content_hash=ar.content_hash
        WHERE b.case_id=$1 AND b.application_id=$2 AND b.case_version=$3 AND b.application_revision=$4 AND b.consent_version=$5 AND b.revoked_at IS NULL
          AND ar.metadata->>'shared_archive_resource'=$6
          AND right(u.storage_ref,64) ~ '^[a-f0-9]{64}$'
          AND u.storage_ref=concat('feishu-base://resident-welcome/',b.application_id,'/',ar.id,'/',right(u.storage_ref,64))
        ORDER BY ar.created_at DESC,ar.id DESC LIMIT 2 FOR SHARE OF b,ar,u")
        .bind(case).bind(row.get::<Uuid,_>("application_id")).bind(row.get::<i64,_>("version"))
        .bind(row.get::<i64,_>("application_revision")).bind(row.get::<i64,_>("consent_version"))
        .bind(row.get::<String,_>("resource_sha256")).fetch_all(&mut **tx).await?;
    ensure!(cards.len() <= 1, "card_version_ambiguous");
    let card = cards.first().map(|c| json!({"artifact":c.get::<Uuid,_>("id"),"digest":c.get::<String,_>("content_hash"),"token_hash":c.get::<String,_>("token_hash")}));
    let basis = json!({"destination":destination,"case_version":row.get::<i64,_>("version"),
        "field_hash":row.get::<String,_>("field_hash"),"application_revision":row.get::<i64,_>("application_revision"),
        "consent_version":row.get::<i64,_>("consent_version"),"projection_hash":row.get::<String,_>("projection_hash"),
        "authority":rule.grant_id,"publish":publish.grant_id,"card":card});
    Ok(
        json!({"case_ref":case,"record":row.get::<String,_>("record_ref"),"profile":req.profile,
        "route":route,"target":row.get::<Uuid,_>("target"),"building":snapshot.building,
        "namespace":row.get::<String,_>("namespace"),"conversation":row.get::<String,_>("conversation_ref"),
        "arrival_date":arrival,"field_hash":row.get::<String,_>("field_hash"),"resource_sha256":row.get::<String,_>("resource_sha256"),
        "destination":destination,"basis_hash":digest(&serde_json::to_vec(&basis)?),"parts":parts,"card":card}),
    )
}

pub(super) async fn states(tx: &mut Transaction<'_, Postgres>, case: Uuid) -> Result<Value> {
    let rows = sqlx::query(
        "SELECT part,status FROM qintopia_agent_os.resident_arrival_parts WHERE case_id=$1",
    )
    .bind(case)
    .fetch_all(&mut **tx)
    .await?;
    let mut out = serde_json::Map::new();
    for row in rows {
        out.insert(row.get("part"), json!(row.get::<String, _>("status")));
    }
    Ok(Value::Object(out))
}
