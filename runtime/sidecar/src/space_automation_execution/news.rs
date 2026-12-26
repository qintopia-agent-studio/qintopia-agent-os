//! Scheduled publication only. The same work-item, lease, Space and QiWe gates
//! apply to a news edition as to the existing executor, with a local-date fence.
use super::*;
use crate::daily_news::{self, Edition, Input, Schedule};
use anyhow::ensure;
use chrono::{DateTime, NaiveDate, Utc};
use chrono_tz::Tz;
use std::collections::HashSet;

struct Slot {
    tenant: String,
    now: DateTime<Utc>,
    day: NaiveDate,
    zone: Tz,
    due: DateTime<Utc>,
    authority_until: Option<DateTime<Utc>>,
    request_end: daily_news::RequestEnd,
}

enum Phase {
    Fetch,
    Reserve,
    Handoff(Uuid),
}

fn check_window(input: &Input, due: DateTime<Utc>, now: DateTime<Utc>) -> Result<()> {
    ensure!(
        now >= due && now < due + chrono::Duration::minutes(input.settings.window_minutes),
        "news_outside_window"
    );
    Ok(())
}

async fn gate(
    tx: &mut Transaction<'_, Postgres>,
    claim: &ExecutionClaim,
    input: &Input,
    phase: Phase,
) -> Result<Slot> {
    let due: DateTime<Utc> =
        serde_json::from_value(claim.payload["trigger"]["scheduled_for_utc"].clone())?;
    let idempotency =
        crate::automation_dispatcher::schedule_idempotency_key(claim.automation_id, due);
    // Respect the same tenant-before-definition lock order as a private
    // confirmation. No transaction stays open over external network I/O.
    sqlx::query(
        "SELECT t.tenant_key FROM qintopia_agent_os.collaboration_tenants t
        JOIN qintopia_messages.conversations c ON c.tenant_id=t.tenant_key
        WHERE c.id=$1 AND t.initialized FOR SHARE OF t",
    )
    .bind(claim.space_id)
    .fetch_optional(&mut **tx)
    .await?
    .context("news_authorization_revoked")?;
    let row=sqlx::query(
        "SELECT a.timezone,a.trigger_config,c.tenant_id,d.change AS decision,a.created_by_person_id
         FROM qintopia_agent_os.automation_definition_versions a
         JOIN qintopia_agent_os.work_items cfg ON cfg.id=a.created_from_work_item_id AND cfg.space_id=a.space_id
              AND cfg.work_item_type='space_change_request' AND cfg.source_type='trusted_conversation'
              AND cfg.status='completed' AND cfg.purpose='daily_news'
              AND cfg.human_owner=a.created_by_person_id::text AND cfg.capability_key='erhua.manage_space_configuration'
         JOIN qintopia_agent_os.agent_management_proposals d ON d.operation_id=(cfg.source_refs->>'management_operation')::uuid
              AND d.confirmed_at IS NOT NULL AND d.change->>'action'='news'
              AND d.news_preview_accepted_at IS NOT NULL AND d.news_delivery_hash IS NOT NULL
              AND d.change#>>'{after,key}'=a.definition_key AND d.change#>>'{after,version}'=a.version::text
              AND d.change->>'space'=a.space_id::text AND d.change->'authority'=a.trigger_config->'delegation'
         JOIN qintopia_agent_os.business_definition_versions b ON b.id=a.business_definition_id AND b.space_id=a.space_id
         JOIN qintopia_messages.conversations c ON c.id=a.space_id
         JOIN qintopia_agent_os.collaboration_scope_bindings g ON g.conversation_id=c.id AND g.tenant_key=c.tenant_id
         JOIN qintopia_agent_os.collaboration_scopes s ON s.id=g.scope_id AND s.tenant_key=g.tenant_key
         JOIN qintopia_agent_os.work_items w ON w.space_id=c.id AND w.id=$6
         JOIN qintopia_agent_os.space_policy_versions p ON p.space_id=c.id AND p.id=$8
         JOIN qintopia_agent_os.capabilities cap ON cap.capability_key='erhua.daily_news'
         JOIN qintopia_agent_os.capabilities exec ON exec.capability_key='erhua.execute_space_business'
         WHERE a.id=$1 AND a.space_id=$2 AND a.definition_key=$3 AND b.definition_key=a.definition_key
           AND g.id=$4 AND g.version=$5 AND g.revoked_at IS NULL AND s.status='active'
           AND d.tenant_key=c.tenant_id AND d.change->>'binding'=g.id::text
           AND d.change->>'binding_version'=g.version::text AND d.change#>'{after,settings}'=b.definition#>'{input,settings}'
           AND p.status='active' AND p.definition_key='default'
           AND w.idempotency_key=$7 AND w.source_type='space_automation_schedule'
           AND w.requester_agent='system' AND w.target_agent='erhua' AND w.payload=$9
           AND a.status='active' AND a.trigger_kind='schedule' AND b.status='active'
           AND b.definition=$10 AND b.approval_policy='space_admin_confirmation'
           AND cap.enabled AND exec.enabled AND cap.review_policy='space_admin_confirmation'
           AND NOT EXISTS (SELECT 1 FROM qintopia_agent_os.collaboration_scope_bindings other
              WHERE other.tenant_key=g.tenant_key AND other.conversation_id=c.id AND other.revoked_at IS NULL AND other.id<>g.id)
           AND NOT EXISTS (SELECT 1 FROM qintopia_agent_os.collaboration_ledger l WHERE l.tenant_key=c.tenant_id
              AND ((l.kind='group' AND l.object_ref=c.id::text) OR (l.kind='agent' AND l.object_ref='erhua'))
              AND l.status<>'active') FOR SHARE OF a,b,c,g,s,p,cap,exec,cfg,d FOR UPDATE OF w")
        .bind(claim.automation_id).bind(claim.space_id).bind(&claim.automation_key)
        .bind(input.binding).bind(input.binding_version).bind(claim.work_item_id).bind(idempotency)
        .bind(claim.policy_id).bind(&claim.payload).bind(&claim.business_definition)
        .fetch_optional(&mut **tx).await?.context("news_authorization_revoked")?;
    let tenant: String = row.get("tenant_id");
    let trigger: Value = row.get("trigger_config");
    let decision: Value = row.get("decision");
    let authority_until = crate::person_collaboration::authorize_news_execution(
        tx,
        &tenant,
        claim.space_id,
        input,
        &decision,
        claim.policy_id,
        row.get("created_by_person_id"),
    )
    .await
    .context("news_authorization_revoked")?;
    let schedule = Schedule::read(&trigger, row.get("timezone"))?;
    ensure!(
        decision["after"]["paused"] == false
            && decision["after"]["schedule"] == json!(schedule)
            && decision["after"]["skip_date"] == trigger["skip_date"],
        "news_authorization_revoked"
    );
    let zone = schedule.zone()?;
    ensure!(
        schedule.next(due - chrono::Duration::minutes(1))? == due,
        "news_invalid_schedule"
    );
    let day = due.with_timezone(&zone).date_naive();
    let sampled = std::time::Instant::now();
    let (now, lease): (DateTime<Utc>, DateTime<Utc>) = sqlx::query_as(
        "SELECT clock_timestamp(),claim_expires_at FROM qintopia_agent_os.work_items WHERE id=$1",
    )
    .bind(claim.work_item_id)
    .fetch_one(&mut **tx)
    .await?;
    let limit = authority_until.unwrap_or(lease).min(lease);
    let expires = daily_news::RequestEnd::new(sampled, limit - now, "news_authorization_revoked")?;
    expires.check()?;
    #[cfg(all(test, feature = "postgres-integration-tests"))]
    let now = EDITION_TIME.try_with(|at| *at).unwrap_or(now);
    ensure!(trigger["skip_date"] != json!(day), "news_skipped_date");
    check_window(input, due, now)?;
    let window = due + chrono::Duration::minutes(input.settings.window_minutes);
    let request_end = expires.earlier(daily_news::RequestEnd::new(
        sampled,
        window - now,
        "news_outside_window",
    )?);
    let reserved: Option<(Uuid, Uuid, Uuid)> = sqlx::query_as(
        "SELECT id,work_item_id,attempt_id FROM qintopia_agent_os.daily_news_editions
          WHERE space_id=$1 AND plan_key=$2 AND business_date=$3 FOR SHARE",
    )
    .bind(claim.space_id)
    .bind(&claim.automation_key)
    .bind(day)
    .fetch_optional(&mut **tx)
    .await?;
    match phase {
        Phase::Handoff(id) => ensure!(
            reserved == Some((id, claim.work_item_id, required_attempt_id(claim)?)),
            "news_authorization_revoked"
        ),
        _ => ensure!(reserved.is_none(), "news_already_reserved"),
    }
    ensure!(daily_news::ready(&input.settings), "news_not_ready");
    authorize_live_claim_in_tx(
        tx,
        claim,
        if matches!(phase, Phase::Handoff(_)) {
            LiveAuthorizationGate::QiweSend
        } else {
            LiveAuthorizationGate::NewsFetch
        },
    )
    .await
    .context("news_authorization_revoked")?;
    Ok(Slot {
        tenant,
        now,
        day,
        zone,
        due,
        authority_until,
        request_end,
    })
}

async fn history(
    tx: &mut Transaction<'_, Postgres>,
    claim: &ExecutionClaim,
) -> Result<HashSet<String>> {
    let rows: Vec<String> = sqlx::query_scalar(
        "SELECT unnest(item_keys) FROM qintopia_agent_os.daily_news_editions
            WHERE space_id=$1 AND plan_key=$2 AND reserved_at>clock_timestamp()-interval '7 days'",
    )
    .bind(claim.space_id)
    .bind(&claim.automation_key)
    .fetch_all(&mut **tx)
    .await?;
    Ok(rows.into_iter().collect())
}

struct FetchGate<'a> {
    pool: &'a PgPool,
    claim: &'a ExecutionClaim,
    input: &'a Input,
    slot: &'a Slot,
}
impl daily_news::RequestGate for FetchGate<'_> {
    async fn authorize(&mut self) -> Result<daily_news::RequestEnd> {
        let Self {
            pool,
            claim,
            input,
            slot,
        } = self;

        // An already-issued fetch grant cannot be extended by waiting.
        slot.request_end.check()?;
        let mut tx = pool.begin().await?;
        let current = gate(&mut tx, claim, input, Phase::Fetch).await?;
        ensure!(
            current.tenant == slot.tenant && current.zone == slot.zone && current.day == slot.day,
            "news_authorization_revoked"
        );
        tx.commit().await?;
        Ok(slot.request_end.earlier(current.request_end))
    }
}

async fn prepare(pool: &PgPool, claim: &ExecutionClaim, input: &Input) -> Result<Edition> {
    let mut tx = pool.begin().await?;
    let slot = gate(&mut tx, claim, input, Phase::Fetch).await?;
    let prior = history(&mut tx, claim).await?;
    append_event_in_tx(&mut tx,claim.work_item_id,"news_fetch_started","Authorized single-source news read",
        json!({"attempt_id":required_attempt_id(claim)?,"scheduled_for":slot.due,"provider":input.settings.provider})).await?;
    tx.commit().await?;
    #[cfg(all(test, feature = "postgres-integration-tests"))]
    if let Ok(barrier) = BEFORE_READ.try_with(Clone::clone) {
        barrier.wait().await;
        barrier.wait().await;
    }
    let edition = daily_news::produce(
        input.settings.clone(),
        slot.now,
        slot.day,
        prior,
        None,
        FetchGate {
            pool,
            claim,
            input,
            slot: &slot,
        },
    )
    .await?;
    let mut tx = pool.begin().await?;
    let current = gate(&mut tx, claim, input, Phase::Reserve).await?;
    ensure!(
        current.day == slot.day && current.zone == slot.zone && current.tenant == slot.tenant,
        "news_authorization_revoked"
    );
    ensure!(
        edition.oldest >= daily_news::cutoff(&input.settings, current.now, current.day),
        "news_expired_content"
    );
    let latest = history(&mut tx, claim).await?;
    ensure!(
        !edition.keys.iter().any(|k| latest.contains(k)),
        "news_edition_duplicate"
    );
    let artifact:Uuid=sqlx::query_scalar("INSERT INTO qintopia_agent_os.artifacts
        (work_item_id,artifact_type,review_status,created_by_agent,title,summary,content_text,content_hash,information_class,metadata)
        VALUES($1,'daily_news_text','not_required','erhua','每日新闻','Source-bound news edition',$2,$3,'internal_ops',$4) RETURNING id")
        .bind(claim.work_item_id).bind(&edition.text).bind(sha256_hex(edition.text.as_bytes()))
        .bind(json!({"plan":claim.automation_key,"version":claim.automation_version,"provider":input.settings.provider,"business_date":slot.day}))
        .fetch_one(&mut *tx).await?;
    let attempt = required_attempt_id(claim)?;
    let id: Uuid = sqlx::query_scalar(
        "INSERT INTO qintopia_agent_os.daily_news_editions
        (tenant_key,space_id,plan_key,business_date,work_item_id,artifact_id,attempt_id,item_keys)
        VALUES($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT DO NOTHING RETURNING id",
    )
    .bind(&slot.tenant)
    .bind(claim.space_id)
    .bind(&claim.automation_key)
    .bind(slot.day)
    .bind(claim.work_item_id)
    .bind(artifact)
    .bind(attempt)
    .bind(&edition.keys)
    .fetch_optional(&mut *tx)
    .await?
    .context("news_already_reserved")?;
    append_event_in_tx(
        &mut tx,
        claim.work_item_id,
        "news_edition_reserved",
        "News edition reserved before handoff",
        json!({"edition":id,"artifact":artifact,"attempt_id":attempt,"external_send_executed":false,
            "automatic_retry_allowed":false}),
    )
    .await?;
    tx.commit().await?;

    #[cfg(all(test, feature = "postgres-integration-tests"))]
    if let Ok(barrier) = AFTER_RESERVE.try_with(Clone::clone) {
        barrier.wait().await;
        barrier.wait().await;
    }

    // Reservation prevents replay. Only this second commit hands the attempt
    // to the sender. It serializes with revocation under the same tenant lock.
    let mut tx = pool.begin().await?;
    let live = gate(&mut tx, claim, input, Phase::Handoff(id)).await?;
    ensure!(
        live.day == slot.day && live.zone == slot.zone && live.tenant == slot.tenant,
        "news_authorization_revoked"
    );
    append_event_in_tx(&mut tx,claim.work_item_id,"space_automation_send_committed","News handoff authorized before send",
        json!({"edition":id,"artifact":artifact,"attempt_id":attempt,"target_derived_from_space":true,
            "external_send_executed":null,"external_send_outcome":"sending","automatic_retry_allowed":false})).await?;

    // now() is fixed at transaction start and may predate a wait for locks.
    // Bound the final DB round trip and commit conservatively using elapsed time.
    let started = std::time::Instant::now();
    let (db_now, lease): (DateTime<Utc>, DateTime<Utc>) = sqlx::query_as(
        "SELECT clock_timestamp(),claim_expires_at FROM qintopia_agent_os.work_items WHERE id=$1",
    )
    .bind(claim.work_item_id)
    .fetch_one(&mut *tx)
    .await
    .context("news_clock_unavailable")?;
    #[cfg(all(test, feature = "postgres-integration-tests"))]
    let now = HANDOFF_TIME
        .try_with(|at| *at)
        .or_else(|_| EDITION_TIME.try_with(|at| *at))
        .unwrap_or(db_now);
    #[cfg(not(all(test, feature = "postgres-integration-tests")))]
    let now = db_now;
    let check = || -> Result<()> {
        let elapsed = chrono::Duration::from_std(started.elapsed())?;
        ensure!(
            db_now + elapsed < lease
                && live
                    .authority_until
                    .is_none_or(|end| db_now + elapsed < end),
            "news_authorization_revoked"
        );
        check_window(input, slot.due, now + elapsed)?;
        ensure!(
            edition.oldest >= daily_news::cutoff(&input.settings, now + elapsed, slot.day),
            "news_expired_content"
        );
        Ok(())
    };
    check()?;
    tx.commit().await?;
    check()?;
    Ok(edition)
}

#[cfg(all(test, feature = "postgres-integration-tests"))]
type TestSender = std::sync::Arc<dyn Fn(&str, &str) -> SendOutcome + Send + Sync>;
#[cfg(all(test, feature = "postgres-integration-tests"))]
tokio::task_local! {
    static SENDER:TestSender;
    // Simulate local news slots only. Leases, grants and approvals use DB time.
    pub(crate) static EDITION_TIME:DateTime<Utc>;
    pub(crate) static HANDOFF_TIME:DateTime<Utc>;
    pub(crate) static BEFORE_READ:std::sync::Arc<tokio::sync::Barrier>;
    pub(crate) static AFTER_RESERVE:std::sync::Arc<tokio::sync::Barrier>;
}

#[cfg(all(test, feature = "postgres-integration-tests"))]
pub(crate) async fn abandoned_after_commit(
    pool: &PgPool,
    id: Uuid,
    before_handoff: bool,
) -> Result<()> {
    ensure!(daily_news::simulated(), "fixture_required");
    let claim = claim_one(pool, Some(id))
        .await?
        .context("missing news claim")?;
    let ExecutionPlan::DailyNews(input) = validate_claim_and_build_plan(&claim)? else {
        bail!("not news")
    };
    // Drop the in-flight future at either of the two durable boundaries.
    if before_handoff {
        let barrier = std::sync::Arc::new(tokio::sync::Barrier::new(2));
        let pending = AFTER_RESERVE.scope(barrier.clone(), prepare(pool, &claim, &input));
        tokio::select! {
            _ = barrier.wait() => (),
            result = pending => {
                result?;
                bail!("missed reservation boundary")
            },
            _ = tokio::time::sleep(std::time::Duration::from_secs(10)) => bail!("missing reservation")
        }
    } else {
        prepare(pool, &claim, &input).await?;
    }
    sqlx::query(
        "UPDATE qintopia_agent_os.work_items SET claim_expires_at=now()-interval '1 second'
        WHERE id=$1 AND status='processing'",
    )
    .bind(id)
    .execute(pool)
    .await?;
    reconcile_stale_attempts(pool).await
}

#[cfg(all(test, feature = "postgres-integration-tests"))]
pub(crate) async fn run_fixture(
    pool: &PgPool,
    id: Uuid,
    send: impl Fn(&str, &str) -> Option<bool> + Send + Sync + 'static,
) -> Result<String> {
    use clap::Parser;
    ensure!(daily_news::simulated(), "fixture_required");
    let cli = Cli::try_parse_from([
        "sidecar",
        "run-space-automation-execution-worker",
        "--once",
        "--apply",
    ])?;
    let callback: TestSender = std::sync::Arc::new(move |target, text| match send(target, text) {
        Some(true) => SendOutcome::Sent {
            response_summary: json!({"simulated":true}),
        },
        Some(false) => SendOutcome::FailedBeforeSend {
            failure_code: "news_before_send_failed",
        },
        None => SendOutcome::Ambiguous {
            failure_code: "news_ack_lost",
            response_summary: None,
        },
    });
    SENDER
        .scope(callback, execute_one(pool, &cli, Some(id)))
        .await
        .map(|r| r.action_status)
}

type Sender = Box<dyn FnOnce(&str, &str) -> SendOutcome + Send>;

fn sender(cli: &Cli) -> Result<Sender> {
    #[cfg(all(test, feature = "postgres-integration-tests"))]
    if let Ok(callback) = SENDER.try_with(Clone::clone) {
        return Ok(Box::new(move |target, text| callback(target, text)));
    }
    #[cfg(all(
        feature = "qiwe-production-adapter",
        not(feature = "qiwe-staging-adapter"),
        not(test)
    ))]
    {
        validate_execution_compile_boundary()?;
        validate_execution_boundary(cli.database_url_required()?)?;
        ensure!(
            required_env("QINTOPIA_DAILY_NEWS_PUBLISH_APPROVAL")?
                == "approved-production-daily-news",
            "news_not_ready"
        );
        let adapter = QiweAdapterConfig::from_cli(cli)?;
        Ok(Box::new(move |target, text| {
            send_qiwe_text(&adapter, target, text, &HttpClient::production())
        }))
    }
    #[cfg(not(all(
        feature = "qiwe-production-adapter",
        not(feature = "qiwe-staging-adapter"),
        not(test)
    )))]
    {
        let _ = cli;
        bail!("news_not_ready")
    }
}

pub(super) async fn execute(
    pool: &PgPool,
    cli: &Cli,
    claim: &ExecutionClaim,
    input: Input,
) -> Result<ExecutionWorkerReport> {
    let prepared = async {
        let send = sender(cli)?;
        let edition = prepare(pool, claim, &input).await?;
        Ok::<_, anyhow::Error>((send, edition))
    }
    .await;
    let (send, edition) = match prepared {
        Ok(value) => value,
        Err(error) => {
            let detail = error.to_string();
            let reason = if detail.starts_with("news_")
                && detail.bytes().all(|c| c.is_ascii_lowercase() || c == b'_')
            {
                detail.as_str()
            } else {
                "news_preparation_failed"
            };
            if matches!(
                reason,
                "news_already_reserved"
                    | "news_edition_duplicate"
                    | "news_outside_window"
                    | "news_skipped_date"
                    | "news_no_valid_candidates"
                    | "news_editor_empty"
            ) {
                terminal_success(pool, claim, reason, None, 0, false).await?;
            } else {
                terminal_failure(pool, claim, reason, false, None).await?;
            }
            return Ok(report_for_claim(claim, true, reason, None, 0, Some(false)));
        }
    };
    let (status, sent) = match send(&claim.conversation_chat_id, &edition.text) {
        SendOutcome::Sent { response_summary } => {
            terminal_success(
                pool,
                claim,
                "news_platform_confirmed",
                Some(json!({"qiwe_response":response_summary,
                "attempt_id":required_attempt_id(claim)?,"group_visibility":"unverified"})),
                0,
                true,
            )
            .await?;
            ("news_platform_confirmed", Some(true))
        }
        SendOutcome::FailedBeforeSend { failure_code } => {
            terminal_failure(pool, claim, failure_code, false, None).await?;
            (failure_code, Some(false))
        }
        SendOutcome::Ambiguous {
            failure_code,
            response_summary,
        } => {
            terminal_ambiguous(pool, claim, failure_code, response_summary).await?;
            ("news_delivery_unknown", None)
        }
    };
    Ok(report_for_claim(claim, true, status, None, 0, sent))
}
