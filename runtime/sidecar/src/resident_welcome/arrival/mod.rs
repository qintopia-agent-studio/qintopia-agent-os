//! Independent arrival forwarding; never creates or mutates a welcome card.
mod archive;
mod context;
mod copy;
mod formal;
pub(super) mod receiver;
mod refresh;
use super::store::audit;
pub use receiver::run_ingress;

#[cfg(all(test, feature = "postgres-integration-tests"))]
pub(super) async fn fixture_request(
    pool: &sqlx::PgPool,
    tenant: &str,
    mode: &str,
    value: serde_json::Value,
) -> anyhow::Result<serde_json::Value> {
    handle(
        pool,
        &Scope {
            tenant: tenant.into(),
            mode: mode.into(),
        },
        &serde_json::from_value(value)?,
    )
    .await
}

// Leave the test transaction open so another connection can exercise
// revocation against the actual uncommitted formal send claim.
#[cfg(all(test, feature = "postgres-integration-tests"))]
pub(super) async fn fixture_formal_begin(
    pool: &PgPool,
    tx: &mut Transaction<'_, Postgres>,
    tenant: &str,
    value: &Value,
) -> Result<Value> {
    let scope = Scope {
        tenant: tenant.into(),
        mode: "synthetic".into(),
    };
    formal::begin(pool, tx, &scope, &serde_json::from_value(value.clone())?).await
}

#[cfg(all(test, feature = "postgres-integration-tests"))]
pub(super) async fn fixture_refresh<F>(
    pool: &PgPool,
    tenant: &str,
    mode: &str,
    request: Value,
    get: F,
) -> Result<Value>
where
    F: FnOnce(String, String, String) -> Result<Value> + Send + 'static,
{
    refresh::reobserve(
        pool,
        &Scope {
            tenant: tenant.into(),
            mode: mode.into(),
        },
        &serde_json::from_value(request)?,
        get,
    )
    .await
}
use anyhow::{anyhow, ensure, Result};
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::{postgres::PgPoolOptions, PgPool, Postgres, Row, Transaction};
use std::io::{self, Read};
use uuid::Uuid;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct OperatorRoute {
    target: Uuid,
    building: String,
    namespace: String,
    conversation: String,
}

#[derive(Default, Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    operator_route: Option<OperatorRoute>,
    archive_selection: Option<archive::Selection>,
    operation: String,
    phase: Option<String>,
    proof_hash: Option<String>,
    display_name: Option<String>,
    draft: Option<String>,
    verification_fields: Option<Value>,
    member_observed_at: Option<chrono::DateTime<chrono::Utc>>,
    profile: String,
    case_ref: Option<Uuid>,
    basis_hash: Option<String>,
    part: Option<String>,
    content_hash: Option<String>,
    artifact: Option<Uuid>,
    attempt: Option<Uuid>,
    outcome: Option<String>,
    receipt: Option<String>,
}
pub(super) struct Scope {
    pub(super) tenant: String,
    pub(super) mode: String,
}
fn sha(v: &str) -> bool {
    v.len() == 64
        && v.bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

pub async fn run() -> Result<()> {
    let result = host_request().await;
    let response = match result {
        Ok(v) => json!({"ok":true,"result":v}),
        Err(error) => {
            let code = error.to_string();
            let public = match code.as_str() {
                "disabled"
                | "invalid_request"
                | "permission_denied"
                | "case_or_route_not_ready"
                | "stay_not_applicable"
                | "pms_refresh_required"
                | "arrival_date_required"
                | "changed_stay_requires_review"
                | "reservation_required"
                | "direct_authority_required"
                | "card_version_ambiguous"
                | "welcome_rule_required"
                | "current_target_membership_required"
                | "member_refresh_required"
                | "arrival_phase_conflict"
                | "source_changed"
                | "part_order_required" => code.as_str(),
                _ => "ledger_unavailable",
            };
            json!({"ok":false,"error":public})
        }
    };
    println!("{response}");
    Ok(())
}

/// A configured route reserves both building phases for Erhua. Disabling
/// it cannot silently switch delivery back to an older sender.
pub(super) async fn owns_building(
    tx: &mut Transaction<'_, Postgres>,
    case: Uuid,
    target: Uuid,
) -> Result<bool> {
    Ok(sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_targets t WHERE t.id=$2 AND t.kind='building'
        AND (EXISTS(SELECT 1 FROM qintopia_agent_os.resident_arrival_routes r WHERE r.target_id=t.id)
        OR EXISTS(SELECT 1 FROM qintopia_agent_os.resident_arrival_parts p WHERE p.case_id=$1 AND p.status<>'prepared')
        OR EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_actions a WHERE a.case_id=$1 AND a.foundation_basis ? 'arrival_destination')))")
        .bind(case).bind(target).fetch_one(&mut **tx).await?)
}

/// A confirmed arrival can use the original card host for archive-only work.
/// The caller separately verifies its own application assignment and material.
pub(super) async fn require_archive_basis(
    tx: &mut Transaction<'_, Postgres>,
    tenant: &str,
    case: Uuid,
) -> Result<()> {
    let scope = Scope {
        tenant: tenant.into(),
        mode: "live".into(),
    };
    let req = Request {
        profile: "erhua".into(),
        case_ref: Some(case),
        // Resolve the eligible event from this stay, including check-in
        // without any prior preview. This read never claims a send.
        ..Default::default()
    };
    context::require_archive_event(tx, &scope, &req).await
}

async fn live_pool(database: &str) -> Result<PgPool> {
    let url = url::Url::parse(database)?;
    ensure!(
        matches!(url.scheme(), "postgres" | "postgresql")
            && url.host_str().is_some()
            && !matches!(url.path(), "" | "/" | "/qintopia_test")
            && url.fragment().is_none(),
        "disabled"
    );
    Ok(PgPoolOptions::new()
        .max_connections(2)
        .connect(database)
        .await?)
}

async fn host_request() -> Result<Value> {
    ensure!(
        std::env::var("QINTOPIA_RESIDENT_ARRIVAL_ENABLE").as_deref() == Ok("1"),
        "disabled"
    );
    let scope = Scope {
        tenant: std::env::var("QINTOPIA_RESIDENT_ARRIVAL_TENANT")?,
        mode: std::env::var("QINTOPIA_RESIDENT_ARRIVAL_MODE")?,
    };
    ensure!(
        matches!(scope.mode.as_str(), "synthetic" | "live"),
        "disabled"
    );
    let database = std::env::var("QINTOPIA_RESIDENT_ARRIVAL_DATABASE_URL")?;
    let pool = if scope.mode == "synthetic" {
        super::connect_local(&database).await?
    } else {
        live_pool(&database).await?
    };
    let req = read_request(io::stdin())?;
    handle(&pool, &scope, &req).await
}

// Only the private host's intake projection can exceed the usual
// control envelope. Eleven bounded Feishu cells can be multi-byte UTF-8.
pub(super) const CONTROL_MAX: usize = 8192;
pub(super) const PRIVATE_MAX: usize = 128 * 1024;

#[cfg(all(test, feature = "postgres-integration-tests"))]
pub(super) fn fixture_frame(bytes: &[u8]) -> Result<Value> {
    let value = super::protocol::parse_unique_bounded(bytes, PRIVATE_MAX)?;
    if value.get("fixture").is_some() {
        ensure!(bytes.len() <= CONTROL_MAX, "fixture_frame_limit");
    } else {
        read_request(bytes)?;
    }
    Ok(value)
}

fn read_request(input: impl Read) -> Result<Request> {
    let mut bytes = Vec::new();
    input
        .take((PRIVATE_MAX + 1) as u64)
        .read_to_end(&mut bytes)?;
    ensure!(bytes.len() <= PRIVATE_MAX, "invalid_request");
    let req: Request =
        serde_json::from_value(super::protocol::parse_unique_bounded(&bytes, PRIVATE_MAX)?)?;
    if bytes.len() > CONTROL_MAX {
        ensure!(
            req.profile == "erhua"
                && (req.operation == "save_draft"
                    || (req.phase.as_deref() == Some("formal")
                        && matches!(
                            req.operation.as_str(),
                            "prepare_formal" | "verify_formal" | "begin"
                        ))),
            "invalid_request"
        );
        let fields = req
            .verification_fields
            .as_ref()
            .filter(|v| v.is_object())
            .ok_or_else(|| anyhow!("invalid_request"))?;
        ensure!(
            bytes.len() <= CONTROL_MAX + serde_json::to_vec(fields)?.len(),
            "invalid_request"
        );
    }
    Ok(req)
}

async fn lock_case(tx: &mut Transaction<'_, Postgres>, req: &Request) -> Result<()> {
    let case = req.case_ref.ok_or_else(|| anyhow!("invalid_request"))?;
    sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1,0))")
        .bind(format!("resident-arrival/{case}"))
        .execute(&mut **tx)
        .await?;
    Ok(())
}

async fn handle(pool: &PgPool, scope: &Scope, req: &Request) -> Result<Value> {
    ensure!(req.profile == "erhua", "permission_denied");
    ensure!(
        matches!(req.phase.as_deref(), None | Some("preview" | "formal")),
        "invalid_request"
    );
    if req.operation == "refresh" && scope.mode == "live" {
        return refresh::reobserve(pool, scope, req, |source, property, order| {
            ensure!(
                source == std::env::var("QINTOPIA_RESIDENT_ARRIVAL_SOURCE")?
                    && property == std::env::var("QINTOPIA_RESIDENT_ARRIVAL_PROPERTY")?,
                "permission_denied"
            );
            super::client::Client::new(
                "https://pms.qintopia.cn/",
                std::env::var("QINTOPIA_RESIDENT_ARRIVAL_READ_TOKEN")?,
                source,
                property,
            )?
            .order(&order)
        })
        .await;
    }
    #[cfg(feature = "welcome-synthetic-driver")]
    if req.operation == "refresh" {
        ensure!(scope.mode == "synthetic", "disabled");
        return refresh::reobserve(pool, scope, req, |source, property, order| {
            let client = super::client::Client::synthetic(
                &std::env::var("QINTOPIA_WELCOME_SYNTHETIC_READ_ROOT")?,
                std::env::var("QINTOPIA_WELCOME_SYNTHETIC_READ_TOKEN")?,
                source,
                property,
                std::env::var("QINTOPIA_WELCOME_SYNTHETIC_ENABLE").as_deref() == Ok("1"),
            )?;
            client.order(&order)
        })
        .await;
    }
    let mut tx = pool.begin().await?;
    if req.operation == "pending" {
        let rows = pending(&mut tx, scope, &req.profile).await?;
        tx.commit().await?;
        return Ok(json!({"cases":rows}));
    }
    lock_case(&mut tx, req).await?;
    if req.operation == "save_draft"
        || matches!(
            req.operation.as_str(),
            "prepare_formal" | "verify_formal" | "begin"
        ) && req.phase.as_deref() == Some("formal")
    {
        // Same tenant -> case lock order as the shared rule and approval paths.
        sqlx::query(
            "SELECT 1 FROM qintopia_agent_os.collaboration_tenants WHERE tenant_key=$1 FOR UPDATE",
        )
        .bind(&scope.tenant)
        .fetch_one(&mut *tx)
        .await?;
    }
    let output = match req.operation.as_str() {
        "refresh_route" => {
            let basis = context::resolve(&mut tx, scope, req, true).await?;
            json!({"phase":basis["phase"],"building":basis["destination"]["building"], "target":basis["destination"]["target"], "basis_hash":super::digest(&serde_json::to_vec(&basis)?)})
        }
        "context" => context::current(&mut tx, scope, req).await?,
        "save_draft" => copy::save(&mut tx, scope, req).await?,
        "associate" => archive::associate(&mut tx, scope, req).await?,
        "prepare_formal" => formal::prepare(pool, &mut tx, scope, req).await?,
        "verify_formal" => {
            ensure!(
                req.phase.as_deref() == Some("formal")
                    && req.attempt.is_some()
                    && req.member_observed_at.is_none(),
                "invalid_request"
            );
            // Reuse the full pair decision under the current attempt lock.
            // Verification may not refresh membership or persist new artifacts.
            let proof = formal::prepare(pool, &mut tx, scope, req).await?;
            ensure!(
                proof["status"] == "ready"
                    && req.proof_hash.is_some()
                    && proof["proof_hash"].as_str() == req.proof_hash.as_deref(),
                "source_changed"
            );
            tx.rollback().await?;
            return Ok(json!({"verified":true}));
        }
        "begin" if req.phase.as_deref() == Some("formal") => {
            formal::begin(pool, &mut tx, scope, req).await?
        }
        "finish" if req.phase.as_deref() == Some("formal") => {
            formal::finish(&mut tx, scope, req).await?
        }
        "begin" => begin(&mut tx, scope, req).await?,
        "finish" => finish(&mut tx, scope, req).await?,
        _ => return Err(anyhow!("invalid_request")),
    };
    tx.commit().await?;
    Ok(output)
}

pub(super) async fn pending(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    profile: &str,
) -> Result<Vec<Uuid>> {
    sqlx::query("INSERT INTO qintopia_agent_os.resident_arrival_scan_cursors(tenant_key,profile) VALUES($1,$2) ON CONFLICT DO NOTHING")
        .bind(&scope.tenant).bind(profile).execute(&mut **tx).await?;
    let mut after:Option<Uuid>=sqlx::query_scalar("SELECT after_case FROM qintopia_agent_os.resident_arrival_scan_cursors WHERE tenant_key=$1 AND profile=$2 FOR UPDATE")
        .bind(&scope.tenant).bind(profile).fetch_one(&mut **tx).await?;
    let mut rows = vec![];
    for _ in 0..2 {
        rows=sqlx::query_scalar(&format!("SELECT DISTINCT c.id FROM qintopia_agent_os.welcome_cases c
            JOIN qintopia_agent_os.welcome_source_versions v ON v.source_instance=c.source_instance AND v.property_id=c.property_id AND v.aggregate_type='order' AND v.aggregate_id=c.order_id
            JOIN qintopia_agent_os.welcome_sources s ON s.source_instance=c.source_instance AND s.property_id=c.property_id AND s.enabled AND NOT s.rebuilding AND s.mode=$4
            JOIN qintopia_agent_os.welcome_targets t ON t.source_instance=c.source_instance AND t.property_id=c.property_id AND t.kind='building' AND t.building_code=v.projection->>'building' AND t.enabled
            JOIN qintopia_agent_os.resident_arrival_routes r ON r.target_id=t.id AND r.enabled AND r.tenant_key=$1 AND r.profile=$2
            {events}
            WHERE ($3::uuid IS NULL OR c.id>$3) AND NOT c.manual_hold AND c.application_id IS NOT NULL
            AND NOT v.invalidated AND NOT v.conflicted AND s.execution_epoch>0
            AND NOT EXISTS(SELECT 1 FROM qintopia_agent_os.resident_arrival_parts p WHERE p.case_id=c.id AND p.status IN ('sending','unknown'))
            AND NOT EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_actions a JOIN qintopia_agent_os.welcome_targets b ON b.id=a.target_id
                WHERE a.case_id=c.id AND b.kind='building' AND a.status IN ('sending','unknown','claimed','failed'))
            AND ((events.preview AND (v.projection->>'state'='Reserved' OR (v.projection->>'state'='InHouse' AND EXISTS(
                SELECT 1 FROM qintopia_agent_os.resident_arrival_parts p WHERE p.case_id=c.id AND p.part='text' AND p.status='sent')))
                AND (SELECT count(*) FROM qintopia_agent_os.resident_arrival_parts p WHERE p.case_id=c.id AND p.status='sent')<2
                AND NOT EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_actions a JOIN qintopia_agent_os.welcome_targets b ON b.id=a.target_id
                    WHERE a.case_id=c.id AND b.kind='building' AND a.status='succeeded'
                    AND (a.phase='preview' OR (a.phase='formal' AND a.foundation_basis ? 'arrival_destination'))))
            OR (events.formal AND v.projection->>'state'='InHouse'
                AND (SELECT count(*) FROM qintopia_agent_os.welcome_actions a WHERE a.case_id=c.id AND a.target_id=t.id AND a.phase='formal' AND a.status='succeeded')<2))
            ORDER BY c.id LIMIT 100", events=context::EVENTS))
            .bind(&scope.tenant).bind(profile).bind(after).bind(&scope.mode).fetch_all(&mut **tx).await?;
        if !rows.is_empty() || after.is_none() {
            break;
        }
        after = None;
    }
    sqlx::query("UPDATE qintopia_agent_os.resident_arrival_scan_cursors SET after_case=$3 WHERE tenant_key=$1 AND profile=$2")
        .bind(&scope.tenant).bind(profile).bind(rows.last().copied()).execute(&mut **tx).await?;
    Ok(rows)
}

async fn begin(tx: &mut Transaction<'_, Postgres>, scope: &Scope, req: &Request) -> Result<Value> {
    let case = req.case_ref.unwrap();
    let part = req
        .part
        .as_deref()
        .filter(|p| matches!(*p, "image" | "text"))
        .ok_or_else(|| anyhow!("invalid_request"))?;
    let current = context::current(tx, scope, req).await?;
    ensure!(current["phase"] == "preview", "arrival_phase_conflict");
    ensure!(current["card"]["archive_work"].is_null(), "source_changed");
    let states = &current["parts"];
    if states[part] == "sent" {
        return Ok(json!({"status":"sent"}));
    }
    if states
        .as_object()
        .unwrap()
        .values()
        .any(|s| s == "sending" || s == "unknown")
    {
        return Ok(json!({"status":"unknown"}));
    }
    ensure!(
        req.basis_hash.as_deref() == current["basis_hash"].as_str(),
        "source_changed"
    );
    let content = req
        .content_hash
        .as_deref()
        .filter(|h| sha(h))
        .ok_or_else(|| anyhow!("invalid_request"))?;
    if !current["writing"].is_null() && states["text"] != "sent" {
        let proof = if part == "text" {
            Some(content)
        } else {
            req.proof_hash.as_deref()
        };
        ensure!(
            proof.is_some() && proof == current["writing"]["hash"].as_str(),
            "source_changed"
        );
    }
    if part == "image" {
        ensure!(
            req.artifact.is_some()
                && json!(req.artifact) == current["card"]["artifact"]
                && current["card"]["digest"] == content,
            "source_changed"
        );
    } else {
        ensure!(req.artifact.is_none(), "invalid_request");
        ensure!(
            current["card"].is_null() || states["image"] == "sent",
            "part_order_required"
        );
    }
    let route: Uuid = serde_json::from_value(current["route"].clone())?;
    let key = format!("resident-arrival/{case}");
    let work:Uuid=sqlx::query_scalar("INSERT INTO qintopia_agent_os.work_items(work_item_type,status,requester_agent,target_agent,capability_key,brief_summary,dedupe_key,idempotency_key,source_type,payload)
        VALUES('welcome_delivery','processing',$1,$1,'resident_arrival.forward','排房入住预告',$2,$2,'resident_arrival',$3)
        ON CONFLICT(idempotency_key) DO UPDATE SET updated_at=now() WHERE qintopia_agent_os.work_items.capability_key='resident_arrival.forward' RETURNING id")
        .bind(&req.profile).bind(key).bind(json!({"tenant_key":scope.tenant,"case_ref":case})).fetch_one(&mut **tx).await?;
    sqlx::query("INSERT INTO qintopia_agent_os.resident_arrival_runs(case_id,route_id,work_item_id,destination_basis) VALUES($1,$2,$3,$4)
        ON CONFLICT(case_id) DO UPDATE SET route_id=EXCLUDED.route_id,destination_basis=EXCLUDED.destination_basis")
        .bind(case).bind(route).bind(work).bind(&current["destination"]).execute(&mut **tx).await?;
    let attempt = Uuid::new_v4();
    sqlx::query("INSERT INTO qintopia_agent_os.resident_arrival_parts(case_id,part,status,content_hash,artifact_id,attempt_id,profile)
        VALUES($1,$2,'sending',$3,$4,$5,$6) ON CONFLICT(case_id,part) DO UPDATE SET status='sending',content_hash=EXCLUDED.content_hash,
        artifact_id=EXCLUDED.artifact_id,attempt_id=EXCLUDED.attempt_id,profile=EXCLUDED.profile,receipt_hash=NULL,updated_at=now()
        WHERE qintopia_agent_os.resident_arrival_parts.status='prepared'")
        .bind(case).bind(part).bind(content).bind(req.artifact).bind(attempt).bind(&req.profile).execute(&mut **tx).await?;
    sqlx::query("UPDATE qintopia_agent_os.work_items SET status='processing',target_agent=$2,claimed_by=$3,locked_at=now(),claim_expires_at=now()+interval '5 minutes' WHERE id=$1")
        .bind(work).bind(&req.profile).bind(attempt.to_string()).execute(&mut **tx).await?;
    audit(tx,Some(work),"resident_arrival_part_started",None,json!({"part":part,"attempt":attempt,"basis_hash":req.basis_hash,"content_hash":content,"profile":req.profile})).await?;
    Ok(json!({"status":"started","attempt":attempt}))
}

// A channel acknowledgement proves at most one send. Serialize the
// receipt across cases as well as phases, while keeping same-attempt
// retries idempotent. A collision is audit evidence, not a second success.
async fn receipt_outcome(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    req: &Request,
) -> Result<&'static str> {
    let hash = match (req.outcome.as_deref(), req.receipt.as_deref()) {
        (Some("sent"), Some(hash)) if sha(hash) => hash,
        (Some("unknown"), None) => return Ok("unknown"),
        (Some("not_sent"), None) => return Ok("not_sent"),
        _ => return Err(anyhow!("invalid_request")),
    };
    sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1,0))")
        .bind(format!(
            "arrival-receipt/{}/{}/{hash}",
            scope.tenant, req.profile
        ))
        .execute(&mut **tx)
        .await?;
    let reused: bool = sqlx::query_scalar(
        "SELECT EXISTS(
            SELECT 1 FROM qintopia_agent_os.resident_arrival_parts p
            JOIN qintopia_agent_os.resident_arrival_runs r ON r.case_id=p.case_id
            JOIN qintopia_agent_os.work_items w ON w.id=r.work_item_id
            WHERE p.status='sent' AND p.receipt_hash=$1 AND p.attempt_id IS DISTINCT FROM $2
              AND p.profile=$3 AND w.payload->>'tenant_key'=$4
            UNION ALL
            SELECT 1 FROM qintopia_agent_os.welcome_actions a
            JOIN qintopia_agent_os.work_items w ON w.id=a.work_item_id
            WHERE a.phase='formal' AND a.status='succeeded' AND a.receipt_hash=$1
              AND a.attempt_id IS DISTINCT FROM $2 AND w.target_agent=$3
              AND a.foundation_basis ? 'arrival_destination' AND a.foundation_basis->>'tenant'=$4)",
    )
    .bind(hash)
    .bind(req.attempt)
    .bind(&req.profile)
    .bind(&scope.tenant)
    .fetch_one(&mut **tx)
    .await?;
    Ok(if reused { "unknown" } else { "sent" })
}

async fn finish(tx: &mut Transaction<'_, Postgres>, scope: &Scope, req: &Request) -> Result<Value> {
    let case = req.case_ref.unwrap();
    let part = req
        .part
        .as_deref()
        .ok_or_else(|| anyhow!("invalid_request"))?;
    let row=sqlx::query("SELECT p.status,p.receipt_hash,r.work_item_id FROM qintopia_agent_os.resident_arrival_parts p
        JOIN qintopia_agent_os.resident_arrival_runs r ON r.case_id=p.case_id JOIN qintopia_agent_os.work_items w ON w.id=r.work_item_id
        WHERE p.case_id=$1 AND p.part=$2 AND p.attempt_id=$3 AND p.profile=$4 AND w.payload->>'tenant_key'=$5 FOR UPDATE OF p,r,w")
        .bind(case).bind(part).bind(req.attempt).bind(&req.profile).bind(&scope.tenant).fetch_optional(&mut **tx).await?
        .ok_or_else(||anyhow!("permission_denied"))?;
    let outcome = receipt_outcome(tx, scope, req).await?;
    let status = if outcome == "not_sent" {
        "prepared"
    } else {
        outcome
    };
    let old: String = row.get("status");
    if old != "sending" {
        ensure!(
            old == status
                && (status != "sent"
                    || row.get::<Option<String>, _>("receipt_hash") == req.receipt),
            "permission_denied"
        );
        return Ok(json!({"status":old}));
    }
    let updated=sqlx::query("UPDATE qintopia_agent_os.resident_arrival_parts SET status=$4,receipt_hash=$5,updated_at=now() WHERE case_id=$1 AND part=$2 AND attempt_id=$3 AND status='sending'")
        .bind(case).bind(part).bind(req.attempt).bind(status).bind(if status=="sent" {req.receipt.as_deref()} else {None}).execute(&mut **tx).await?;
    ensure!(updated.rows_affected() == 1, "permission_denied");
    let states = context::states(tx, case).await?;
    let complete = states["text"] == "sent" && states["image"] == "sent";
    let work: Uuid = row.get("work_item_id");
    let work_status = if complete {
        "completed"
    } else if status == "unknown" {
        "awaiting_review"
    } else {
        "awaiting_publish"
    };
    let n=sqlx::query("UPDATE qintopia_agent_os.work_items SET status=$2,claimed_by=NULL,locked_at=NULL,claim_expires_at=NULL,updated_at=now() WHERE id=$1")
        .bind(work).bind(work_status).execute(&mut **tx).await?;
    ensure!(n.rows_affected() == 1, "permission_denied");
    audit(
        tx,
        Some(work),
        "resident_arrival_part_result",
        None,
        json!({"part":part,"attempt":req.attempt,"status":status,"receipt_hash":req.receipt}),
    )
    .await?;
    Ok(json!({"status":status}))
}
