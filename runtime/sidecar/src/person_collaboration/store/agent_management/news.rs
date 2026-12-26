//! Private management commands over a verified person and an exact group binding.
use super::*;
use super::{access::Group, changes::Proposal};
use crate::daily_news::{
    self,
    plans::{self, Patch, Plan},
    Input,
};
use crate::space_configuration::news as space;
use chrono::NaiveDate;

mod delivery;
mod preview;
pub(crate) use delivery::record_news_delivery;
pub(super) use preview::attach_display;

fn enabled(access: &Access) -> Result<()> {
    ensure!(
        daily_news::management_enabled()
            && access.member.is_some()
            && access.simulated == daily_news::simulated(),
        "management_scope_denied"
    );
    Ok(())
}

fn authority(access: &Access, g: &Group) -> Option<Uuid> {
    g.grants
        .iter()
        .find(|d| d.capability == "daily_news" && Some(d.recipient) == access.member)
        .map(|d| d.id)
}

fn manager(access: &Access, g: &Group) -> Result<space::Manager> {
    let manager = space::Manager {
        space: g.space,
        binding: g.binding,
        binding_version: g.version,
        person: access.member_person.context("management_scope_denied")?,
        member: access.member.context("management_scope_denied")?,
        issuer: access.issuer.context("management_scope_denied")?,
        delegation: authority(access, g),
    };
    ensure!(
        manager.owner() == access.owner && (access.owner || manager.delegation.is_some()),
        "management_scope_denied"
    );
    Ok(manager)
}

pub(super) fn natural(change: &Value) -> bool {
    change["action"] == "news"
        || change["intent"]["capability"] == "daily_news"
        || (change["action"] == "revoke" && change["before"]["capability"] == "daily_news")
}

pub(super) async fn reply_proof(tx: &mut Tx<'_>, tenant: &str, turn: &Turn) -> Result<String> {
    // Intent routing is semantic. This is the independent consent boundary:
    // only a whole affirmative turn, never an embedded, quoted or negated phrase.
    let answer = turn
        .text
        .trim()
        .trim_end_matches(['。', '！', '!', '.'])
        .trim();
    let operations: &[&str] = match answer {
        "批准发布" | "同意发布" | "确认开通发布" | "确认批准发布" => {
            &["approve_publish"]
        }
        "确认撤销" => &["revoke_publish", "revoke"],
        "确认撤销发布" | "确认关闭发布" => &["revoke_publish"],
        "确认撤销委派" | "确认收回授权" => &["revoke"],
        "确认委派" | "确认授权" => &["grant"],
        "确认暂停" => &["pause"],
        "确认恢复" => &["resume"],
        "确认启用" => &["create", "resume"],
        "确认修改" | "确认更新" => &["update"],
        "就这么发" | "以后就这么发" | "好，就这么发" | "嗯，这个可以，以后就这么发" => {
            &["create", "update", "resume"]
        }
        "是"
        | "是的"
        | "确认"
        | "确认保存"
        | "没问题，就这么办"
        | "好，就这样"
        | "行"
        | "行，就这样"
        | "可以，就按这个来"
        | "可以"
        | "好"
        | "好的"
        | "同意"
        | "没问题"
        | "就这样"
        | "就这么办"
        | "按这个来" => &[],
        _ => bail!("explicit_reply_required"),
    };
    // Only the immediately preceding inbound turn can be the proposal. No
    // model-provided proposal key. A duplicate can only read its original receipt.
    let (proof, change, delivered): (String, Value, bool) = sqlx::query_as(
        "SELECT p.proof_hash,p.change,
              p.news_delivery_hash IS NOT NULL AND p.news_preview_accepted_at IS NOT NULL
              AND p.news_preview_accepted_at < $5
         FROM qintopia_agent_os.agent_management_proposals p
         JOIN qintopia_messages.messages m ON m.id=p.operation_id AND m.tenant_id=p.tenant_key
         JOIN qintopia_messages.raw_events r ON r.id=m.raw_event_id
         WHERE p.tenant_key=$1 AND p.actor_hash=$2 AND m.sender_id=$3 AND m.chat_id=$3
          AND m.platform='qiwe' AND m.chat_type='direct' AND
          (p.confirmed_by_message=$4 OR (p.confirmed_by_message IS NULL
           AND r.received_at<$5 AND p.created_at<$5 AND p.expires_at>clock_timestamp()
           AND NOT EXISTS (SELECT 1 FROM qintopia_messages.messages n
              JOIN qintopia_messages.raw_events nr ON n.raw_event_id=nr.id
              WHERE n.tenant_id=$1 AND n.platform='qiwe' AND n.chat_type='direct'
               AND n.sender_id=$3 AND n.chat_id=$3 AND n.id NOT IN (m.id,$4)
               AND nr.received_at>=r.received_at AND nr.received_at<=$5)))
         ORDER BY p.confirmed_by_message IS NOT NULL DESC LIMIT 1 FOR UPDATE OF p",
    )
    .bind(tenant)
    .bind(&turn.actor_hash)
    .bind(&turn.sender)
    .bind(turn.message)
    .bind(turn.received)
    .fetch_optional(&mut **tx)
    .await?
    .context("management_reply_invalid")?;
    let operation = change["intent"]["operation"]
        .as_str()
        .or_else(|| change["action"].as_str());
    ensure!(
        natural(&change)
            && (operations.is_empty() || operation.is_some_and(|o| operations.contains(&o))),
        "explicit_reply_required"
    );
    ensure!(delivered, "news_preview_delivery_required");
    Ok(proof)
}

fn check_rights(access: &Access, g: &Group, operation: &str, patch: &Patch) -> Result<()> {
    let can = |action| access.allowed(g, "daily_news", action);
    ensure!(
        can("view")
            && match operation {
                "approve_publish" | "revoke_publish" => access.owner,
                "create" | "pause" | "resume" => can(operation),
                "update" =>
                    (!patch.timing() || can("change_time"))
                        && (!patch.content() || can("edit_content")),
                _ => false,
            },
        "management_scope_denied"
    );
    Ok(())
}

pub(super) fn check_history(access: &Access, g: &Group, stored: &Value) -> Result<()> {
    enabled(access)?;
    check_decision(access, g, stored)
}

fn check_decision(access: &Access, g: &Group, stored: &Value) -> Result<()> {
    let Action::News {
        operation, patch, ..
    } = serde_json::from_value(stored["intent"].clone())?
    else {
        bail!("management_scope_denied")
    };
    check_rights(access, g, &operation, &patch)?;
    ensure!(
        json!(authority(access, g)) == stored["authority"],
        "management_scope_denied"
    );
    Ok(())
}

pub(super) async fn resolve(
    tx: &mut Tx<'_>,
    access: &Access,
    action: &Action,
    id: Uuid,
) -> Result<Proposal> {
    let Action::News {
        group,
        operation,
        plan,
        patch,
        with_sample,
    } = action
    else {
        bail!("invalid_arguments")
    };
    enabled(access)?;
    let g = access.group(group)?;
    check_rights(access, g, operation, patch)?;
    let manager = manager(access, g)?;
    if daily_news::PUBLICATION_ACTIONS.contains(&operation.as_str()) {
        ensure!(
            plan.is_none() && with_sample.is_none() && !patch.timing() && !patch.content(),
            "invalid_arguments"
        );
        let allow = operation == "approve_publish";
        let old = space::publication_change(tx, &manager, allow).await?;
        let plans: Vec<_> = plans::list(tx, g.space, g.binding, g.version)
            .await?
            .into_iter()
            .map(Plan::configuration)
            .collect();
        let active = plans.iter().filter(|p| !p.paused).count();
        let mut p = Proposal::new(
            action,
            Some((access, g)),
            json!({"business":"daily_news","publication_allowed":old.allowed,"policy_grant":old.listed}),
            json!({"business":"daily_news","publication_allowed":allow,"policy_grant":allow}),
        )?;
        let impact = json!({"business":"每日新闻","active_plans":active,"paused_plans":plans.len()-active,
            "operation":operation,"plans_unchanged":true,"external_send_executed":false,
            "description":if allow {"仅允许本群每日新闻在满足执行条件时按计划发布，不会立即发送。"}else{
                "本群全部每日新闻计划停止发布，保留设置和历史，其他业务许可不变。"}});
        p.change["impact"] = impact.clone();
        p.preview["impact"] = impact;
        p.change["plans_hash"] = json!(digest(&serde_json::to_vec(&plans)?));
        p.change["authority"] = Value::Null;
        p.change["approval"] = old.basis;
        p.change["space"] = json!(g.space);
        return Ok(p);
    }
    if let Some(requested) = with_sample {
        ensure!(
            matches!(operation.as_str(), "create" | "update"),
            "invalid_arguments"
        );
        ensure!(
            !requested
                || (mounted(QUERY)
                    && mounted(PREPARE)
                    && access.allowed(g, "daily_news", "preview")),
            "management_scope_denied"
        );
    }
    let creating = operation == "create";
    ensure!(!creating || plan.is_none(), "invalid_arguments");
    let plans = plans::list(tx, g.space, g.binding, g.version).await?;
    let before = if creating {
        None
    } else {
        Some(plans::find(&plans, plan.as_deref())?)
    };
    let key = before.map_or_else(
        || format!("daily_news.{}", &digest(id.as_bytes())[..32]),
        |p| p.key.clone(),
    );
    let after = plans::revise(tx, g.space, before, key, operation, patch).await?;
    ensure!(
        !plans.iter().any(|other| other.key != after.key
            && other.settings == after.settings
            && other.schedule == after.schedule),
        "news_duplicate_plan"
    );
    let auth = space::authorize(tx, &manager, &after).await?;
    let mut p = Proposal::new(action, Some((access, g)), json!(before), json!(after))?;
    // Compare the existing configuration while keeping the complete preview
    // and the exact proposed next delivery the administrator will approve.
    if let Some(previous) = before {
        p.change["before"] = json!(previous.clone().configuration());
    }
    p.change["authority"] = json!(authority(access, g));
    p.change["approval"] = auth;
    p.change["space"] = json!(g.space);
    Ok(p)
}

pub(super) async fn apply(
    tx: &mut Tx<'_>,
    access: &Access,
    g: &Group,
    operation: Uuid,
    change: &Value,
) -> Result<Value> {
    if let Some(allow) = change["after"]["publication_allowed"].as_bool() {
        let mut result = space::change_publication(
            tx,
            &manager(access, g)?,
            operation,
            allow,
            &change["approval"],
        )
        .await?;
        result["group"] = json!(g.name);
        result["scope"] = json!(g.scope);
        return Ok(result);
    }
    let plan: Plan = serde_json::from_value(change["after"].clone())?;
    let input = Input {
        binding: g.binding,
        binding_version: g.version,
        settings: plan.settings.clone(),
    };
    let approved = space::Approved {
        space: g.space,
        person: access.actor.as_ref().context("management_denied")?.person,
        operation,
        plan: &plan,
        input,
        replace_business: change["before"]["settings"] != change["after"]["settings"],
        delegation: authority(access, g),
    };
    space::save(tx, approved).await?;
    let saved = plans::list(tx, g.space, g.binding, g.version).await?;
    let actual = plans::find(&saved, Some(&plan.key))?;
    ensure!(*actual == plan, "management_readback_required");
    Ok(json!({"status":"saved","plan":actual,"external_send_executed":false}))
}

pub(super) async fn readback_publication(
    tx: &mut Tx<'_>,
    access: &Access,
    g: &Group,
    op: Uuid,
    result: &Value,
) -> Result<()> {
    let state = space::publication(tx, &manager(access, g)?).await?;
    ensure!(
        state.basis["decision"] == json!(op)
            && state.basis["version"] == result["policy_version"]
            && state.allowed == state.listed
            && result["publication_allowed"] == state.allowed,
        "management_readback_required"
    );
    Ok(())
}

// Use the original confirmed configuration, never a role supplied by the
// scheduler. Re-run the same grant, membership and scope checks at both gates.
#[cfg(any(
    feature = "qiwe-staging-adapter",
    feature = "qiwe-production-adapter",
    all(test, feature = "postgres-integration-tests")
))]
pub(crate) async fn authorize_news_execution(
    tx: &mut Tx<'_>,
    tenant: &str,
    space_id: Uuid,
    input: &Input,
    decision: &Value,
    policy_id: Uuid,
    configured_by: Uuid,
) -> Result<()> {
    let member: Uuid = serde_json::from_value(decision["member"].clone())?;
    let access = Access::for_news_execution(tx, tenant, member).await?;
    let group = access
        .groups
        .iter()
        .find(|g| {
            g.space == space_id && g.binding == input.binding && g.version == input.binding_version
        })
        .context("management_scope_denied")?;
    check_decision(&access, group, decision)?;
    let manager = manager(&access, group)?;
    let current = manager.qualification(tx).await?;
    ensure!(
        manager.person == configured_by && decision["approval"]["qualification"] == current,
        "management_scope_denied"
    );
    let state = space::publication(tx, &manager).await?;
    ensure!(
        state.allowed && state.basis["policy"] == json!(policy_id),
        "news_publish_not_authorized"
    );
    Ok(())
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Query {
    view: String,
    group: String,
    plan: Option<String>,
    date: Option<NaiveDate>,
    settings: Option<Value>,
}

/// Release the tenant lock during provider/model I/O. Reacquire it before
/// revealing the sample or preparing a change to the selected plan.
pub(super) async fn sample<'s>(
    store: &'s Store,
    tx: Tx<'_>,
    access: &Access,
    mut turn: Turn,
    g: &Group,
    s: &daily_news::Settings,
    zone: chrono_tz::Tz,
) -> Result<(Tx<'s>, Access, Turn, String)> {
    ensure!(
        mounted(QUERY) && access.allowed(g, "daily_news", "preview"),
        "management_scope_denied"
    );
    ensure!(
        env::var("QINTOPIA_ERHUA_MANAGEMENT_PAUSED").as_deref() != Ok("1"),
        "management_paused"
    );
    tx.rollback().await?;
    // Do not hold a tenant lock while waiting for the source/model.
    let edition = daily_news::produce(s.clone(), turn.now, zone, Default::default(), true).await?;
    ensure!(
        !edition.keys.is_empty()
            && edition.oldest >= daily_news::cutoff(s, chrono::Utc::now(), zone),
        "news_expired_content"
    );
    let (mut tx, version, now) = store.begin().await?;
    turn.now = now;
    turn.check_fresh()?;
    ensure!(
        version == turn.version
            && mounted(QUERY)
            && source_hash()? == turn.gateway.source
            && env::var("QINTOPIA_ERHUA_MANAGEMENT_PAUSED").as_deref() != Ok("1"),
        "management_preview_conflict"
    );
    let gateway = Gateway::load(
        &mut tx,
        &store.tenant,
        &turn.gateway.key,
        turn.gateway.source.clone(),
    )
    .await?;
    ensure!(
        gateway.agent_active
            && gateway.version == turn.gateway.version
            && gateway.scope == turn.gateway.scope,
        "management_scope_denied"
    );
    let current = Access::load(store, &mut tx, &turn).await?;
    enabled(&current)?;
    let group = current.group(&g.choice)?;
    ensure!(
        current.member == access.member
            && current.allowed(group, "daily_news", "view")
            && current.allowed(group, "daily_news", "preview")
            && authority(&current, group) == authority(access, g)
            && group.space == g.space
            && group.name == g.name
            && group.scope == g.scope
            && group.binding == g.binding
            && group.version == g.version,
        "management_scope_denied"
    );
    Ok((tx, current, turn, edition.text))
}

pub(super) async fn query(
    store: &Store,
    mut tx: Tx<'_>,
    access: &Access,
    turn: Turn,
    args: Value,
) -> Result<Value> {
    enabled(access)?;
    let q: Query = serde_json::from_value(args).context("invalid_arguments")?;
    let g = access.group(&q.group)?;
    ensure!(
        access.allowed(g, "daily_news", "view")
            && (q.date.is_none() || q.view == "news_result")
            && (q.settings.is_none() || q.view == "news_preview"),
        "management_scope_denied"
    );
    let plans = plans::list(&mut tx, g.space, g.binding, g.version).await?;
    if q.view == "news" && q.plan.is_none() {
        let publication = space::publication(&mut tx, &manager(access, g)?).await?;
        return Ok(
            json!({"group":g.name,"publication_allowed":publication.allowed,"can_approve_publish":access.owner,
                "plans":plans,"providers":daily_news::CATALOG,"simulated":access.simulated}),
        );
    }
    let lookup = || plans::find(&plans, q.plan.as_deref());
    match q.view.as_str() {
        "news" => {
            let plan = lookup()?;
            let templates = plans::templates(&mut tx, g.space, plan).await?;
            Ok(
                json!({"plan":plan,"templates":templates,"providers":daily_news::CATALOG,"simulated":access.simulated}),
            )
        }
        "news_result" => {
            ensure!(
                access.allowed(g, "daily_news", "result"),
                "management_scope_denied"
            );
            let plan = lookup()?;
            let outcome = plans::result(&mut tx, g.space, plan, q.date).await?;
            Ok(json!({"plan":plan,"execution":outcome,"simulated":access.simulated}))
        }
        "news_preview" => {
            let target = |current: &[Plan]| -> Result<Option<Plan>> {
                if current.is_empty() && q.plan.is_none() {
                    return Ok(None);
                }
                let plan = plans::find(current, q.plan.as_deref())?;
                Ok(Some(plan.clone().configuration()))
            };
            let selected = target(&plans)?;
            let draft = selected.is_none();
            let (mut s, zone) = if let Some(plan) = &selected {
                (plan.settings.clone(), plan.schedule.zone()?)
            } else {
                (daily_news::Settings::default(), chrono_tz::Asia::Shanghai)
            };
            if let Some(patch) = &q.settings {
                s = s.changed(patch)?;
            }
            let (mut tx, _, _, text) = sample(store, tx, access, turn, g, &s, zone).await?;
            let current = plans::list(&mut tx, g.space, g.binding, g.version).await?;
            ensure!(
                target(&current).is_ok_and(|now| now == selected),
                "management_preview_conflict"
            );
            Ok(
                json!({"preview_only":true,"draft":draft,"settings":s,"text":text,"external_send_executed":false,"simulated":access.simulated}),
            )
        }
        _ => bail!("invalid_arguments"),
    }
}
