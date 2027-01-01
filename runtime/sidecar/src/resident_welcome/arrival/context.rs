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
use sqlx::{postgres::PgRow, Postgres, Row, Transaction};
use uuid::Uuid;

// The same event must be attributable to this stay in both the bounded scan
// and the locked send decision. A baseline, a replay from an earlier activation
// or a later GET on its own is never a delivery trigger.
// Older inbox work has no epoch. A confirmed, same-epoch text receipt
// can prove eligibility to complete only that case's preview. Never tag
// the entire order: another occupant may have no such receipt.
pub(super) const EVENTS: &str = "JOIN LATERAL (
    SELECT bool_or(i.envelope->>'event_type' IN ('pms.order.created','pms.stay.arrangement_changed')) AS preview,
           bool_or(i.envelope->>'event_type'='pms.stay.checked_in'
               AND i.event_id IS NOT DISTINCT FROM v.projection->'arrival_check_in'->>'event') AS formal
    FROM qintopia_agent_os.welcome_inbox i
    JOIN qintopia_agent_os.work_items w ON w.id=i.work_item_id
      AND (w.metadata->>'arrival_epoch'=s.execution_epoch::text OR (
        NOT (w.metadata ? 'arrival_epoch') AND w.work_item_type='welcome_event'
        AND w.capability_key='resident_welcome.coordinate'
        AND i.envelope->>'event_type' IN ('pms.order.created','pms.stay.arrangement_changed')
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
    WHERE i.source_instance=c.source_instance AND i.property_id=c.property_id AND i.status='completed'
        AND i.envelope->>'origin'='live' AND i.envelope->>'aggregate_type'='order' AND i.envelope->>'aggregate_id'=c.order_id
        AND i.envelope->'refs'->>'order_id'=c.order_id AND i.envelope->'refs'->>'stay_id'=c.stay_id
        AND (i.envelope->>'recorded_at')::timestamptz>=r.activated_at
        AND (i.envelope->>'recorded_at')::timestamptz>=s.admission_after
        AND (i.envelope->>'aggregate_revision')::numeric<=v.revision
    ) events ON events.preview OR events.formal";

pub(super) async fn current(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    req: &Request,
) -> Result<Value> {
    let current = resolve(tx, scope, req, false).await?;
    if req.attempt.is_some() {
        require_attempt(tx, req, &current["phase"]).await?;
    }
    Ok(current)
}

async fn require_attempt(
    tx: &mut Transaction<'_, Postgres>,
    req: &Request,
    phase: &Value,
) -> Result<()> {
    let sql = match req.phase.as_deref() {
        Some("preview") if phase == "preview" => {
            "SELECT EXISTS(
            SELECT 1 FROM qintopia_agent_os.resident_arrival_parts WHERE case_id=$1 AND part=$2
            AND attempt_id=$3 AND status='sending' AND profile=$4 FOR SHARE)"
        }
        Some("formal") if phase == "formal" => {
            "SELECT EXISTS(
            SELECT 1 FROM qintopia_agent_os.welcome_actions a
            JOIN qintopia_agent_os.work_items w ON w.id=a.work_item_id
            WHERE a.case_id=$1 AND a.part=$2 AND a.attempt_id=$3 AND a.status='sending'
            AND a.phase='formal' AND a.foundation_basis ? 'arrival_destination'
            AND w.target_agent=$4 FOR SHARE OF a)"
        }
        _ => return Err(anyhow!("source_changed")),
    };
    let valid: bool = sqlx::query_scalar(sql)
        .bind(req.case_ref)
        .bind(&req.part)
        .bind(req.attempt)
        .bind(&req.profile)
        .fetch_one(&mut **tx)
        .await?;
    ensure!(valid, "source_changed");
    Ok(())
}

// Only the alternate event admission is shared with the card host. Its
// application assignment, consent and binding are checked in shared.rs.
async fn applicable_stay(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    req: &Request,
    archive_only: bool,
) -> Result<(PgRow, Snapshot, chrono::NaiveDate)> {
    let case = req.case_ref.ok_or_else(|| anyhow!("invalid_request"))?;
    let operator = req.operator_route.as_ref();
    let rows = sqlx::query(&format!("SELECT c.*,events.preview,events.formal,a.revision AS application_revision,a.consent_version,a.field_hash,a.record_ref,
        EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_actions wa
            WHERE wa.case_id=c.id AND wa.phase='formal' AND wa.foundation_basis ? 'arrival_destination'
              AND (wa.status IN ('sending','unknown','succeeded','retryable')
                OR (wa.status='cancelled' AND wa.attempt_id IS NOT NULL))) AS formal_started,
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
        JOIN qintopia_agent_os.resident_arrival_routes r ON r.target_id=t.id AND ($9 OR r.enabled) AND r.tenant_key=$2 AND r.resource_ref=a.resource_ref
        JOIN qintopia_agent_os.welcome_foundation_targets f ON f.target_id=t.id AND f.tenant_key=r.tenant_key
        JOIN qintopia_agent_os.collaboration_scopes sc ON sc.id=f.scope_id AND sc.tenant_key=f.tenant_key AND sc.status='active'
        JOIN qintopia_agent_os.collaboration_tenants ten ON ten.tenant_key=r.tenant_key AND ten.initialized AND ten.mode=$4
        JOIN qintopia_agent_os.capabilities cap ON cap.capability_key='resident_arrival.forward'
            AND ($9 OR (cap.enabled AND $3=ANY(cap.allowed_callers)))
        {EVENTS}
        WHERE c.id=$1 AND NOT c.manual_hold
          AND ($5::uuid IS NULL OR (t.id=$5 AND t.building_code=$6 AND t.namespace=$7 AND t.conversation_ref=$8))
        ORDER BY r.id LIMIT 2 FOR SHARE OF c,a,l,p,ids,v,s,t,r,f,sc,ten,cap"))
        .bind(case).bind(&scope.tenant).bind(&req.profile).bind(&scope.mode)
        .bind(operator.map(|r| r.target)).bind(operator.map(|r| &r.building))
        .bind(operator.map(|r| &r.namespace)).bind(operator.map(|r| &r.conversation)).bind(archive_only)
        .fetch_all(&mut **tx).await?;
    ensure!(rows.len() == 1, "case_or_route_not_ready");
    let row = rows.into_iter().next().unwrap();
    let route: Uuid = row.get("route");
    let profile: String = sqlx::query_scalar(
        "SELECT profile FROM qintopia_agent_os.resident_arrival_routes WHERE id=$1",
    )
    .bind(route)
    .fetch_one(&mut **tx)
    .await?;
    ensure!(archive_only || profile == req.profile, "permission_denied");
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
    let arrival = snapshot
        .arrival_date
        .ok_or_else(|| anyhow!("arrival_date_required"))?;
    Ok((row, snapshot, arrival))
}

pub(super) async fn require_archive_event(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    req: &Request,
) -> Result<()> {
    let (row, snapshot, arrival) = applicable_stay(tx, scope, req, true).await?;
    let eligible = match snapshot.state {
        StayState::Reserved => row.get::<bool, _>("preview") && arrival >= snapshot.business_date,
        StayState::InHouse => row.get::<bool, _>("formal") && arrival <= snapshot.business_date,
        StayState::Terminated => false,
    };
    ensure!(
        eligible && snapshot.observed_at <= Utc::now() + Duration::seconds(5),
        "case_not_ready"
    );
    Ok(())
}

pub(super) async fn resolve(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    req: &Request,
    read_basis: bool,
) -> Result<Value> {
    let (row, snapshot, arrival) = applicable_stay(tx, scope, req, false).await?;
    let case = req.case_ref.unwrap();
    let route: Uuid = row.get("route");
    ensure!(
        (read_basis || snapshot.observed_at >= Utc::now() - Duration::seconds(60))
            && snapshot.observed_at <= Utc::now() + Duration::seconds(5),
        "pms_refresh_required"
    );
    let destination = json!({"route":route,"route_version":row.get::<i64,_>("route_version"),
        "target":row.get::<Uuid,_>("target"),"target_version":row.get::<i64,_>("target_version"),
        "building":row.get::<String,_>("building_code"),"namespace":row.get::<String,_>("namespace"),
        "conversation":row.get::<String,_>("conversation_ref"),"arrival_date":arrival,
        "application":row.get::<Uuid,_>("application_id"),"person":row.get::<Uuid,_>("person_id"),
        "identity_link":row.get::<Uuid,_>("identity_link_id"),"identity_version":row.get::<i64,_>("identity_version"),
        "epoch":row.get::<i64,_>("execution_epoch")});
    crate::resident_welcome::shared::check_manual_history(
        tx,
        &scope.tenant,
        row.get("application_id"),
        row.get("target"),
        case,
    )
    .await?;
    let preview = states(tx, case).await?;
    let in_house = snapshot.state == StayState::InHouse && arrival <= snapshot.business_date;
    let formal_due = in_house && row.get::<bool, _>("formal");
    let current_preview =
        super::formal::preview_is_current(tx, case, &destination, &preview).await?;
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
    // A preview may only be supplemented under standing publication rights.
    // A confirmed formal pair does not authorize the preview or reopen it.
    let late = in_house
        && current_preview
        && preview["text"] == "sent"
        && row.get::<bool, _>("preview")
        && publish.status == "autonomous"
        && !row.get::<bool, _>("formal_started");
    let formal_ready = formal_due && (!late || preview["image"] == "sent");
    let formal = match req.phase.as_deref() {
        Some("formal") => true,
        Some("preview") => false,
        _ => formal_ready,
    };
    ensure!(formal || current_preview, "changed_stay_requires_review");
    let phase = if formal { "formal" } else { "preview" };
    let parts =
        super::formal::check_history(tx, scope, case, &destination, formal, &preview).await?;
    if formal {
        // A late preview image is its own promised part. A concurrent formal
        // request must not close it out or overtake an unconfirmed attempt.
        ensure!(formal_ready, "arrival_phase_conflict");
    } else {
        ensure!(
            row.get::<bool, _>("preview")
                && ((snapshot.state == StayState::Reserved && arrival >= snapshot.business_date)
                    || late),
            "reservation_required"
        );
    }
    ensure!(
        rule.status == "autonomous"
            && rule.grant_id == Some(row.get("authority_grant"))
            && (publish.status == "autonomous"
                || (formal && publish.status == "confirmation_required")),
        "direct_authority_required"
    );
    if read_basis && req.attempt.is_none() {
        ensure!(
            !parts
                .as_object()
                .unwrap()
                .values()
                .any(|v| v == "unknown" || v == "sending"),
            "pms_refresh_required"
        );
        return Ok(
            json!({"phase":phase,"snapshot": snapshot, "destination":destination,"parts":parts,"field_hash":row.get::<String,_>("field_hash"),"consent_version":row.get::<i64,_>("consent_version"),"version":row.get::<i64,_>("version")}),
        );
    }
    // A scoped status read must never turn an unknown send into a request
    // for fresh membership. Do not expose materials or grant an attempt.
    if formal
        && req.operation == "context"
        && req.attempt.is_none()
        && parts
            .as_object()
            .unwrap()
            .values()
            .any(|v| v == "unknown" || v == "sending")
    {
        return Ok(json!({"case_ref":case,"phase":phase,"profile":req.profile,
            "target":destination["target"],"building":snapshot.building,
            "namespace":destination["namespace"],"conversation":destination["conversation"],
            "parts":parts,"basis_hash":null}));
    }
    let member = if formal {
        super::formal::member(tx, &destination).await?
    } else {
        Value::Null
    };
    let card = super::archive::current(tx, case, &row, scope, req).await?;
    let mut basis = json!({"member":member,"phase":phase,"destination":destination,"case_version":row.get::<i64,_>("version"),
        "field_hash":row.get::<String,_>("field_hash"),"application_revision":row.get::<i64,_>("application_revision"),
        "consent_version":row.get::<i64,_>("consent_version"),"projection_hash":row.get::<String,_>("projection_hash"),
        "authority":rule.grant_id,"publish":publish.grant_id,"card":card});
    let writing = super::copy::plan(tx, scope, case, target_scope, &basis).await?;
    if !writing.is_null() {
        basis["style"] = writing["style"].clone();
    }
    let basis_hash = digest(&serde_json::to_vec(&basis)?);
    if read_basis {
        // An in-flight read must match the original host proof before and
        // after the GET. It cannot claim a new part or change the target.
        require_attempt(tx, req, &json!(phase)).await?;
        ensure!(
            req.basis_hash.as_ref() == Some(&basis_hash),
            "source_changed"
        );
        return Ok(
            json!({"snapshot":snapshot,"basis_hash":basis_hash,"phase":phase,
            "destination":destination,"parts":parts,"attempt":req.attempt,"part":req.part}),
        );
    }
    Ok(
        json!({"case_ref":case,"writing":writing,"member":member,"phase":phase,"formal_due":formal_due,"scope_id":target_scope,"authority_person":author,"record":row.get::<String,_>("record_ref"),"profile":req.profile,
        "route":route,"target":row.get::<Uuid,_>("target"),"building":snapshot.building,
        "namespace":row.get::<String,_>("namespace"),"conversation":row.get::<String,_>("conversation_ref"),
        "arrival_date":arrival,"field_hash":row.get::<String,_>("field_hash"),"resource_sha256":row.get::<String,_>("resource_sha256"),
        "destination":destination,"basis_hash":basis_hash,"parts":parts,"card":card}),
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
