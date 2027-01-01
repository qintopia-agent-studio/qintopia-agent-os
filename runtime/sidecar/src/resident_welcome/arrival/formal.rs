//! Building delivery uses the existing formal action identity and the same
//! effective policy, content approval and membership checks as other welcomes.
use super::{context, Request, Scope};
use crate::{
    person_collaboration::effective_knowledge_in,
    resident_welcome::{
        digest,
        foundation::{self, WelcomeSetting},
        store::{audit, create_profile_work},
    },
};
use anyhow::{anyhow, ensure, Result};
use serde_json::{json, Value};
use sqlx::{PgPool, Postgres, Row, Transaction};
use uuid::Uuid;

// Never pick a same-name resident, use another gateway's account or pass a
// room roster to the model. An ambiguous confirmed account needs human review.
pub(super) async fn member(
    tx: &mut Transaction<'_, Postgres>,
    destination: &Value,
) -> Result<Value> {
    let person: Uuid = serde_json::from_value(destination["person"].clone())?;
    let rows = sqlx::query(
        "SELECT id,source_ref,version FROM qintopia_identity.source_identity_links
        WHERE namespace=$1 AND subject_type='qiwe_sender' AND person_id=$2 AND status='confirmed'
        LIMIT 2 FOR SHARE",
    )
    .bind(destination["namespace"].as_str())
    .bind(person)
    .fetch_all(&mut **tx)
    .await?;
    ensure!(rows.len() == 1, "current_target_membership_required");
    let row = &rows[0];
    Ok(
        json!({"link":row.get::<Uuid,_>("id"),"version":row.get::<i64,_>("version"),
        "hash":digest(row.get::<&str,_>("source_ref").as_bytes())}),
    )
}

// A positive, individually verified match is not a roster snapshot. Never
// mark neighbours absent or overwrite a newer departure on a partial read.
async fn observe_member(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    req: &Request,
    current: &Value,
) -> Result<()> {
    let Some(observed) = req.member_observed_at else {
        ensure!(
            scope.mode == "synthetic",
            "current_target_membership_required"
        );
        return Ok(());
    };
    let now = chrono::Utc::now();
    ensure!(
        observed >= now - chrono::Duration::seconds(60)
            && observed <= now + chrono::Duration::seconds(5),
        "current_target_membership_required"
    );
    let target: Uuid = serde_json::from_value(current["target"].clone())?;
    let link: Uuid = serde_json::from_value(current["member"]["link"].clone())?;
    let updated=sqlx::query("INSERT INTO qintopia_agent_os.welcome_members(target_id,identity_link_id,current,observed_at)
        VALUES($1,$2,true,$3) ON CONFLICT(target_id,identity_link_id) DO UPDATE SET
        episode=welcome_members.episode+CASE WHEN welcome_members.current THEN 0 ELSE 1 END,
        current=true,observed_at=EXCLUDED.observed_at,version=welcome_members.version+1
        WHERE welcome_members.observed_at < EXCLUDED.observed_at")
        .bind(target).bind(link).bind(observed).execute(&mut **tx).await?;
    ensure!(
        updated.rows_affected() == 1,
        "current_target_membership_required"
    );
    Ok(())
}

// A new live event can advance only the epoch. In particular a changed
// route, target version, date, application or identity is never equivalent.
fn same_destination(old: &Value, current: &Value, allow_earlier: bool) -> bool {
    if old == current {
        return true;
    }
    let (Some(prior), Some(now)) = (old["epoch"].as_i64(), current["epoch"].as_i64()) else {
        return false;
    };
    if !allow_earlier || prior >= now {
        return false;
    }
    let mut expected = current.clone();
    expected["epoch"] = json!(prior);
    old == &expected
}

// Determine whether an unfinished preview can still be completed in this
// activation. An older run is evidence only. Check every other destination
// field before allowing a new, independently admitted check-in to proceed.
pub(super) async fn preview_is_current(
    tx: &mut Transaction<'_, Postgres>,
    case: Uuid,
    destination: &Value,
    preview: &Value,
) -> Result<bool> {
    if preview
        .as_object()
        .unwrap()
        .values()
        .all(|v| v == "prepared")
    {
        return Ok(true);
    }
    let prior: Value = sqlx::query_scalar(
        "SELECT destination_basis FROM qintopia_agent_os.resident_arrival_runs
         WHERE case_id=$1 FOR SHARE",
    )
    .bind(case)
    .fetch_optional(&mut **tx)
    .await?
    .ok_or_else(|| anyhow!("changed_stay_requires_review"))?;
    ensure!(
        same_destination(&prior, destination, true),
        "changed_stay_requires_review"
    );
    Ok(prior["epoch"] == destination["epoch"])
}

pub(super) async fn check_history(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    case: Uuid,
    destination: &Value,
    formal: bool,
    preview: &Value,
) -> Result<Value> {
    // Read after locking the case. The legacy sender also locks the same case
    // before checking route ownership. No action in another building is replayed.
    let epoch = destination["epoch"]
        .as_i64()
        .ok_or_else(|| anyhow!("source_changed"))?;
    let rows=sqlx::query("SELECT a.target_id,a.phase,a.part,a.status,a.foundation_basis,a.execution_epoch,a.receipt_hash,
            NOT EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_actions txt
                WHERE txt.case_id=a.case_id AND txt.target_id=a.target_id AND txt.phase='formal' AND txt.part='text') AS text_unclaimed,
            (a.status IN ('retryable','cancelled') AND a.receipt_hash IS NULL AND EXISTS(
                SELECT 1 FROM qintopia_agent_os.work_item_events e
                WHERE e.work_item_id=a.work_item_id AND e.event_type='arrival_formal_result'
                AND e.actor_type='system' AND e.data->>'status'='retryable'
                AND e.data->>'attempt'=a.attempt_id::text AND e.data->>'part'=a.part)) AS not_sent
        FROM qintopia_agent_os.welcome_actions a JOIN qintopia_agent_os.welcome_targets t ON t.id=a.target_id
        WHERE a.case_id=$1 AND t.kind='building' AND (a.status IN ('claimed','sending','unknown','succeeded','failed')
            OR (a.phase='formal' AND a.foundation_basis ? 'arrival_destination'
                AND (a.status='retryable' OR (a.status='cancelled' AND a.attempt_id IS NOT NULL))))
        FOR SHARE OF a")
        .bind(case).fetch_all(&mut **tx).await?;
    // The host must claim before any external send. No text action means it
    // never reached that boundary. Old writers could pre-create the pair,
    // so also accept a legacy text with the same proof as first takeover.
    // Otherwise require an exact pre-channel result or a current attempt.
    let continuing_text = formal
        && rows.iter().any(|r| {
            r.get::<&str, _>("phase") == "formal"
                && r.get::<&str, _>("part") == "text"
                && (r.get::<bool, _>("not_sent")
                    || (r.get::<i64, _>("execution_epoch") == epoch
                        && matches!(
                            r.get::<&str, _>("status"),
                            "sending" | "unknown" | "succeeded"
                        )))
        });
    let mut parts = json!({});
    for row in &rows {
        let phase: &str = row.get("phase");
        let state: &str = row.get("status");
        let part: &str = row.get("part");
        let basis: Value = row
            .get::<Option<Value>, _>("foundation_basis")
            .unwrap_or_default();
        let prior = &basis["arrival_destination"];
        let carry_image = phase == "formal"
            && part == "image"
            && state == "succeeded"
            && row
                .get::<Option<&str>, _>("receipt_hash")
                .is_some_and(super::sha)
            && basis["arrival_content"].is_object()
            && formal
            && row.get::<i64, _>("execution_epoch") < epoch
            && (row.get::<bool, _>("text_unclaimed")
                || continuing_text
                || untouched_legacy(tx, scope, case, row.get("target_id"), destination, false)
                    .await?
                    .iter()
                    .any(|(_, part)| part == "text"));
        // Compare the route separately from the attempt evidence below.
        // A missing proof is a phase conflict, not a changed stay.
        let stopped_attempt = matches!(state, "retryable" | "cancelled");
        ensure!(
            json!(row.get::<Uuid, _>("target_id")) == destination["target"]
                && (prior.is_null()
                    || (prior["epoch"] == row.get::<i64, _>("execution_epoch")
                        && same_destination(prior, destination, stopped_attempt || carry_image))),
            "changed_stay_requires_review"
        );
        if stopped_attempt {
            ensure!(
                formal && !prior.is_null() && row.get::<bool, _>("not_sent"),
                "arrival_phase_conflict"
            );
            continue;
        }
        if phase == "preview" {
            ensure!(formal && state == "succeeded", "arrival_phase_conflict");
        } else if phase == "formal" {
            ensure!(
                formal && !prior.is_null() && matches!(state, "succeeded" | "unknown" | "sending"),
                "arrival_phase_conflict"
            );
            parts[part] = json!(if state == "succeeded" { "sent" } else { state });
        }
    }
    if !formal {
        return Ok(preview.clone());
    }
    ensure!(
        !preview
            .as_object()
            .unwrap()
            .values()
            .any(|v| v == "unknown" || v == "sending"),
        "arrival_phase_conflict"
    );
    Ok(parts)
}

// Recompute the existing intake fingerprint from the private host's current
// read. Only the permitted display string may reach the rendered artifact.
// Never put verification_fields in work items, proofs, logs or responses.
pub(super) fn verified_name<'a>(req: &'a Request, current: &Value) -> Result<&'a str> {
    let fields = req
        .verification_fields
        .as_ref()
        .filter(|v| v.is_object())
        .ok_or_else(|| anyhow!("source_changed"))?;
    let observed = json!({"fields":fields, "valid":true, "consent_active":true});
    ensure!(
        digest(&serde_json::to_vec(&observed)?) == current["field_hash"],
        "source_changed"
    );
    let name = req
        .display_name
        .as_deref()
        .ok_or_else(|| anyhow!("invalid_request"))?;
    // Only an explicitly mapped, empty nickname can enable the applicant's
    // separate consent to show their registered name. Never use the PMS name.
    let alias = fields.get("nickname");
    let missing = alias.is_some_and(|v| v.is_null() || v.as_str().is_some_and(|s| s.is_empty()));
    let candidate = if missing && fields["name_public"] == true {
        fields["name"].as_str()
    } else {
        alias.and_then(Value::as_str)
    };
    let expected = candidate
        .filter(|s| !s.trim().is_empty())
        .map(|s| s.split_whitespace().collect::<Vec<_>>().join(" "));
    ensure!(
        name == "新伙伴"
            || (current["phase"] == "preview" && name == "一位新伙伴")
            || (!name.is_empty()
                && name.chars().count() <= 180
                && !name.chars().any(char::is_control)
                && ![
                    "电话",
                    "手机",
                    "微信",
                    "联系方式",
                    "身份证",
                    "护照",
                    "支付",
                    "银行卡",
                    "内部",
                    "备注",
                    "密码",
                    "证件",
                    "http:",
                    "https:",
                    "www.",
                    "@"
                ]
                .iter()
                .any(|word| name.to_lowercase().contains(word))
                && name.chars().filter(char::is_ascii_digit).count() < 7
                && expected.as_deref() == Some(name)),
        "source_changed"
    );
    Ok(name)
}

async fn approved_pair(
    pool: &PgPool,
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    req: &Request,
    current: &Value,
) -> Result<Value> {
    ensure!(
        req.phase.as_deref() == Some("formal")
            && current["phase"] == "formal"
            && req.basis_hash.as_deref() == current["basis_hash"].as_str(),
        "source_changed"
    );
    let case = req.case_ref.unwrap();
    let target: Uuid = serde_json::from_value(current["target"].clone())?;
    let space: Uuid = serde_json::from_value(current["scope_id"].clone())?;
    let image: Uuid = serde_json::from_value(current["card"]["artifact"].clone())
        .map_err(|_| anyhow!("source_changed"))?;
    let name = verified_name(req, current)?;
    if req.operation == "prepare_formal" {
        observe_member(tx, scope, req, current).await?;
    }
    let rule = effective_knowledge_in(tx, &scope.tenant, space, "resident_welcome", Some(case))
        .await?
        .ok_or_else(|| anyhow!("welcome_rule_required"))?;
    let setting: WelcomeSetting = serde_json::from_value(rule.content.clone())?;
    setting.validate()?;
    ensure!(
        setting.phase == "formal" && current["authority_person"] == json!(rule.author),
        "welcome_rule_required"
    );
    let template = if current["writing"].is_null() {
        setting.text_template.clone()
    } else {
        let draft = &current["writing"];
        let text = draft["template"]
            .as_str()
            .ok_or_else(|| anyhow!("source_changed"))?
            .replace("{arrival}", "已经入住");
        ensure!(
            draft["hash"] == digest(text.replace("{name}", name).as_bytes()),
            "source_changed"
        );
        text
    };
    let text = foundation::register_eligible_text(
        tx,
        case,
        target,
        &template,
        &rule.id.to_string(),
        Some("erhua"),
        Some(name),
    )
    .await?;
    let mut pair = json!({});
    for (part, artifact) in [("image", image), ("text", text)] {
        match foundation::decision_for_eligible_case(
            pool,
            tx,
            case,
            target,
            "formal",
            artifact,
            &scope.mode,
        )
        .await
        {
            Ok(basis) => pair[part] = basis,
            Err(err)
                if matches!(req.operation.as_str(), "begin" | "verify_formal")
                    && err.to_string() == "current_target_membership_required" =>
            {
                // Only a stale positive observation can be refreshed before submission.
                let link: Uuid = serde_json::from_value(current["member"]["link"].clone())?;
                let stale: bool = sqlx::query_scalar(
                    "SELECT EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_members
                     WHERE target_id=$1 AND identity_link_id=$2 AND current
                     AND observed_at<clock_timestamp()-interval '60 seconds' FOR SHARE)",
                )
                .bind(target)
                .bind(link)
                .fetch_one(&mut **tx)
                .await?;
                ensure!(!stale, "member_refresh_required");
                return Err(err);
            }
            // Consume existing decisions only. A missing approval pauses both
            // parts without assigning a reviewer or contacting another profile.
            Err(err)
                if matches!(
                    err.to_string().as_str(),
                    "content_approval_required"
                        | "upper_confirmation_required"
                        | "operations_confirmation_required"
                ) =>
            {
                return Ok(json!({"status":"awaiting_approval"}))
            }
            Err(err) => return Err(err),
        }
    }
    // A claim always requires a fresh proof for both parts. Only a confirmed
    // receipt may survive renewed approvals, and only for the identical card
    // and rendered text in the same case version. Destination is pinned by
    // check_history. Unresolved attempts retain the full original proof.
    let hash = digest(&serde_json::to_vec(&pair)?);
    let content = json!({
        "case_version":pair["image"]["case_version"], "image":image,
        "image_hash":pair["image"]["content_hash"], "text_hash":pair["text"]["content_hash"]
    });
    let changed: bool = sqlx::query_scalar(
        "SELECT EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_actions
         WHERE case_id=$1 AND target_id=$2 AND phase='formal' AND status IN ('succeeded','sending','unknown')
           AND foundation_basis->>'arrival_pair' IS DISTINCT FROM $3
           AND (status<>'succeeded' OR foundation_basis->'arrival_content' IS DISTINCT FROM $4))",
    )
    .bind(case)
    .bind(target)
    .bind(&hash)
    .bind(&content)
    .fetch_one(&mut **tx)
    .await?;
    ensure!(!changed, "source_changed");
    let body: String =
        sqlx::query_scalar("SELECT content_text FROM qintopia_agent_os.artifacts WHERE id=$1")
            .bind(text)
            .fetch_one(&mut **tx)
            .await?;
    ensure!(
        digest(body.as_bytes()) == pair["text"]["content_hash"],
        "source_changed"
    );
    pair["content"] = content;
    Ok(json!({"status":"ready","proof_hash":hash,"text":body,"pair":pair}))
}

pub(super) async fn prepare(
    pool: &PgPool,
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    req: &Request,
) -> Result<Value> {
    let current = context::current(tx, scope, req).await?;
    let mut prepared = approved_pair(pool, tx, scope, req, &current).await?;
    prepared.as_object_mut().unwrap().remove("pair");
    Ok(prepared)
}

// Legacy preparations already target Erhua, but retain their original
// requester. Lock the entire pair before the first effect. A prior claim
// can be reset to prepared, so status alone is never sufficient.
async fn untouched_legacy(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    case: Uuid,
    target: Uuid,
    destination: &Value,
    claim: bool,
) -> Result<Vec<(Uuid, String)>> {
    // Refresh readers already share the confirmed image. Only a claim
    // needs the exclusive lock on both actions and their work items.
    let lock = if claim {
        "FOR UPDATE OF a,w"
    } else {
        "AND a.part='text' FOR SHARE OF a,w"
    };
    let rows = sqlx::query(&format!("SELECT a.work_item_id,a.part,a.foundation_basis ? 'arrival_destination' AS owned,
        a.status='prepared' AND a.fence=0 AND a.attempt_id IS NULL AND a.receipt_hash IS NULL
        AND a.execution_epoch<=$3 AND a.target_version=$4 AND a.foundation_basis->>'tenant'=$5
        AND w.requester_agent='anan' AND w.target_agent='erhua' AND w.work_item_type='welcome_delivery'
        AND w.capability_key='resident_welcome.coordinate' AND w.status='awaiting_publish'
        AND w.idempotency_key=concat('welcome-v1/',a.case_id,'/formal/',a.target_id,'/',a.part)
        AND w.attempts=0 AND w.claimed_by IS NULL AND w.locked_at IS NULL AND w.claim_expires_at IS NULL AS untouched
        FROM qintopia_agent_os.welcome_actions a JOIN qintopia_agent_os.work_items w ON w.id=a.work_item_id
        WHERE a.case_id=$1 AND a.target_id=$2 AND a.phase='formal' {lock}"))
        .bind(case).bind(target).bind(destination["epoch"].as_i64())
        .bind(destination["target_version"].as_i64()).bind(&scope.tenant)
        .fetch_all(&mut **tx).await?;
    let mut prepared = Vec::new();
    for row in rows {
        if row.get::<Option<bool>, _>("owned") == Some(true) {
            continue;
        }
        ensure!(
            row.get::<Option<bool>, _>("untouched") == Some(true),
            "arrival_phase_conflict"
        );
        prepared.push((row.get("work_item_id"), row.get("part")));
    }
    Ok(prepared)
}

pub(super) async fn begin(
    pool: &PgPool,
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    req: &Request,
) -> Result<Value> {
    let case = req.case_ref.unwrap();
    let part = req
        .part
        .as_deref()
        .filter(|v| matches!(*v, "image" | "text"))
        .ok_or_else(|| anyhow!("invalid_request"))?;
    let current = context::current(tx, scope, req).await?;
    let parts = &current["parts"];
    if parts[part] == "sent" {
        return Ok(json!({"status":"sent"}));
    }
    if parts
        .as_object()
        .unwrap()
        .values()
        .any(|s| s == "sending" || s == "unknown")
    {
        return Ok(json!({"status":"unknown"}));
    }
    // WelcomeSetting.parts describes authorization coverage, not ordering.
    // The host also sends the original card before the formal greeting.
    ensure!(
        part == "image" || parts["image"] == "sent",
        "part_order_required"
    );
    let approved = approved_pair(pool, tx, scope, req, &current).await?;
    ensure!(
        approved["status"] == "ready"
            && req.proof_hash.as_deref() == approved["proof_hash"].as_str(),
        "source_changed"
    );
    let mut basis = approved["pair"][part].clone();
    let artifact: Uuid = serde_json::from_value(basis["artifact_ref"].clone())?;
    ensure!(
        req.content_hash.as_deref() == basis["content_hash"].as_str()
            && req.artifact == (part == "image").then_some(artifact),
        "source_changed"
    );
    basis["arrival_destination"] = current["destination"].clone();
    basis["arrival_pair"] = approved["proof_hash"].clone();
    basis["arrival_content"] = approved["pair"]["content"].clone();
    let target: Uuid = serde_json::from_value(current["target"].clone())?;
    let key = format!("welcome-v1/{case}/formal/{target}/{part}");
    let work = create_profile_work(
        tx,
        &key,
        "welcome_delivery",
        "erhua",
        "erhua",
        "awaiting_publish",
    )
    .await?;
    let adopt = untouched_legacy(tx, scope, case, target, &current["destination"], true)
        .await?
        .iter()
        .any(|(id, saved_part)| *id == work && saved_part == part);
    // check_history locked the previous attempt and required its exact
    // not_sent event. Cancellation alone never grants a fresh attempt.
    let resume_cancelled: bool = sqlx::query_scalar(
        "SELECT EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_actions
         WHERE case_id=$1 AND target_id=$2 AND phase='formal' AND part=$3 AND work_item_id=$4
           AND status='cancelled' AND attempt_id IS NOT NULL AND receipt_hash IS NULL
           AND foundation_basis ? 'arrival_destination' AND foundation_basis->>'tenant'=$5
           AND foundation_basis->'arrival_content'=$6 FOR UPDATE)",
    )
    .bind(case)
    .bind(target)
    .bind(part)
    .bind(work)
    .bind(&scope.tenant)
    .bind(&basis["arrival_content"])
    .fetch_one(&mut **tx)
    .await?;
    let attempt = Uuid::new_v4();
    // Only our own pre-channel not_sent result can cross an epoch. Require
    // the original attempt's audit and unchanged content, then replace the
    // fence and attempt together under the existing action and work key.
    let updated=sqlx::query("INSERT INTO qintopia_agent_os.welcome_actions
        (case_id,target_id,phase,part,work_item_id,approval_id,target_version,execution_epoch,status,fence,attempt_id,artifact_id,foundation_basis)
        VALUES ($1,$2,'formal',$3,$4,$5,$6,$7,'sending',1,$8,$9,$10)
        ON CONFLICT(case_id,phase,target_id,part) DO UPDATE SET approval_id=EXCLUDED.approval_id,publish_grant_id=NULL,publish_grant_version=NULL,
            target_version=EXCLUDED.target_version,execution_epoch=EXCLUDED.execution_epoch,
            status='sending',fence=welcome_actions.fence+1,attempt_id=EXCLUDED.attempt_id,
            artifact_id=EXCLUDED.artifact_id,foundation_basis=EXCLUDED.foundation_basis,version=welcome_actions.version+1
        WHERE (welcome_actions.status IN ('prepared','retryable') OR (welcome_actions.status='cancelled' AND $11))
            AND welcome_actions.work_item_id=EXCLUDED.work_item_id
            AND ($12 OR (welcome_actions.status='prepared' AND welcome_actions.attempt_id IS NULL
                AND welcome_actions.execution_epoch=EXCLUDED.execution_epoch) OR (
                welcome_actions.status IN ('retryable','cancelled') AND welcome_actions.execution_epoch<=EXCLUDED.execution_epoch
                AND welcome_actions.receipt_hash IS NULL AND welcome_actions.foundation_basis ? 'arrival_destination'
                AND welcome_actions.foundation_basis->'arrival_content'=EXCLUDED.foundation_basis->'arrival_content'))")
        .bind(case).bind(target).bind(part).bind(work).bind(basis["approval_ref"].as_str().map(Uuid::parse_str).transpose()?)
        .bind(current["destination"]["target_version"].as_i64()).bind(current["destination"]["epoch"].as_i64())
        .bind(attempt).bind(artifact).bind(&basis).bind(resume_cancelled).bind(adopt).execute(&mut **tx).await?;
    ensure!(updated.rows_affected() == 1, "arrival_phase_conflict");
    // Mark the exact work once so our own proven not_sent result can be
    // resumed without changing the historical requester.
    let claimed = sqlx::query("UPDATE qintopia_agent_os.work_items SET status='processing',
        metadata=CASE WHEN $4 THEN metadata || jsonb_build_object('arrival_takeover',$5::text) ELSE metadata END,
        claimed_by=$2,locked_at=now(),claim_expires_at=now()+interval '5 minutes',attempts=attempts+1
        WHERE id=$1 AND target_agent='erhua' AND (requester_agent='erhua' OR
            (requester_agent='anan' AND ($4 OR metadata->>'arrival_takeover'=$5)))
            AND (status='awaiting_publish' OR (status='cancelled' AND $3))
            AND claimed_by IS NULL AND locked_at IS NULL AND claim_expires_at IS NULL")
        .bind(work).bind(attempt.to_string()).bind(resume_cancelled).bind(adopt).bind(&scope.tenant).execute(&mut **tx).await?;
    ensure!(claimed.rows_affected() == 1, "arrival_phase_conflict");
    audit(
        tx,
        Some(work),
        "arrival_formal_started",
        None,
        json!({"attempt":attempt,"part":part,"proof_hash":req.proof_hash,"adopted_preparation":adopt}),
    )
    .await?;
    Ok(json!({"status":"started","attempt":attempt}))
}

pub(super) async fn finish(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    req: &Request,
) -> Result<Value> {
    let row=sqlx::query("SELECT a.id,a.work_item_id,a.status,a.receipt_hash FROM qintopia_agent_os.welcome_actions a
        JOIN qintopia_agent_os.work_items w ON w.id=a.work_item_id
        WHERE a.case_id=$1 AND a.part=$2 AND a.attempt_id=$3 AND a.phase='formal' AND w.target_agent=$4
        AND a.foundation_basis->>'tenant'=$5 AND a.foundation_basis ? 'arrival_destination' FOR UPDATE OF a,w")
        .bind(req.case_ref).bind(req.part.as_deref()).bind(req.attempt).bind(&req.profile).bind(&scope.tenant)
        .fetch_optional(&mut **tx).await?.ok_or_else(||anyhow!("permission_denied"))?;
    let outcome = super::receipt_outcome(tx, scope, req).await?;
    let (state, work_state) = match outcome {
        "sent" => ("succeeded", "completed"),
        "unknown" => ("unknown", "awaiting_review"),
        "not_sent" => ("retryable", "awaiting_publish"),
        _ => anyhow::bail!("invalid_request"),
    };
    let receipt = req.receipt.as_deref().filter(|_| outcome == "sent");
    let work: Uuid = row.get("work_item_id");
    if row.get::<&str, _>("status") != state {
        ensure!(
            row.get::<&str, _>("status") == "sending",
            "permission_denied"
        );
        sqlx::query("UPDATE qintopia_agent_os.welcome_actions SET status=$2,receipt_hash=$3,version=version+1 WHERE id=$1")
            .bind(row.get::<Uuid,_>("id")).bind(state).bind(receipt).execute(&mut **tx).await?;
        sqlx::query("UPDATE qintopia_agent_os.work_items SET status=$2,claimed_by=NULL,locked_at=NULL,claim_expires_at=NULL WHERE id=$1")
            .bind(work).bind(work_state).execute(&mut **tx).await?;
        audit(tx,Some(work),"arrival_formal_result",None,json!({"attempt":req.attempt,"part":req.part,"status":state,"receipt_hash":req.receipt})).await?;
    } else {
        ensure!(
            row.get::<Option<&str>, _>("receipt_hash") == receipt,
            "permission_denied"
        );
    }
    Ok(json!({"status":if state=="retryable" {"prepared"} else {outcome}}))
}

#[cfg(test)]
#[test]
fn formal_verification_accepts_long_utf8_fields_only_in_private_proofs() -> Result<()> {
    // Two valid 1,500-character cells already exceed the old 8 KiB frame.
    let fields = json!({"name":"模拟登记名","nickname":"小林","phone":"","consent":true,
        "interests":"阅读。".repeat(500),"occupation":"绘画。".repeat(500)});
    let hash = digest(&serde_json::to_vec(&json!({
        "fields":fields,"valid":true,"consent_active":true
    }))?);
    let mut input = json!({"profile":"erhua","case_ref":Uuid::new_v4(),"phase":"formal",
        "operation":"prepare_formal","display_name":"小林","verification_fields":fields});
    let read = |v: &Value| super::read_request(serde_json::to_vec(v)?.as_slice());
    assert!(serde_json::to_vec(&input)?.len() > 8192);
    let current = json!({"field_hash":hash});
    for operation in ["prepare_formal", "verify_formal", "begin"] {
        input["operation"] = json!(operation);
        assert_eq!(verified_name(&read(&input)?, &current)?, "小林");
    }
    input["verification_fields"]["occupation"] = json!("耕读。".repeat(500));
    assert_eq!(
        verified_name(&read(&input)?, &current)
            .unwrap_err()
            .to_string(),
        "source_changed"
    );
    input["phase"] = json!("preview");
    assert!(matches!(read(&input),Err(e) if e.to_string()=="invalid_request"));
    input["phase"] = json!("formal");
    input["operation"] = json!("finish");
    assert!(matches!(read(&input),Err(e) if e.to_string()=="invalid_request"));
    input["operation"] = json!("begin");
    input["display_name"] = json!("x".repeat(8193));
    assert!(matches!(read(&input),Err(e) if e.to_string()=="invalid_request"));
    input["display_name"] = json!("小林");
    input["verification_fields"]["occupation"] = json!("x".repeat(128 * 1024));
    assert!(matches!(read(&input),Err(e) if e.to_string()=="invalid_request"));
    Ok(())
}
