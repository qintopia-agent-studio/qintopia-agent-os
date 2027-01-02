//! The platform acknowledgement is independent of the owner's next inbound turn.
//! This path cannot create a proposal, approve it, or initiate a send.
use super::*;
use futures::TryStreamExt;

// Only the original, authenticated QiWe envelope can identify a quoted
// message. A malformed or foreign quote must not fall back to plain consent.
pub(super) enum Reference {
    Absent,
    Invalid,
    Quoted {
        deliveries: Vec<String>,
        display: Option<String>,
    },
}

impl Reference {
    pub(super) fn from_event(raw: &Value, guid: &str, receiver: &str) -> Self {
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
        let mut deliveries = Vec::new();
        for key in ["msgId", "msgUniqueIdentifier", "msgServerId"] {
            if quote[key].is_null() {
                continue;
            }
            let id = field(quote, key);
            if id.is_empty()
                || id == "0"
                || id.starts_with('-')
                || id.len() > 240
                || id.chars().any(char::is_whitespace)
            {
                return Self::Invalid;
            }
            deliveries.push(digest(format!("{guid}\n{receiver}\n{id}").as_bytes()));
        }
        if deliveries.is_empty() {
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
            deliveries,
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
    delivery_alias_hash: Option<String>,
}

pub(crate) async fn record_management_delivery(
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
                .into_iter()
                .chain(delivery.delivery_alias_hash.as_ref())
                .all(|h| h.len() == 64
                    && h.bytes()
                        .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase()))
            && env::var("QINTOPIA_ERHUA_MANAGEMENT_PAUSED").as_deref() != Ok("1"),
        "management_preview_delivery_required"
    );
    let message = trusted_receipt(store, gateway, t, &source)
        .await?
        .context("trusted_message_evidence_required")?
        .message;
    let (mut tx, version, _) = store.begin().await?;
    let gateway = Gateway::load(&mut tx, &store.tenant, gateway, source).await?;
    ensure!(gateway.agent_active, "agent_tool_denied");
    let actor = gateway.actor_hash(&store.tenant, &t.sender_id)?;
    // Store::begin holds the tenant row FOR UPDATE. Check both columns
    // under that lock so even a server-only replay cannot claim another
    // proposal's alias as its primary identifier (or vice versa).
    let row = sqlx::query(
        "UPDATE qintopia_agent_os.agent_management_proposals
         SET management_preview_accepted_at=clock_timestamp(),management_delivery_hash=$6,management_delivery_alias_hash=$7
         WHERE tenant_key=$1 AND operation_id=$2 AND actor_hash=$3 AND expected_version=$4
           AND change->>'display_hash'=$5
           AND confirmed_at IS NULL AND management_preview_accepted_at IS NULL
           AND expires_at>clock_timestamp()
           AND $6 IS DISTINCT FROM $7
           AND NOT EXISTS (
             SELECT 1 FROM qintopia_agent_os.agent_management_proposals prior
             WHERE prior.tenant_key=$1 AND (prior.management_delivery_hash IN ($6,$7)
                OR prior.management_delivery_alias_hash IN ($6,$7)))",
    )
    .bind(&store.tenant)
    .bind(message)
    .bind(actor)
    .bind(version)
    .bind(delivery.display_hash)
    .bind(delivery.delivery_hash)
    .bind(delivery.delivery_alias_hash)
    .execute(&mut *tx)
    .await?;
    ensure!(
        row.rows_affected() == 1,
        "management_preview_delivery_required"
    );
    tx.commit().await.context("outcome_unknown")?;
    Ok(json!({"recorded":true}))
}

// Before normalization there is no tenant/chat row. Use the authenticated
// sender and room, never message text, to identify a possible private turn.
fn pending_private(payload: &Value, raw: &Value, sender: &str) -> bool {
    let room = field(raw, "fromRoomId");
    let code = field(payload, "eventCode");
    let code = if code.is_empty() {
        field(raw, "eventCode")
    } else {
        code
    };
    if !matches!(room.trim(), "" | "0")
        || !matches!(
            code.trim(),
            "" | "single_msg_event" | "private_msg_event" | "friend_msg_event" | "user_msg_event"
        )
        || field(raw, "cmd")
            .trim()
            .parse::<u64>()
            .is_ok_and(|cmd| !matches!(cmd, 15000 | 15500))
    {
        return false;
    }
    [
        field(raw, "senderId"),
        field(payload, "senderId"),
        field(payload, "fromUser"),
        field(raw, "fromUser"),
        field(raw, "fromUserId"),
    ]
    .iter()
    .any(|id| id.trim() == sender)
}

pub(super) async fn reply_proof(
    tx: &mut Tx<'_>,
    tenant: &str,
    turn: &Turn,
    id: Uuid,
) -> Result<String> {
    let row = sqlx::query(
        "SELECT p.proof_hash,p.change,p.management_delivery_hash,p.management_delivery_alias_hash,
              m.id AS request_id,r.received_at AS requested,p.confirmed_by_message IS NOT NULL AS replay,
              EXISTS (
                SELECT 1 FROM qintopia_messages.messages reply
                JOIN qintopia_messages.raw_events rr ON rr.id=reply.raw_event_id
                 AND rr.event_id=reply.message_id AND reply.event_id=reply.message_id
                WHERE reply.id=$4 AND reply.tenant_id=$1 AND reply.platform='qiwe'
                  AND reply.chat_type='direct' AND reply.sender_id=$3 AND reply.chat_id=$3
                  AND rr.source='qiwe' AND rr.subject='qintopia.qiwe.raw.authenticated'
                  AND rr.ingress_auth_verified AND rr.received_at=$5
                  AND rr.management_previous_turn_id=r.management_turn_id AND rr.management_turn_id<>r.management_turn_id
              ) AS adjacent,
              p.management_preview_accepted_at IS NOT NULL AND p.management_preview_accepted_at < $5 AS delivered,
              p.confirmed_by_message IS NOT NULL OR
                (p.management_preview_accepted_at < date_trunc('second',$6::timestamptz)
                 AND date_trunc('second',$6::timestamptz) <= $5) AS sent_after_preview,
              p.confirmed_by_message IS NOT NULL OR NOT EXISTS (
                SELECT 1 FROM qintopia_agent_os.agent_management_proposals other
                 WHERE other.tenant_key=p.tenant_key AND other.actor_hash=p.actor_hash
                   AND other.operation_id<>p.operation_id AND other.expires_at>=$5
                   AND other.created_at<=$5
                   AND (other.confirmed_at IS NULL OR other.confirmed_at>=$5)
              ) AS unique_direct_reply
         FROM qintopia_agent_os.agent_management_proposals p
         JOIN qintopia_messages.messages m ON m.id=p.operation_id AND m.tenant_id=p.tenant_key
         JOIN qintopia_messages.raw_events r ON r.id=m.raw_event_id
         WHERE p.operation_id=$7 AND p.change ? 'display_hash' AND p.tenant_key=$1 AND p.actor_hash=$2 AND m.sender_id=$3 AND m.chat_id=$3
          AND m.platform='qiwe' AND m.chat_type='direct'
          AND r.source='qiwe' AND r.subject='qintopia.qiwe.raw.authenticated' AND r.ingress_auth_verified
          AND r.event_id=m.message_id AND m.event_id=m.message_id AND
          (p.confirmed_by_message=$4 OR (p.confirmed_by_message IS NULL
           AND r.received_at<$5 AND p.created_at<$5 AND p.expires_at>clock_timestamp()))
         FOR UPDATE OF p",
    )
    .bind(tenant)
    .bind(&turn.actor_hash)
    .bind(&turn.sender)
    .bind(turn.message)
    .bind(turn.received)
    .bind(turn.sent).bind(id)
    .fetch_optional(&mut **tx)
    .await?
    .context("management_reply_invalid")?;
    if !row.get::<bool, _>("replay") {
        ensure!(row.get::<bool, _>("adjacent"), "management_reply_invalid");
        let mut messages = sqlx::query_as::<_, (Value, bool)>(
            "SELECT nr.payload,n.id IS NULL FROM qintopia_messages.raw_events nr
             LEFT JOIN qintopia_messages.messages n ON n.platform='qiwe' AND n.message_id=nr.event_id
               AND n.raw_event_id=nr.id AND n.event_id=nr.event_id
             WHERE nr.source='qiwe' AND nr.subject='qintopia.qiwe.raw.authenticated' AND nr.ingress_auth_verified
              AND nr.received_at BETWEEN $5 AND $6
              AND (n.id IS NULL OR (n.tenant_id=$1 AND n.chat_type='direct'
                AND n.sender_id=$2 AND n.chat_id=$2 AND n.id NOT IN ($3,$4)))",
        )
        .bind(tenant)
        .bind(&turn.sender)
        .bind(row.get::<Uuid, _>("request_id"))
        .bind(turn.message)
        .bind(row.get::<chrono::DateTime<chrono::Utc>, _>("requested"))
        .bind(turn.received)
        .fetch(&mut **tx);
        // Ignore only a provably different QiWe account/device. Unknown origins
        // and same-source messages (including non-text messages) block consent.
        while let Some((payload, pending)) = messages.try_next().await? {
            let data =
                qiwe_data(&payload).map_err(|_| anyhow::anyhow!("management_reply_invalid"))?;
            // The adapter can also decode a string containing a list. Only
            // consider this form as interruption evidence, never as consent.
            let events = match data.as_ref() {
                Value::Array(items) if pending => items.as_slice(),
                raw => std::slice::from_ref(raw),
            };
            for raw in events {
                if pending && !pending_private(&payload, raw, &turn.sender) {
                    continue;
                }
                ensure!(
                    qiwe_origin(raw).is_ok_and(|(guid, receiver)| {
                        digest(format!("{guid}\n{receiver}").as_bytes()) != turn.gateway.source
                    }),
                    "management_reply_invalid"
                );
            }
        }
    }
    let change: Value = row.get("change");
    let delivery: String = row
        .get::<Option<String>, _>("management_delivery_hash")
        .filter(|_| row.get::<bool, _>("delivered"))
        .context("management_preview_delivery_required")?;
    // A late response to an unrelated private question may have intervened.
    // Never infer the target of an unquoted "yes" from the inbound sequence.
    let addressed = match &turn.reference {
        // The raw QiWe timestamp is precise to seconds. A delayed callback
        // cannot establish order within that second without a matching quote.
        Reference::Absent => {
            row.get::<bool, _>("sent_after_preview") && row.get::<bool, _>("unique_direct_reply")
        }
        Reference::Invalid => false,
        Reference::Quoted {
            deliveries,
            display,
        } => {
            let alias: Option<String> = row.get("management_delivery_alias_hash");
            deliveries
                .iter()
                .all(|id| id == &delivery || alias.as_ref() == Some(id))
                && display
                    .as_ref()
                    .is_none_or(|hash| change["display_hash"] == *hash)
        }
    };
    ensure!(addressed, "management_preview_reference_required");
    Ok(row.get("proof_hash"))
}
