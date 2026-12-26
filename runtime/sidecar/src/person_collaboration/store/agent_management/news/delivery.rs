//! The platform acknowledgement is independent of the owner's next inbound turn.
//! This path cannot create a proposal, approve it, or initiate a send.
use super::*;

pub(super) fn render(g: &Group, allowed: bool, allow: bool, impact: &Value) -> Result<String> {
    // Keep potentially untrusted display names on their own unambiguous line.
    for label in [&g.name, &g.scope] {
        ensure!(
            !label.trim().is_empty() && !label.chars().any(|c| c.is_control()
                || matches!(c, '「' | '」' | '\u{2028}'..='\u{202e}' | '\u{2066}'..='\u{2069}')),
            "management_group_ambiguous"
        );
    }
    let before = if allowed { "已允许" } else { "未生效" };
    let action = if allow { "开通" } else { "撤销" };
    let active = &impact["active_plans"];
    let paused = &impact["paused_plans"];
    let description = impact["description"]
        .as_str()
        .context("invalid_arguments")?;
    Ok(format!(
        "每日新闻发布确认\n群「{}」 · 范围「{}」\n当前许可{before}，拟{action}本群每日新闻发布许可。\n已启用 {active} 条计划，已暂停 {paused} 条。计划设置保持不变。\n{description}\n尚未变更。如同意，请在十分钟内直接回复“可以”。",
        g.name, g.scope
    ))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Delivery {
    display_hash: String,
    source_hash: String,
    delivery_hash: String,
}

pub(crate) async fn record_news_delivery(
    store: &Store,
    gateway: &str,
    t: &TrustedContext,
    args: Value,
) -> Result<Value> {
    let delivery: Delivery =
        serde_json::from_value(args).map_err(|_| anyhow::anyhow!("invalid_arguments"))?;
    let source = source_hash()?;
    ensure!(
        delivery.source_hash == source
            && [&delivery.display_hash, &delivery.delivery_hash]
                .iter()
                .all(|h| h.len() == 64
                    && h.bytes()
                        .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase()))
            && env::var("QINTOPIA_ERHUA_MANAGEMENT_PAUSED").as_deref() != Ok("1"),
        "news_preview_delivery_required"
    );
    let (message, _, _) = trusted_receipt(store, gateway, t, &source)
        .await?
        .context("trusted_message_evidence_required")?;
    let (mut tx, version, _) = store.begin().await?;
    let gateway = Gateway::load(&mut tx, &store.tenant, gateway, source).await?;
    ensure!(gateway.agent_active, "agent_tool_denied");
    let actor = gateway.actor_hash(&store.tenant, &t.sender_id)?;
    // Never replace an earlier receipt, even if the transport resubmits it.
    let row = sqlx::query(
        "UPDATE qintopia_agent_os.agent_management_proposals
         SET news_preview_accepted_at=clock_timestamp(),news_delivery_hash=$6
         WHERE tenant_key=$1 AND operation_id=$2 AND actor_hash=$3 AND expected_version=$4
           AND change->>'display_hash'=$5 AND change->>'action'='news'
           AND change#>>'{intent,operation}' IN ('approve_publish','revoke_publish')
           AND confirmed_at IS NULL AND news_preview_accepted_at IS NULL
           AND expires_at>clock_timestamp()",
    )
    .bind(&store.tenant)
    .bind(message)
    .bind(actor)
    .bind(version)
    .bind(delivery.display_hash)
    .bind(delivery.delivery_hash)
    .execute(&mut *tx)
    .await?;
    ensure!(row.rows_affected() == 1, "news_preview_delivery_required");
    tx.commit().await.context("outcome_unknown")?;
    Ok(json!({"recorded":true}))
}
