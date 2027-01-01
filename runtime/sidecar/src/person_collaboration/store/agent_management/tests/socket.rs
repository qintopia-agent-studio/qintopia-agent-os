//! Capture and the model are simulated at the boundaries. The Python tool,
//! Unix socket, broker checks, SQLx writes and readbacks are real.
use super::*;
use crate::event::{NormalizedMessageEvent, RawQiweEvent};
use std::io::{BufRead, BufReader, Write};
use std::process::{Command, Stdio};

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
#[ignore = "explicit disposable PostgreSQL and QiWe test Python required"]
async fn same_profile_through_broker() -> Result<()> {
    // Keep process-wide socket configuration away from unrelated tests.
    if env::var("QINTOPIA_MANAGEMENT_SOCKET_CHILD").as_deref() != Ok("1") {
        let status = Command::new(env::current_exe()?)
            .arg(
                concat!(module_path!(), "::same_profile_through_broker")
                    .split_once("::")
                    .unwrap()
                    .1,
            )
            .args(["--ignored", "--exact", "--nocapture"])
            .env("QINTOPIA_MANAGEMENT_SOCKET_CHILD", "1")
            .status()?;
        ensure!(status.success(), "management_socket_smoke_failed");
        return Ok(());
    }
    enable_fixture();
    let s = Scenario::new().await?;
    s.enroll(OWNER, true).await?;
    s.enroll(PEER, false).await?;
    // A stale client cannot bypass the server by retaining a registered handler.
    let action = json!({"action":"plan","group":"AI 群","operation":"pause"});
    env::set_var("QINTOPIA_ERHUA_MANAGEMENT_PAUSED", "1");
    assert_eq!(
        s.ask(OWNER, PREPARE, action.clone())
            .await
            .unwrap_err()
            .to_string(),
        "management_paused"
    );
    env::remove_var("QINTOPIA_ERHUA_MANAGEMENT_PAUSED");
    env::set_var("QINTOPIA_ERHUA_MANAGEMENT_TOOLS", QUERY);
    assert_eq!(
        s.ask(OWNER, PREPARE, action).await.unwrap_err().to_string(),
        "agent_tool_denied"
    );
    assert_eq!(
        s.ask(OWNER, QUERY, json!({"view":"self"})).await?["role"],
        "owner"
    );
    env::set_var("QINTOPIA_ERHUA_MANAGEMENT_TOOLS", ALL.join(","));
    exercise_client(s.store, None).await
}

pub(super) async fn exercise_client(store: Store, news: Option<(Value, Value)>) -> Result<()> {
    let root = tempfile::tempdir()?;
    let path = root.path().join("m.sock");
    let token = Uuid::new_v4().to_string();
    env::set_var("QINTOPIA_FOUNDATION_GATEWAY_ID", GATEWAY);
    env::set_var("QINTOPIA_FOUNDATION_SOCKET", &path);
    env::set_var("QINTOPIA_FOUNDATION_PROFILE", "erhua");
    env::set_var("QINTOPIA_FOUNDATION_TOKEN", &token);
    let pool = store.pool.clone();
    let tenant = store.tenant.clone();
    let broker = crate::person_collaboration::foundation_server::broker(store);
    let news_enabled = news.is_some();
    let server = match news {
        Some((source, selection)) => {
            tokio::spawn(crate::daily_news::fixtures(source, selection, broker))
        }
        None => tokio::spawn(broker),
    };
    tokio::time::timeout(std::time::Duration::from_secs(3), async {
        while !path.exists() && !server.is_finished() {
            tokio::task::yield_now().await;
        }
    })
    .await?;
    ensure!(path.exists(), "broker_start_failed");
    let mut client = Command::new("python3")
        .args([
            "-B",
            "-u",
            "../../skills/person-foundation/tests/management_socket_smoke.py",
        ])
        .current_dir(env!("CARGO_MANIFEST_DIR"))
        .env_clear()
        .env("PATH", env::var("PATH")?)
        .env("HOME", root.path())
        .env("QINTOPIA_FOUNDATION_LOCAL_ENABLE", "1")
        .env("QINTOPIA_PROFILE_ID", "erhua")
        .env("QINTOPIA_FOUNDATION_SOCKET", &path)
        .env("QINTOPIA_FOUNDATION_TOKEN", token)
        .env("QINTOPIA_FOUNDATION_GATEWAY_ID", GATEWAY)
        .env("QINTOPIA_ERHUA_PRIVATE_MANAGEMENT", "1")
        .env(
            "QINTOPIA_ERHUA_DAILY_NEWS_MANAGEMENT",
            if news_enabled { "1" } else { "0" },
        )
        .env("QINTOPIA_ERHUA_MANAGEMENT_TOOLS", ALL.join(","))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()?;
    let mut input = client.stdin.take().unwrap();
    let mut turns = 0;
    // A client turn waits for the broker before writing the next line. Keep
    // the executor available to serve its socket even when called in a task.
    let mut lines = BufReader::new(client.stdout.take().unwrap()).lines();
    while let Some(line) = tokio::task::block_in_place(|| lines.next()) {
        let line = line?;
        if news_enabled && line == "next-qiwe-second" {
            // Use the receipt clock for an unquoted decision. The host and
            // database may disagree about the current second at a boundary.
            let clock = || {
                sqlx::query_scalar::<_, DateTime<Utc>>("SELECT clock_timestamp()").fetch_one(&pool)
            };
            let first = clock().await?;
            let sent = tokio::time::timeout(std::time::Duration::from_secs(3), async {
                let mut now = first;
                while now.timestamp() <= first.timestamp() {
                    let remaining = 1_000_000 - u64::from(now.timestamp_subsec_micros());
                    tokio::time::sleep(std::time::Duration::from_micros(remaining)).await;
                    now = clock().await?;
                }
                Ok::<_, sqlx::Error>(now.timestamp())
            })
            .await??;
            writeln!(input, "{sent}")?;
            continue;
        }
        let [raw, message]: [Value; 2] = serde_json::from_str(&line)?;
        let mut raw = RawQiweEvent::from_value(raw)?;
        assert!(!raw.ingress_auth_verified);
        // Only the protected subject establishes this fact on actual NATS.
        raw.ingress_auth_verified = true;
        if news_enabled {
            // The peer submits the next turn only after the previous operation
            // returns. Timestamp that simulated arrival on the same clock as
            // the receipt, independent of host/container clock skew.
            raw.received_at = sqlx::query_scalar("SELECT clock_timestamp()")
                .fetch_one(&pool)
                .await?;
        }
        crate::db::persist_raw_event(&pool, "qintopia.qiwe.raw.authenticated", &raw).await?;
        let message = NormalizedMessageEvent::from_value(message)?;
        let id = crate::db::persist_message(&pool, "qintopia.qiwe.message", &message).await?;
        // The channel writer defaults to qintopia. Scope this unique fixture
        // receipt to the disposable test tenant before any broker call.
        sqlx::query("UPDATE qintopia_messages.messages SET tenant_id=$2 WHERE id=$1")
            .bind(id)
            .bind(&tenant)
            .execute(&pool)
            .await?;
        writeln!(input, "stored")?;
        turns += 1;
    }
    let status = tokio::task::block_in_place(|| client.wait())?;
    server.abort();
    let _ = server.await;
    ensure!(
        status.success() && turns > 0 && !path.exists(),
        "management_socket_smoke_failed"
    );
    Ok(())
}
