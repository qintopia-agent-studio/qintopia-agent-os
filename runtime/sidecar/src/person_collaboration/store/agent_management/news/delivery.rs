//! The platform acknowledgement is independent of the owner's next inbound turn.
//! This path cannot create a proposal, approve it, or initiate a send.
use super::*;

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
           AND change->>'display_hash'=$5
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
