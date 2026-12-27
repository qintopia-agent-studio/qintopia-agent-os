//! Model suggestions become proposals. Only a different authenticated provider
//! message can commit one. No argument can supply a confirmation or sender.
use super::*;
use access::{simulated_plan, Group};
use hmac::{Hmac, Mac};
use sha2::Sha256;

#[derive(Serialize, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case", deny_unknown_fields)]
pub(super) enum Action {
    RequestOwner {},
    RequestAccess {},
    Grant {
        application: Uuid,
        group: String,
        capability: String,
        permissions: Vec<String>,
        #[serde(skip_serializing_if = "Option::is_none")]
        duration_days: Option<i32>,
    },
    Revoke {
        grant: Uuid,
    },
    Plan {
        group: String,
        operation: String,
        #[serde(skip_serializing_if = "Option::is_none")]
        time: Option<String>,
    },
    News {
        group: String,
        operation: String,
        #[serde(default)]
        plan: Option<String>,
        #[serde(default)]
        patch: Box<crate::daily_news::plans::Patch>,
        #[serde(skip_serializing_if = "Option::is_none")]
        with_sample: Option<bool>,
    },
    CheckReply {},
}

fn tool_for(action: &Action) -> &'static str {
    match action {
        Action::RequestOwner {} | Action::RequestAccess {} => REQUEST,
        _ => PREPARE,
    }
}

pub(super) struct Proposal {
    pub(super) change: Value,
    pub(super) preview: Value,
}

impl Proposal {
    pub(super) fn new(
        action: &Action,
        group: Option<(&Access, &Group)>,
        before: Value,
        after: Value,
    ) -> Result<Self> {
        let mut intent = serde_json::to_value(action)?;
        let mut change = json!({"action":intent["action"],"before":before,"after":after});
        let mut preview = change.clone();
        if let Some((access, g)) = group {
            change["member"] = json!(access.member.context("management_denied")?);
            change["binding"] = json!(g.binding);
            change["binding_version"] = json!(g.version);
            change["label_hash"] = json!(digest(&serde_json::to_vec(&(&g.name, &g.scope))?));
            preview["group"] = json!(g.name);
            preview["scope"] = json!(g.scope);
            preview["choice"] = json!(g.choice);
            if intent.get("group").is_some() {
                intent["group"] = json!(g.choice);
            }
        }
        change["intent"] = intent;
        Ok(Self { change, preview })
    }
}

// Recomputed both for the preview and under the tenant lock at confirmation.
async fn resolve(
    store: &Store,
    tx: &mut Tx<'_>,
    access: &Access,
    action: &Action,
    operation_id: Uuid,
) -> Result<Proposal> {
    match action {
        Action::RequestOwner {} | Action::RequestAccess {} => {
            ensure!(
                access.member.is_none() && access.pending.is_none(),
                "management_application_exists"
            );
            // A colleague with a verified personal link can go straight to the
            // owner's review. This never produces authority or seeds an owner.
            let state = if matches!(action, Action::RequestAccess {}) && access.actor.is_some() {
                "awaiting_owner_grant"
            } else {
                "pending_independent_review"
            };
            let mut p = Proposal::new(
                action,
                None,
                Value::Null,
                json!({"state":state,"privileges":[] }),
            )?;
            p.change["source_version"] = json!(access.link);
            Ok(p)
        }
        Action::Grant {
            application,
            group,
            capability,
            permissions,
            duration_days,
        } => {
            ensure!(access.owner, "management_denied");
            let target = access
                .applications
                .iter()
                .find(|m| m.id == *application)
                .context("management_verified_applicant_required")?;
            ensure!(
                target.person != access.actor.as_ref().context("management_denied")?.person,
                "self_grant_denied"
            );
            let g = access.group(group)?;
            let actions: &[&str] = match capability.as_str() {
                "group_operations" => &["view", "history"],
                "daily_news" if crate::daily_news::management_enabled() => {
                    crate::daily_news::RIGHTS
                }
                "broadcast_plan" if access.simulated => &["view", "change_time", "pause", "resume"],
                _ => bail!("management_not_supported"),
            };
            ensure!(
                !permissions.is_empty()
                    && (!matches!(capability.as_str(), "broadcast_plan" | "daily_news")
                        || permissions.iter().any(|a| a == "view"))
                    && permissions.len() <= actions.len()
                    && permissions.iter().enumerate().all(
                        |(i, a)| actions.contains(&a.as_str()) && !permissions[..i].contains(a)
                    )
                    && duration_days.is_none_or(|d| (1..=3650).contains(&d)),
                "invalid_arguments"
            );
            let prior = g
                .grants
                .iter()
                .find(|x| x.recipient == *application && x.capability == *capability);
            let mut p = Proposal::new(
                action,
                Some((access, g)),
                json!(prior),
                json!({"application":application,"capability":capability,"permissions":permissions,
                       "duration_days":duration_days,"delegation":false,"publish":false}),
            )?;
            p.preview["applicant_name"] = json!(target.name);
            p.change["applicant_hash"] = json!(digest(target.name.as_bytes()));
            Ok(p)
        }
        Action::Revoke { grant } => {
            let (g, current) = access.grant(*grant)?;
            let target = access
                .applications
                .iter()
                .find(|m| m.id == current.recipient)
                .context("management_verified_applicant_required")?;
            let mut p = Proposal::new(
                action,
                Some((access, g)),
                json!(current),
                json!({"revoked":true,"pause_group":false}),
            )?;
            p.preview["applicant_name"] = json!(target.name);
            p.change["applicant_hash"] = json!(digest(target.name.as_bytes()));
            Ok(p)
        }
        Action::Plan {
            group,
            operation,
            time,
        } => {
            ensure!(access.simulated, "management_not_supported");
            let g = access.group(group)?;
            ensure!(
                access.allowed(g, "broadcast_plan", operation)
                    && access.allowed(g, "broadcast_plan", "view"),
                "management_scope_denied"
            );
            let before = simulated_plan(tx, &store.tenant, g).await?;
            let mut after = before.clone();
            match (operation.as_str(), time.as_deref()) {
                ("pause" | "resume", None) => after["paused"] = json!(operation == "pause"),
                ("change_time", Some(t))
                    if t.len() == 5
                        && chrono::NaiveTime::parse_from_str(t, "%H:%M")
                            .is_ok_and(|time| time.format("%H:%M").to_string() == t) =>
                {
                    after["time"] = json!(t)
                }
                _ => bail!("invalid_arguments"),
            }
            ensure!(before != after, "management_no_change");
            after["version"] = json!(
                before["version"]
                    .as_i64()
                    .context("management_readback_required")?
                    + 1
            );
            let mut p = Proposal::new(action, Some((access, g)), before, after)?;
            // Replacing a delegation invalidates even a previously identical permission.
            p.change["authority"] = json!(g
                .grants
                .iter()
                .find(|grant| grant.capability == "broadcast_plan"
                    && Some(grant.recipient) == access.member)
                .map(|grant| grant.id));
            Ok(p)
        }
        Action::News { .. } => news::resolve(tx, access, action, operation_id).await,
        Action::CheckReply {} => bail!("invalid_arguments"),
    }
}

fn binding(turn: &Turn, operation: Uuid, change: &Value) -> Result<String> {
    Ok(digest(&serde_json::to_vec(&json!([
        turn.actor_hash,
        turn.version,
        operation,
        change
    ]))?))
}

// The process key is deliberately ephemeral. A broker restart invalidates pending
// previews but never erases committed receipts or restores a revoked delegation.
fn proof(hash: &str) -> Result<String> {
    static KEY: OnceLock<Uuid> = OnceLock::new();
    let mut mac = Hmac::<Sha256>::new_from_slice(KEY.get_or_init(Uuid::new_v4).as_bytes())?;
    mac.update(hash.as_bytes());
    Ok(format!("{:x}", mac.finalize().into_bytes())[..16].to_owned())
}

async fn prior_proposal(
    store: &Store,
    tx: &mut Tx<'_>,
    turn: &Turn,
) -> Result<Option<sqlx::postgres::PgRow>> {
    sqlx::query(
        "SELECT change,change_hash,proof_hash,expires_at,result
         FROM qintopia_agent_os.agent_management_proposals
         WHERE tenant_key=$1 AND operation_id=$2 AND actor_hash=$3",
    )
    .bind(&store.tenant)
    .bind(turn.message)
    .bind(&turn.actor_hash)
    .fetch_optional(&mut **tx)
    .await
    .map_err(Into::into)
}

pub(super) async fn prepare<'s>(
    store: &'s Store,
    mut tx: Tx<'s>,
    mut turn: Turn,
    mut access: Access,
    tool: &str,
    action: Action,
) -> Result<Value> {
    ensure!(tool_for(&action) == tool, "agent_tool_denied");
    turn.check_fresh()?;
    let mut prior = prior_proposal(store, &mut tx, &turn).await?;
    let mut sampled = None;
    if let (
        None,
        Action::News {
            group,
            with_sample: Some(true),
            ..
        },
    ) = (&prior, &action)
    {
        // A sample must succeed before the proposal becomes confirmable. Never
        // retain the article text, or fetch it again when reading a receipt.
        let draft = resolve(store, &mut tx, &access, &action, turn.message).await?;
        let after: crate::daily_news::plans::Plan =
            serde_json::from_value(draft.change["after"].clone())?;
        let output;
        (tx, access, turn, output) = news::sample(
            store,
            tx,
            &access,
            turn,
            access.group(group)?,
            news::Sample {
                settings: &after.settings,
                zone: after.schedule.zone()?,
                max_chars: news::sample_budget(&draft, &access)?,
            },
        )
        .await?;
        // Sampling released the tenant lock. Another delivery may have saved
        // the proposal in the meantime. Only the winner can present its sample.
        prior = prior_proposal(store, &mut tx, &turn).await?;
        if prior.is_none() {
            sampled = Some((draft.change, output));
        }
    }
    let original = prior.as_ref().map(|r| r.get::<Value, _>("change"));
    if let (Some(row), Some(stored)) = (&prior, &original) {
        let mut intent = serde_json::to_value(&action)?;
        if let Some(name) = intent["group"].as_str() {
            intent["group"] = json!(access.group(name)?.choice);
        }
        ensure!(intent == stored["intent"], "management_preview_conflict");
        if let Some(result) = row.get::<Option<Value>, _>("result") {
            return historical(&access, stored, result);
        }
    }
    let mut p = resolve(store, &mut tx, &access, &action, turn.message).await?;
    if let Some((expected, _)) = &sampled {
        ensure!(&p.change == expected, "management_preview_conflict");
    }
    let display = news::attach_display(
        &mut p,
        &access,
        sampled.as_ref().map(|(_, output)| output.text.as_str()),
        original.as_ref(),
    )?;
    let hash = binding(&turn, turn.message, &p.change)?;
    let code = proof(&hash)?;
    let expires: DateTime<Utc> = if let Some(row) = prior {
        let expires = row.get("expires_at");
        ensure!(
            row.get::<String, _>("change_hash") == hash
                && row.get::<String, _>("proof_hash") == digest(code.as_bytes())
                && expires > turn.now,
            "management_preview_conflict"
        );
        expires
    } else {
        sqlx::query_scalar(
        "INSERT INTO qintopia_agent_os.agent_management_proposals
          (operation_id,tenant_key,actor_hash,expected_version,change,change_hash,proof_hash,expires_at)
         VALUES($1,$2,$3,$4,$5,$6,$7,clock_timestamp()+interval '10 minutes')
         ON CONFLICT DO NOTHING
         RETURNING expires_at")
        .bind(turn.message).bind(&store.tenant).bind(&turn.actor_hash).bind(turn.version)
        .bind(&p.change).bind(&hash).bind(digest(code.as_bytes())).fetch_optional(&mut *tx)
        .await?.context("management_preview_conflict")?
    };
    // Even before the first delivery is acknowledged, only its producer may
    // issue the display. A second platform message would be impossible to
    // quote reliably against the single receipt stored for this decision.
    if original.is_some() && news::natural(&p.change) {
        tx.commit().await.context("outcome_unknown")?;
        return Ok(
            json!({"status":"receipt_only","receipt":turn.message,"expires_at":expires,
            "reply":"已生成过这份预览，本次仅返回原提案回执。若未收到完整预览，请重新提出请求。",
            "simulated":access.simulated}),
        );
    }
    let reply = if news::natural(&p.change) {
        display.context("management_preview_conflict")?
    } else {
        format!("确认管理 {code}")
    };
    let mut result = json!({"status":"awaiting_confirmation","receipt":turn.message,"preview":p.preview,"expires_at":expires,
        "reply":reply,"simulated":access.simulated});
    // Reauthorization and the proposal insert can both wait on other rows.
    if let Some((_, output)) = &sampled {
        output.check_fresh()?;
    }
    tx.commit().await.context("outcome_unknown")?;
    if let Some((_, output)) = sampled {
        output.check_fresh()?;
        result["sample"] =
            json!({"text":output.text, "preview_only":true, "external_send_executed":false});
    }
    Ok(result)
}

// Read the original result without a new proposal, even when writes are paused.
// Both lookup and redelivery must still satisfy the current visibility rules.
pub(super) async fn receipt(
    store: &Store,
    tx: &mut Tx<'_>,
    turn: &Turn,
    access: &Access,
    id: Uuid,
) -> Result<Value> {
    let row = sqlx::query(
        "SELECT change,result FROM qintopia_agent_os.agent_management_proposals
         WHERE tenant_key=$1 AND actor_hash=$2 AND operation_id=$3",
    )
    .bind(&store.tenant)
    .bind(&turn.actor_hash)
    .bind(id)
    .fetch_optional(&mut **tx)
    .await?
    .context("management_receipt_unavailable")?;
    let Some(result) = row.get::<Option<Value>, _>("result") else {
        return Ok(json!({"receipt":id,"status":"not_confirmed"}));
    };
    historical(access, &row.get("change"), result)
}

fn historical(access: &Access, stored: &Value, mut result: Value) -> Result<Value> {
    if let Some(binding) = stored.get("binding") {
        ensure!(
            json!(access.member.context("management_denied")?) == stored["member"],
            "management_denied"
        );
        ensure!(
            access.simulated || result["simulated"] == false,
            "management_not_supported"
        );
        let group = access
            .groups
            .iter()
            .find(|g| json!(g.binding) == *binding && json!(g.version) == stored["binding_version"])
            .context("management_scope_denied")?;
        if stored["action"] == "news" {
            news::check_history(access, group, stored)?;
        } else if stored["action"] == "plan" {
            let operation = stored["intent"]["operation"]
                .as_str()
                .context("invalid_arguments")?;
            ensure!(
                access.simulated
                    && (access.owner
                        || group
                            .grants
                            .iter()
                            .any(|grant| json!(grant.id) == stored["authority"]))
                    && access.allowed(group, "broadcast_plan", "view")
                    && access.allowed(group, "broadcast_plan", operation),
                "management_scope_denied"
            );
        } else {
            ensure!(access.owner, "management_denied");
        }
    } else {
        ensure!(
            json!(access.pending.or(access.member)) == result["application"],
            "management_denied"
        );
    }
    result["historical_receipt"] = json!(true);
    Ok(result)
}

pub(super) async fn confirm(
    store: &Store,
    tx: &mut Tx<'_>,
    turn: &Turn,
    access: &Access,
    tool: &str,
) -> Result<Value> {
    let code = turn
        .text
        .strip_prefix("确认管理 ")
        .filter(|s| s.len() == 16 && s.bytes().all(|b| b.is_ascii_hexdigit()));
    let proof_hash = if let Some(code) = code {
        digest(code.as_bytes())
    } else {
        ensure!(
            tool == PREPARE && crate::daily_news::management_enabled(),
            "explicit_reply_required"
        );
        news::reply_proof(tx, &store.tenant, turn).await?
    };
    let row = sqlx::query(
        "SELECT operation_id,expected_version,change,change_hash,created_at,expires_at,
                confirmed_by_message,result FROM qintopia_agent_os.agent_management_proposals
         WHERE tenant_key=$1 AND actor_hash=$2 AND proof_hash=$3 FOR UPDATE",
    )
    .bind(&store.tenant)
    .bind(&turn.actor_hash)
    .bind(&proof_hash)
    .fetch_optional(&mut **tx)
    .await?
    .context("management_reply_invalid")?;
    let operation: Uuid = row.get("operation_id");
    let stored: Value = row.get("change");
    ensure!(
        news::natural(&stored) == code.is_none(),
        "explicit_reply_required"
    );
    let action: Action = serde_json::from_value(stored["intent"].clone())?;
    ensure!(tool_for(&action) == tool, "agent_tool_denied");
    if let Some(confirmed) = row.get::<Option<Uuid>, _>("confirmed_by_message") {
        ensure!(confirmed == turn.message, "management_reply_consumed");
        return historical(access, &stored, row.get("result"));
    }
    ensure!(
        operation != turn.message
            && turn.received > row.get::<DateTime<Utc>, _>("created_at")
            && turn.received <= turn.now + Duration::seconds(5)
            && turn.now < row.get::<DateTime<Utc>, _>("expires_at"),
        "management_reply_expired"
    );
    ensure!(
        turn.version == row.get::<i64, _>("expected_version"),
        "configuration_version_conflict"
    );
    let mut p = resolve(store, tx, access, &action, operation).await?;
    news::attach_display(&mut p, access, None, Some(&stored))?;
    let hash = binding(turn, operation, &p.change)?;
    ensure!(
        p.change == stored
            && row.get::<String, _>("change_hash") == hash
            && digest(proof(&hash)?.as_bytes()) == proof_hash,
        "management_preview_conflict"
    );
    let mut result = if let Action::News { group, .. } = &action {
        news::apply(tx, access, access.group(group)?, operation, &p.change).await?
    } else {
        apply(store, tx, turn, access, &action, &p.change).await?
    };
    result["receipt"] = json!(operation);
    result["simulated"] = json!(access.simulated);
    let saved: Value = sqlx::query_scalar(
        "UPDATE qintopia_agent_os.agent_management_proposals
         SET confirmed_by_message=$2,confirmed_at=clock_timestamp(),result=$3
         WHERE operation_id=$1 AND confirmed_by_message IS NULL AND expires_at>clock_timestamp()
         RETURNING result",
    )
    .bind(operation)
    .bind(turn.message)
    .bind(&result)
    .fetch_optional(&mut **tx)
    .await?
    .context("management_reply_expired")?;
    if let Action::News {
        group,
        operation: op,
        ..
    } = &action
    {
        if crate::daily_news::PUBLICATION_ACTIONS.contains(&op.as_str()) {
            news::readback_publication(tx, access, access.group(group)?, operation, &saved).await?;
        }
    }
    if let Action::Plan { group, .. } = &action {
        ensure!(
            simulated_plan(tx, &store.tenant, access.group(group)?).await? == saved["plan"],
            "management_readback_required"
        );
    }
    if tool == PREPARE {
        let actor = access.actor.as_ref().context("management_denied")?;
        record(
            tx,
            &store.tenant,
            actor,
            operation,
            &hash,
            turn.version,
            &saved,
        )
        .await?;
    }
    Ok(saved)
}

async fn apply(
    store: &Store,
    tx: &mut Tx<'_>,
    turn: &Turn,
    access: &Access,
    action: &Action,
    change: &Value,
) -> Result<Value> {
    let tenant = &store.tenant;
    match action {
        Action::RequestOwner {} | Action::RequestAccess {} => {
            let g = &turn.gateway;
            let owner = matches!(action, Action::RequestOwner {});
            let (id, version) = match access.link {
                Some(link) => link,
                None => sqlx::query_as(
                    "INSERT INTO qintopia_identity.source_identity_links
                 (namespace,subject_type,source_ref,adapter_metadata)
                 VALUES($1,'qiwe_sender',$2,jsonb_build_object('first_observation_ref',$3::text,
                    'first_observed_at',clock_timestamp()))
                 ON CONFLICT DO NOTHING RETURNING id,version",
                )
                .bind(&g.namespace)
                .bind(&turn.sender)
                .bind(turn.message.to_string())
                .fetch_optional(&mut **tx)
                .await?
                .context("identity_version_conflict")?,
            };
            // A stale pending application never blocks a fresh identity check.
            sqlx::query("UPDATE qintopia_agent_os.agent_management_requests SET revoked_at=clock_timestamp()
                WHERE tenant_key=$1 AND link_id=$2 AND person_id IS NULL AND revoked_at IS NULL
                  AND created_at<=clock_timestamp()-interval '1 day'")
                .bind(tenant).bind(id).execute(&mut **tx).await?;
            let saved=sqlx::query(
                "INSERT INTO qintopia_agent_os.agent_management_requests
                 (tenant_key,gateway_key,gateway_version,source_hash,link_id,link_version,requested_owner,message_ref,
                  person_id,verified_by,verification_ref)
                 SELECT $1,$2,$3,$4,id,version,$7,$8,CASE WHEN NOT $7 AND status='confirmed' THEN person_id END,
                        CASE WHEN NOT $7 AND status='confirmed' THEN confirmed_by END,
                        CASE WHEN NOT $7 AND status='confirmed' THEN evidence_ref END
                 FROM qintopia_identity.source_identity_links WHERE id=$5 AND version=$6
                 ON CONFLICT DO NOTHING RETURNING id,person_id")
                .bind(tenant).bind(&g.key).bind(g.version).bind(&g.source).bind(id).bind(version)
                .bind(owner).bind(turn.message)
                .fetch_optional(&mut **tx).await?.context("management_application_exists")?;
            let request: Uuid = saved.get("id");
            let verified = saved.get::<Option<Uuid>, _>("person_id");
            ensure!(
                verified == access.actor.as_ref().filter(|_| !owner).map(|a| a.person),
                "management_readback_required"
            );
            Ok(json!({"status":change["after"]["state"],"application":request,"privileges":[]}))
        }
        Action::Grant {
            application,
            group,
            capability,
            permissions,
            duration_days,
        } => {
            let g = access.group(group)?;
            let owner = access.member.context("management_denied")?;
            sqlx::query("UPDATE qintopia_agent_os.agent_management_grants SET revoked_at=clock_timestamp()
                WHERE tenant_key=$1 AND recipient=$2 AND binding_id=$3 AND capability=$4 AND revoked_at IS NULL")
                .bind(tenant).bind(application).bind(g.binding).bind(capability).execute(&mut **tx).await?;
            let row=sqlx::query("INSERT INTO qintopia_agent_os.agent_management_grants
                (tenant_key,issuer,recipient,binding_id,binding_version,capability,actions,expires_at)
                VALUES($1,$2,$3,$4,$5,$6,$7,clock_timestamp()+make_interval(days=>$8))
                RETURNING id,actions,expires_at")
                .bind(tenant).bind(owner).bind(application).bind(g.binding).bind(g.version)
                .bind(capability).bind(permissions).bind(duration_days).fetch_one(&mut **tx).await?;
            let grant: Uuid = row.get("id");
            let current = Access::load(store, tx, turn).await?;
            let (_, saved) = current.grant(grant)?;
            ensure!(
                saved.permissions == *permissions
                    && saved.recipient == *application
                    && saved.capability == *capability,
                "management_readback_required"
            );
            Ok(json!({"status":"granted","grant":saved}))
        }
        Action::Revoke { grant } => {
            let revoked: Uuid = sqlx::query_scalar(
                "UPDATE qintopia_agent_os.agent_management_grants
                SET revoked_at=clock_timestamp() WHERE tenant_key=$1 AND id=$2 AND issuer=$3
                AND revoked_at IS NULL RETURNING id",
            )
            .bind(tenant)
            .bind(grant)
            .bind(access.member)
            .fetch_optional(&mut **tx)
            .await?
            .context("management_grant_unavailable")?;
            ensure!(
                Access::load(store, tx, turn).await?.grant(revoked).is_err(),
                "management_readback_required"
            );
            Ok(json!({"status":"revoked","grant":revoked,"plan_changed":false}))
        }
        Action::Plan { .. } if access.simulated => {
            Ok(json!({"status":"simulated","plan":change["after"]}))
        }
        _ => bail!("management_not_supported"),
    }
}
