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
        let _guard = REGISTRATION.lock().await;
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
    let root = tempfile::tempdir()?;
    let path = root.path().join("m.sock");
    let token = Uuid::new_v4().to_string();
    env::set_var("QINTOPIA_FOUNDATION_GATEWAY_ID", GATEWAY);
    env::set_var("QINTOPIA_FOUNDATION_SOCKET", &path);
    env::set_var("QINTOPIA_FOUNDATION_PROFILE", "erhua");
    env::set_var("QINTOPIA_FOUNDATION_TOKEN", &token);
    let pool = s.store.pool.clone();
    let tenant = s.store.tenant.clone();
    sqlx::query(r#"INSERT INTO qintopia_agent_os.capabilities
         (capability_key,provider_agent,display_name,allowed_callers,metadata)
         VALUES('demo_activity','person_foundation','活动管理',ARRAY['erhua'],
          '{"delegable_actions":{"view":"查看活动","edit":"编辑活动","close_registration":"关闭报名"}}')"#)
         .execute(&pool).await?;
    let server = tokio::spawn(crate::person_collaboration::foundation_server::broker(
        s.store,
    ));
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
        .env("HERMES_HOME", root.path().join(".hermes/profiles/erhua"))
        .env("QINTOPIA_FOUNDATION_LOCAL_ENABLE", "1")
        .env("QINTOPIA_PROFILE_ID", "erhua")
        .env("QINTOPIA_FOUNDATION_SOCKET", &path)
        .env("QINTOPIA_FOUNDATION_TOKEN", token)
        .env("QINTOPIA_FOUNDATION_GATEWAY_ID", GATEWAY)
        .env("QINTOPIA_ERHUA_PRIVATE_MANAGEMENT", "1")
        .env("QINTOPIA_ERHUA_MANAGEMENT_TOOLS", ALL.join(","))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()?;
    let mut input = client.stdin.take().unwrap();
    let mut turns = 0;
    for line in BufReader::new(client.stdout.take().unwrap()).lines() {
        let line = line?;
        // Test harness only. Never expose registration changes as a tool.
        if matches!(
            line.as_str(),
            "enable_news" | "disable_news" | "remove_demo"
        ) {
            if line == "remove_demo" {
                sqlx::query("DELETE FROM qintopia_agent_os.capabilities WHERE capability_key='demo_activity'").execute(&pool).await?;
            } else {
                sqlx::query("UPDATE qintopia_agent_os.capabilities SET enabled=$1,updated_at=clock_timestamp() WHERE capability_key='daily_news'").bind(line=="enable_news").execute(&pool).await?;
            }
            writeln!(input, "ready")?;
            continue;
        }
        let [raw, message]: [Value; 2] = serde_json::from_str(&line)?;
        let bytes = serde_json::to_vec(&raw)?;
        assert!(!RawQiweEvent::from_slice(&bytes)?.ingress_auth_verified);
        let (raw, turn) = RawQiweEvent::from_ingress_slice(&bytes, true)?;
        ensure!(turn.is_some(), "missing authenticated private turn");
        crate::db::persist_raw_event_with_management_turn(
            &pool,
            "qintopia.qiwe.raw.authenticated",
            &raw,
            turn,
        )
        .await?;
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
    let status = client.wait()?;
    server.abort();
    sqlx::query("UPDATE qintopia_agent_os.capabilities SET enabled=false,updated_at=clock_timestamp() WHERE capability_key='daily_news'").execute(&pool).await?;
    sqlx::query("DELETE FROM qintopia_agent_os.capabilities WHERE capability_key='demo_activity'")
        .execute(&pool)
        .await?;
    let _ = server.await;
    ensure!(
        status.success() && turns > 0 && !path.exists(),
        "management_socket_smoke_failed"
    );
    Ok(())
}
