//! Exercise the real broker parser, verified raw events and an owned temporary DB.
use super::*;
use crate::person_collaboration::{
    foundation_consumer_tests::{find, fixture},
    foundation_server::{broker_invoke, parse_broker_request},
    store::StoreMode,
};
const GATEWAY: &str = "synthetic-qiwe-one";
const OWNER: &str = "sim-owner";
const PEER: &str = "sim-peer";

struct Scenario {
    store: Store,
    operator: Actor,
    person: Uuid,
    colleague: Uuid,
    appointment: Uuid,
}

impl Scenario {
    async fn new() -> Result<Self> {
        let (store, operator, state) = fixture().await?;
        let root = find(&state, "scopes", "秦托邦");
        let people:Vec<Uuid>=sqlx::query_scalar("SELECT person_id FROM qintopia_identity.source_identity_links
            WHERE namespace=$1 AND source_ref IN ('fixture-person-1','fixture-person-2') ORDER BY source_ref")
            .bind(&store.tenant).fetch_all(&store.pool).await?;
        let appointment = sqlx::query_scalar(
            "INSERT INTO qintopia_agent_os.collaboration_appointments
            (tenant_key,person_id,role_id,scope_id) VALUES($1,$2,$3,$4) RETURNING id",
        )
        .bind(&store.tenant)
        .bind(people[0])
        .bind(find(&state, "roles", "社区负责人"))
        .bind(root)
        .fetch_one(&store.pool)
        .await?;
        sqlx::query(
            "UPDATE qintopia_identity.person_identity_gateways SET scope_id=$2
            WHERE tenant_key=$1 AND gateway_key=$3",
        )
        .bind(&store.tenant)
        .bind(root)
        .bind(GATEWAY)
        .execute(&store.pool)
        .await?;
        for (i, name) in [("一栋", "AI 群"), ("二栋", "在地群")] {
            sqlx::query(
                "UPDATE qintopia_messages.conversations c SET platform='qiwe',display_name=$3
                FROM qintopia_agent_os.collaboration_scope_bindings b
                WHERE c.id=b.conversation_id AND b.tenant_key=$1 AND b.scope_id=$2",
            )
            .bind(&store.tenant)
            .bind(find(&state, "scopes", i))
            .bind(name)
            .execute(&store.pool)
            .await?;
        }
        Ok(Self {
            store,
            operator,
            person: people[0],
            colleague: people[1],
            appointment,
        })
    }

    async fn message(&self, sender: &str, text: &str) -> Result<String> {
        let event = Uuid::new_v4().to_string();
        let sent = Utc::now();
        let payload = json!({"data":{"cmd":15000,"timestamp":sent.timestamp(),"senderId":sender,"userId":"sim-receiver",
            "guid":"sim-device","fromRoomId":0,"msgUniqueIdentifier":event,
            "msgData":{"content":text},"senderName":"相同昵称","msgType":2}});
        let raw:Uuid=sqlx::query_scalar("INSERT INTO qintopia_messages.raw_events
            (event_id,source,subject,received_at,payload,ingress_auth_verified)
            VALUES($1,'qiwe','qintopia.qiwe.raw.authenticated',clock_timestamp(),$2,true) RETURNING id")
            .bind(&event).bind(payload).fetch_one(&self.store.pool).await?;
        sqlx::query("INSERT INTO qintopia_messages.messages
           (tenant_id,platform,message_id,event_id,chat_id,chat_type,sender_id,message_kind,text,sent_at,received_at,raw_event_id)
           VALUES($1,'qiwe',$2,$2,$3,'direct',$3,'text',$4,$6,clock_timestamp(),$5)")
            .bind(&self.store.tenant).bind(&event).bind(sender).bind(text).bind(raw).bind(sent)
            .execute(&self.store.pool).await?;
        Ok(event)
    }

    async fn call(&self, sender: &str, event: &str, tool: &str, args: Value) -> Result<Value> {
        self.invoke(sender, event, tool, args, "person_foundation_tool")
            .await
    }

    async fn invoke(
        &self,
        sender: &str,
        event: &str,
        tool: &str,
        args: Value,
        operation: &str,
    ) -> Result<Value> {
        let payload = json!({"operation":operation,"schema_version":1,"agent":"erhua",
            "tool":tool,"arguments":args,"token":"fixture","trusted_context":{
                "platform":"qiwe","chat_type":"direct","chat_id":sender,"sender_id":sender,
                "message_id":event,"gateway_id":GATEWAY}});
        broker_invoke(
            &self.store,
            GATEWAY,
            "erhua",
            parse_broker_request(&serde_json::to_vec(&payload)?)?,
        )
        .await
    }

    async fn ask(&self, sender: &str, tool: &str, args: Value) -> Result<Value> {
        self.call(
            sender,
            &self.message(sender, "模拟当前私聊").await?,
            tool,
            args,
        )
        .await
    }

    async fn confirm(&self, sender: &str, tool: &str, p: &Value) -> Result<Value> {
        let event = self
            .message(sender, p["reply"].as_str().context("missing_reply")?)
            .await?;
        self.call(sender, &event, tool, json!({"action":"check_reply"}))
            .await
    }

    async fn review(&self, request: Uuid, owner: bool) -> Result<Review> {
        Ok(Review {
            operation_id: Uuid::new_v4(),
            request,
            verification_ref: Uuid::new_v4(),
            expected_version: sqlx::query_scalar(
                "SELECT version FROM qintopia_agent_os.collaboration_tenants
                WHERE tenant_key=$1",
            )
            .bind(&self.store.tenant)
            .fetch_one(&self.store.pool)
            .await?,
            person: Some(if owner { self.person } else { self.colleague }),
            appointment: owner.then_some(self.appointment),
            revoke: false,
        })
    }

    async fn enroll(&self, sender: &str, owner: bool) -> Result<Uuid> {
        let before = self.ask(sender, QUERY, json!({"view":"self"})).await?;
        let preview = self
            .ask(
                sender,
                REQUEST,
                json!({"action":if owner{"request_owner"}else{"request_access"}}),
            )
            .await?;
        let pending = self.confirm(sender, REQUEST, &preview).await?;
        assert_eq!(pending["status"], "pending_independent_review");
        let request = serde_json::from_value(pending["application"].clone())?;
        let review = self.review(request, owner).await?;
        let simulated = self
            .store
            .review_entry(&self.operator, &review, false, GATEWAY, &source_hash()?)
            .await?;
        assert_eq!(simulated["applied"], false);
        let during = self.ask(sender, QUERY, json!({"view":"self"})).await?;
        assert_eq!(during["identity_verified"], before["identity_verified"]);
        assert_eq!(during["role"], "resident");
        assert_eq!(during["pending"], true);
        let applied = self
            .store
            .review_entry(&self.operator, &review, true, GATEWAY, &source_hash()?)
            .await?;
        assert_eq!(applied["applied"], true);
        Ok(request)
    }
}

fn enable_fixture() {
    // These gates belong only to the disposable test process. No production enable flag.
    env::set_var("QINTOPIA_ERHUA_PRIVATE_MANAGEMENT", "1");
    env::set_var("QINTOPIA_ERHUA_MANAGEMENT_TOOLS", ALL.join(","));
    env::set_var(
        "QINTOPIA_ERHUA_MANAGEMENT_SOURCE_SHA256",
        digest(b"sim-device\nsim-receiver"),
    );
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn private_delegation_rechecks_every_receipt() -> Result<()> {
    enable_fixture();
    let s = Scenario::new().await?;
    let me = json!({"view":"self"});
    let groups = json!({"view":"groups"});
    let unbound = s.ask(OWNER, QUERY, me.clone()).await?;
    assert_eq!(unbound["identity_verified"], false);
    assert!(s.ask(OWNER, QUERY, groups.clone()).await.is_err());
    s.enroll(OWNER, true).await?;
    assert_eq!(s.ask(OWNER, QUERY, me.clone()).await?["role"], "owner");
    assert_eq!(
        s.ask(OWNER, QUERY, groups.clone()).await?["groups"]
            .as_array()
            .unwrap()
            .len(),
        2
    );
    let peer = s.enroll(PEER, false).await?;
    assert_eq!(
        s.ask(PEER, QUERY, groups.clone()).await?["groups"],
        json!([])
    );
    assert!(s
        .ask(PEER, QUERY, json!({"view":"applications"}))
        .await
        .is_err());
    let grant = json!({"action":"grant","application":peer,"group":"AI 群",
            "capability":"broadcast_plan","permissions":["view","pause","change_time"],"duration_days":30});
    assert!(s.ask(PEER, PREPARE, grant.clone()).await.is_err());
    let original = s.message(OWNER, "模拟委派").await?;
    let preview = s.call(OWNER, &original, PREPARE, grant.clone()).await?;
    let repeat = s.call(OWNER, &original, PREPARE, grant.clone()).await?;
    assert_eq!(preview, repeat);
    let mut changed = grant.clone();
    changed["duration_days"] = json!(1);
    assert!(s.call(OWNER, &original, PREPARE, changed).await.is_err());
    let lookup = json!({"view":"receipt","receipt":preview["receipt"]});
    assert_eq!(
        s.ask(OWNER, QUERY, lookup.clone()).await?["status"],
        "not_confirmed"
    );
    assert!(s.confirm(PEER, PREPARE, &preview).await.is_err());
    let reply = preview["reply"].as_str().unwrap();
    let wrong = s.message(OWNER, &format!("不要{reply}")).await?;
    assert!(s
        .call(OWNER, &wrong, PREPARE, json!({"action":"check_reply"}))
        .await
        .is_err());
    let event = s.message(OWNER, reply).await?;
    let confirm = json!({"action":"check_reply"});
    let (a, b) = tokio::join!(
        s.call(OWNER, &event, PREPARE, confirm.clone()),
        s.call(OWNER, &event, PREPARE, confirm.clone())
    );
    let (first, again) = (a?, b?);
    assert_eq!(first["grant"], again["grant"]);
    let replay = s.call(OWNER, &original, PREPARE, grant.clone()).await?;
    assert_eq!(replay["historical_receipt"], true);
    assert_eq!(replay["grant"], first["grant"]);
    assert_ne!(first["historical_receipt"], again["historical_receipt"]);
    let saved = s.ask(OWNER, QUERY, lookup.clone()).await?;
    assert_eq!(saved["grant"], first["grant"]);
    assert_eq!(saved["historical_receipt"], true);
    assert!(s.ask(PEER, QUERY, lookup).await.is_err());
    assert!(s.confirm(OWNER, PREPARE, &preview).await.is_err());
    let allowed = s.ask(PEER, QUERY, groups.clone()).await?;
    assert_eq!(allowed["groups"].as_array().unwrap().len(), 1);
    assert!(!allowed.to_string().contains("在地群"));
    let view = json!({"view":"plan","group":"AI 群"});
    assert!(s
        .ask(PEER, QUERY, json!({"view":"plan","group":"在地群"}))
        .await
        .is_err());
    let time = json!({"action":"plan","group":"AI 群","operation":"change_time","time":"09:10"});
    let preview = s.ask(PEER, PREPARE, time).await?;
    assert_eq!(
        s.ask(PEER, QUERY, view.clone()).await?["plan"]["time"],
        "08:00"
    );
    let edited = s.confirm(PEER, PREPARE, &preview).await?;
    assert_eq!(edited["plan"]["time"], "09:10");
    let lookup = json!({"view":"receipt","receipt":edited["receipt"]});
    assert_eq!(
        s.ask(PEER, QUERY, lookup.clone()).await?["plan"],
        edited["plan"]
    );
    let pause = json!({"action":"plan","group":"AI 群","operation":"pause"});
    let old = s.ask(PEER, PREPARE, pause.clone()).await?;
    let revoke = s
        .ask(
            OWNER,
            PREPARE,
            json!({"action":"revoke","grant":first["grant"]["id"]}),
        )
        .await?;
    assert_eq!(
        s.confirm(OWNER, PREPARE, &revoke).await?["status"],
        "revoked"
    );
    assert!(s.confirm(PEER, PREPARE, &old).await.is_err());
    assert!(s.ask(PEER, QUERY, lookup).await.is_err());
    assert!(s.ask(PEER, PREPARE, pause).await.is_err());
    assert_eq!(s.ask(PEER, QUERY, groups).await?["groups"], json!([]));
    assert_eq!(
        s.ask(OWNER, QUERY, view).await?["plan"],
        json!({"version":2,"time":"09:10","paused":false})
    );
    assert_eq!(
        s.ask(OWNER, QUERY, json!({"view":"plan","group":"在地群"}))
            .await?["plan"]["time"],
        "08:00"
    );
    Ok(())
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn evidence_is_not_a_display_name_or_a_model_argument() -> Result<()> {
    enable_fixture();
    let s = Scenario::new().await?;
    let event = s.message(OWNER, "模拟").await?;
    let me = json!({"view":"self"});
    for (path, bad) in [
        ("guid", "other-device"),
        ("msgType", "20"),
        ("timestamp", "1"),
        ("receiverId", "another-account"),
        ("userId", "other-account"),
        ("senderId", "same-nickname"),
        ("fromRoomId", "a-group"),
        ("msgUniqueIdentifier", "other-message"),
        ("cmd", "15500"),
    ] {
        let raw: Value = sqlx::query_scalar(
            "SELECT payload FROM qintopia_messages.raw_events WHERE event_id=$1",
        )
        .bind(&event)
        .fetch_one(&s.store.pool)
        .await?;
        let mut tampered = raw.clone();
        tampered["data"][path] = json!(bad);
        sqlx::query("UPDATE qintopia_messages.raw_events SET payload=$1 WHERE event_id=$2")
            .bind(tampered)
            .bind(&event)
            .execute(&s.store.pool)
            .await?;
        assert!(s.call(OWNER, &event, QUERY, me.clone()).await.is_err());
        sqlx::query("UPDATE qintopia_messages.raw_events SET payload=$1 WHERE event_id=$2")
            .bind(raw)
            .bind(&event)
            .execute(&s.store.pool)
            .await?;
    }
    sqlx::query(
        "UPDATE qintopia_messages.raw_events SET ingress_auth_verified=false WHERE event_id=$1",
    )
    .bind(&event)
    .execute(&s.store.pool)
    .await?;
    assert!(s.call(OWNER, &event, QUERY, me.clone()).await.is_err());
    for fake in [
        json!({"action":"request_owner","person":"spoof"}),
        json!({"action":"check_reply","approved":true}),
        json!({"action":"request_access","endpoint":"http://example.invalid"}),
    ] {
        assert!(s.ask(OWNER, REQUEST, fake).await.is_err());
    }
    let preview = s
        .ask(OWNER, REQUEST, json!({"action":"request_owner"}))
        .await?;
    assert!(s.confirm("imitator", REQUEST, &preview).await.is_err());
    let request = s.confirm(OWNER, REQUEST, &preview).await?;
    let mut review = s
        .review(
            serde_json::from_value(request["application"].clone())?,
            true,
        )
        .await?;
    review.person = Some(s.operator.person_ref());
    assert!(s
        .store
        .review_entry(&s.operator, &review, true, GATEWAY, &source_hash()?)
        .await
        .is_err());
    assert_eq!(s.ask(OWNER, QUERY, me.clone()).await?["role"], "resident");
    sqlx::query(
        "UPDATE qintopia_identity.person_identity_gateways SET account_kind='shared'
        WHERE tenant_key=$1 AND gateway_key=$2",
    )
    .bind(&s.store.tenant)
    .bind(GATEWAY)
    .execute(&s.store.pool)
    .await?;
    assert!(s.ask(OWNER, QUERY, me).await.is_err());
    Ok(())
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn appointments_bindings_terms_and_real_mode_boundaries() -> Result<()> {
    enable_fixture();
    let mut s = Scenario::new().await?;
    s.enroll(OWNER, true).await?;
    let peer = s.enroll(PEER, false).await?;
    let q = json!({"view":"groups"});
    let delegate = json!({"action":"grant","application":peer,"group":"AI 群","capability":"group_operations",
        "permissions":["view","history"]});
    for bad in [
        json!(["publish"]),
        json!(["manage"]),
        json!(["pause"]),
        json!(["view", "view"]),
    ] {
        let mut grant = delegate.clone();
        grant["permissions"] = bad;
        assert!(s.ask(OWNER, PREPARE, grant).await.is_err());
    }
    let preview = s.ask(OWNER, PREPARE, delegate.clone()).await?;
    sqlx::query(
        "UPDATE qintopia_agent_os.agent_management_proposals SET expires_at=clock_timestamp()
        WHERE tenant_key=$1 AND result IS NULL",
    )
    .bind(&s.store.tenant)
    .execute(&s.store.pool)
    .await?;
    assert!(s.confirm(OWNER, PREPARE, &preview).await.is_err());
    let preview = s.ask(OWNER, PREPARE, delegate.clone()).await?;
    let g = s.confirm(OWNER, PREPARE, &preview).await?;
    assert!(g["grant"]["expires"].is_null());
    assert_eq!(
        s.ask(PEER, QUERY, json!({"view":"self"})).await?["role"],
        "group_admin"
    );
    assert!(s
        .ask(PEER, QUERY, json!({"view":"plan","group":"AI 群"}))
        .await
        .is_err());
    assert_eq!(
        s.ask(PEER, QUERY, json!({"view":"history","group":"AI 群"}))
            .await?["last_management_change"]["status"],
        "granted"
    );
    sqlx::query(
        "UPDATE qintopia_agent_os.agent_management_grants SET expires_at=clock_timestamp()
        WHERE tenant_key=$1",
    )
    .bind(&s.store.tenant)
    .execute(&s.store.pool)
    .await?;
    assert_eq!(s.ask(PEER, QUERY, q.clone()).await?["groups"], json!([]));
    sqlx::query(
        "UPDATE qintopia_messages.conversations SET display_name='AI 群'
        WHERE tenant_id=$1 AND platform='qiwe'",
    )
    .bind(&s.store.tenant)
    .execute(&s.store.pool)
    .await?;
    assert_eq!(
        s.ask(OWNER, PREPARE, delegate.clone())
            .await
            .unwrap_err()
            .to_string(),
        "management_group_ambiguous"
    );
    let mut named = delegate;
    let choices = s.ask(OWNER, QUERY, q.clone()).await?;
    assert_ne!(choices["groups"][0]["scope"], choices["groups"][1]["scope"]);
    named["group"] = choices["groups"][0]["choice"].clone();
    let preview = s.ask(OWNER, PREPARE, named.clone()).await?;
    s.confirm(OWNER, PREPARE, &preview).await?;
    assert_eq!(
        s.ask(PEER, QUERY, q.clone()).await?["groups"]
            .as_array()
            .unwrap()
            .len(),
        1
    );
    sqlx::query(
        "UPDATE qintopia_agent_os.collaboration_scope_bindings SET version=version+1
        WHERE tenant_key=$1",
    )
    .bind(&s.store.tenant)
    .execute(&s.store.pool)
    .await?;
    assert_eq!(s.ask(PEER, QUERY, q.clone()).await?["groups"], json!([]));
    assert!(s.ask(OWNER, PREPARE, named).await.is_err());
    assert!(s
        .ask(
            OWNER,
            QUERY,
            json!({"view":"receipt","receipt":g["receipt"]})
        )
        .await
        .is_err());
    // Same disposable instance, production policy gates. No live connection.
    sqlx::query(
        "UPDATE qintopia_agent_os.collaboration_tenants SET mode='live' WHERE tenant_key=$1",
    )
    .bind(&s.store.tenant)
    .execute(&s.store.pool)
    .await?;
    s.store.mode = StoreMode::Live;
    assert_eq!(
        s.ask(OWNER, QUERY, json!({"view":"plan","group":"AI 群"}))
            .await
            .unwrap_err()
            .to_string(),
        "management_not_supported"
    );
    assert!(!s
        .ask(OWNER, QUERY, q.clone())
        .await?
        .to_string()
        .contains("broadcast_plan"));
    sqlx::query(
        "UPDATE qintopia_agent_os.collaboration_appointments SET status='revoked' WHERE id=$1",
    )
    .bind(s.appointment)
    .execute(&s.store.pool)
    .await?;
    assert!(s.ask(OWNER, QUERY, q).await.is_err());
    let ended = s.ask(OWNER, QUERY, json!({"view":"self"})).await?;
    assert_eq!(ended["role"], "resident");
    assert_eq!(ended["pending"], false);
    Ok(())
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn a_verified_personal_link_can_reapply_but_never_self_grant() -> Result<()> {
    enable_fixture();
    let s = Scenario::new().await?;
    s.enroll(OWNER, true).await?;
    let request = s.enroll(PEER, false).await?;
    let mut revoke = s.review(request, false).await?;
    revoke.person = None;
    revoke.revoke = true;
    let source = source_hash()?;
    let apply = || {
        s.store
            .review_entry(&s.operator, &revoke, true, GATEWAY, &source)
    };
    assert_eq!(apply().await?["applied"], true);
    assert_eq!(apply().await?["replayed"], true);
    let status = s.ask(PEER, QUERY, json!({"view":"self"})).await?;
    assert_eq!(status["identity_verified"], true);
    assert_eq!(status["role"], "resident");
    assert!(s.ask(PEER, QUERY, json!({"view":"groups"})).await.is_err());
    let request_owner = s
        .ask(PEER, REQUEST, json!({"action":"request_owner"}))
        .await?;
    assert_eq!(
        request_owner["preview"]["after"]["state"],
        "pending_independent_review"
    );
    let p = s
        .ask(PEER, REQUEST, json!({"action":"request_access"}))
        .await?;
    assert_eq!(p["preview"]["after"]["state"], "awaiting_owner_grant");
    let receipt = s.confirm(PEER, REQUEST, &p).await?;
    assert_eq!(receipt["status"], "awaiting_owner_grant");
    assert_ne!(receipt["application"], json!(request));
    assert_eq!(
        s.ask(PEER, QUERY, json!({"view":"groups"})).await?["groups"],
        json!([])
    );
    assert!(s.confirm(PEER, REQUEST, &request_owner).await.is_err());
    let candidates = s.ask(OWNER, QUERY, json!({"view":"applications"})).await?;
    assert_eq!(
        candidates["applications"][0]["application"],
        receipt["application"]
    );
    Ok(())
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn replacement_owner_cannot_recover_an_old_private_receipt() -> Result<()> {
    enable_fixture();
    let s = Scenario::new().await?;
    let owner = s.enroll(OWNER, true).await?;
    let peer = s.enroll(PEER, false).await?;
    let action = json!({"action":"grant","application":peer,"group":"AI 群","capability":"group_operations","permissions":["view"]});
    let p = s.ask(OWNER, PREPARE, action.clone()).await?;
    let old = s.confirm(OWNER, PREPARE, &p).await?;
    let stale = s.ask(OWNER, PREPARE, action.clone()).await?;
    let mut revoke = s.review(owner, true).await?;
    revoke.revoke = true;
    revoke.appointment = None;
    revoke.person = None;
    s.store
        .review_entry(&s.operator, &revoke, true, GATEWAY, &source_hash()?)
        .await?;
    assert_ne!(s.enroll(OWNER, true).await?, owner);
    assert!(s
        .ask(
            OWNER,
            QUERY,
            json!({"view":"receipt","receipt":old["receipt"]})
        )
        .await
        .is_err());
    assert!(s.confirm(OWNER, PREPARE, &stale).await.is_err());
    let groups = json!({"view":"groups"});
    assert_eq!(
        s.ask(PEER, QUERY, groups.clone()).await?["groups"],
        json!([])
    );
    let new = s.ask(OWNER, PREPARE, action).await?;
    sqlx::query("INSERT INTO qintopia_agent_os.collaboration_ledger
        (tenant_key,kind,object_ref,label,description,status)
        SELECT tenant_id,'group',id::text,'模拟群','模拟停用','retired' FROM qintopia_messages.conversations
        WHERE tenant_id=$1 AND display_name='AI 群' ON CONFLICT(tenant_key,kind,object_ref) DO UPDATE SET status='retired'")
        .bind(&s.store.tenant).execute(&s.store.pool).await?;
    assert!(s.confirm(OWNER, PREPARE, &new).await.is_err());
    let visible = s.ask(OWNER, QUERY, groups.clone()).await?;
    assert_eq!(visible["groups"].as_array().unwrap().len(), 1);
    assert_eq!(visible["groups"][0]["name"], "在地群");
    sqlx::query(
        "INSERT INTO qintopia_agent_os.collaboration_ledger
        (tenant_key,kind,object_ref,label,description,status)
        VALUES ($1,'agent','erhua','二花','模拟停用','retired')
        ON CONFLICT(tenant_key,kind,object_ref) DO UPDATE SET status='retired'",
    )
    .bind(&s.store.tenant)
    .execute(&s.store.pool)
    .await?;
    assert!(s.ask(OWNER, QUERY, groups).await.is_err());
    Ok(())
}

// Both isolated tests temporarily change the same capability registration.
static REGISTRATION: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());
mod delegation;
mod socket;
