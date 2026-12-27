#![cfg(feature = "postgres-integration-tests")]
#[path = "arrival/tests.rs"]
mod arrival_tests;
use super::{
    foundation::{CardMaterial, SyntheticOutcome},
    review::ReviewRequest,
    store::Store,
};
use crate::person_collaboration::{
    Actor, Assignment, Change, Command, KnowledgeWrite, Store as People,
};
use anyhow::Result;
use chrono::{Duration, Utc};
use serde_json::{json, Value};
use uuid::Uuid;

fn id(v: &Value) -> Uuid {
    serde_json::from_value(v.clone()).unwrap()
}
fn find(state: &Value, collection: &str, label: &str) -> Uuid {
    id(&state[collection]
        .as_array()
        .unwrap()
        .iter()
        .find(|v| v["label"] == label)
        .unwrap()["id"])
}
async fn assign(
    people: &People,
    owner: &Actor,
    person: Uuid,
    scope: Uuid,
    confirm: Option<Uuid>,
) -> Result<Value> {
    let state = people.state(owner).await?;
    let prior = state["relations"]
        .as_array()
        .unwrap()
        .iter()
        .find(|r| {
            r["person"] == json!(person)
                && r["scope"] == json!(scope)
                && r["agent"] == "erhua"
                && r["status"] == "active"
        })
        .map(|r| r["id"].clone());
    let assignment: Assignment = serde_json::from_value(
        json!({"collaboration":prior,"person":person,"role":find(&state,"roles","舍长"),"duty":find(&state,"duties","居民服务"),"scope":scope,"agent":"erhua","domain":"community_service","responsibility":"合成欢迎居民服务","valid_until":null,"proxy_for":null,"permissions":[{"action":"designate","mode":"autonomous","reviewer":null},{"action":"confirm_knowledge","mode":"autonomous","reviewer":null},{"action":"change_rules","mode":"autonomous","reviewer":null},{"action":"review","mode":"autonomous","reviewer":null},{"action":"publish","mode":if confirm.is_some(){"confirmation"}else{"autonomous"},"reviewer":confirm}],"delegation":null}),
    )?;
    people
        .command(
            owner,
            &Command {
                operation_id: Uuid::new_v4(),
                expected_version: state["version"].as_i64().unwrap(),
                change: Change::Assign(Box::new(assignment)),
            },
            true,
        )
        .await
}
struct Fixture {
    welcome: Store,
    people: People,
    owner: Actor,
    tenant: String,
    seed: Value,
    stewards: [Uuid; 2],
}
async fn fixture() -> Result<Fixture> {
    let database = crate::foundation_test_support::database_url("QINTOPIA_COLLABORATION_TEST")?;
    let tenant = format!("synthetic-collaboration-welcome-{}", Uuid::new_v4());
    let people = People::local(&database, &tenant).await?;
    let welcome = Store::local(&database).await?;
    crate::db::run_migrations(&welcome.pool).await?;
    let owner = people.actor(people.bootstrap_fixture().await?).await?;
    let state = people.state(&owner).await?;
    let stewards = [
        find(&state, "people", "人员甲 · 合成样例 A"),
        find(&state, "people", "人员甲 · 合成样例 B"),
    ];
    for (person, building) in stewards.iter().zip(["一栋", "二栋"]) {
        assign(
            &people,
            &owner,
            *person,
            find(&state, "scopes", building),
            None,
        )
        .await?;
    }
    let seed = welcome.bootstrap_foundation_fixture(&tenant).await?;
    Ok(Fixture {
        welcome,
        people,
        owner,
        tenant,
        seed,
        stewards,
    })
}
fn target(f: &Fixture, n: usize) -> Uuid {
    id(&f.seed["targets"][n]["target_ref"])
}
fn case(f: &Fixture, n: usize) -> Uuid {
    id(&f.seed["targets"][n]["case_ref"])
}
fn scope(f: &Fixture, n: usize) -> Uuid {
    id(&f.seed["targets"][n]["scope_ref"])
}
async fn setting(
    f: &Fixture,
    n: usize,
    mode: &str,
    parts: &[&str],
    case_ref: Option<Uuid>,
    expected: i64,
) -> Result<Value> {
    f.welcome.foundation_configure(&f.tenant,f.stewards[n],target(f,n),&KnowledgeWrite{operation_id:Uuid::new_v4(),expected_version:expected,scope:scope(f,n),key:"resident_welcome".into(),kind:"rule".into(),shared:false,case_ref,content:json!({"mode":mode,"parts":parts,"phase":"formal","text_template":"欢迎 {name} 来到社区，一起从容生活。"}),effective_at:None,effective_until:None}).await
}
async fn render(f: &Fixture, n: usize) -> Result<Value> {
    f.welcome
        .foundation_render(
            case(f, n),
            &CardMaterial {
                display_name: "合成小林".into(),
                description: "喜欢阅读与散步，期待认识新朋友。".into(),
                welcome_text: "合成资料，不代表任何实际住客。".into(),
            },
        )
        .await
}
async fn prepare(f: &Fixture, n: usize) -> Result<Value> {
    f.welcome
        .foundation_prepare(case(f, n), target(f, n), "formal")
        .await
}
async fn artifacts(f: &Fixture, n: usize) -> Result<Vec<Value>> {
    let state = f.welcome.foundation_state(&f.tenant, f.stewards[n]).await?;
    Ok(state["targets"][0]["artifacts"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|v| v["case_ref"] == json!(case(f, n)))
        .cloned()
        .collect())
}
async fn approve(f: &Fixture, n: usize, artifact: &Value, reviewer: Uuid) -> Result<Value> {
    f.welcome
        .foundation_approve(
            &f.tenant,
            reviewer,
            &ReviewRequest {
                operation: Uuid::new_v4(),
                artifact: id(&artifact["artifact_ref"]),
                target: target(f, n),
                target_version: 1,
                phase: "formal".into(),
                content_hash: artifact["content_hash"].as_str().unwrap().into(),
            },
        )
        .await
}
async fn effects(f: &Fixture) -> Result<i64> {
    Ok(sqlx::query_scalar("SELECT count(*) FROM qintopia_agent_os.welcome_synthetic_effects e JOIN qintopia_agent_os.welcome_actions a ON a.id=e.action_id JOIN qintopia_agent_os.welcome_cases c ON c.id=a.case_id WHERE c.source_instance=$1").bind(f.seed["source"].as_str().unwrap()).fetch_one(&f.welcome.pool).await?)
}

#[tokio::test]
#[ignore = "explicit isolated database required"]
async fn foundation_welcome_direct_review_real_agents_and_partial_unknown_recovery() -> Result<()> {
    let f = fixture().await?;
    setting(&f, 0, "direct", &["text", "image"], None, 0).await?;
    setting(&f, 1, "review", &["text", "image"], None, 0).await?;
    render(&f, 0).await?;
    render(&f, 1).await?;
    let direct = prepare(&f, 0).await?;
    assert_eq!(direct["actions"].as_array().unwrap().len(), 2);
    let fake:i64=sqlx::query_scalar("SELECT count(*) FROM qintopia_agent_os.welcome_approvals a JOIN qintopia_agent_os.welcome_artifact_bindings b ON b.artifact_id=a.artifact_id WHERE b.case_id=$1").bind(case(&f,0)).fetch_one(&f.welcome.pool).await?;
    assert_eq!(fake, 0, "direct never fabricates approval");
    let waiting = prepare(&f, 1).await?;
    assert!(waiting["actions"].as_array().unwrap().is_empty());
    assert_eq!(waiting["waiting"].as_array().unwrap().len(), 2);
    let a = id(&direct["actions"][0]);
    let b = id(&direct["actions"][1]);
    assert_eq!(
        f.welcome
            .foundation_execute(a, SyntheticOutcome::Unavailable)
            .await?["status"],
        "waiting"
    );
    assert_eq!(effects(&f).await?, 0);
    assert_eq!(
        f.welcome
            .foundation_execute(a, SyntheticOutcome::Success)
            .await?["status"],
        "succeeded"
    );
    assert_eq!(
        f.welcome
            .foundation_execute(b, SyntheticOutcome::DefiniteNoSend)
            .await?["status"],
        "retryable"
    );
    assert_eq!(effects(&f).await?, 1);
    let again = prepare(&f, 0).await?;
    assert_eq!(direct["actions"], again["actions"]);
    f.welcome
        .foundation_execute(a, SyntheticOutcome::Success)
        .await?;
    assert_eq!(
        f.welcome
            .foundation_execute(b, SyntheticOutcome::UnknownAfterSend)
            .await?["status"],
        "unknown"
    );
    f.welcome
        .foundation_execute(b, SyntheticOutcome::Success)
        .await?;
    for (action, status) in [(a, "succeeded"), (b, "unknown")] {
        assert_eq!(
            f.welcome
                .foundation_execute(action, SyntheticOutcome::Unavailable)
                .await?["status"],
            status,
            "executor downtime must preserve the stored result"
        );
    }
    assert_eq!(effects(&f).await?, 2, "unknown must not blindly resend");
    let reopened = Store::local(&crate::foundation_test_support::database_url(
        "QINTOPIA_COLLABORATION_TEST",
    )?)
    .await?;
    assert_eq!(
        reopened.foundation_reconcile_unknown(b).await?["status"],
        "succeeded"
    );
    for artifact in artifacts(&f, 1).await? {
        approve(&f, 1, &artifact, f.stewards[1]).await?;
    }
    let reviewed = prepare(&f, 1).await?;
    assert_eq!(reviewed["actions"].as_array().unwrap().len(), 2);
    for action in reviewed["actions"].as_array().unwrap() {
        f.welcome
            .foundation_execute(id(action), SyntheticOutcome::Success)
            .await?;
    }
    assert_eq!(effects(&f).await?, 4);
    let agents:Vec<String>=sqlx::query_scalar("SELECT DISTINCT e.actor_id FROM qintopia_agent_os.work_item_events e JOIN qintopia_agent_os.work_items w ON w.id=e.work_item_id WHERE e.event_type='welcome_agent_result' AND (w.id IN (SELECT work_item_id FROM qintopia_agent_os.welcome_actions WHERE case_id=ANY($1)) OR e.data->'result'->>'case_ref'=ANY($2)) ORDER BY e.actor_id")
        .bind(vec![case(&f,0),case(&f,1)]).bind(vec![case(&f,0).to_string(),case(&f,1).to_string()]).fetch_all(&f.welcome.pool).await?;
    assert_eq!(agents, vec!["anan", "erhua", "huabaosi"]);
    let stored:Vec<u8>=sqlx::query_scalar("SELECT d.content FROM qintopia_agent_os.welcome_local_artifact_data d JOIN qintopia_agent_os.welcome_artifact_bindings b ON b.artifact_id=d.artifact_id WHERE b.case_id=$1 AND d.media_type='image/png' LIMIT 1").bind(case(&f,0)).fetch_one(&f.welcome.pool).await?;
    // The process returns a real, decodable fixed PNG; visual layout is tested separately.
    let image = image::load_from_memory(&stored)?;
    assert_eq!((image.width(), image.height()), (1, 1));
    let runtime:Vec<Value>=sqlx::query_scalar("SELECT e.data FROM qintopia_agent_os.work_item_events e JOIN qintopia_agent_os.work_items w ON w.id=e.work_item_id WHERE e.event_type='welcome_runtime_result' AND w.idempotency_key LIKE ANY($1)")
        .bind(vec![format!("%{}%",case(&f,0)),format!("%{}%",case(&f,1))]).fetch_all(&f.welcome.pool).await?;
    let operations: std::collections::BTreeSet<String> = runtime
        .iter()
        .map(|e| {
            format!(
                "{}.{}",
                e["agent"].as_str().unwrap(),
                e["operation"].as_str().unwrap()
            )
        })
        .collect();
    assert_eq!(
        operations,
        [
            "anan.prepare",
            "anan.request_card",
            "erhua.forward",
            "erhua.forward_review",
            "huabaosi.render_card"
        ]
        .into_iter()
        .map(str::to_owned)
        .collect()
    );
    let mut call_ids = std::collections::HashSet::new();
    for event in &runtime {
        assert_eq!(event["runtime"], "local_scripted_agent_runtime");
        assert_eq!(event["plugin_version"], "0.1.0");
        assert!(event["process_id"].as_u64().unwrap() > 0);
        assert_ne!(
            event["process_id"].as_u64().unwrap(),
            u64::from(std::process::id())
        );
        assert!(call_ids.insert(event["call_id"].clone().to_string()));
        for hash in ["request_sha256", "output_sha256", "plugin_source_sha256"] {
            assert_eq!(event[hash].as_str().unwrap().len(), 64);
        }
        let invocation:i64=sqlx::query_scalar("SELECT count(*) FROM qintopia_agent_os.work_item_events WHERE event_type='welcome_runtime_invoked' AND data->>'call_id'=$1 AND data->>'request_sha256'=$2")
            .bind(event["call_id"].as_str().unwrap()).bind(event["request_sha256"].as_str().unwrap()).fetch_one(&f.welcome.pool).await?;
        assert_eq!(invocation, 1);
    }
    let render = runtime
        .iter()
        .find(|e| {
            e["operation"] == "render_card" && e["output_binding"]["case_ref"] == json!(case(&f, 0))
        })
        .unwrap();
    assert_eq!(
        render["output_binding"]["content_hash"],
        super::digest(&stored),
        "the actual Agent PNG became the stored Artifact"
    );
    let forwards: Vec<_> = runtime
        .iter()
        .filter(|e| e["operation"] == "forward")
        .collect();
    assert_eq!(
        forwards
            .iter()
            .filter(|e| e["output_binding"]["action_ref"] == json!(a))
            .count(),
        1,
        "success does not repeat the Agent send tool"
    );
    assert_eq!(
        forwards
            .iter()
            .filter(|e| e["output_binding"]["action_ref"] == json!(b))
            .count(),
        2,
        "only explicit no-send retries; unknown readback never runs the send tool again"
    );
    let bound_effects:i64=sqlx::query_scalar("SELECT count(*) FROM qintopia_agent_os.welcome_synthetic_effects effect JOIN qintopia_agent_os.welcome_actions action ON action.id=effect.action_id JOIN qintopia_agent_os.work_item_events e ON e.work_item_id=action.work_item_id AND e.event_type='welcome_runtime_result' AND e.data->>'operation'='forward' WHERE action.case_id=ANY($1) AND e.data->'output_binding'->>'action_ref'=effect.action_id::text AND e.data->'output_binding'->>'attempt_ref'=effect.attempt_id::text AND e.data->'output_binding'->>'artifact_ref'=effect.artifact_id::text AND e.data->'output_binding'->>'content_hash'=effect.content_hash")
        .bind(vec![case(&f,0),case(&f,1)]).fetch_one(&f.welcome.pool).await?;
    assert_eq!(
        bound_effects, 4,
        "every actual synthetic provider effect consumed the bound Agent instruction"
    );

    Ok(())
}

#[tokio::test]
#[ignore = "explicit isolated database required"]
async fn foundation_welcome_single_overrides_future_expiry_and_content_versions() -> Result<()> {
    let f = fixture().await?;
    setting(&f, 0, "direct", &["text", "image"], None, 0).await?;
    render(&f, 0).await?;
    let old = prepare(&f, 0).await?;
    setting(&f, 0, "review", &["text", "image"], Some(case(&f, 0)), 0).await?;
    assert!(f
        .welcome
        .foundation_execute(id(&old["actions"][0]), SyntheticOutcome::Success)
        .await
        .is_err());
    assert_eq!(effects(&f).await?, 0);
    let one = prepare(&f, 0).await?;
    assert_eq!(one["waiting"][0]["reason"], "content_approval_required");
    // One-time review does not overwrite the persistent direct default.
    let state = f.welcome.foundation_state(&f.tenant, f.stewards[0]).await?;
    assert_eq!(state["targets"][0]["rule"]["content"]["mode"], "direct");
    let art = artifacts(&f, 0).await?;
    let granted = approve(&f, 0, &art[0], f.stewards[0]).await?;
    f.welcome
        .foundation_revoke_approval(&f.tenant, f.stewards[0], id(&granted["approval_ref"]), 1)
        .await?;
    assert!(prepare(&f, 0).await?["waiting"]
        .as_array()
        .unwrap()
        .iter()
        .any(|v| v["reason"] == "content_approval_required"));
    // W10: direct only for the current case leaves the next default untouched.
    setting(&f, 0, "review", &["text", "image"], None, 1).await?;
    setting(&f, 0, "direct", &["text", "image"], Some(case(&f, 0)), 1).await?;
    assert_eq!(
        prepare(&f, 0).await?["actions"].as_array().unwrap().len(),
        2
    );
    assert_eq!(
        f.welcome.foundation_state(&f.tenant, f.stewards[0]).await?["targets"][0]["rule"]
            ["content"]["mode"],
        "review"
    );
    // Expired case setting resolves to the then-current default, with no sleeps.
    sqlx::query("UPDATE qintopia_agent_os.collaboration_knowledge_revisions r SET effective_at=clock_timestamp()-interval '2 hours',effective_until=clock_timestamp()-interval '1 hour' FROM qintopia_agent_os.collaboration_knowledge_items i WHERE i.id=r.item_id AND i.tenant_key=$1 AND i.case_ref=$2").bind(&f.tenant).bind(case(&f,0)).execute(&f.welcome.pool).await?;
    assert_eq!(
        prepare(&f, 0).await?["waiting"][0]["reason"],
        "content_approval_required"
    );
    let future = KnowledgeWrite {
        operation_id: Uuid::new_v4(),
        expected_version: 2,
        scope: scope(&f, 0),
        key: "resident_welcome".into(),
        kind: "rule".into(),
        shared: false,
        case_ref: None,
        content: json!({"mode":"direct","parts":["text","image"],"phase":"formal","text_template":"未来版本欢迎"}),
        effective_at: Some(Utc::now() + Duration::hours(1)),
        effective_until: None,
    };
    f.welcome
        .foundation_configure(&f.tenant, f.stewards[0], target(&f, 0), &future)
        .await?;
    assert_eq!(
        prepare(&f, 0).await?["waiting"][0]["reason"],
        "content_approval_required"
    );
    Ok(())
}

#[tokio::test]
#[ignore = "explicit isolated database required"]
async fn foundation_welcome_timing_permission_change_and_scope_fail_closed() -> Result<()> {
    let f = fixture().await?;
    setting(&f, 0, "direct", &["text"], None, 0).await?;
    render(&f, 0).await?;
    let text_only = prepare(&f, 0).await?;
    assert_eq!(text_only["actions"].as_array().unwrap().len(), 1);
    assert_eq!(text_only["waiting"][0]["part"], "image");
    assert!(f.welcome.foundation_configure(&f.tenant,f.stewards[1],target(&f,0),&KnowledgeWrite{operation_id:Uuid::new_v4(),expected_version:1,scope:scope(&f,0),key:"resident_welcome".into(),kind:"rule".into(),shared:false,case_ref:None,content:json!({"mode":"direct","parts":["text","image"],"phase":"formal","text_template":"越权"}),effective_at:None,effective_until:None}).await.is_err());
    setting(&f, 0, "direct", &["text", "image"], None, 1).await?;
    sqlx::query("UPDATE qintopia_agent_os.welcome_source_versions SET projection=jsonb_set(projection,'{state}','\"Reserved\"') WHERE source_instance=$1 AND aggregate_id='synthetic-order-0'").bind(f.seed["source"].as_str().unwrap()).execute(&f.welcome.pool).await?;
    assert_eq!(
        prepare(&f, 0).await?["waiting"][0]["reason"],
        "actual_check_in_required"
    );
    sqlx::query("UPDATE qintopia_agent_os.welcome_source_versions SET projection=jsonb_set(projection,'{state}','\"InHouse\"') WHERE source_instance=$1 AND aggregate_id='synthetic-order-0'").bind(f.seed["source"].as_str().unwrap()).execute(&f.welcome.pool).await?;
    sqlx::query("UPDATE qintopia_agent_os.welcome_members SET current=false WHERE target_id=$1")
        .bind(target(&f, 0))
        .execute(&f.welcome.pool)
        .await?;
    assert_eq!(
        prepare(&f, 0).await?["waiting"][0]["reason"],
        "current_target_membership_required"
    );
    sqlx::query("UPDATE qintopia_agent_os.welcome_members SET current=true WHERE target_id=$1")
        .bind(target(&f, 0))
        .execute(&f.welcome.pool)
        .await?;
    let ready = prepare(&f, 0).await?;
    let action = id(&ready["actions"][0]);
    let claim = f.welcome.claim_delivery(action, Uuid::new_v4()).await?;
    let grant:Uuid=sqlx::query_scalar("SELECT g.id FROM qintopia_agent_os.collaboration_grants g JOIN qintopia_agent_os.agent_collaborations c ON c.id=g.collaboration_id JOIN qintopia_agent_os.collaboration_appointments a ON a.id=c.appointment_id WHERE g.tenant_key=$1 AND a.person_id=$2 AND g.action_key='publish' AND g.status='active'").bind(&f.tenant).bind(f.stewards[0]).fetch_one(&f.welcome.pool).await?;
    let state = f.people.state(&f.owner).await?;
    f.people
        .command(
            &f.owner,
            &Command {
                operation_id: Uuid::new_v4(),
                expected_version: state["version"].as_i64().unwrap(),
                change: Change::RevokeGrant { grant },
            },
            true,
        )
        .await?;
    assert!(f.welcome.begin_synthetic_attempt(&claim).await.is_err());
    assert_eq!(effects(&f).await?, 0);
    // Historical rebuild may keep artifacts, but never re-admit or execute backlog.
    f.welcome
        .start_rebuild(
            f.seed["source"].as_str().unwrap(),
            "fixture-property",
            "synthetic-head",
        )
        .await?;
    assert!(f
        .welcome
        .foundation_render(
            case(&f, 0),
            &CardMaterial {
                display_name: "合成".into(),
                description: "".into(),
                welcome_text: "欢迎".into()
            }
        )
        .await
        .is_err());
    Ok(())
}

#[tokio::test]
#[ignore = "explicit isolated database required"]
async fn foundation_welcome_upper_confirmation_and_executor_retention() -> Result<()> {
    let f = fixture().await?;
    assign(&f.people, &f.owner, f.stewards[1], scope(&f, 0), None).await?;
    assign(
        &f.people,
        &f.owner,
        f.stewards[0],
        scope(&f, 0),
        Some(f.stewards[1]),
    )
    .await?;
    setting(&f, 0, "direct", &["text", "image"], None, 0).await?;
    for agent in ["anan", "huabaosi"] {
        sqlx::query("UPDATE qintopia_agent_os.collaboration_local_executors SET available=false WHERE tenant_key=$1 AND agent_key=$2").bind(&f.tenant).bind(agent).execute(&f.welcome.pool).await?;
        assert!(render(&f, 0).await.is_err());
        sqlx::query("UPDATE qintopia_agent_os.collaboration_local_executors SET available=true WHERE tenant_key=$1 AND agent_key=$2").bind(&f.tenant).bind(agent).execute(&f.welcome.pool).await?;
    }
    render(&f, 0).await?;
    sqlx::query("UPDATE qintopia_agent_os.collaboration_local_executors SET available=false WHERE tenant_key=$1 AND agent_key='erhua'").bind(&f.tenant).execute(&f.welcome.pool).await?;
    assert!(prepare(&f, 0).await.is_err());
    sqlx::query("UPDATE qintopia_agent_os.collaboration_local_executors SET available=true WHERE tenant_key=$1 AND agent_key='erhua'").bind(&f.tenant).execute(&f.welcome.pool).await?;
    let pending = prepare(&f, 0).await?;
    assert_eq!(
        pending["waiting"][0]["reason"],
        "upper_confirmation_required"
    );
    let materials = artifacts(&f, 0).await?;
    assert!(
        approve(&f, 0, &materials[0], f.stewards[0]).await.is_err(),
        "own rule cannot bypass upper confirmer"
    );
    for artifact in materials {
        approve(&f, 0, &artifact, f.stewards[1]).await?;
    }
    let ready = prepare(&f, 0).await?;
    assert_eq!(ready["actions"].as_array().unwrap().len(), 2);
    let action = id(&ready["actions"][0]);
    sqlx::query("UPDATE qintopia_agent_os.collaboration_local_executors SET available=false WHERE tenant_key=$1 AND agent_key='erhua'").bind(&f.tenant).execute(&f.welcome.pool).await?;
    assert_eq!(
        f.welcome
            .foundation_execute(action, SyntheticOutcome::Success)
            .await?["reason"],
        "executor_unavailable"
    );
    assert_eq!(effects(&f).await?, 0);
    sqlx::query("UPDATE qintopia_agent_os.collaboration_local_executors SET available=true WHERE tenant_key=$1 AND agent_key='erhua'").bind(&f.tenant).execute(&f.welcome.pool).await?;
    assert_eq!(
        f.welcome
            .foundation_execute(action, SyntheticOutcome::Success)
            .await?["status"],
        "succeeded"
    );
    assert_eq!(effects(&f).await?, 1);
    Ok(())
}

#[tokio::test]
#[ignore = "explicit isolated database required"]
async fn foundation_welcome_month_review_never_reuses_previous_case_approval() -> Result<()> {
    let f = fixture().await?;
    let setting = KnowledgeWrite {
        operation_id: Uuid::new_v4(),
        expected_version: 0,
        scope: scope(&f, 0),
        key: "resident_welcome".into(),
        kind: "rule".into(),
        shared: false,
        case_ref: None,
        content: json!({"mode":"review","parts":["text","image"],"phase":"formal","text_template":"欢迎 {name}，慢慢熟悉这里。"}),
        effective_at: None,
        effective_until: Some(Utc::now() + Duration::days(30)),
    };
    f.welcome
        .foundation_configure(&f.tenant, f.stewards[0], target(&f, 0), &setting)
        .await?;
    render(&f, 0).await?;
    prepare(&f, 0).await?;
    for artifact in artifacts(&f, 0).await? {
        approve(&f, 0, &artifact, f.stewards[0]).await?;
    }
    assert_eq!(
        prepare(&f, 0).await?["actions"].as_array().unwrap().len(),
        2
    );
    let raw:Value=sqlx::query_scalar("SELECT projection FROM qintopia_agent_os.welcome_source_versions WHERE source_instance=$1 AND aggregate_id='synthetic-order-1'").bind(f.seed["source"].as_str().unwrap()).fetch_one(&f.welcome.pool).await?;
    let mut snapshot: super::state::Snapshot = serde_json::from_value(raw)?;
    snapshot.revision = "2".into();
    snapshot.building = "一栋".into();
    f.welcome.apply_snapshot(None, &snapshot).await?;
    render(&f, 1).await?;
    let second = f
        .welcome
        .foundation_prepare(case(&f, 1), target(&f, 0), "formal")
        .await?;
    assert!(second["actions"].as_array().unwrap().is_empty());
    assert_eq!(second["waiting"][0]["reason"], "content_approval_required");
    assert_eq!(effects(&f).await?, 0);
    Ok(())
}

#[tokio::test]
#[ignore = "explicit isolated database required"]
async fn foundation_welcome_content_revision_consent_and_legacy_bypass_rejected() -> Result<()> {
    let f = fixture().await?;
    setting(&f, 0, "direct", &["text", "image"], None, 0).await?;
    render(&f, 0).await?;
    let before = prepare(&f, 0).await?;
    let image_action: Uuid = sqlx::query_scalar(
        "SELECT id FROM qintopia_agent_os.welcome_actions WHERE case_id=$1 AND part='image'",
    )
    .bind(case(&f, 0))
    .fetch_one(&f.welcome.pool)
    .await?;
    let previous: Uuid =
        sqlx::query_scalar("SELECT artifact_id FROM qintopia_agent_os.welcome_actions WHERE id=$1")
            .bind(image_action)
            .fetch_one(&f.welcome.pool)
            .await?;
    f.welcome
        .foundation_render(
            case(&f, 0),
            &CardMaterial {
                display_name: "合成小林".into(),
                description: "本人更正：喜欢徒步，也喜欢阅读。".into(),
                welcome_text: "旧文案不能代替目标规则".into(),
            },
        )
        .await?;
    assert!(f
        .welcome
        .foundation_execute(image_action, SyntheticOutcome::Success)
        .await
        .is_err());
    let after = prepare(&f, 0).await?;
    assert_eq!(before["actions"], after["actions"]);
    let current: Uuid =
        sqlx::query_scalar("SELECT artifact_id FROM qintopia_agent_os.welcome_actions WHERE id=$1")
            .bind(image_action)
            .fetch_one(&f.welcome.pool)
            .await?;
    assert_ne!(previous, current);
    // A legacy welcome grant cannot authorize this target after foundation binding.
    let grant:Uuid=sqlx::query_scalar("INSERT INTO qintopia_agent_os.welcome_grants(person_id,source_instance,property_id,target_id,action,expires_at,appointed_by) VALUES($1,$2,'fixture-property',$3,'publish',now()+interval '1 day',$1) RETURNING id")
        .bind(f.stewards[0]).bind(f.seed["source"].as_str().unwrap()).bind(target(&f,0)).fetch_one(&f.welcome.pool).await?;
    let hash: String =
        sqlx::query_scalar("SELECT content_hash FROM qintopia_agent_os.artifacts WHERE id=$1")
            .bind(current)
            .fetch_one(&f.welcome.pool)
            .await?;
    let approval:Uuid=sqlx::query_scalar("INSERT INTO qintopia_agent_os.welcome_approvals(artifact_id,target_id,target_version,phase,content_hash,grant_id,grant_version,approved_by) VALUES($1,$2,1,'formal',$3,$4,1,$5) RETURNING id")
        .bind(current).bind(target(&f,0)).bind(hash).bind(grant).bind(f.stewards[0]).fetch_one(&f.welcome.pool).await?;
    assert!(f
        .welcome
        .prepare_delivery(case(&f, 0), approval, grant)
        .await
        .is_err());
    let app:Value=sqlx::query_scalar("SELECT jsonb_build_object('source',a.source_instance,'resource',a.resource_ref,'record',a.record_ref,'person',a.person_id) FROM qintopia_agent_os.welcome_applications a JOIN qintopia_agent_os.welcome_cases c ON c.application_id=a.id WHERE c.id=$1").bind(case(&f,0)).fetch_one(&f.welcome.pool).await?;
    f.welcome
        .application_from_readback(
            &super::channels::ApplicationRevision {
                source: app["source"].as_str().unwrap().into(),
                resource: app["resource"].as_str().unwrap().into(),
                record: app["record"].as_str().unwrap().into(),
                person: Some(id(&app["person"])),
                revision: 2,
                valid: true,
                consent_version: 2,
                consent_active: false,
                field_hash: super::digest(b"synthetic consent withdrawn"),
            },
            "synthetic-application-base",
        )
        .await?;
    assert!(f
        .welcome
        .foundation_execute(image_action, SyntheticOutcome::Success)
        .await
        .is_err());
    assert_eq!(effects(&f).await?, 0);
    Ok(())
}

async fn publish_only_confirmer(f: &Fixture) -> Result<()> {
    let state = f.people.state(&f.owner).await?;
    let assignment: Assignment = serde_json::from_value(json!({
        "collaboration":null,"person":f.stewards[1],"role":find(&state,"roles","舍长"),
        "duty":find(&state,"duties","居民服务"),"scope":scope(f,0),"agent":"erhua",
        "domain":"community_service","responsibility":"合成上层发布确认人",
        "valid_until":null,"proxy_for":null,"permissions":[{"action":"publish","mode":"autonomous","reviewer":null}],"delegation":null
    }))?;
    f.people
        .command(
            &f.owner,
            &Command {
                operation_id: Uuid::new_v4(),
                expected_version: state["version"].as_i64().unwrap(),
                change: Change::Assign(Box::new(assignment)),
            },
            true,
        )
        .await?;
    assign(
        &f.people,
        &f.owner,
        f.stewards[0],
        scope(f, 0),
        Some(f.stewards[1]),
    )
    .await?;
    Ok(())
}

#[tokio::test]
#[ignore = "explicit isolated database required"]
async fn foundation_welcome_direct_upper_confirmation_needs_publish_without_review() -> Result<()> {
    let f = fixture().await?;
    publish_only_confirmer(&f).await?;
    setting(&f, 0, "direct", &["text", "image"], None, 0).await?;
    render(&f, 0).await?;
    let pending = prepare(&f, 0).await?;
    assert_eq!(
        pending["waiting"][0]["approval_kind"],
        "publish_confirmation"
    );
    assert_eq!(pending["waiting"][0]["reviewer"], json!(f.stewards[1]));
    let upper_state = f.welcome.foundation_state(&f.tenant, f.stewards[1]).await?;
    let first = upper_state["targets"]
        .as_array()
        .unwrap()
        .iter()
        .find(|t| t["target_ref"] == json!(target(&f, 0)))
        .unwrap();
    assert_eq!(first["review"], "denied");
    assert_eq!(first["publish"], "autonomous");
    for material in artifacts(&f, 0).await? {
        let accepted = approve(&f, 0, &material, f.stewards[1]).await?;
        assert_eq!(accepted["approval_kind"], "publish_confirmation");
    }
    let ready = prepare(&f, 0).await?;
    assert_eq!(ready["actions"].as_array().unwrap().len(), 2);
    let content:i64=sqlx::query_scalar("SELECT count(*) FROM qintopia_agent_os.welcome_approvals a JOIN qintopia_agent_os.welcome_artifact_bindings b ON b.artifact_id=a.artifact_id WHERE b.case_id=$1 AND a.foundation_basis->>'approval_kind'='content_review'").bind(case(&f,0)).fetch_one(&f.welcome.pool).await?;
    assert_eq!(content, 0, "direct does not invent a content review");
    for action in ready["actions"].as_array().unwrap() {
        f.welcome
            .foundation_execute(id(action), SyntheticOutcome::Success)
            .await?;
    }
    assert_eq!(effects(&f).await?, 2);
    Ok(())
}

#[tokio::test]
#[ignore = "explicit isolated database required"]
async fn foundation_welcome_review_and_upper_confirmation_remain_separate() -> Result<()> {
    let f = fixture().await?;
    publish_only_confirmer(&f).await?;
    setting(&f, 0, "review", &["text", "image"], None, 0).await?;
    render(&f, 0).await?;
    let pending = prepare(&f, 0).await?;
    assert_eq!(pending["waiting"][0]["approval_kind"], "content_review");
    assert_eq!(pending["waiting"][0]["reviewer"], json!(f.stewards[0]));
    let material = artifacts(&f, 0).await?;
    // A valid upper confirmation for the first part cannot replace its content review.
    let upper_first = approve(&f, 0, &material[0], f.stewards[1]).await?;
    assert_eq!(upper_first["approval_kind"], "publish_confirmation");
    assert!(prepare(&f, 0).await?["actions"]
        .as_array()
        .unwrap()
        .is_empty());
    let own_first = approve(&f, 0, &material[0], f.stewards[0]).await?;
    assert_eq!(own_first["approval_kind"], "content_review");
    // A content review for the other part likewise cannot replace upper confirmation.
    let own_second = approve(&f, 0, &material[1], f.stewards[0]).await?;
    assert_eq!(own_second["approval_kind"], "content_review");
    let midway = prepare(&f, 0).await?;
    assert_eq!(midway["actions"].as_array().unwrap().len(), 1);
    assert_eq!(
        midway["waiting"][0]["approval_kind"],
        "publish_confirmation"
    );
    let upper_second = approve(&f, 0, &material[1], f.stewards[1]).await?;
    let ready = prepare(&f, 0).await?;
    assert_eq!(ready["actions"].as_array().unwrap().len(), 2);
    // Either independently revocable decision invalidates a prepared send.
    f.welcome
        .foundation_revoke_approval(
            &f.tenant,
            f.stewards[1],
            id(&upper_second["approval_ref"]),
            1,
        )
        .await?;
    f.welcome
        .foundation_revoke_approval(&f.tenant, f.stewards[0], id(&own_first["approval_ref"]), 1)
        .await?;
    for action in ready["actions"].as_array().unwrap() {
        assert!(f
            .welcome
            .foundation_execute(id(action), SyntheticOutcome::Success)
            .await
            .is_err());
    }
    assert_eq!(effects(&f).await?, 0);
    let blocked = prepare(&f, 0).await?;
    assert!(blocked["waiting"]
        .as_array()
        .unwrap()
        .iter()
        .any(|w| w["approval_kind"] == "content_review"));
    assert!(blocked["waiting"]
        .as_array()
        .unwrap()
        .iter()
        .any(|w| w["approval_kind"] == "publish_confirmation"));
    Ok(())
}

#[path = "steward_tests.rs"]
mod steward_tests;

#[tokio::test]
#[ignore = "explicit isolated database required"]
async fn foundation_welcome_approval_replay_recovers_preparation_without_resending() -> Result<()> {
    let f = fixture().await?;
    setting(&f, 0, "review", &["text", "image"], None, 0).await?;
    render(&f, 0).await?;
    prepare(&f, 0).await?;
    let artifact = artifacts(&f, 0).await?.remove(0);
    let request = ReviewRequest {
        operation: Uuid::new_v4(),
        artifact: id(&artifact["artifact_ref"]),
        target: target(&f, 0),
        target_version: 1,
        phase: "formal".into(),
        content_hash: artifact["content_hash"].as_str().unwrap().into(),
    };
    sqlx::query("UPDATE qintopia_agent_os.collaboration_local_executors SET available=false WHERE tenant_key=$1 AND agent_key='anan'").bind(&f.tenant).execute(&f.welcome.pool).await?;
    let error = f
        .welcome
        .foundation_approve(&f.tenant, f.stewards[0], &request)
        .await
        .unwrap_err();
    assert!(
        error.to_string().contains("executor_unavailable"),
        "{error}"
    );
    let saved: i64 =
        sqlx::query_scalar("SELECT count(*) FROM qintopia_agent_os.welcome_approvals WHERE id=$1")
            .bind(request.operation)
            .fetch_one(&f.welcome.pool)
            .await?;
    assert_eq!(saved, 1, "approval committed before preparation failed");
    sqlx::query("UPDATE qintopia_agent_os.collaboration_local_executors SET available=true WHERE tenant_key=$1 AND agent_key='anan'").bind(&f.tenant).execute(&f.welcome.pool).await?;
    for _ in 0..2 {
        let replay = f
            .welcome
            .foundation_approve(&f.tenant, f.stewards[0], &request)
            .await?;
        assert_eq!(replay["approval_ref"], json!(request.operation));
    }
    let actions: i64 = sqlx::query_scalar("SELECT count(*) FROM qintopia_agent_os.welcome_actions WHERE case_id=$1 AND artifact_id=$2").bind(case(&f,0)).bind(request.artifact).fetch_one(&f.welcome.pool).await?;
    assert_eq!(
        actions, 1,
        "replay must restore one action without duplication"
    );
    assert_eq!(effects(&f).await?, 0, "approval retry must never send");
    Ok(())
}

async fn assert_manual_receipts(
    f: &Fixture,
    binding: Uuid,
    record: &str,
    staff: &Value,
    digest: &Value,
) -> Result<()> {
    let pool = &f.welcome.pool;
    let source = f.seed["source"].as_str().unwrap();
    let call = |r: Value| super::shared::fixture_step(pool, &f.tenant, binding, r);
    let manual_target = format!("manual-{binding}");
    sqlx::query("INSERT INTO qintopia_agent_os.welcome_targets(source_instance,property_id,kind,display_name,namespace,conversation_ref,enabled) VALUES($1,'fixture-property','internal','模拟单条目标',$2,$3,true)")
        .bind(source).bind(format!("{source}/qiwe")).bind(&manual_target).execute(pool).await?;
    // An assigned application can be handled internally before a PMS link exists.
    let mut internal = staff.clone();
    let linked: Uuid = sqlx::query_scalar(
        "UPDATE qintopia_agent_os.welcome_cases SET application_id=NULL WHERE id=$1 RETURNING id",
    )
    .bind(case(f, 0))
    .fetch_one(pool)
    .await?;
    internal["internal_only"] = json!(true);
    internal["conversation"] = json!(manual_target);
    internal["profile"] = json!("intake");
    internal["authorization"] = json!({"scope":"assigned_work","owner":"silaoshi"});
    internal["manual"] = json!({"rule":"automatic","platform":"workflow","chat_type":"task","chat_id":"application_intake","sender_id":"runner","message_id":format!("intake:{}","a".repeat(64))});
    internal["operation"] = json!("manual_context");
    let context = call(internal.clone()).await?;
    internal["evidence"] = context["evidence"].clone();
    internal["evidence_hash"] = context["evidence_hash"].clone();
    internal["operation"] = json!("open");
    let opened = call(internal.clone()).await?;
    internal["work"] = opened["work"].clone();
    internal["operation"] = json!("register");
    internal["digest"] = digest.clone();
    call(internal.clone()).await?;
    internal["operation"] = json!("begin_upload");
    let upload = call(internal.clone()).await?;
    assert_eq!(upload["started"], true);
    internal["operation"] = json!("finish_upload");
    internal["attachment"] = json!("testtoken");
    // The previously cancelled stay upload is not this internal claim.
    assert_eq!(
        call(internal.clone()).await.unwrap_err().to_string(),
        "artifact_conflict"
    );
    internal["attempt"] = upload["attempt"].clone();
    internal["artifact"] = call(internal.clone()).await?["artifact"].clone();
    for part in ["notice", "image", "text"] {
        internal["part"] = json!(part);
        internal["content_hash"] = digest.clone();
        internal["operation"] = json!("begin_manual");
        let claim = call(internal.clone()).await?;
        assert_eq!(claim["status"], "started");
        let mut finish = internal.clone();
        finish["operation"] = json!("finish_manual");
        finish["delivery_work"] = claim["delivery_work"].clone();
        finish["attempt"] = claim["attempt"].clone();
        finish["outcome"] = json!("sent");
        finish["receipt"] = json!(super::digest(b"test receipt"));
        call(finish).await?;
        assert_eq!(call(internal.clone()).await?["status"], "sent");
    }
    internal["operation"] = json!("open");
    internal["profile"] = json!("silaoshi");
    assert_eq!(call(internal.clone()).await?["work"], opened["work"]);
    let mut revised = internal.clone();
    revised["material"] = json!(super::digest(b"changed photo"));
    let fresh = call(revised).await?;
    assert_ne!(fresh["work"], opened["work"]);
    assert!(fresh["known_attachments"]
        .as_array()
        .unwrap()
        .contains(&json!(super::digest(b"testtoken"))));
    internal["operation"] = json!("manual_context");
    assert!(call(internal.clone()).await.is_err());
    internal["manual"] = json!({"rule":"requested_media","platform":"wecom","chat_type":"group","chat_id":manual_target,"sender_id":"operator","message_id":"fresh","native_message":{"id":Uuid::new_v4(),"text":"模拟索卡","observed":Utc::now().timestamp()}});
    let request = call(internal.clone()).await?;
    internal["evidence"] = request["evidence"].clone();
    internal["evidence_hash"] = request["evidence_hash"].clone();
    internal["operation"] = json!("begin_manual");
    internal["part"] = json!("image");
    assert_eq!(call(internal.clone()).await?["status"], "started");
    assert_eq!(call(internal.clone()).await?["status"], "unknown");
    internal["manual"]["message_id"] = json!("second");
    assert_eq!(call(internal).await?["status"], "started");
    sqlx::query("UPDATE qintopia_agent_os.welcome_cases SET application_id=(SELECT application_id FROM qintopia_agent_os.application_intake_states WHERE binding_id=$1 AND record_ref=$2) WHERE id=$3")
        .bind(binding).bind(record).bind(linked).execute(pool).await?;
    let mut single = staff.clone();
    let message = Uuid::new_v4().to_string();
    single["conversation"] = json!(manual_target);
    single["operation"] = json!("manual_context");
    single["manual"] = json!({"rule":"operations","platform":"wecom","chat_type":"direct","chat_id":"simulated-operator-chat","sender_id":"simulated-operator","message_id":message});
    let raw:Uuid=sqlx::query_scalar("INSERT INTO qintopia_messages.raw_events(event_id,source,subject,received_at,payload,ingress_auth_verified) VALUES($1,'wecom','qintopia.wecom.raw.authenticated',clock_timestamp(),'{}',false) RETURNING id")
        .bind(&message).fetch_one(pool).await?;
    sqlx::query("INSERT INTO qintopia_messages.messages(tenant_id,platform,message_id,event_id,chat_id,chat_type,sender_id,message_kind,text,sent_at,received_at,raw_event_id,raw) VALUES($1,'wecom',$2,$2,'simulated-operator-chat','direct','simulated-operator','text',$3,clock_timestamp(),clock_timestamp(),$4,'{}')")
        .bind(&f.tenant).bind(&message).bind(format!("制作欢迎卡 {record}")).bind(raw).execute(pool).await?;
    assert_eq!(
        call(single.clone()).await.unwrap_err().to_string(),
        "permission_denied"
    );
    sqlx::query("UPDATE qintopia_messages.raw_events SET ingress_auth_verified=true WHERE id=$1")
        .bind(raw)
        .execute(pool)
        .await?;
    let ctx = call(single.clone()).await?;
    let mut native = single.clone();
    native["manual"]["message_id"] = json!(Uuid::new_v4().to_string());
    assert_eq!(
        call(native.clone()).await.unwrap_err().to_string(),
        "permission_denied"
    );
    native["manual"]["native_message"] = json!({"id":Uuid::new_v4(),"text":format!("制作欢迎卡 {record}"),"observed":Utc::now().timestamp()});
    assert_eq!(call(native.clone()).await?["text"], ctx["text"]);
    native["manual"]["platform"] = json!("qiwe");
    assert_eq!(
        call(native.clone()).await.unwrap_err().to_string(),
        "permission_denied"
    );
    native["manual"]["platform"] = json!("wecom");
    native["manual"]["native_message"]["observed"] = json!(1);
    assert_eq!(
        call(native).await.unwrap_err().to_string(),
        "permission_denied"
    );
    assert_eq!(ctx["governed"], false);
    assert_eq!(ctx["text"], json!(format!("制作欢迎卡 {record}")));
    single["evidence"] = ctx["evidence"].clone();
    single["evidence_hash"] = ctx["evidence_hash"].clone();
    single["operation"] = json!("begin_manual");
    single["content_hash"] = digest.clone();
    assert_eq!(
        call(single.clone()).await?["status"],
        "needs_review",
        "image requires notice receipt"
    );
    single["part"] = json!("notice");
    single["content_hash"] = json!(super::digest(b"simulated notice"));
    let notice = call(single.clone()).await?;
    assert_eq!(notice["status"], "started");
    assert_eq!(call(single.clone()).await?["status"], "unknown");
    let mut finish = single.clone();
    finish["operation"] = json!("finish_manual");
    finish["attempt"] = notice["attempt"].clone();
    finish["delivery_work"] = notice["delivery_work"].clone();
    finish["outcome"] = json!("sent");
    finish["receipt"] = json!(super::digest(b"simulated transport receipt"));
    call(finish.clone()).await?;
    call(finish).await?;
    assert_eq!(call(single.clone()).await?["status"], "sent");
    single["part"] = json!("image");
    single["content_hash"] = digest.clone();
    let image = call(single.clone()).await?;
    assert_eq!(image["status"], "started");
    single["part"] = json!("text");
    assert_eq!(
        call(single.clone()).await?["status"],
        "needs_review",
        "unknown image stops the third message"
    );
    let mut old = staff.clone();
    old["conversation"] = json!(manual_target);
    assert_eq!(
        call(old).await?["status"],
        "unknown",
        "another route cannot repeat a submitted image"
    );
    Ok(())
}

#[tokio::test]
#[ignore = "explicit isolated database required"]
async fn shared_profile_ledger_reuses_card_and_fences_parts_after_unknown() -> Result<()> {
    // The fixture can connect only to the explicitly enabled disposable loopback database.
    let f = fixture().await?;
    let pool = &f.welcome.pool;
    let source = f.seed["source"].as_str().unwrap();
    setting(&f, 0, "direct", &["image", "text"], None, 0).await?;
    let binding: Uuid = sqlx::query_scalar("INSERT INTO qintopia_agent_os.business_property_bindings(tenant_key,scope_id,source_instance,property_id) VALUES($1,$2,$3,'fixture-property') RETURNING id")
        .bind(&f.tenant).bind(scope(&f,0)).bind(source).fetch_one(pool).await?;
    let record = "recSharedFixture";
    let optout = "recOptOutFixture";
    let read = f
        .people
        .application_read_open(binding, "resident-application", optout)
        .await?;
    let optout_state = f.people.application_read_save(binding, "resident-application", optout, id(&read["read_token"]),
        &serde_json::from_value(json!({"field_hash":super::digest(b"optout"),"identity_hash":super::digest(b"optout person"),"valid":true,"consent_active":false,"source_version":null}))?).await?;
    let field_hash = super::digest(b"fixture material projection");
    let intake = f
        .people
        .application_read_open(binding, "resident-application", record)
        .await?;
    let saved=f.people.application_read_save(binding,"resident-application",record,id(&intake["read_token"]),
        &serde_json::from_value(json!({"field_hash":field_hash,"identity_hash":super::digest(b"fixture identity"),"valid":true,"consent_active":true,"source_version":null}))?).await?;
    let application = id(&saved["application"]);
    sqlx::query("UPDATE qintopia_agent_os.welcome_applications SET person_id=(SELECT person_id FROM qintopia_agent_os.welcome_cases WHERE id=$2) WHERE id=$1").bind(application).bind(case(&f,0)).execute(pool).await?;
    sqlx::query("UPDATE qintopia_agent_os.welcome_cases SET application_id=$2 WHERE id=$1")
        .bind(case(&f, 0))
        .bind(application)
        .execute(pool)
        .await?;
    let mut r = json!({"operation":"open","profile":"silaoshi","record":record,"template":"fixture-v10",
                          "authorization":{"scope":"assigned_work","owner":"silaoshi"},
                          "material":super::digest(b"fixture material"),"resource":super::digest(b"fixture attachment cell"),"field_hash":field_hash});
    let call = |r: Value| super::shared::fixture_step(pool, &f.tenant, binding, r);
    assert_eq!(
        call(r.clone()).await.unwrap_err().to_string(),
        "scope_unavailable"
    );
    sqlx::query(
        "UPDATE qintopia_agent_os.welcome_sources SET mode='live' WHERE source_instance=$1",
    )
    .bind(source)
    .execute(pool)
    .await?;
    sqlx::query(
        "UPDATE qintopia_agent_os.collaboration_tenants SET mode='live' WHERE tenant_key=$1",
    )
    .bind(&f.tenant)
    .execute(pool)
    .await?;
    // The fixture uses the real ingestion path in its isolated tenant. Model the
    // same two active assignments at the live-mode boundary without network I/O.
    let work_ids: Vec<Uuid> = serde_json::from_value(saved["work_items"].clone())?;
    let optout_work: Vec<Uuid> = serde_json::from_value(optout_state["work_items"].clone())?;
    sqlx::query("UPDATE qintopia_agent_os.work_items SET purpose='application_review',metadata=metadata||'{\"local_only\":false}'::jsonb WHERE id=ANY($1)")
        .bind(&optout_work).execute(pool).await?;
    for who in ["silaoshi", "anan"] {
        let scope_for =
            |operation: &str| call(json!({"operation":operation,"profile":who,"record":optout}));
        assert_eq!(scope_for("notice_assignment").await?["assigned"], true);
        assert_eq!(scope_for("profile_assignment").await?["assigned"], false);
    }
    sqlx::query("UPDATE qintopia_agent_os.work_items SET purpose='application_review', metadata=metadata || '{\"local_only\":false}'::jsonb WHERE id=ANY($1)")
        .bind(&work_ids).execute(pool).await?;
    let assignment = |who: &str, rec: &str| {
        call(json!({"operation":"profile_assignment","profile":who,"record":rec}))
    };
    assert_eq!(assignment("anan", record).await?["assigned"], true);
    assert_eq!(assignment("silaoshi", record).await?["assigned"], true);
    assert_eq!(assignment("anan", "recNeighbour").await?["assigned"], false);
    assert_eq!(assignment("other-agent", record).await?["assigned"], false);
    sqlx::query("UPDATE qintopia_agent_os.work_items SET target_agent='elsewhere' WHERE id=$1")
        .bind(work_ids[0])
        .execute(pool)
        .await?;
    assert_eq!(assignment("anan", record).await?["assigned"], false);
    assert_eq!(assignment("silaoshi", record).await?["assigned"], true);
    sqlx::query("UPDATE qintopia_agent_os.work_items SET target_agent='anan',status='cancelled' WHERE id=$1").bind(work_ids[0]).execute(pool).await?;
    assert_eq!(assignment("anan", record).await?["assigned"], false);
    let mut outside = r.clone();
    outside["profile"] = json!("anan");
    outside["authorization"]["owner"] = json!("anan");
    assert_eq!(
        call(outside).await.unwrap_err().to_string(),
        "permission_denied"
    );
    let registered = json!({"scope":"registered_applications","record":record});
    for (actor, authorization) in [
        ("silaoshi", registered.clone()),
        ("anan", json!({"scope":"assigned_work","owner":"silaoshi"})),
        ("other-agent", json!(null)),
        (
            "other-agent",
            json!({"scope":"assigned_work","owner":"other-agent"}),
        ),
        (
            "other-agent",
            json!({"scope":"registered_applications","record":"recNeighbour"}),
        ),
    ] {
        let mut denied = r.clone();
        denied["profile"] = json!(actor);
        denied["authorization"] = authorization;
        assert_eq!(
            call(denied).await.unwrap_err().to_string(),
            "permission_denied"
        );
    }
    let workflow_request = r.clone();
    // Isolate a different archive cell so the normal cross-profile
    // generation and publication assertions below still use their own card.
    let mut old = r.clone();
    old["resource"] = json!(super::digest(b"replacement photo field"));
    let mut changed = old.clone();
    old["work"] = call(old.clone()).await?["work"].clone();
    old["digest"] = json!(super::digest(b"submitted PNG"));
    old["operation"] = json!("register");
    let original = call(old.clone()).await?["artifact"].clone();
    old["operation"] = json!("begin_upload");
    let issued = call(old.clone()).await?;
    // Rebind the same application before the original host can settle.
    // The previous case is no longer eligible to make any new claim.
    let successor_case:Uuid=sqlx::query_scalar(
        "INSERT INTO qintopia_agent_os.welcome_cases(source_instance,property_id,order_id,stay_id,occupant_id,person_id,identity_link_id,identity_version,application_id,admitted)
         SELECT source_instance,property_id,'new-order','new-stay',occupant_id,person_id,identity_link_id,identity_version,application_id,admitted
         FROM qintopia_agent_os.welcome_cases WHERE id=$1 RETURNING id")
        .bind(case(&f,0)).fetch_one(pool).await?;
    sqlx::query("INSERT INTO qintopia_agent_os.welcome_source_versions(source_instance,property_id,aggregate_type,aggregate_id,revision,projection_hash,projection)
        SELECT v.source_instance,v.property_id,'order','new-order',v.revision,v.projection_hash,
          v.projection || jsonb_build_object('stay','new-stay','order','new-order')
        FROM qintopia_agent_os.welcome_cases c JOIN qintopia_agent_os.welcome_source_versions v
          ON v.source_instance=c.source_instance AND v.property_id=c.property_id AND v.aggregate_id=c.order_id AND v.aggregate_type='order'
        WHERE c.id=$1").bind(case(&f,0)).execute(pool).await?;
    let detach="UPDATE qintopia_agent_os.welcome_cases SET application_id=NULL, manual_hold=true WHERE id=$1";
    sqlx::query(detach).bind(case(&f, 0)).execute(pool).await?;
    let rebound = call(changed.clone()).await?;
    assert_eq!(rebound["work"], old["work"]);
    assert_eq!(rebound["receipt_only"], true);
    changed["material"] = json!(super::digest(b"new photo"));
    changed["template"] = json!("new-template");
    let recovered = call(changed.clone()).await?;
    assert_eq!(recovered["work"], old["work"]);
    assert_eq!(recovered["receipt_only"], true);
    assert_eq!(recovered["attempt"], issued["attempt"]);
    assert_eq!(recovered["receipt_material"], old["material"]);
    assert_eq!(
        recovered["receipt_template_hash"],
        super::digest(b"fixture-v10")
    );
    old["attempt"] = issued["attempt"].clone();
    old["operation"] = json!("finish_upload");
    old["receipt_only"] = json!(true);
    old["attachment"] = json!("submittedToken");
    for (key, bad) in [
        ("attempt", json!(Uuid::new_v4())),
        ("work", json!(Uuid::new_v4())),
        ("material", changed["material"].clone()),
        ("template", changed["template"].clone()),
        ("digest", json!(super::digest(b"other PNG"))),
    ] {
        let mut wrong = old.clone();
        wrong[key] = bad;
        assert!(call(wrong).await.is_err(), "{key}");
    }
    let done = call(old.clone()).await?;
    assert_eq!(done["historical"], true);
    assert_eq!(done["artifact"], original);
    assert_eq!(call(old.clone()).await?, done);
    let inactive:bool=sqlx::query_scalar("SELECT revoked_at IS NOT NULL FROM qintopia_agent_os.welcome_artifact_bindings WHERE artifact_id=$1")
        .bind(id(&original)).fetch_one(pool).await?;
    assert!(inactive);
    let fresh = call(changed.clone()).await?;
    let mut replacement = changed.clone();
    replacement["work"] = fresh["work"].clone();
    replacement["digest"] = json!(super::digest(b"new stay PNG"));
    replacement["operation"] = json!("register");
    let new_card = call(replacement).await?;
    let bound:Uuid=sqlx::query_scalar("SELECT case_id FROM qintopia_agent_os.welcome_artifact_bindings WHERE artifact_id=$1 AND revoked_at IS NULL")
        .bind(id(&new_card["artifact"])).fetch_one(pool).await?;
    assert_eq!(bound, successor_case);
    sqlx::query(detach)
        .bind(successor_case)
        .execute(pool)
        .await?;
    sqlx::query("UPDATE qintopia_agent_os.welcome_cases SET application_id=$1, manual_hold=false WHERE id=$2")
        .bind(application).bind(case(&f,0)).execute(pool).await?;
    let mut restored = workflow_request.clone();
    restored["resource"] = old["resource"].clone();
    let successor = call(restored.clone()).await?;
    assert_ne!(successor["work"], old["work"]);
    assert!(successor["upload_status"].is_null());
    restored["work"] = successor["work"].clone();
    restored["digest"] = old["digest"].clone();
    restored["operation"] = json!("register");
    assert_eq!(call(restored).await?["upload_status"], "prepared");
    assert_eq!(call(old.clone()).await?, done);
    old["operation"] = json!("begin_send");
    old["artifact"] = original;
    old["receipt_only"] = json!(false);
    assert!(call(old).await.is_err());
    let next = call(changed.clone()).await?;
    assert_ne!(next["work"], recovered["work"]);
    assert_eq!(
        next["known_attachments"],
        json!([super::digest(b"submittedToken")])
    );
    changed["work"] = next["work"].clone();
    changed["digest"] = json!(super::digest(b"replacement PNG"));
    changed["operation"] = json!("register");
    assert_eq!(call(changed).await?["upload_status"], "prepared");
    let work = call(r.clone()).await?["work"].clone();
    r["profile"] = json!("other-agent");
    r["authorization"] = registered;
    assert_eq!(call(r.clone()).await?["work"], work);
    r["work"] = work;
    r["digest"] = json!(super::digest(b"fixture PNG bytes"));
    r["operation"] = json!("register");
    let artifact = call(r.clone()).await?["artifact"].clone();
    r["operation"] = json!("begin_upload");
    let (first, second) = tokio::join!(call(r.clone()), call(r.clone()));
    let replies = [first?, second?];
    assert_ne!(replies[0]["started"], replies[1]["started"]);
    let attempt = replies.iter().find(|v| v["started"] == true).unwrap()["attempt"].clone();
    // Changing the work key or switching to the pre-stay archive cannot
    // start a second upload to the same application cell.
    let mut other = workflow_request.clone();
    other["template"] = json!("different-template");
    assert_eq!(
        call(other.clone()).await.unwrap_err().to_string(),
        "source_changed"
    );
    other["internal_only"] = json!(true);
    assert_eq!(call(other).await.unwrap_err().to_string(), "source_changed");
    r["operation"] = json!("cancel_unstarted_upload");
    r["attempt"] = attempt;
    assert_eq!(call(r.clone()).await?["released"], true);
    r["operation"] = json!("begin_upload");
    assert_eq!(call(r.clone()).await?["started"], true);
    r["operation"] = json!("cancel_unstarted_upload");
    assert_eq!(
        call(r.clone()).await.unwrap_err().to_string(),
        "artifact_conflict"
    );
    r["operation"] = json!("finish_upload");
    r["attachment"] = json!("fixtureToken");
    assert_eq!(call(r.clone()).await?["artifact"], artifact);
    r["attachment"] = json!("differentToken");
    assert_eq!(
        call(r.clone()).await.unwrap_err().to_string(),
        "artifact_conflict"
    );
    r["operation"] = json!("begin_send");
    r["artifact"] = artifact;
    r["target"] = json!("building-1");
    r["namespace"] = json!(format!("{source}/qiwe"));
    r["conversation"] = json!("not-the-authorized-group");
    r["part"] = json!("image");
    assert_eq!(
        call(r.clone()).await.unwrap_err().to_string(),
        "approval_required"
    );
    let internal:Uuid=sqlx::query_scalar("INSERT INTO qintopia_agent_os.welcome_targets(source_instance,property_id,kind,display_name,namespace,conversation_ref,enabled) VALUES($1,'fixture-property','internal','模拟内部群',$2,'fixture-internal',true) RETURNING id")
        .bind(source).bind(format!("{source}/qiwe")).fetch_one(pool).await?;
    let mut staff = r.clone();
    staff["conversation"] = json!("fixture-internal");
    staff["target"] = json!("staff");
    staff["profile"] = json!("silaoshi");
    staff["authorization"] = json!({"scope":"assigned_work","owner":"silaoshi"});
    assert_manual_receipts(&f, binding, record, &staff, &r["digest"]).await?;
    assert_eq!(call(staff.clone()).await?["status"], "awaiting_approval");
    for action in ["review", "publish"] {
        sqlx::query("INSERT INTO qintopia_agent_os.welcome_grants(person_id,source_instance,property_id,target_id,action,expires_at,appointed_by) VALUES($1,$2,'fixture-property',$3,$4,now()+interval '1 hour',$1)")
            .bind(f.stewards[0]).bind(source).bind(internal).bind(action).execute(pool).await?;
    }
    assert_eq!(call(staff.clone()).await?["status"], "awaiting_approval");
    let reviewer = super::store::Actor {
        person: f.stewards[0],
        source: source.into(),
        property: "fixture-property".into(),
        expires: Utc::now() + Duration::minutes(5),
    };
    f.welcome
        .approve(
            &reviewer,
            &ReviewRequest {
                operation: Uuid::new_v4(),
                artifact: id(&staff["artifact"]),
                target: internal,
                target_version: 1,
                phase: "internal".into(),
                content_hash: staff["digest"].as_str().unwrap().into(),
            },
        )
        .await?;
    let sent = call(staff.clone()).await?;
    assert_eq!(sent["status"], "started");
    staff["operation"] = json!("finish_send");
    staff["attempt"] = sent["attempt"].clone();
    staff["outcome"] = json!("not_sent");
    assert_eq!(call(staff.clone()).await?["status"], "retryable");
    // Work left over from an earlier live executor must be reconciled at cutover.
    sqlx::query(
        "UPDATE qintopia_agent_os.welcome_actions SET execution_epoch=0 WHERE target_id=$1",
    )
    .bind(internal)
    .execute(pool)
    .await?;
    staff["operation"] = json!("begin_send");
    assert_eq!(call(staff).await?["status"], "needs_review");
    r["conversation"] = json!("synthetic-building-0");
    let started = call(r.clone()).await?;
    assert_eq!(started["status"], "started");
    assert_eq!(call(r.clone()).await?["status"], "unknown");
    r["operation"] = json!("finish_send");
    r["attempt"] = started["attempt"].clone();
    r["outcome"] = json!("unknown");
    assert_eq!(call(r.clone()).await?["status"], "unknown");
    r["operation"] = json!("begin_send");
    assert_eq!(call(r.clone()).await?["status"], "unknown");
    r["part"] = json!("text");
    let text = call(r.clone()).await?;
    assert_eq!(text["status"], "started");
    assert!(text["text"].as_str().unwrap().contains("欢迎"));
    r["operation"] = json!("finish_send");
    r["attempt"] = text["attempt"].clone();
    r["outcome"] = json!("sent");
    r["receipt"] = json!(super::digest(b"fixture receipt"));
    let final_text_receipt = r.clone();
    r["attempt"] = started["attempt"].clone();
    r["part"] = json!("image");
    assert_eq!(call(r.clone()).await?["status"], "succeeded");
    r["material"] = json!(super::digest(b"new version"));
    r["operation"] = json!("open");
    let revised = call(r.clone()).await?;
    let known = revised["known_attachments"].as_array().unwrap();
    assert_eq!(known.len(), 2);
    for token in ["fixtureToken", "testtoken"] {
        assert!(known.contains(&json!(super::digest(token.as_bytes()))));
    }
    let mut other_cell = r.clone();
    other_cell["resource"] = json!(super::digest(b"separate cell"));
    assert_eq!(call(other_cell).await?["known_attachments"], json!([]));
    r["work"] = revised["work"].clone();
    r["operation"] = json!("register");
    r["digest"] = json!(super::digest(b"new picture"));
    r["attachment"] = json!("newToken");
    r["artifact"] = call(r.clone()).await?["artifact"].clone();
    r["operation"] = json!("finish_upload");
    call(r.clone()).await?;
    r["operation"] = json!("begin_send");
    assert_eq!(call(r.clone()).await?["status"], "needs_review");
    r = final_text_receipt;
    check_workflow_reassignment(&f, binding, work_ids[1], workflow_request).await?;
    sqlx::query(
        "UPDATE qintopia_agent_os.welcome_applications SET consent_active=false WHERE id=$1",
    )
    .bind(application)
    .execute(pool)
    .await?;
    assert_eq!(call(r.clone()).await?["status"], "succeeded");
    r["operation"] = json!("open");
    assert_eq!(
        call(r.clone()).await.unwrap_err().to_string(),
        "case_not_ready"
    );
    Ok(())
}

async fn check_workflow_reassignment(
    fixture: &Fixture,
    binding: Uuid,
    assigned_work: Uuid,
    mut request: Value,
) -> Result<()> {
    let pool = &fixture.welcome.pool;
    let call = |r| super::shared::fixture_step(pool, &fixture.tenant, binding, r);
    request["profile"] = json!("intake-workflow");
    request["material"] = json!(super::digest(b"workflow material"));
    let opened = call(request.clone()).await?;
    let actor: String =
        sqlx::query_scalar("SELECT requester_agent FROM qintopia_agent_os.work_items WHERE id=$1")
            .bind(id(&opened["work"]))
            .fetch_one(pool)
            .await?;
    assert_eq!(actor, "intake-workflow");

    // The host has already checked the represented owner's assignment before reading the source.
    let preflight = call(
        json!({"operation":"profile_assignment","profile":"silaoshi","record":request["record"]}),
    )
    .await?;
    assert_eq!(preflight["assigned"], true);
    let mut reassignment = pool.begin().await?;
    sqlx::query("UPDATE qintopia_agent_os.work_items SET target_agent='reassigned' WHERE id=$1")
        .bind(assigned_work)
        .execute(&mut *reassignment)
        .await?;
    let holder: i32 = sqlx::query_scalar("SELECT pg_backend_pid()")
        .fetch_one(&mut *reassignment)
        .await?;
    let commit_when_blocked = async {
        tokio::time::timeout(std::time::Duration::from_secs(10), async {
            loop {
                let blocked: bool = sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE datname=current_database() AND $1=ANY(pg_blocking_pids(pid)))")
                    .bind(holder).fetch_one(pool).await?;
                if blocked {
                    return Ok::<_, sqlx::Error>(());
                }
                tokio::task::yield_now().await;
            }
        }).await??;
        reassignment.commit().await?;
        Ok::<_, anyhow::Error>(())
    };
    request["material"] = json!(super::digest(b"changed workflow material"));
    let (recheck, committed) = tokio::join!(call(request), commit_when_blocked);
    committed?;
    assert_eq!(recheck.unwrap_err().to_string(), "permission_denied");
    let count: i64 = sqlx::query_scalar("SELECT count(*) FROM qintopia_agent_os.work_items WHERE requester_agent='intake-workflow' AND idempotency_key LIKE $1")
        .bind(format!("shared-welcome-card/{}/%", case(fixture, 0))).fetch_one(pool).await?;
    assert_eq!(
        count, 1,
        "the reassigned application must not create another work item"
    );
    Ok(())
}
