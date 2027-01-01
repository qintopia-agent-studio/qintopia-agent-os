//! Profile-local QiWe entry to the shared Person and appointment store.
//! No synthetic group session, generic configuration command or publisher is exposed.
use super::{digest, Actor, Store};
use crate::person_collaboration::foundation_server::TrustedContext;
use anyhow::{bail, ensure, Context, Result};
use chrono::{DateTime, Duration, Utc};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sqlx::{Postgres, Row, Transaction};
use std::{env, sync::OnceLock};
use uuid::Uuid;

mod access;
mod changes;
mod news;
#[cfg(any(
    feature = "qiwe-staging-adapter",
    feature = "qiwe-production-adapter",
    all(test, feature = "postgres-integration-tests")
))]
pub(crate) use news::authorize_news_execution;
pub(crate) use news::record_news_delivery;
mod review;
#[cfg(all(test, feature = "postgres-integration-tests"))]
mod tests;
use access::Access;
use changes::Action;
pub(crate) use review::Review;

const QUERY: &str = "management_query";
const REQUEST: &str = "management_request";
const PREPARE: &str = "management_prepare";
const ALL: [&str; 3] = [QUERY, REQUEST, PREPARE];
type Tx<'a> = Transaction<'a, Postgres>;

pub(crate) fn mounted(tool: &str) -> bool {
    let tools = env::var("QINTOPIA_ERHUA_MANAGEMENT_TOOLS").unwrap_or_default();
    env::var("QINTOPIA_ERHUA_PRIVATE_MANAGEMENT").as_deref() == Ok("1")
        && tools.split(',').all(|name| ALL.contains(&name))
        && tools.split(',').any(|name| name == tool)
}

fn source_hash() -> Result<String> {
    let sha = env::var("QINTOPIA_ERHUA_MANAGEMENT_SOURCE_SHA256")
        .context("management_source_unconfigured")?;
    ensure!(
        sha.len() == 64 && sha.bytes().all(|b| b.is_ascii_hexdigit()),
        "management_source_unconfigured"
    );
    Ok(sha)
}

struct Gateway {
    key: String,
    namespace: String,
    version: i64,
    scope: Uuid,
    source: String,
    agent_active: bool,
}

impl Gateway {
    fn actor_hash(&self, tenant: &str, sender: &str) -> Result<String> {
        Ok(digest(&serde_json::to_vec(&json!([
            tenant,
            self.key,
            self.version,
            self.namespace,
            self.scope,
            self.source,
            sender
        ]))?))
    }

    async fn load(tx: &mut Tx<'_>, tenant: &str, key: &str, source: String) -> Result<Self> {
        let row = sqlx::query(
            "SELECT g.namespace, g.version, g.scope_id,
                    NOT EXISTS (SELECT 1 FROM qintopia_agent_os.collaboration_ledger e
                        WHERE e.tenant_key=$1 AND e.kind='agent' AND e.object_ref='erhua'
                          AND e.status<>'active') AS agent_active
             FROM qintopia_identity.person_identity_gateways g
             JOIN qintopia_agent_os.collaboration_scopes s
               ON s.tenant_key=g.tenant_key AND s.id=g.scope_id AND s.status='active'
             WHERE g.tenant_key=$1 AND g.gateway_key=$2 AND g.active
               AND g.subject_type='qiwe_sender' AND g.account_kind='personal'
               AND (SELECT count(*) FROM qintopia_identity.person_identity_gateways x
                    WHERE x.namespace=g.namespace AND x.subject_type=g.subject_type AND x.active)=1
               AND NOT EXISTS (SELECT 1 FROM qintopia_agent_os.collaboration_tenants t
                    WHERE t.tenant_key<>$1 AND t.identity_namespace=g.namespace)
             FOR SHARE OF g,s",
        )
        .bind(tenant)
        .bind(key)
        .fetch_optional(&mut **tx)
        .await?
        .context("management_gateway_unavailable")?;
        Ok(Self {
            key: key.into(),
            source,
            namespace: row.get("namespace"),
            version: row.get("version"),
            scope: row.get("scope_id"),
            agent_active: row.get("agent_active"),
        })
    }
}

// The ordinary message topic is not an authentication source. Reconstruct every
// security-relevant field, including the exact reply, from the protected raw row.
fn field(value: &Value, key: &str) -> String {
    match &value[key] {
        Value::String(s) => s.clone(),
        Value::Number(n) if n.is_u64() => n.to_string(),
        _ => String::new(),
    }
}

fn qiwe_data(payload: &Value) -> Result<std::borrow::Cow<'_, Value>> {
    use std::borrow::Cow;

    use crate::strict_json::{parse_strict_bounded_str, QIWE_STRING_DATA_LIMITS};
    // QiWe splits batched callbacks before capture. A string-encoded envelope
    // must also contain one unambiguous object, with no duplicate keys.
    match &payload["data"] {
        Value::String(s) => parse_strict_bounded_str(s, QIWE_STRING_DATA_LIMITS)
            .map(Cow::Owned)
            .context("trusted_message_evidence_required"),
        value => Ok(Cow::Borrowed(value)),
    }
}

fn qiwe_origin(raw: &Value) -> Result<(String, String)> {
    let guid = field(raw, "guid");
    let receiver = field(raw, "userId");
    ensure!(
        [&guid, &receiver]
            .iter()
            .all(|s| !s.is_empty() && s.as_str() != "0" && !s.contains('\n'))
            && (raw["receiverId"].is_null() || field(raw, "receiverId") == receiver),
        "trusted_message_evidence_required"
    );
    Ok((guid, receiver))
}

fn original_message(
    payload: &Value,
    t: &TrustedContext,
    source: &str,
    sent: DateTime<Utc>,
) -> Result<(String, news::Reference)> {
    let data = qiwe_data(payload)?;
    let raw = data.as_ref();
    let (guid, receiver) = qiwe_origin(raw)?;
    let provider_id = ["msgUniqueIdentifier", "msgServerId", "requestId"]
        .into_iter()
        .map(|k| field(raw, k))
        .find(|s| !s.is_empty() && s != "0");
    ensure!(
        t.sender_id != "0"
            && receiver != t.sender_id
            && digest(format!("{guid}\n{receiver}").as_bytes()) == source
            && [&raw["fromRoomId"], &payload["fromGroup"]]
                .iter()
                .all(|v| v.is_null()
                    || v.as_str().is_some_and(|s| matches!(s, "" | "0"))
                    || v.as_u64() == Some(0))
            && field(raw, "cmd") == "15000"
            && matches!(field(raw, "msgType").as_str(), "0" | "2")
            && field(raw, "timestamp").parse::<i64>().ok() == Some(sent.timestamp())
            && field(raw, "senderId") == t.sender_id
            && provider_id.as_deref() == Some(&t.message_id)
            && t.message_id != guid,
        "trusted_message_evidence_required"
    );
    let text = raw["msgData"]["content"]
        .as_str()
        .or_else(|| raw["content"].as_str())
        .filter(|s| !s.is_empty() && s.len() <= 32_000)
        .map(str::to_owned)
        .context("trusted_message_evidence_required")?;
    Ok((text, news::Reference::from_event(raw, &guid, &receiver)))
}

struct Turn {
    gateway: Gateway,
    actor_hash: String,
    sender: String,
    message: Uuid,
    sent: DateTime<Utc>,
    received: DateTime<Utc>,
    text: String,
    reference: news::Reference,
    version: i64,
    now: DateTime<Utc>,
}

impl Turn {
    fn check_fresh(&self) -> Result<()> {
        ensure!(
            self.received > self.now - Duration::minutes(10)
                && self.received <= self.now + Duration::seconds(5),
            "trusted_message_expired"
        );
        Ok(())
    }
}

pub(crate) async fn invoke(
    store: &Store,
    gateway: &str,
    t: TrustedContext,
    tool: &str,
    args: Value,
) -> Result<Value> {
    ensure!(mounted(tool), "agent_tool_denied");
    ensure!(
        tool == QUERY || env::var("QINTOPIA_ERHUA_MANAGEMENT_PAUSED").as_deref() != Ok("1"),
        "management_paused"
    );
    let source = source_hash()?;
    // Capture and Hermes proceed independently. Only a missing receipt may be
    // polled, before any operation is started. Never retry a submitted change.
    let mut receipt = None;
    for attempt in 0..4 {
        if attempt != 0 {
            tokio::time::sleep(std::time::Duration::from_millis(100)).await;
        }
        receipt = trusted_receipt(store, gateway, &t, &source).await?;
        if receipt.is_some() {
            break;
        }
    }
    let receipt = receipt.context("trusted_message_evidence_required")?;
    invoke_verified(store, gateway, &t, tool, args, source, receipt).await
}

struct Receipt {
    message: Uuid,
    sent: DateTime<Utc>,
    received: DateTime<Utc>,
    text: String,
    reference: news::Reference,
}

async fn trusted_receipt(
    store: &Store,
    gateway: &str,
    t: &TrustedContext,
    source: &str,
) -> Result<Option<Receipt>> {
    ensure!(
        t.gateway_id == gateway
            && t.platform == "qiwe"
            && t.chat_type == "direct"
            && t.sender_id == t.chat_id
            && [&t.sender_id, &t.message_id]
                .iter()
                .all(|s| !s.is_empty() && s.len() <= 240 && !s.chars().any(char::is_whitespace)),
        "trusted_context_unavailable"
    );
    let row = sqlx::query(
        "SELECT m.id, m.sent_at, r.received_at, r.payload FROM qintopia_messages.messages m
         JOIN qintopia_messages.raw_events r ON r.id=m.raw_event_id AND r.event_id=m.message_id
         WHERE m.tenant_id=$1 AND m.platform='qiwe' AND m.chat_id=$2 AND m.sender_id=$2
           AND m.message_id=$3 AND m.event_id=$3 AND m.chat_type='direct' AND m.message_kind='text' AND m.sent_at IS NOT NULL
           AND m.sent_at BETWEEN r.received_at-interval '10 minutes' AND r.received_at+interval '5 seconds'
           AND r.source='qiwe' AND r.ingress_auth_verified AND r.subject='qintopia.qiwe.raw.authenticated'")
        .bind(&store.tenant).bind(&t.sender_id).bind(&t.message_id).fetch_optional(&store.pool).await?;
    let Some(row) = row else { return Ok(None) };
    let sent = row.get("sent_at");
    let (text, reference) = original_message(&row.get("payload"), t, source, sent)?;
    Ok(Some(Receipt {
        message: row.get("id"),
        sent,
        received: row.get("received_at"),
        text,
        reference,
    }))
}

async fn invoke_verified(
    store: &Store,
    gateway: &str,
    t: &TrustedContext,
    tool: &str,
    args: Value,
    source: String,
    receipt: Receipt,
) -> Result<Value> {
    let (mut tx, version, now) = store.begin().await?;
    let gateway = Gateway::load(&mut tx, &store.tenant, gateway, source).await?;
    ensure!(gateway.agent_active, "agent_tool_denied");
    let actor_hash = gateway.actor_hash(&store.tenant, &t.sender_id)?;
    let turn = Turn {
        gateway,
        actor_hash,
        sender: t.sender_id.clone(),
        message: receipt.message,
        sent: receipt.sent,
        received: receipt.received,
        text: receipt.text,
        reference: receipt.reference,
        version,
        now,
    };
    let access = Access::load(store, &mut tx, &turn).await?;
    if tool == QUERY {
        turn.check_fresh()?;
        if matches!(
            args["view"].as_str(),
            Some("news" | "news_result" | "news_preview")
        ) {
            return news::query(store, tx, &access, turn, args).await;
        }
        return access.query(store, &mut tx, &turn, args).await;
    }
    let action: Action =
        serde_json::from_value(args).map_err(|_| anyhow::anyhow!("invalid_arguments"))?;
    if !matches!(action, Action::CheckReply {}) {
        return changes::prepare(store, tx, turn, access, tool, action).await;
    }
    let result = changes::confirm(store, &mut tx, &turn, &access, tool).await?;
    tx.commit().await.context("outcome_unknown")?;
    Ok(result)
}

async fn record(
    tx: &mut Tx<'_>,
    tenant: &str,
    actor: &Actor,
    operation: Uuid,
    hash: &str,
    version: i64,
    result: &Value,
) -> Result<()> {
    sqlx::query(
        "INSERT INTO qintopia_agent_os.collaboration_commands
        (id,tenant_key,actor_identity_id,actor_person_id,request_hash,expected_version,result)
        VALUES($1,$2,$3,$4,$5,$6,$7)",
    )
    .bind(operation)
    .bind(tenant)
    .bind(actor.link)
    .bind(actor.person)
    .bind(hash)
    .bind(version)
    .bind(result)
    .execute(&mut **tx)
    .await?;
    sqlx::query(
        "UPDATE qintopia_agent_os.collaboration_tenants SET version=version+1 WHERE tenant_key=$1",
    )
    .bind(tenant)
    .execute(&mut **tx)
    .await?;
    Ok(())
}
