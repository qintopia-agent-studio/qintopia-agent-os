//! Bind consent to the accepted news preview without trusting the model's
//! description of what was said or assuming private replies arrive in order.
use super::*;
use futures::TryStreamExt;

fn affirmative(answer: &str, operation: &str) -> bool {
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
        _ => return false,
    };
    operations.is_empty() || operations.contains(&operation)
}

pub(in super::super) async fn reply_proof(
    tx: &mut Tx<'_>,
    tenant: &str,
    turn: &Turn,
) -> Result<String> {
    let answer = turn
        .text
        .trim()
        .trim_end_matches(['。', '！', '!', '.'])
        .trim();
    // Only the immediately preceding inbound turn can own the decision.
    // A previously confirmed message can only read its original receipt.
    let row = sqlx::query(
        "SELECT p.proof_hash,p.change,p.news_delivery_hash,p.news_delivery_alias_hash,
              m.id AS request_id,r.received_at AS requested,p.confirmed_by_message IS NOT NULL AS replay,
              p.news_preview_accepted_at IS NOT NULL AND p.news_preview_accepted_at < $5 AS delivered,
              p.confirmed_by_message IS NOT NULL OR
                (p.news_preview_accepted_at < date_trunc('second',$6::timestamptz)
                 AND date_trunc('second',$6::timestamptz) <= $5) AS sent_after_preview,
              p.confirmed_by_message IS NOT NULL OR NOT EXISTS (
                SELECT 1 FROM qintopia_agent_os.agent_management_proposals other
                 WHERE other.tenant_key=p.tenant_key AND other.actor_hash=p.actor_hash
                   AND other.operation_id<>p.operation_id AND other.expires_at>=$5
                   AND other.news_preview_accepted_at IS NOT NULL
                   AND other.news_preview_accepted_at<=$5
                   AND other.change->>'direct_reply_hash'=p.change->>'direct_reply_hash'
              ) AS unique_direct_reply
         FROM qintopia_agent_os.agent_management_proposals p
         JOIN qintopia_messages.messages m ON m.id=p.operation_id AND m.tenant_id=p.tenant_key
         JOIN qintopia_messages.raw_events r ON r.id=m.raw_event_id
         WHERE p.tenant_key=$1 AND p.actor_hash=$2 AND m.sender_id=$3 AND m.chat_id=$3
          AND m.platform='qiwe' AND m.chat_type='direct'
          AND r.source='qiwe' AND r.subject='qintopia.qiwe.raw.authenticated' AND r.ingress_auth_verified
          AND r.event_id=m.message_id AND m.event_id=m.message_id AND
          (p.confirmed_by_message=$4 OR (p.confirmed_by_message IS NULL
           AND r.received_at<$5 AND p.created_at<$5 AND p.expires_at>clock_timestamp()))
         ORDER BY p.confirmed_by_message IS NOT NULL DESC,r.received_at DESC LIMIT 1 FOR UPDATE OF p",
    )
    .bind(tenant)
    .bind(&turn.actor_hash)
    .bind(&turn.sender)
    .bind(turn.message)
    .bind(turn.received)
    .bind(turn.sent)
    .fetch_optional(&mut **tx)
    .await?
    .context("management_reply_invalid")?;
    if !row.get::<bool, _>("replay") {
        let mut messages = sqlx::query_scalar::<_, Value>(
            "SELECT nr.payload FROM qintopia_messages.messages n
             JOIN qintopia_messages.raw_events nr ON n.raw_event_id=nr.id
             WHERE n.tenant_id=$1 AND n.platform='qiwe' AND n.chat_type='direct'
              AND nr.source='qiwe' AND nr.subject='qintopia.qiwe.raw.authenticated' AND nr.ingress_auth_verified
              AND nr.event_id=n.message_id AND n.event_id=n.message_id
              AND n.sender_id=$2 AND n.chat_id=$2 AND n.id NOT IN ($3,$4)
              AND nr.received_at BETWEEN $5 AND $6",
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
        while let Some(payload) = messages.try_next().await? {
            let origin = qiwe_data(&payload).and_then(|data| qiwe_origin(&data));
            ensure!(
                origin.is_ok_and(|(guid, receiver)| {
                    digest(format!("{guid}\n{receiver}").as_bytes()) != turn.gateway.source
                }),
                "management_reply_invalid"
            );
        }
    }
    let change: Value = row.get("change");
    let operation = change["intent"]["operation"]
        .as_str()
        .or_else(|| change["action"].as_str())
        .context("explicit_reply_required")?;
    let direct = change["direct_reply_hash"] == json!(digest(answer.as_bytes()));
    ensure!(
        natural(&change) && (direct || affirmative(answer, operation)),
        "explicit_reply_required"
    );
    let delivery: String = row
        .get::<Option<String>, _>("news_delivery_hash")
        .filter(|_| row.get::<bool, _>("delivered"))
        .context("news_preview_delivery_required")?;
    // A late response to an unrelated private question may have intervened.
    // Never infer the target of an unquoted "yes" from the inbound sequence.
    let addressed = match &turn.reference {
        // The raw QiWe timestamp is precise to seconds. A delayed callback
        // cannot establish order within that second without a matching quote.
        Reference::Absent => {
            direct
                && row.get::<bool, _>("sent_after_preview")
                && row.get::<bool, _>("unique_direct_reply")
        }
        Reference::Invalid => false,
        Reference::Quoted {
            deliveries,
            display,
        } => {
            let alias: Option<String> = row.get("news_delivery_alias_hash");
            deliveries
                .iter()
                .all(|id| id == &delivery || alias.as_ref() == Some(id))
                && display
                    .as_ref()
                    .is_none_or(|hash| change["display_hash"] == *hash)
        }
    };
    ensure!(addressed, "news_preview_reference_required");
    Ok(row.get("proof_hash"))
}
