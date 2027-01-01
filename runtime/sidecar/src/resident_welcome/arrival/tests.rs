use super::{approve, artifacts, assign, case, fixture, id, scope, setting, target, Fixture};
use crate::{
    person_collaboration::authorize_current,
    resident_welcome::{
        arrival::fixture_request,
        digest,
        protocol::VerifiedEvent,
        state::{Snapshot, StayState},
    },
};
use anyhow::{ensure, Result};
use chrono::{Duration, Utc};
use serde_json::{json, Value};
use sqlx::Row;
use uuid::Uuid;

#[path = "scenarios.rs"]
mod scenarios;
#[path = "takeover_tests.rs"]
mod takeover_tests;

async fn request(f: &Fixture, n: usize, mut value: Value) -> Result<Value> {
    value["profile"] = json!("erhua");
    value["case_ref"] = json!(case(f, n));
    fixture_request(&f.welcome.pool, &f.tenant, "synthetic", value).await
}
async fn context(f: &Fixture, n: usize) -> Result<Value> {
    request(f, n, json!({"operation":"context"})).await
}

async fn event(
    f: &Fixture,
    n: usize,
    kind: &str,
    origin: &str,
    state: StayState,
    building: Option<&str>,
) -> Result<()> {
    let raw:Value=sqlx::query_scalar("SELECT v.projection FROM qintopia_agent_os.welcome_cases c JOIN qintopia_agent_os.welcome_source_versions v ON v.source_instance=c.source_instance AND v.property_id=c.property_id AND v.aggregate_type='order' AND v.aggregate_id=c.order_id WHERE c.id=$1")
        .bind(case(f,n)).fetch_one(&f.welcome.pool).await?;
    let mut snapshot: Snapshot = serde_json::from_value(raw)?;
    snapshot.revision = (snapshot.revision.parse::<u64>()? + 1).to_string();
    snapshot.state = state;
    snapshot.arrival_date = Some(Utc::now().date_naive() + Duration::days(2));
    if snapshot.state == StayState::InHouse {
        snapshot.business_date = snapshot.arrival_date.unwrap();
    }
    snapshot.observed_at = Utc::now();
    if let Some(building) = building {
        snapshot.building = building.into();
    }
    submit_observed(f, kind, origin, &snapshot, None).await
}

async fn submit_observed(
    f: &Fixture,
    kind: &str,
    origin: &str,
    snapshot: &Snapshot,
    event_revision: Option<&str>,
) -> Result<()> {
    let envelope = json!({"schema_version":"pms.events.v1","event_id":format!("arrival-{}",Uuid::new_v4()),
        "source_instance":snapshot.source,"property_id":snapshot.property,"event_type":kind,"aggregate_type":"order",
        "aggregate_id":snapshot.order,"aggregate_revision":event_revision.unwrap_or(&snapshot.revision),"recorded_at":Utc::now(),"effective_at":null,
        "source_fact_ref":"simulated-allocation","publish_seq":snapshot.revision,"refs":{"order_id":snapshot.order,"stay_id":snapshot.stay},"origin":origin});
    let verified = VerifiedEvent::from_feed(
        &serde_json::to_vec(&envelope)?,
        &snapshot.source,
        &snapshot.property,
    )?;
    let ack = f.welcome.accept(&verified).await?;
    let claim = f
        .welcome
        .claim(&snapshot.source, &snapshot.property, Uuid::new_v4())
        .await?
        .unwrap();
    f.welcome.consume_snapshot(&claim, snapshot).await?;
    assert_eq!(
        f.welcome.accept(&verified).await?.receipt_id,
        ack.receipt_id
    );
    Ok(())
}

fn verification_fields(record: &str) -> Value {
    let mut fields = json!({"name":"模拟登记名","nickname":format!("模拟{record}"),"phone":"13800138000","consent":true});
    if record == "recArrival1" {
        fields["interests"] = json!("阅读。".repeat(500));
        fields["occupation"] = json!("绘画。".repeat(500));
    }
    fields
}

fn application_hash(record: &str) -> String {
    digest(
        &serde_json::to_vec(&json!({"fields":verification_fields(record),
        "valid":true,"consent_active":true}))
        .unwrap(),
    )
}

async fn configured(admit: bool) -> Result<Fixture> {
    let f = fixture().await?;
    sqlx::query("UPDATE qintopia_agent_os.capabilities SET enabled=true,allowed_callers=ARRAY['erhua'] WHERE capability_key='resident_arrival.forward'")
        .execute(&f.welcome.pool).await?;
    sqlx::query("UPDATE qintopia_agent_os.collaboration_local_executors SET available=false WHERE tenant_key=$1 AND agent_key<>'erhua'")
        .bind(&f.tenant).execute(&f.welcome.pool).await?;
    for n in 0..2 {
        let mut tx = f.welcome.pool.begin().await?;
        let rules = authorize_current(
            &mut tx,
            &f.tenant,
            f.stewards[n],
            scope(&f, n),
            "erhua",
            "community_service",
            "change_rules",
        )
        .await?;
        sqlx::query("INSERT INTO qintopia_agent_os.resident_arrival_routes(target_id,tenant_key,profile,authority_person,authority_grant,resource_ref,resource_sha256,enabled,activated_at) VALUES($1,$2,'erhua',$3,$4,'synthetic-application-base',$5,true,clock_timestamp()-interval '1 minute')")
            .bind(target(&f,n)).bind(&f.tenant).bind(f.stewards[n]).bind(rules.grant_id).bind("2".repeat(64)).execute(&mut *tx).await?;
        let record = format!("recArrival{n}");
        sqlx::query("UPDATE qintopia_agent_os.welcome_applications a SET record_ref=$2,field_hash=$3 FROM qintopia_agent_os.welcome_cases c WHERE c.id=$1 AND a.id=c.application_id")
            .bind(case(&f,n)).bind(&record).bind(application_hash(&record)).execute(&mut *tx).await?;
        tx.commit().await?;
        if admit {
            event(
                &f,
                n,
                "pms.order.created",
                "live",
                StayState::Reserved,
                None,
            )
            .await?;
        }
    }
    Ok(f)
}

async fn card(f: &Fixture, n: usize, replace: bool) -> Result<Uuid> {
    registered_card(f, case(f, n), replace).await
}

async fn registered_card(f: &Fixture, case_id: Uuid, replace: bool) -> Result<Uuid> {
    use base64ct::{Base64, Encoding};
    let png = Base64::decode_vec("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+BhcAAAAAASUVORK5CYII=")
        .expect("valid simulated PNG");
    let mut tx = f.welcome.pool.begin().await?;
    if replace {
        sqlx::query("UPDATE qintopia_agent_os.welcome_artifact_bindings SET revoked_at=now() WHERE case_id=$1")
            .bind(case_id).execute(&mut *tx).await?;
    }
    let work = crate::resident_welcome::store::create_work(
        &mut tx,
        &format!("arrival-card-fixture/{}", Uuid::new_v4()),
        "welcome_card",
        "silaoshi",
        "completed",
    )
    .await?;
    let artifact = Uuid::new_v4();
    let row=sqlx::query("SELECT c.application_id,c.version,a.revision,a.consent_version,a.record_ref FROM qintopia_agent_os.welcome_cases c JOIN qintopia_agent_os.welcome_applications a ON a.id=c.application_id WHERE c.id=$1")
        .bind(case_id).fetch_one(&mut *tx).await?;
    let storage = format!(
        "feishu-base://resident-welcome/{}/{}/{}",
        row.get::<Uuid, _>("application_id"),
        artifact,
        digest(format!("simulated-{}", row.get::<String, _>("record_ref")).as_bytes())
    );
    sqlx::query("INSERT INTO qintopia_agent_os.artifacts(id,work_item_id,artifact_type,created_by_agent,content_hash,artifact_uri,metadata) VALUES($1,$2,'welcome_card','silaoshi',$3,$4,$5)")
        .bind(artifact).bind(work).bind(digest(&png)).bind(&storage).bind(json!({"shared_archive_resource":"2".repeat(64)})).execute(&mut *tx).await?;
    sqlx::query("INSERT INTO qintopia_agent_os.welcome_artifact_bindings(artifact_id,case_id,application_id,application_revision,case_version,consent_version,template_version) VALUES($1,$2,$3,$4,$5,$6,'simulated-original-card')")
        .bind(artifact).bind(case_id).bind(row.get::<Uuid,_>("application_id")).bind(row.get::<i64,_>("revision")).bind(row.get::<i64,_>("version")).bind(row.get::<i64,_>("consent_version")).execute(&mut *tx).await?;
    sqlx::query("INSERT INTO qintopia_agent_os.welcome_upload_intents(artifact_id,status,storage_ref,content_hash) VALUES($1,'registered',$2,$3)")
        .bind(artifact).bind(storage).bind(digest(&png)).execute(&mut *tx).await?;
    tx.commit().await?;
    Ok(artifact)
}
async fn start(f: &Fixture, n: usize, part: &str) -> Result<Value> {
    let current = context(f, n).await?;
    request(f,n,json!({"operation":"begin","part":part,"basis_hash":current["basis_hash"],
        "artifact":if part=="image" {current["card"]["artifact"].clone()}else{Value::Null},
        "content_hash":if part=="image" {current["card"]["digest"].clone()}else{json!(digest("模拟预告".as_bytes()))}})).await
}
async fn finish(
    f: &Fixture,
    n: usize,
    part: &str,
    started: &Value,
    outcome: &str,
) -> Result<Value> {
    request(
        f,
        n,
        json!({"operation":"finish","part":part,"attempt":started["attempt"],"outcome":outcome,
        "receipt":if outcome=="sent" {json!(digest(started["attempt"].as_str().unwrap().as_bytes()))}else{Value::Null}}),
    )
    .await
}

#[tokio::test]
#[ignore = "requires isolated loopback PostgreSQL"]
async fn resident_arrival_postgres_receipts_and_races() -> Result<()> {
    let f = configured(true).await?;
    let c = context(&f, 0).await?;
    assert!(c["card"].is_null());
    assert_eq!(
        c["arrival_date"],
        json!((Utc::now().date_naive() + Duration::days(2)).to_string())
    );
    assert_ne!(c["target"], context(&f, 1).await?["target"]);
    let args = json!({"operation":"begin","part":"text","basis_hash":c["basis_hash"],"content_hash":digest(b"text")});
    let (a, b) = tokio::join!(request(&f, 0, args.clone()), request(&f, 0, args));
    let (a, b) = (a?, b?);
    assert_eq!(
        [&a, &b].iter().filter(|v| v["status"] == "started").count(),
        1
    );
    assert_eq!(
        [&a, &b].iter().filter(|v| v["status"] == "unknown").count(),
        1
    );
    let started = if a["status"] == "started" { a } else { b };
    finish(&f, 0, "text", &started, "sent").await?;
    assert_eq!(start(&f, 0, "text").await?["status"], "sent");
    card(&f, 0, false).await?;
    let image = start(&f, 0, "image").await?;
    assert_eq!(image["status"], "started");
    finish(&f, 0, "image", &image, "unknown").await?;
    assert_eq!(start(&f, 0, "image").await?["status"], "unknown");
    assert!(finish(&f, 0, "image", &image, "not_sent").await.is_err());
    let locks:i64=sqlx::query_scalar("SELECT count(*) FROM qintopia_agent_os.resident_arrival_runs r JOIN qintopia_agent_os.work_items w ON w.id=r.work_item_id WHERE r.case_id=$1 AND (w.claimed_by IS NOT NULL OR w.locked_at IS NOT NULL OR w.claim_expires_at IS NOT NULL)")
        .bind(case(&f,0)).fetch_one(&f.welcome.pool).await?;
    assert_eq!(locks, 0);
    card(&f, 1, false).await?;
    assert!(start(&f, 1, "text").await.is_err());
    let img = start(&f, 1, "image").await?;
    finish(&f, 1, "image", &img, "sent").await?;
    let text = start(&f, 1, "text").await?;
    finish(&f, 1, "text", &text, "sent").await?;
    card(&f, 1, true).await?;
    assert_eq!(start(&f, 1, "image").await?["status"], "sent");
    scenarios::formal_receipts(&f).await?;
    scenarios::conflicting_receipts().await?;
    takeover_tests::manual_history().await?;
    Ok(())
}

#[tokio::test]
#[ignore = "requires isolated loopback PostgreSQL"]
async fn resident_arrival_postgres_admission_and_revocation() -> Result<()> {
    let f = configured(false).await?;
    assert!(context(&f, 0).await.is_err());
    event(
        &f,
        0,
        "pms.order.created",
        "baseline",
        StayState::Reserved,
        None,
    )
    .await?;
    assert!(context(&f, 0).await.is_err());
    event(
        &f,
        0,
        "pms.stay.arrangement_changed",
        "historical_correction",
        StayState::Reserved,
        None,
    )
    .await?;
    assert!(context(&f, 0).await.is_err());
    event(
        &f,
        0,
        "pms.stay.arrangement_changed",
        "live",
        StayState::Reserved,
        None,
    )
    .await?;
    assert!(context(&f, 0).await.is_ok());
    sqlx::query("UPDATE qintopia_agent_os.resident_arrival_routes SET activated_at=clock_timestamp()+interval '1 day' WHERE target_id=$1")
        .bind(target(&f,0)).execute(&f.welcome.pool).await?;
    assert!(context(&f, 0).await.is_err());
    sqlx::query("UPDATE qintopia_agent_os.resident_arrival_routes SET activated_at=clock_timestamp()-interval '1 day' WHERE target_id=$1")
        .bind(target(&f,0)).execute(&f.welcome.pool).await?;
    let text = start(&f, 0, "text").await?;
    finish(&f, 0, "text", &text, "sent").await?;
    event(
        &f,
        0,
        "pms.stay.arrangement_changed",
        "live",
        StayState::Reserved,
        Some("二栋"),
    )
    .await?;
    assert_eq!(
        context(&f, 0).await.unwrap_err().to_string(),
        "changed_stay_requires_review"
    );
    event(
        &f,
        1,
        "pms.order.created",
        "live",
        StayState::Reserved,
        None,
    )
    .await?;
    card(&f, 1, false).await?;
    let started = start(&f, 1, "image").await?;
    // A new activation must not legitimize a changed building or an image
    // whose delivery is still in progress. The old receipt may still close.
    scenarios::bump_epoch(&f).await?;
    for (n, reason) in ["changed_stay_requires_review", "arrival_phase_conflict"]
        .into_iter()
        .enumerate()
    {
        event(
            &f,
            n,
            "pms.stay.checked_in",
            "live",
            StayState::InHouse,
            None,
        )
        .await?;
        assert_eq!(context(&f, n).await.unwrap_err().to_string(), reason);
    }
    sqlx::query("UPDATE qintopia_agent_os.welcome_applications a SET consent_active=false FROM qintopia_agent_os.welcome_cases c WHERE c.id=$1 AND a.id=c.application_id")
        .bind(case(&f,1)).execute(&f.welcome.pool).await?;
    assert!(context(&f, 1).await.is_err());
    // The provider's already-authorized receipt still closes after revocation.
    finish(&f, 1, "image", &started, "sent").await?;
    assert!(start(&f, 1, "text").await.is_err());
    scenarios::current_check_in().await?;
    scenarios::approval_and_membership().await?;
    takeover_tests::registered_before_renewal().await?;
    takeover_tests::checkin_only_archive().await?;
    Ok(())
}

#[tokio::test]
#[ignore = "requires isolated loopback PostgreSQL"]
async fn resident_arrival_postgres_current_guards() -> Result<()> {
    let f = configured(true).await?;
    let original = context(&f, 0).await?;
    let other = context(&f, 1).await?;
    sqlx::query("UPDATE qintopia_agent_os.welcome_source_versions v SET projection=projection-'arrival_date' FROM qintopia_agent_os.welcome_cases c WHERE c.id=$1 AND v.source_instance=c.source_instance AND v.aggregate_id=c.order_id AND v.aggregate_type='order'")
        .bind(case(&f,0)).execute(&f.welcome.pool).await?;
    assert_eq!(
        context(&f, 0).await.unwrap_err().to_string(),
        "arrival_date_required"
    );
    // Even with a broken projection, the second room cannot distinguish
    // the first room's error from an inaccessible or missing stay.
    for key in ["target", "building", "namespace", "conversation"] {
        let mut route = json!({"target":original["target"],"building":original["building"],
            "namespace":original["namespace"],"conversation":original["conversation"]});
        route[key] = if key == "namespace" {
            json!("unrelated-namespace")
        } else {
            other[key].clone()
        };
        for operation in ["context", "refresh_route"] {
            let denied =
                request(&f, 0, json!({"operation":operation,"operator_route":route})).await;
            assert!(
                matches!(denied, Err(e) if e.to_string()=="case_or_route_not_ready"),
                "{key} {operation}"
            );
        }
    }
    event(
        &f,
        0,
        "pms.stay.arrangement_changed",
        "live",
        StayState::Reserved,
        None,
    )
    .await?;
    let changed=request(&f,0,json!({"operation":"begin","part":"text","basis_hash":original["basis_hash"],"content_hash":digest(b"text")})).await;
    assert_eq!(changed.unwrap_err().to_string(), "source_changed");
    let started = start(&f, 0, "text").await?;
    finish(&f, 0, "text", &started, "not_sent").await?;
    let retried = start(&f, 0, "text").await?;
    assert_ne!(started["attempt"], retried["attempt"]);
    assert!(finish(&f, 0, "text", &started, "sent").await.is_err());
    finish(&f, 0, "text", &retried, "sent").await?;
    event(
        &f,
        0,
        "pms.stay.cancelled",
        "live",
        StayState::Terminated,
        None,
    )
    .await?;
    assert!(context(&f, 0).await.is_err());
    assign(&f.people, &f.owner, f.stewards[0], scope(&f, 1), None).await?;
    assign(
        &f.people,
        &f.owner,
        f.stewards[1],
        scope(&f, 1),
        Some(f.stewards[0]),
    )
    .await?;
    assert!(context(&f, 1).await.is_err());
    scenarios::old_entry_and_epoch().await?;
    scenarios::historical_archive().await?;
    takeover_tests::changed_photo().await?;
    Ok(())
}

#[tokio::test]
#[ignore = "requires isolated loopback PostgreSQL and Python"]
async fn resident_arrival_postgres_profile_journey() -> Result<()> {
    let f = configured(true).await?;
    for n in 0..2 {
        setting(&f, n, "direct", &["image", "text"], None, 0).await?;
    }
    scenarios::application(&f, 1).await?;
    let configs = json!([context(&f, 0).await?, context(&f, 1).await?]);
    let report = run_journey(&f, configs, None).await?;
    assert_eq!(
        report["sent_parts"],
        json!(["text", "text", "image", "image", "text", "image", "image", "text"])
    );
    assert_eq!(report["profile_lifecycle"], "mount-unmount-remount");
    let count:i64=sqlx::query_scalar("SELECT count(*) FROM qintopia_agent_os.resident_arrival_parts WHERE case_id=ANY($1) AND status='sent'")
        .bind(vec![case(&f,0),case(&f,1)]).fetch_one(&f.welcome.pool).await?;
    assert_eq!(count, 4);
    let formal:i64=sqlx::query_scalar("SELECT count(*) FROM qintopia_agent_os.welcome_actions a JOIN qintopia_agent_os.work_items w ON w.id=a.work_item_id
        WHERE a.case_id=ANY($1) AND a.phase='formal' AND a.status='succeeded' AND w.requester_agent='erhua' AND w.target_agent='erhua' AND a.receipt_hash IS NOT NULL")
        .bind(vec![case(&f,0),case(&f,1)]).fetch_one(&f.welcome.pool).await?;
    assert_eq!(formal, 4);
    let reused:i64=sqlx::query_scalar("SELECT count(*) FROM qintopia_agent_os.resident_arrival_parts p JOIN qintopia_agent_os.welcome_actions a
        ON a.artifact_id=p.artifact_id AND a.case_id=p.case_id AND a.part='image' AND a.phase='formal' WHERE p.case_id=ANY($1)")
        .bind(vec![case(&f,0),case(&f,1)]).fetch_one(&f.welcome.pool).await?;
    assert_eq!(reused, 2);
    assert_ne!(id(&report["targets"][0]), id(&report["targets"][1]));
    Ok(())
}

async fn run_journey(
    f: &Fixture,
    configs: Value,
    joint: Option<std::sync::Arc<crate::resident_welcome::client::Client>>,
) -> Result<Value> {
    use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
    let directory = tempfile::tempdir()?;
    let socket = directory.path().join("ledger.sock");
    let listener = tokio::net::UnixListener::bind(&socket)?;
    let script = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../skills/resident-arrival/tests/ledger_journey.py");
    let path = socket.clone();
    let source = if joint.is_some() {
        "--joint".to_owned()
    } else {
        f.seed["source"].as_str().unwrap().to_owned()
    };
    let mut read_roots = std::collections::HashMap::new();
    let task = tokio::task::spawn_blocking(move || {
        std::process::Command::new("python3")
            .arg("-B")
            .arg(script)
            .arg(path)
            .arg(configs.to_string())
            .arg(source)
            .env_remove("PYTHONPATH")
            .env_remove("ARRIVAL_JOINT_SIGNING_KEY")
            .env_remove("ARRIVAL_JOINT_READ_TOKEN")
            .env_remove("QINTOPIA_COLLABORATION_TEST_DATABASE_URL")
            .output()
    });
    tokio::pin!(task);
    use crate::resident_welcome::arrival::{fixture_frame, CONTROL_MAX, PRIVATE_MAX};
    let mut long_steps = std::collections::HashSet::new();
    let output = loop {
        tokio::select! {
            result=&mut task => break result??,
            accepted=listener.accept()=> {
                let (stream,_)=accepted?;
                let (read,mut write)=stream.into_split();
                let mut reader=BufReader::new(read).take((PRIVATE_MAX+1) as u64);
                let mut line=String::new();
                use tokio::io::AsyncReadExt;
                reader.read_line(&mut line).await?;
                let frame=line.strip_suffix('\n').ok_or_else(||anyhow::anyhow!("fixture_frame_limit"))?;
                let value=fixture_frame(frame.as_bytes())?;
                let long_step = (frame.len()>CONTROL_MAX).then(||value["operation"].as_str().unwrap().to_owned());
                let result=if let Some(client)=joint.clone() {
                    // The ledger runs against the real admission policy in a disposable
                    // database. Only the local PMS fixture may supply the reread.
                    ensure!(value.get("fixture").is_none(),"unexpected_joint_fixture");
                    if value["operation"]=="refresh" {
                        crate::resident_welcome::arrival::fixture_refresh(&f.welcome.pool,&f.tenant,"live",value,
                            move |_,_,order|client.order(&order)).await
                    } else {
                        fixture_request(&f.welcome.pool,&f.tenant,"live",value).await
                    }
                } else if value["fixture"]=="wire" {
                    use crate::resident_welcome::projection;
                    let source=f.seed["source"].as_str().unwrap();
                    let n=value["index"].as_u64().unwrap() as usize;
                    ensure!(n<2,"fixture_index");
                    let wire=projection::order(&value["wire"],source,"fixture-property",Some(&format!("synthetic-order-{n}")))?;
                    let snap=projection::normalize(&wire)?;
                    let updated=sqlx::query("UPDATE qintopia_agent_os.welcome_source_versions SET projection=projection || $2,projection_hash=$3 WHERE source_instance=$1 AND property_id='fixture-property' AND aggregate_type='order' AND aggregate_id=$5 AND revision=$4::numeric")
                        .bind(source).bind(json!(snap)).bind(&snap.source_hash).bind(&snap.revision).bind(&snap.order).execute(&f.welcome.pool).await?;
                    ensure!(updated.rows_affected()==1,"fixture_revision");
                    if n == 0 && snap.state == StayState::InHouse {
                        scenarios::refresh_during_retry(f, wire).await?;
                    }
                    read_roots.insert(case(f,n),value["root"].as_str().unwrap().to_owned()); Ok(json!({}))
                } else if value["fixture"]=="check_in" {
                    let n=value["index"].as_u64().unwrap() as usize;
                    ensure!(n<2,"fixture_index");
                    event(f,n,"pms.stay.checked_in","live",StayState::InHouse,None).await?;
                    Ok(json!({}))
                } else if value["fixture"]=="expire" {
                    if value["member"]==true {
                        let index = value["index"].as_u64().unwrap_or(0) as usize;
                        ensure!(index < 2,"fixture_index");
                        let stale = sqlx::query("UPDATE qintopia_agent_os.welcome_members SET observed_at=clock_timestamp()-interval '2 minutes' WHERE target_id=$1 AND current")
                            .bind(target(f,index)).execute(&f.welcome.pool).await?;
                        ensure!(stale.rows_affected()>0,"missing_member_observation");
                    }
                    if value["member_only"] != true {
                        sqlx::query("UPDATE qintopia_agent_os.welcome_source_versions SET projection=jsonb_set(projection,'{observed_at}',to_jsonb(clock_timestamp()-interval '2 minutes')) WHERE source_instance=$1 AND aggregate_type='order' AND aggregate_id='synthetic-order-0'")
                            .bind(f.seed["source"].as_str().unwrap()).execute(&f.welcome.pool).await?;
                    }
                    Ok(json!({}))
                } else if value["operation"]=="refresh" {
                    let root=read_roots[&id(&value["case_ref"])].clone();
                    crate::resident_welcome::arrival::fixture_refresh(&f.welcome.pool,&f.tenant,"synthetic",value,
                        move |source,property,order|crate::resident_welcome::client::Client::synthetic(
                            &root,"simulated-read-only".into(),source,property,true)?.order(&order)).await
                } else if value["fixture"]=="archive" {
                    scenarios::original(f,1,value["material"].as_str().unwrap(),value["digest"].as_str().unwrap()).await?;
                    // A later attachment for stale input must not replace the confirmed current card.
                    scenarios::original_file(f,1,&digest(b"previous photo"),&digest(b"previous card"),"simulated-stale","fixture-v10").await?;
                    Ok(json!({}))
                } else if value["fixture"]=="card" {
                    let n=value["index"].as_u64().unwrap() as usize;
                    ensure!(n<2,"fixture_index");
                    card(f,n,value["replace"]==true).await.map(|v|json!({"artifact":v}))
                } else {
                    fixture_request(&f.welcome.pool,&f.tenant,"synthetic",value).await
                };
                if result.is_ok() {
                    if let Some(step) = long_step { long_steps.insert(step); }
                }
                let reply=match result { Ok(v)=>json!({"ok":true,"result":v}),Err(e)=>json!({"ok":false,"error":e.to_string()}) };
                write.write_all(format!("{reply}\n").as_bytes()).await?;
            }
        }
    };
    ensure!(
        output.status.success(),
        "Python arrival journey failed: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    if joint.is_none() {
        for step in ["prepare_formal", "begin", "verify_formal"] {
            ensure!(
                long_steps.contains(step),
                "missing long formal frame: {step}"
            );
        }
    }
    Ok(serde_json::from_slice(&output.stdout)?)
}

// Optional joint acceptance. Green PMS creates the booking through its normal API;
// only the transport origin, identity evidence and group are isolated fixtures.
#[cfg(feature = "welcome-synthetic-driver")]
#[tokio::test]
#[ignore = "requires Green PMS joint fixture and disposable PostgreSQL"]
async fn arrival_green_pms_booking() -> Result<()> {
    use crate::resident_welcome::{
        arrival::receiver, channels::ApplicationRevision, client::Client, protocol::SigningKey,
        store::Actor,
    };
    use std::sync::Arc;
    let source = "synthetic-pms-joint-20260911";
    let property = "prop_qintopia_demo";
    let order = std::env::var("ARRIVAL_JOINT_ORDER")?;
    let f = configured(false).await?;
    setting(&f, 0, "direct", &["image", "text"], None, 0).await?;
    let store = &f.welcome;
    sqlx::query("INSERT INTO qintopia_agent_os.welcome_sources(source_instance,property_id,mode,enabled,rebuilding,execution_epoch,admission_after) VALUES($1,$2,'live',true,false,1,now()-interval '1 hour')")
        .bind(source).bind(property).execute(&store.pool).await?;
    let key = SigningKey {
        key_id: "local-synthetic".into(),
        source_instance: source.into(),
        properties: [property.into()].into_iter().collect(),
        secret: zeroize::Zeroizing::new(std::env::var("ARRIVAL_JOINT_SIGNING_KEY")?.into_bytes()),
    };
    let reader = Arc::new(Client::synthetic(
        "http://127.0.0.1:18442/",
        std::env::var("ARRIVAL_JOINT_READ_TOKEN")?,
        source.into(),
        property.into(),
        true,
    )?);
    let listener = tokio::net::TcpListener::bind(("127.0.0.1", 18872)).await?;
    let ingress = receiver::listen(listener, store, &key);
    tokio::pin!(ingress);
    let ready = async {
        loop {
            if !store
                .consume_for(source, property, reader.clone(), true)
                .await?
            {
                tokio::time::sleep(std::time::Duration::from_millis(100)).await;
            }
            let case = sqlx::query("SELECT c.id,c.occupant_id,v.projection->>'building' AS building FROM qintopia_agent_os.welcome_cases c JOIN qintopia_agent_os.welcome_source_versions v ON v.source_instance=c.source_instance AND v.property_id=c.property_id AND v.aggregate_type='order' AND v.aggregate_id=c.order_id WHERE c.source_instance=$1 AND c.property_id=$2 AND c.order_id=$3 AND NOT c.manual_hold")
                .bind(source).bind(property).bind(&order).fetch_optional(&store.pool).await?;
            if let Some(row) = case {
                return Ok::<_, anyhow::Error>(row);
            }
        }
    };
    let row = tokio::select! {
        result=&mut ingress=>return result,
        result=tokio::time::timeout(std::time::Duration::from_secs(60),ready)=>result??,
    };
    let case: Uuid = row.get("id");
    let intake:bool=sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_inbox i
        JOIN qintopia_agent_os.work_items w ON w.id=i.work_item_id WHERE i.source_instance=$1 AND i.property_id=$2
        AND i.envelope->>'aggregate_id'=$3 AND i.status='completed' AND w.requester_agent='erhua' AND w.target_agent='erhua'
        AND w.metadata->>'arrival_epoch'='1')")
        .bind(source).bind(property).bind(&order).fetch_one(&store.pool).await?;
    ensure!(intake, "arrival_intake_not_owned_by_erhua");
    let building: String = row.get("building");
    ensure!(!building.is_empty(), "missing_pms_building");
    let person: Uuid =
        sqlx::query_scalar("SELECT person_id FROM qintopia_agent_os.welcome_cases WHERE id=$1")
            .bind(super::case(&f, 0))
            .fetch_one(&store.pool)
            .await?;
    let actor = Actor {
        person,
        source: source.into(),
        property: property.into(),
        expires: Utc::now() + Duration::minutes(5),
    };
    sqlx::query("INSERT INTO qintopia_agent_os.welcome_grants(person_id,source_instance,property_id,action,expires_at,appointed_by) VALUES($1,$2,$3,'identity',now()+interval '1 hour',$1)")
        .bind(person).bind(source).bind(property).execute(&store.pool).await?;
    let link=sqlx::query_scalar("SELECT id FROM qintopia_identity.source_identity_links WHERE namespace=$1 AND subject_type='pms_occupant' AND source_ref=$2")
        .bind(format!("pms/{source}/{property}/occupant")).bind(row.get::<String,_>("occupant_id")).fetch_one(&store.pool).await?;
    store
        .change_identity(
            &actor,
            Uuid::new_v4(),
            link,
            person,
            1,
            Uuid::new_v4(),
            false,
        )
        .await?;
    let app = store
        .application_from_readback(
            &ApplicationRevision {
                source: source.into(),
                resource: "synthetic-application-base".into(),
                record: "recJoint".into(),
                person: Some(person),
                revision: 1,
                valid: true,
                consent_version: 1,
                consent_active: true,
                field_hash: application_hash("recJoint"),
            },
            "synthetic-application-base",
        )
        .await?;
    store
        .bind_case(&actor, Uuid::new_v4(), case, link, app, 1)
        .await?;
    sqlx::query("UPDATE qintopia_agent_os.welcome_targets SET source_instance=$2,property_id=$3,building_code=$4 WHERE id=$1")
        .bind(target(&f,0)).bind(source).bind(property).bind(&building).execute(&store.pool).await?;
    sqlx::query("UPDATE qintopia_agent_os.resident_arrival_routes SET activated_at=now()-interval '1 hour' WHERE target_id=$1")
        .bind(target(&f,0)).execute(&store.pool).await?;
    sqlx::query(
        "UPDATE qintopia_agent_os.collaboration_tenants SET mode='live' WHERE tenant_key=$1",
    )
    .bind(&f.tenant)
    .execute(&store.pool)
    .await?;
    let mut tx = store.pool.begin().await?;
    let queue = crate::resident_welcome::arrival::pending(
        &mut tx,
        &crate::resident_welcome::arrival::Scope {
            tenant: f.tenant.clone(),
            mode: "live".into(),
        },
        "erhua",
    )
    .await?;
    assert_eq!(queue, vec![case]);
    use crate::resident_welcome::shared::require_card_readiness;
    require_card_readiness(&mut tx, &f.tenant, case, "register").await?;
    assert!(
        require_card_readiness(&mut tx, &f.tenant, case, "begin_send")
            .await
            .is_err()
    );
    sqlx::query(
        "UPDATE qintopia_agent_os.resident_arrival_routes SET enabled=false WHERE target_id=$1",
    )
    .bind(target(&f, 0))
    .execute(&mut *tx)
    .await?;
    // Pausing the publisher must not block an independently authorized archive.
    // It cannot take the send path or survive loss of the source itself.
    require_card_readiness(&mut tx, &f.tenant, case, "register").await?;
    assert!(
        require_card_readiness(&mut tx, &f.tenant, case, "begin_send")
            .await
            .is_err()
    );
    sqlx::query("UPDATE qintopia_agent_os.welcome_sources SET enabled=false WHERE source_instance=$1 AND property_id=$2")
        .bind(source).bind(property).execute(&mut *tx).await?;
    assert!(require_card_readiness(&mut tx, &f.tenant, case, "register")
        .await
        .is_err());
    // Keep the existing route enabled in this disposable fixture. The same
    // real PMS order now advances to check-in via its explicit command API.
    tx.rollback().await?;
    let call = |mut input: Value| {
        input["case_ref"] = json!(case);
        input["profile"] = json!("erhua");
        fixture_request(&store.pool, &f.tenant, "live", input)
    };
    let preview = call(json!({"operation":"context"})).await?;
    ensure!(
        preview["phase"] == "preview" && preview["building"] == building,
        "joint_preview_not_eligible"
    );
    ensure!(
        call(json!({"operation":"context","phase":"formal"}))
            .await
            .is_err(),
        "joint_preview_was_formal"
    );
    ensure!(
        preview["card"].is_null() && preview["parts"] == json!({}),
        "unexpected_delivery"
    );
    let original = registered_card(&f, case, false).await?;
    let first = run_journey(
        &f,
        call(json!({"operation":"context"})).await?,
        Some(reader.clone()),
    )
    .await?;
    assert_eq!(first["phase"], "preview");
    assert_eq!(first["target"], preview["target"]);
    println!("ARRIVAL_JOINT_PREVIEW_READY");
    let checked_in = async {
        loop {
            if !store
                .consume_for(source, property, reader.clone(), true)
                .await?
            {
                tokio::time::sleep(std::time::Duration::from_millis(100)).await;
            }
            let complete:bool=sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_inbox i
                JOIN qintopia_agent_os.work_items w ON w.id=i.work_item_id
                WHERE i.source_instance=$1 AND i.property_id=$2 AND i.envelope->>'aggregate_id'=$3
                AND i.envelope->>'event_type'='pms.stay.checked_in' AND i.status='completed'
                AND w.requester_agent='erhua' AND w.target_agent='erhua' AND w.metadata->>'arrival_epoch'='1')")
                .bind(source).bind(property).bind(&order).fetch_one(&store.pool).await?;
            if complete {
                return Ok::<_, anyhow::Error>(());
            }
        }
    };
    tokio::select! {
        result=&mut ingress=>return result,
        result=tokio::time::timeout(std::time::Duration::from_secs(60),checked_in)=>result??,
    };
    let formal = call(json!({"operation":"context"})).await?;
    ensure!(
        formal["phase"] == "formal" && formal["destination"] == preview["destination"],
        "joint_formal_not_eligible"
    );
    // The two earlier receipts remain readable for reconciliation, but a
    // replay of either part cannot create a new attempt after check-in.
    for part in ["image", "text"] {
        assert_eq!(
            call(json!({"operation":"begin","phase":"preview","part":part})).await?,
            json!({"status":"sent"})
        );
    }
    ensure!(
        formal["card"]["artifact"] == json!(original) && formal["parts"] == json!({}),
        "unexpected_formal_state"
    );
    let second = run_journey(&f, formal.clone(), Some(reader.clone())).await?;
    assert_eq!(second["phase"], "formal");
    assert_eq!(second["target"], first["target"]);
    let count:i64=sqlx::query_scalar("SELECT count(DISTINCT attempt_id) FROM (
        SELECT attempt_id FROM qintopia_agent_os.resident_arrival_parts WHERE case_id=$1 AND status='sent'
             AND receipt_hash IS NOT NULL AND (part='text' OR artifact_id=$2)
        UNION ALL SELECT attempt_id FROM qintopia_agent_os.welcome_actions WHERE case_id=$1 AND phase='formal'
             AND status='succeeded' AND target_id=$3 AND receipt_hash IS NOT NULL AND (part='text' OR artifact_id=$2)
        ) delivered").bind(case).bind(original).bind(target(&f,0)).fetch_one(&store.pool).await?;
    assert_eq!(count, 4);
    let ledger = || async {
        sqlx::query_scalar::<_, Value>(
            "SELECT jsonb_agg(to_jsonb(d) ORDER BY phase,part) FROM (
           SELECT 'preview'::text AS phase, part, status, attempt_id, receipt_hash
             FROM qintopia_agent_os.resident_arrival_parts WHERE case_id=$1
           UNION ALL
           SELECT phase, part, status, attempt_id, receipt_hash
             FROM qintopia_agent_os.welcome_actions WHERE case_id=$1 AND phase='formal'
        ) d",
        )
        .bind(case)
        .fetch_one(&store.pool)
        .await
    };
    let original_receipts = ledger().await?;
    assert_eq!(original_receipts.as_array().unwrap().len(), 4);
    let inbox: Uuid = sqlx::query_scalar(
        "SELECT id FROM qintopia_agent_os.welcome_inbox
        WHERE source_instance=$1 AND property_id=$2 AND envelope->>'aggregate_id'=$3
        AND envelope->>'event_type'='pms.stay.checked_in' AND status='completed'",
    )
    .bind(source)
    .bind(property)
    .bind(&order)
    .fetch_one(&store.pool)
    .await?;
    let ack = std::env::temp_dir().join(format!("{inbox}.replayed"));
    println!("ARRIVAL_JOINT_FOUR_RECEIPTS");
    // Keep servicing the signed HTTP endpoint until the client has actually
    // received the duplicate acknowledgement with this inbox ID.
    let duplicate = async {
        while !ack.is_file() {
            tokio::time::sleep(std::time::Duration::from_millis(50)).await;
        }
    };
    tokio::select! {
        result=&mut ingress=>return result,
        result=tokio::time::timeout(std::time::Duration::from_secs(30),duplicate)=>result?,
    };
    assert!(
        !store
            .consume_for(source, property, reader.clone(), true)
            .await?
    );
    let mut replay = formal;
    replay["after_replay"] = json!(true);
    assert_eq!(
        run_journey(&f, replay, Some(reader)).await?,
        json!({"empty_after_replay":true})
    );
    assert_eq!(ledger().await?, original_receipts);
    println!("ARRIVAL_JOINT_REPLAY_UNCHANGED");
    Ok(())
}

#[tokio::test]
#[ignore = "requires a disposable PostgreSQL"]
async fn resident_arrival_postgres_shared_feed_cannot_own_live_route() -> Result<()> {
    use crate::resident_welcome::{ingress::Entry, tests::raw_event};
    let f = configured(false).await?;
    let store = &f.welcome;
    let source = f.seed["source"].as_str().unwrap();
    let property = "fixture-property";
    let verified = |id| {
        VerifiedEvent::from_feed(
            &raw_event(source, id, "1", "pms.order.created"),
            source,
            property,
        )
    };
    let event = verified("shared-first")?;
    sqlx::query("UPDATE qintopia_agent_os.welcome_sources SET mode='live', enabled=true, rebuilding=false, cursor=NULL, execution_epoch=7, admission_after=now()-interval '1 minute' WHERE source_instance=$1")
        .bind(source).execute(&store.pool).await?;
    assert_eq!(
        store
            .accept_page(source, property, None, "empty", &[])
            .await
            .unwrap_err()
            .to_string(),
        "live_ingress_not_activated"
    );
    assert_eq!(
        store
            .accept_page(source, property, None, "next", std::slice::from_ref(&event))
            .await
            .unwrap_err()
            .to_string(),
        "live_ingress_not_activated"
    );
    assert!(sqlx::query_scalar::<_,bool>("SELECT cursor IS NULL AND NOT EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_inbox WHERE source_instance=$1 AND event_id='shared-first') FROM qintopia_agent_os.welcome_sources WHERE source_instance=$1")
        .bind(source).fetch_one(&store.pool).await?);
    let first = store.accept_for(&event, Entry::ResidentArrival).await?;
    assert!(store.accept(&event).await.is_err());
    assert_eq!(
        store
            .accept_for(&event, Entry::ResidentArrival)
            .await?
            .receipt_id,
        first.receipt_id
    );
    assert!(sqlx::query_scalar::<_,bool>("SELECT w.target_agent='erhua' AND w.metadata->>'arrival_epoch'='7' FROM qintopia_agent_os.work_items w JOIN qintopia_agent_os.welcome_inbox i ON i.work_item_id=w.id WHERE i.id=$1")
        .bind(first.receipt_id).fetch_one(&store.pool).await?);

    sqlx::query(
        "UPDATE qintopia_agent_os.welcome_sources SET mode='shadow' WHERE source_instance=$1",
    )
    .bind(source)
    .execute(&store.pool)
    .await?;
    let shadow = store.accept(&verified("shadow")?).await?;
    assert!(sqlx::query_scalar::<_,bool>("SELECT w.target_agent='anan' AND NOT (w.metadata ? 'arrival_epoch') FROM qintopia_agent_os.work_items w JOIN qintopia_agent_os.welcome_inbox i ON i.work_item_id=w.id WHERE i.id=$1")
        .bind(shadow.receipt_id).fetch_one(&store.pool).await?);
    Ok(())
}

#[tokio::test]
#[ignore = "requires a disposable PostgreSQL"]
async fn resident_arrival_postgres_only_continuous_check_in_is_retained() -> Result<()> {
    let f = configured(true).await?;
    for (kind, building, expected) in [
        ("pms.stay.checked_in", None, true),
        ("pms.order.context_changed", None, true),
        ("pms.stay.arrangement_changed", Some("moved"), false),
        ("pms.stay.checked_in", None, true),
        ("pms.order.context_changed", Some("other-building"), false),
        ("pms.stay.checked_in", None, true),
        ("pms.stay.check_in_revoked", None, false),
    ] {
        event(&f, 0, kind, "live", StayState::InHouse, building).await?;
        let proof: bool=sqlx::query_scalar("SELECT v.projection ? 'arrival_check_in' FROM qintopia_agent_os.welcome_cases c JOIN qintopia_agent_os.welcome_source_versions v ON v.source_instance=c.source_instance AND v.property_id=c.property_id AND v.aggregate_type='order' AND v.aggregate_id=c.order_id WHERE c.id=$1")
            .bind(case(&f,0)).fetch_one(&f.welcome.pool).await?;
        assert_eq!(proof, expected, "{kind} {building:?}");
    }
    event(
        &f,
        0,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    let read_projection = || {
        sqlx::query_scalar::<_,Value>("SELECT v.projection FROM qintopia_agent_os.welcome_cases c
        JOIN qintopia_agent_os.welcome_source_versions v ON v.source_instance=c.source_instance
        AND v.property_id=c.property_id AND v.aggregate_type='order' AND v.aggregate_id=c.order_id WHERE c.id=$1")
        .bind(case(&f,0)).fetch_one(&f.welcome.pool)
    };
    let mut snap: Snapshot = serde_json::from_value(read_projection().await?)?;
    snap.observed_at = Utc::now();
    f.welcome.apply_snapshot(None, &snap).await?;
    assert!(read_projection().await?.get("arrival_check_in").is_some());
    sqlx::query("UPDATE qintopia_agent_os.welcome_sources SET execution_epoch=execution_epoch+1 WHERE source_instance=$1 AND property_id=$2")
        .bind(&snap.source).bind(&snap.property).execute(&f.welcome.pool).await?;
    snap.observed_at = Utc::now();
    f.welcome.apply_snapshot(None, &snap).await?;
    let fresh = read_projection().await?;
    assert!(
        fresh.get("arrival_check_in").is_none() && fresh.get("arrival_pending_check_in").is_none()
    );
    Ok(())
}

#[tokio::test]
#[ignore = "requires a disposable PostgreSQL"]
async fn resident_arrival_postgres_editor_is_scoped_and_version_bound() -> Result<()> {
    use crate::resident_welcome::editor::{edit, Turn};
    let f = configured(false).await?;
    let now = Utc::now();
    let turn = |n: usize, seconds| Turn {
        tenant: &f.tenant,
        person: f.stewards[n],
        scope: scope(&f, 0),
        message: Uuid::new_v4(),
        sent_at: now + Duration::seconds(seconds),
    };
    let pool = &f.welcome.pool;
    let show = json!({"action":"show"});
    assert_eq!(
        edit(pool, turn(1, 0), show.clone())
            .await
            .unwrap_err()
            .to_string(),
        "scope_access_denied"
    );
    let sample = |version| json!({"action":"sample","expected_version":version,"preview":"给大家介绍一下{name}，{arrival}。","formal":"{name}，{arrival}，很高兴和你做邻居！"});
    for extra in [
        "已经入住",
        "预计明天入住",
        "住二楼",
        "房间三〇一",
        "电话",
        "３楼",
        "\u{202e}",
        "\u{200b}",
        "\u{e000}",
    ] {
        let mut unsafe_sample = sample(0);
        unsafe_sample["preview"] = json!(format!("{{name}}{{arrival}}，{extra}。"));
        assert_eq!(
            edit(pool, turn(0, 0), unsafe_sample)
                .await
                .unwrap_err()
                .to_string(),
            "invalid_arguments"
        );
    }
    let old = edit(pool, turn(0, 0), sample(0)).await?;
    assert!(edit(pool, turn(0, 1), sample(0)).await.is_err());
    let new = edit(pool, turn(0, 1), sample(1)).await?;
    let confirm =
        |v: &Value| json!({"action":"confirm","sample_ref":v["ref"],"expected_version":0});
    assert!(edit(pool, turn(0, 1), confirm(&new)).await.is_err());
    assert!(edit(pool, turn(0, 2), confirm(&old)).await.is_err());
    assert!(edit(pool, turn(1, 2), confirm(&new)).await.is_err());
    assert_eq!(
        edit(pool, turn(0, 2), show.clone()).await?["style_version"],
        0
    );
    let saved = edit(pool, turn(0, 3), confirm(&new)).await?;
    assert_eq!(saved["sent"], false);
    assert_eq!(
        edit(pool, turn(0, 4), show).await?["style"]["ref"],
        saved["ref"]
    );
    assert!(edit(pool, turn(0, 4), confirm(&new)).await.is_err());
    sqlx::query(
        "UPDATE qintopia_agent_os.resident_arrival_routes SET enabled=false WHERE target_id=$1",
    )
    .bind(target(&f, 0))
    .execute(pool)
    .await?;
    assert_eq!(
        edit(pool, turn(0, 5), sample(2))
            .await
            .unwrap_err()
            .to_string(),
        "scope_access_denied"
    );
    let grant:Uuid = sqlx::query_scalar("UPDATE qintopia_agent_os.resident_arrival_routes SET enabled=true WHERE target_id=$1 RETURNING authority_grant")
        .bind(target(&f,0)).fetch_one(pool).await?;
    let pending = edit(pool, turn(0, 6), sample(2)).await?;
    let mut next = confirm(&pending);
    next["expected_version"] = json!(1);
    let revoked=sqlx::query("UPDATE qintopia_agent_os.collaboration_grants SET status='revoked',revoked_at=clock_timestamp(),version=version+1 WHERE id=$1")
        .bind(grant).execute(pool).await?;
    assert_eq!(revoked.rows_affected(), 1);
    for action in [json!({"action":"show"}), sample(3), next] {
        assert_eq!(
            edit(pool, turn(0, 7), action)
                .await
                .unwrap_err()
                .to_string(),
            "scope_access_denied"
        );
    }
    Ok(())
}
