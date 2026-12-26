//! The platform acknowledgement is independent of the owner's next inbound turn.
//! This path cannot create a proposal, approve it, or initiate a send.
use super::*;

// Only the original, authenticated QiWe envelope can identify a quoted
// message. A malformed or foreign quote must not fall back to plain consent.
pub(in super::super) enum Reference {
    Absent,
    Invalid,
    Quoted {
        delivery: String,
        display: Option<String>,
    },
}

impl Reference {
    pub(in super::super) fn from_event(raw: &Value, guid: &str, receiver: &str) -> Self {
        let quote = &raw["msgData"]["reply"];
        if quote.is_null() || quote.as_object().is_some_and(|v| v.is_empty()) {
            return Self::Absent;
        }
        if !quote.is_object()
            || ["userId", "senderId", "fromUserId"]
                .iter()
                .any(|k| !quote[*k].is_null() && field(quote, k) != receiver)
        {
            return Self::Invalid;
        }
        let mut ids = ["msgId", "msgUniqueIdentifier", "msgServerId"]
            .iter()
            .filter(|k| !quote[**k].is_null())
            .map(|k| field(quote, k));
        let Some(id) = ids.next() else {
            return Self::Invalid;
        };
        if id.is_empty()
            || id == "0"
            || id.starts_with('-')
            || id.len() > 240
            || id.chars().any(char::is_whitespace)
            || ids.any(|other| other != id)
        {
            return Self::Invalid;
        }
        let mut display = None;
        for content in [&quote["content"], &quote["msgData"]["content"]] {
            if !content.is_null() {
                let Some(text) = content.as_str() else {
                    return Self::Invalid;
                };
                let hash = digest(text.as_bytes());
                if display.as_ref().is_some_and(|old| *old != hash) {
                    return Self::Invalid;
                }
                display = Some(hash);
            }
        }
        Self::Quoted {
            delivery: digest(format!("{guid}\n{receiver}\n{id}").as_bytes()),
            display,
        }
    }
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
    let message = trusted_receipt(store, gateway, t, &source)
        .await?
        .context("trusted_message_evidence_required")?
        .message;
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
