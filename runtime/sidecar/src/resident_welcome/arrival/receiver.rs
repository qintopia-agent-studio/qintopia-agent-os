//! The PMS delivery worker owns retries until a durable ACK. Readback runs independently.
use super::super::{
    client::Client,
    ingress,
    protocol::{self, SigningKey},
    recovery::ReadSource,
    store::Store,
};
use crate::local_http::{request, respond};
use anyhow::{ensure, Result};
use chrono::Utc;
use std::{net::Ipv4Addr, sync::Arc, time::Duration};
use tokio::net::{TcpListener, TcpStream};

fn setting(name: &str) -> Result<String> {
    Ok(std::env::var(format!("QINTOPIA_RESIDENT_ARRIVAL_{name}"))?)
}

pub async fn run_ingress(port: u16) -> Result<()> {
    ensure!(
        port != 0 && setting("INGRESS_ENABLE")? == "1" && setting("MODE")? == "live",
        "arrival_ingress_disabled"
    );
    let source = setting("SOURCE")?;
    let property = setting("PROPERTY")?;
    let key_id = setting("KEY_ID")?;
    ensure!(
        [&source, &property, &key_id]
            .into_iter()
            .all(|id| protocol::reference(id)),
        "invalid_arrival_scope"
    );
    let secret = zeroize::Zeroizing::new(setting("SIGNING_KEY")?.into_bytes());
    let token = setting("READ_TOKEN")?;
    ensure!(
        (32..=256).contains(&secret.len())
            && !secret.iter().any(u8::is_ascii_control)
            && secret.as_slice() != token.as_bytes(),
        "invalid_arrival_key"
    );
    let reader = Client::new(
        "https://pms.qintopia.cn/",
        token,
        source.clone(),
        property.clone(),
    )?;
    let key = SigningKey {
        key_id,
        secret,
        source_instance: source.clone(),
        properties: [property.clone()].into_iter().collect(),
    };
    let store = Store {
        pool: super::live_pool(&setting("DATABASE_URL")?).await?,
    };
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, port)).await?;
    tokio::try_join!(
        listen(listener, &store, &key),
        consume(&store, &source, &property, Arc::new(reader))
    )?;
    Ok(())
}

async fn consume(
    store: &Store,
    source: &str,
    property: &str,
    reader: Arc<dyn ReadSource>,
) -> Result<()> {
    loop {
        match store
            .consume_for(source, property, reader.clone(), true)
            .await
        {
            Ok(true) => continue,
            Ok(false) => {}
            Err(_) => eprintln!("arrival_readback_deferred"),
        }
        tokio::time::sleep(Duration::from_secs(5)).await;
    }
}

pub(in crate::resident_welcome) async fn listen(
    listener: TcpListener,
    store: &Store,
    key: &SigningKey,
) -> Result<()> {
    let port = listener.local_addr()?.port();
    loop {
        let (mut stream, _) = listener.accept().await?;
        let _ = tokio::time::timeout(
            Duration::from_secs(5),
            handle(&mut stream, port, store, key),
        )
        .await;
    }
}

async fn handle(stream: &mut TcpStream, port: u16, store: &Store, key: &SigningKey) -> Result<()> {
    let response = match request(stream, port).await {
        Ok(incoming) => {
            ingress::receive(
                store,
                &incoming,
                std::slice::from_ref(key),
                Utc::now().timestamp(),
                ingress::Entry::ResidentArrival,
            )
            .await
        }
        Err(error) => ingress::Response {
            status: if error.to_string() == "body_too_large" {
                413
            } else {
                400
            },
            body: serde_json::json!({"code":"invalid_request"}),
        },
    };
    respond(
        stream,
        response.status,
        "application/json",
        &serde_json::to_vec(&response.body)?,
        None,
    )
    .await
}

#[cfg(all(test, feature = "postgres-integration-tests"))]
mod tests {
    use super::*;
    use crate::local_http::Request;
    use crate::resident_welcome::tests::{headers, key, raw_event};
    use ingress::Entry;
    use uuid::Uuid;

    #[tokio::test]
    #[ignore = "requires a disposable PostgreSQL"]
    async fn signed_arrival_source_and_claim_fences() -> Result<()> {
        let db = crate::foundation_test_support::database_url("QINTOPIA_WELCOME_TEST")?;
        let store = Store::local(&db).await?;
        crate::db::run_migrations(&store.pool).await?;
        let source = format!("synthetic-receiver-{}", Uuid::new_v4());
        let property = "fixture-property";
        sqlx::query("INSERT INTO qintopia_agent_os.welcome_sources(source_instance,property_id,mode) VALUES ($1,$2,'live')")
            .bind(&source).bind(property).execute(&store.pool).await?;
        let key = key(&source);
        let keys = std::slice::from_ref(&key);
        let now = Utc::now().timestamp();
        let raw = raw_event(&source, "event-1", "1", "pms.order.created");
        let request = Request {
            method: "POST".into(),
            path: protocol::PATH.into(),
            headers: headers(&raw, now, &key),
            body: raw,
        };
        assert_eq!(
            ingress::receive(&store, &request, keys, now, Entry::ResidentArrival)
                .await
                .status,
            503
        );
        sqlx::query("UPDATE qintopia_agent_os.welcome_sources SET enabled=true,rebuilding=false,execution_epoch=1,admission_after=now()-interval '1 minute' WHERE source_instance=$1")
            .bind(&source).execute(&store.pool).await?;
        assert_ne!(
            ingress::receive(&store, &request, keys, now, Entry::Shared)
                .await
                .status,
            202
        );
        assert_eq!(
            ingress::receive(&store, &request, keys, now + 400, Entry::ResidentArrival)
                .await
                .status,
            401
        );
        assert!(!sqlx::query_scalar::<_, bool>(
            "SELECT EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_inbox WHERE source_instance=$1)"
        ).bind(&source).fetch_one(&store.pool).await?);
        let first = ingress::receive(&store, &request, keys, now, Entry::ResidentArrival).await;
        let duplicate = ingress::receive(&store, &request, keys, now, Entry::ResidentArrival).await;
        assert_eq!((first.status, duplicate.status), (202, 200));
        assert_eq!(first.body["receipt_id"], duplicate.body["receipt_id"]);
        // No target has been configured yet. Only the dedicated endpoint can own
        // this intake, and no ordinary worker can claim it.
        assert!(sqlx::query_scalar::<_, bool>(
            "SELECT w.requester_agent='erhua' AND w.target_agent='erhua' AND w.metadata->>'arrival_epoch'='1'
             FROM qintopia_agent_os.welcome_inbox i JOIN qintopia_agent_os.work_items w ON w.id=i.work_item_id
             WHERE i.source_instance=$1"
        ).bind(&source).fetch_one(&store.pool).await?);
        assert!(store
            .claim(&source, property, Uuid::new_v4())
            .await?
            .is_none());
        let claim = store
            .claim_for(&source, property, Uuid::new_v4(), true)
            .await?
            .unwrap();
        sqlx::query("UPDATE qintopia_agent_os.welcome_sources SET execution_epoch=2 WHERE source_instance=$1")
            .bind(&source).execute(&store.pool).await?;
        assert!(store.finish(&claim, false).await.is_err());
        sqlx::query(
            "UPDATE qintopia_agent_os.welcome_sources SET enabled=false WHERE source_instance=$1",
        )
        .bind(&source)
        .execute(&store.pool)
        .await?;
        let replay = ingress::receive(&store, &request, keys, now, Entry::ResidentArrival).await;
        assert_eq!(replay.status, 200);
        assert_eq!(replay.body["receipt_id"], first.body["receipt_id"]);
        assert_eq!(
            ingress::receive(&store, &request, keys, now + 400, Entry::ResidentArrival)
                .await
                .status,
            401
        );
        assert!(store
            .claim_for(&source, property, Uuid::new_v4(), true)
            .await?
            .is_none());

        // The same event type in the existing shared fixture stays with its
        // original owner when no arrival route has been enabled.
        let shared = format!("synthetic-legacy-{}", Uuid::new_v4());
        sqlx::query("INSERT INTO qintopia_agent_os.welcome_sources(source_instance,property_id,mode) VALUES ($1,$2,'synthetic')")
            .bind(&shared).bind(property).execute(&store.pool).await?;
        let event = protocol::VerifiedEvent::from_feed(
            &raw_event(&shared, "event-2", "1", "pms.order.created"),
            &shared,
            property,
        )?;
        let old = store.accept(&event).await?;
        assert!(sqlx::query_scalar::<_, bool>(
            "SELECT w.requester_agent='anan' AND w.target_agent='anan' AND w.metadata->>'arrival_epoch'='0'
             FROM qintopia_agent_os.welcome_inbox i JOIN qintopia_agent_os.work_items w ON w.id=i.work_item_id
             WHERE i.id=$1"
        ).bind(old.receipt_id).fetch_one(&store.pool).await?);
        Ok(())
    }
}
