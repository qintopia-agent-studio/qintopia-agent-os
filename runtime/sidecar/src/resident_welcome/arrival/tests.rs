use super::{assign, case, fixture, id, scope, target, Fixture};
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

async fn request(f: &Fixture, n: usize, mut value: Value) -> Result<Value> {
    value["profile"] = json!("erhua");
    value["case_ref"] = json!(case(f, n));
    fixture_request(&f.welcome.pool, &f.tenant, value).await
}
async fn context(f: &Fixture, n: usize) -> Result<Value> {
    request(f, n, json!({"operation":"context"})).await
}

async fn stored_projection(f: &Fixture, n: usize) -> Result<Value> {
    let raw:Value=sqlx::query_scalar("SELECT v.projection FROM qintopia_agent_os.welcome_cases c JOIN qintopia_agent_os.welcome_source_versions v ON v.source_instance=c.source_instance AND v.property_id=c.property_id AND v.aggregate_type='order' AND v.aggregate_id=c.order_id WHERE c.id=$1")
        .bind(case(f,n)).fetch_one(&f.welcome.pool).await?;
    Ok(raw)
}

fn stay_event(snapshot: &Snapshot, kind: &str, origin: &str) -> Result<VerifiedEvent> {
    let envelope = json!({"schema_version":"pms.events.v1","event_id":format!("arrival-{}",Uuid::new_v4()),
        "source_instance":snapshot.source,"property_id":snapshot.property,"event_type":kind,"aggregate_type":"order",
        "aggregate_id":snapshot.order,"aggregate_revision":snapshot.revision,"recorded_at":Utc::now(),"effective_at":null,
        "source_fact_ref":"simulated-allocation","publish_seq":snapshot.revision,"refs":{"order_id":snapshot.order,"stay_id":snapshot.stay},"origin":origin});
    VerifiedEvent::from_feed(
        &serde_json::to_vec(&envelope)?,
        &snapshot.source,
        &snapshot.property,
    )
    .map_err(Into::into)
}

async fn event(
    f: &Fixture,
    n: usize,
    kind: &str,
    origin: &str,
    state: StayState,
    building: Option<&str>,
) -> Result<()> {
    let mut snapshot: Snapshot = serde_json::from_value(stored_projection(f, n).await?)?;
    snapshot.revision = (snapshot.revision.parse::<u64>()? + 1).to_string();
    snapshot.state = state;
    snapshot.arrival_date = Some(Utc::now().date_naive() + Duration::days(2));
    snapshot.observed_at = Utc::now();
    if let Some(building) = building {
        snapshot.building = building.into();
    }
    let verified = stay_event(&snapshot, kind, origin)?;
    consume(f, &verified, &snapshot).await
}

async fn consume(f: &Fixture, event: &VerifiedEvent, read: &Snapshot) -> Result<()> {
    let ack = f.welcome.accept(event).await?;
    let claim = f
        .welcome
        .claim(&read.source, &read.property, Uuid::new_v4())
        .await?
        .unwrap();
    assert_eq!(claim.inbox_id, ack.receipt_id);
    f.welcome.consume_snapshot(&claim, read).await?;
    assert_eq!(f.welcome.accept(event).await?.receipt_id, ack.receipt_id);
    Ok(())
}

async fn configured(admit: bool) -> Result<Fixture> {
    let f = fixture().await?;
    sqlx::query("UPDATE qintopia_agent_os.capabilities SET enabled=true,allowed_callers=ARRAY['erhua'] WHERE capability_key='resident_arrival.forward'")
        .execute(&f.welcome.pool).await?;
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
        sqlx::query("UPDATE qintopia_agent_os.welcome_applications a SET record_ref=$2 FROM qintopia_agent_os.welcome_cases c WHERE c.id=$1 AND a.id=c.application_id")
            .bind(case(&f,n)).bind(format!("recArrival{n}")).execute(&mut *tx).await?;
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
    use base64ct::{Base64, Encoding};
    let png = Base64::decode_vec("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+BhcAAAAAASUVORK5CYII=")
        .expect("valid simulated PNG");
    let mut tx = f.welcome.pool.begin().await?;
    if replace {
        sqlx::query("UPDATE qintopia_agent_os.welcome_artifact_bindings SET revoked_at=now() WHERE case_id=$1")
            .bind(case(f,n)).execute(&mut *tx).await?;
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
    let row=sqlx::query("SELECT c.application_id,c.version,a.revision,a.consent_version FROM qintopia_agent_os.welcome_cases c JOIN qintopia_agent_os.welcome_applications a ON a.id=c.application_id WHERE c.id=$1")
        .bind(case(f,n)).fetch_one(&mut *tx).await?;
    let storage = format!(
        "feishu-base://resident-welcome/{}/{}/{}",
        row.get::<Uuid, _>("application_id"),
        artifact,
        digest(format!("simulated-recArrival{n}").as_bytes())
    );
    sqlx::query("INSERT INTO qintopia_agent_os.artifacts(id,work_item_id,artifact_type,created_by_agent,content_hash,artifact_uri,metadata) VALUES($1,$2,'welcome_card','silaoshi',$3,$4,$5)")
        .bind(artifact).bind(work).bind(digest(&png)).bind(&storage).bind(json!({"shared_archive_resource":"2".repeat(64)})).execute(&mut *tx).await?;
    sqlx::query("INSERT INTO qintopia_agent_os.welcome_artifact_bindings(artifact_id,case_id,application_id,application_revision,case_version,consent_version,template_version) VALUES($1,$2,$3,$4,$5,$6,'simulated-original-card')")
        .bind(artifact).bind(case(f,n)).bind(row.get::<Uuid,_>("application_id")).bind(row.get::<i64,_>("revision")).bind(row.get::<i64,_>("version")).bind(row.get::<i64,_>("consent_version")).execute(&mut *tx).await?;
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
        "receipt":if outcome=="sent" {json!(digest(b"simulated-receipt"))}else{Value::Null}}),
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
    Ok(())
}

async fn pending_cases(f: &Fixture) -> Result<Value> {
    fixture_request(
        &f.welcome.pool,
        &f.tenant,
        json!({"profile":"erhua","operation":"pending"}),
    )
    .await
}

async fn check_move_awaiting_readback() -> Result<()> {
    let f = configured(true).await?;
    let mut next: Snapshot = serde_json::from_value(stored_projection(&f, 0).await?)?;
    assert_eq!(context(&f, 0).await?["destination"]["building"], "一栋");
    next.revision = (next.revision.parse::<u64>()? + 1).to_string();
    next.building = "二栋".into();
    let notice = stay_event(&next, "pms.stay.arrangement_changed", "live")?;
    let receipt = f.welcome.accept(&notice).await?;
    let claim = f
        .welcome
        .claim(&next.source, &next.property, Uuid::new_v4())
        .await?
        .unwrap();
    assert_eq!(claim.inbox_id, receipt.receipt_id);
    // The order GET was unavailable. Until the retry, only the other case is actionable.
    f.welcome.retry_inbox(&claim).await?;
    assert_eq!(pending_cases(&f).await?["cases"], json!([case(&f, 1)]));
    assert_eq!(
        context(&f, 0).await.unwrap_err().to_string(),
        "case_or_route_not_ready"
    );
    sqlx::query("UPDATE qintopia_agent_os.work_items SET available_at=now() WHERE id=$1")
        .bind(claim.work_item_id)
        .execute(&f.welcome.pool)
        .await?;
    next.observed_at = Utc::now();
    consume(&f, &notice, &next).await?;
    // The cursor may wrap or resume after the unaffected case.
    assert!(pending_cases(&f).await?["cases"]
        .as_array()
        .unwrap()
        .contains(&json!(case(&f, 0))));
    let current = context(&f, 0).await?;
    assert_eq!(current["destination"]["building"], "二栋");
    assert_eq!(current["destination"]["target"], json!(target(&f, 1)));
    Ok(())
}

// The scanner and the locked case decision must agree. One historical
// text receipt must not enable a new announcement for a different case.
async fn check_preview_provenance() -> Result<()> {
    let f = configured(true).await?;
    assert_eq!(
        pending_cases(&f).await?["cases"].as_array().unwrap().len(),
        2
    );
    let text = start(&f, 0, "text").await?;
    finish(&f, 0, "text", &text, "sent").await?;
    let change = |metadata: Value| {
        sqlx::query(
            "UPDATE qintopia_agent_os.work_items w SET metadata=$2
        FROM qintopia_agent_os.welcome_inbox i WHERE w.id=i.work_item_id
        AND i.source_instance=$1 AND w.metadata ? 'arrival_mode'",
        )
        .bind(f.seed["source"].as_str().unwrap())
        .bind(metadata)
        .execute(&f.welcome.pool)
    };
    let epoch: i64 = sqlx::query_scalar(
        "SELECT execution_epoch FROM qintopia_agent_os.welcome_sources WHERE source_instance=$1",
    )
    .bind(f.seed["source"].as_str().unwrap())
    .fetch_one(&f.welcome.pool)
    .await?;
    for wrong in [
        json!({"arrival_mode":"live","arrival_epoch":epoch}),
        json!({"arrival_mode":"synthetic","arrival_epoch":epoch+1}),
    ] {
        assert_eq!(change(wrong).await?.rows_affected(), 2);
        assert_eq!(pending_cases(&f).await?["cases"], json!([]));
        assert_eq!(
            context(&f, 0).await.unwrap_err().to_string(),
            "case_or_route_not_ready"
        );
    }
    assert_eq!(change(json!({})).await?.rows_affected(), 2);
    assert_eq!(pending_cases(&f).await?["cases"], json!([case(&f, 0)]));
    assert_eq!(
        context(&f, 1).await.unwrap_err().to_string(),
        "case_or_route_not_ready"
    );
    assert_eq!(start(&f, 0, "text").await?["status"], "sent");
    card(&f, 0, false).await?;
    assert_eq!(start(&f, 0, "image").await?["status"], "started");
    Ok(())
}

#[tokio::test]
#[ignore = "requires isolated loopback PostgreSQL"]
async fn resident_arrival_postgres_admission_and_revocation() -> Result<()> {
    check_preview_provenance().await?;
    check_move_awaiting_readback().await?;
    // Work recorded before opting into Erhua belongs to the shared workflow.
    let shared = configured(false).await?;
    let routes = |enabled: bool| {
        sqlx::query(
            "UPDATE qintopia_agent_os.resident_arrival_routes SET enabled=$2 WHERE tenant_key=$1",
        )
        .bind(&shared.tenant)
        .bind(enabled)
        .execute(&shared.welcome.pool)
    };
    routes(false).await?;
    event(
        &shared,
        0,
        "pms.order.created",
        "live",
        StayState::Reserved,
        None,
    )
    .await?;
    event(
        &shared,
        1,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    routes(true).await?;
    assert_eq!(
        context(&shared, 0).await.unwrap_err().to_string(),
        "case_or_route_not_ready"
    );
    assert!(stored_projection(&shared, 1)
        .await?
        .get("arrival_check_in")
        .is_none());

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
    sqlx::query("UPDATE qintopia_agent_os.welcome_applications a SET consent_active=false FROM qintopia_agent_os.welcome_cases c WHERE c.id=$1 AND a.id=c.application_id")
        .bind(case(&f,1)).execute(&f.welcome.pool).await?;
    assert!(context(&f, 1).await.is_err());
    // The provider's already-authorized receipt still closes after revocation.
    finish(&f, 1, "image", &started, "sent").await?;
    assert!(start(&f, 1, "text").await.is_err());
    Ok(())
}

#[tokio::test]
#[ignore = "requires isolated loopback PostgreSQL"]
async fn resident_arrival_postgres_current_guards() -> Result<()> {
    let f = configured(true).await?;
    let original = context(&f, 0).await?;
    sqlx::query("UPDATE qintopia_agent_os.welcome_source_versions v SET projection=projection-'arrival_date' FROM qintopia_agent_os.welcome_cases c WHERE c.id=$1 AND v.source_instance=c.source_instance AND v.aggregate_id=c.order_id AND v.aggregate_type='order'")
        .bind(case(&f,0)).execute(&f.welcome.pool).await?;
    assert_eq!(
        context(&f, 0).await.unwrap_err().to_string(),
        "arrival_date_required"
    );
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
    Ok(())
}

#[tokio::test]
#[ignore = "requires isolated loopback PostgreSQL and Python"]
async fn resident_arrival_postgres_profile_journey() -> Result<()> {
    use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
    let f = configured(true).await?;
    let configs = json!([context(&f, 0).await?, context(&f, 1).await?]);
    let directory = tempfile::tempdir()?;
    let socket = directory.path().join("ledger.sock");
    let listener = tokio::net::UnixListener::bind(&socket)?;
    let script = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../skills/resident-arrival/tests/ledger_journey.py");
    let path = socket.clone();
    let source = f.seed["source"].as_str().unwrap().to_owned();
    let mut read_roots = std::collections::HashMap::new();
    let task = tokio::task::spawn_blocking(move || {
        std::process::Command::new("python3")
            .arg("-B")
            .arg(script)
            .arg(path)
            .arg(configs.to_string())
            .arg(source)
            .env_remove("PYTHONPATH")
            .output()
    });
    tokio::pin!(task);
    let output = loop {
        tokio::select! {
            result=&mut task => break result??,
            accepted=listener.accept()=> {
                let (stream,_)=accepted?;
                let (read,mut write)=stream.into_split();
                let mut reader=BufReader::new(read).take(8193);
                let mut line=String::new();
                use tokio::io::AsyncReadExt;
                reader.read_line(&mut line).await?;
                ensure!(line.len()<=8192,"fixture_frame_limit");
                let value:Value=serde_json::from_str(&line)?;
                let result=if value["fixture"]=="wire" {
                    use crate::resident_welcome::projection;
                    let source=f.seed["source"].as_str().unwrap();
                    let n=value["index"].as_u64().unwrap() as usize;
                    ensure!(n<2,"fixture_index");
                    let wire=projection::order(&value["wire"],source,"fixture-property",Some(&format!("synthetic-order-{n}")))?;
                    let snap=projection::normalize(&wire)?;
                    let updated=sqlx::query("UPDATE qintopia_agent_os.welcome_source_versions SET projection=$2,projection_hash=$3 WHERE source_instance=$1 AND property_id='fixture-property' AND aggregate_type='order' AND aggregate_id=$5 AND revision=$4::numeric")
                        .bind(source).bind(json!(snap)).bind(&snap.source_hash).bind(&snap.revision).bind(&snap.order).execute(&f.welcome.pool).await?;
                    ensure!(updated.rows_affected()==1,"fixture_revision");
                    read_roots.insert(case(&f,n),value["root"].as_str().unwrap().to_owned()); Ok(json!({}))
                } else if value["fixture"]=="expire" {
                    sqlx::query("UPDATE qintopia_agent_os.welcome_source_versions SET projection=jsonb_set(projection,'{observed_at}',to_jsonb(clock_timestamp()-interval '2 minutes')) WHERE source_instance=$1 AND aggregate_type='order' AND aggregate_id='synthetic-order-0'")
                        .bind(f.seed["source"].as_str().unwrap()).execute(&f.welcome.pool).await?; Ok(json!({}))
                } else if value["operation"]=="refresh" {
                    let root=read_roots[&id(&value["case_ref"])].clone();
                    crate::resident_welcome::arrival::fixture_refresh(&f.welcome.pool,&f.tenant,value,root).await
                } else if value["fixture"]=="card" {
                    let n=value["index"].as_u64().unwrap() as usize;
                    ensure!(n<2,"fixture_index");
                    card(&f,n,value["replace"]==true).await.map(|v|json!({"artifact":v}))
                } else {
                    fixture_request(&f.welcome.pool,&f.tenant,value).await
                };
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
    let report: Value = serde_json::from_slice(&output.stdout)?;
    assert_eq!(
        report["sent_parts"],
        json!(["text", "text", "image", "image"])
    );
    assert_eq!(report["profile_lifecycle"], "mount-unmount-remount");
    let count:i64=sqlx::query_scalar("SELECT count(*) FROM qintopia_agent_os.resident_arrival_parts WHERE case_id=ANY($1) AND status='sent'")
        .bind(vec![case(&f,0),case(&f,1)]).fetch_one(&f.welcome.pool).await?;
    assert_eq!(count, 4);
    assert_ne!(id(&report["targets"][0]), id(&report["targets"][1]));
    Ok(())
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
        result=receiver::listen(listener,store,&key)=>return result,
        result=tokio::time::timeout(std::time::Duration::from_secs(60),ready)=>result??,
    };
    let case: Uuid = row.get("id");
    let building: String = row.get("building");
    ensure!(!building.is_empty(), "missing_pms_building");
    let person = f.stewards[0];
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
                field_hash: digest(b"joint"),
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
    assert!(require_card_readiness(&mut tx, &f.tenant, case, "register")
        .await
        .is_err());
    tx.commit().await?;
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
    let claim_shared = || store.claim(source, property, Uuid::new_v4());
    let claim_live = || store.claim_for(source, property, Uuid::new_v4(), true);
    let verified = |id| {
        VerifiedEvent::from_feed(
            &raw_event(source, id, "1", "pms.order.created"),
            source,
            property,
        )
    };
    let event = verified("shared-first")?;
    // Same receiving agent as production, but admitted on the shared fixture.
    sqlx::query(
        "UPDATE qintopia_agent_os.welcome_sources SET execution_epoch=7 WHERE source_instance=$1",
    )
    .bind(source)
    .execute(&store.pool)
    .await?;
    let simulated = verified("routed-fixture")?;
    let fixture_ack = store.accept(&simulated).await?;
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
    let conflict = |error: anyhow::Error| {
        let rejection = error
            .downcast::<crate::resident_welcome::protocol::Rejection>()
            .unwrap();
        assert_eq!(
            (rejection.status, rejection.code),
            (409, "event_ingress_conflict")
        );
    };
    conflict(
        store
            .accept_for(&simulated, Entry::ResidentArrival)
            .await
            .err()
            .expect("fixture receipt must not be acknowledged as live"),
    );
    assert!(claim_live().await?.is_none());
    assert_eq!(
        store.accept(&simulated).await?.receipt_id,
        fixture_ack.receipt_id
    );
    let first = store.accept_for(&event, Entry::ResidentArrival).await?;
    conflict(store.accept(&event).await.err().expect("dedicated receipt"));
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
    assert_eq!(
        store
            .accept_for(&event, Entry::ResidentArrival)
            .await?
            .receipt_id,
        first.receipt_id
    );
    let old = verified("shadow")?;
    let shadow = store.accept(&old).await?;
    assert_eq!(store.accept(&old).await?.receipt_id, shadow.receipt_id);
    conflict(
        store
            .accept(&event)
            .await
            .err()
            .expect("dedicated receipt must not become shared"),
    );
    let err = store
        .accept_page(
            source,
            property,
            None,
            "cross",
            std::slice::from_ref(&event),
        )
        .await
        .unwrap_err();
    conflict(err);
    // Same shared listener, different mode: acknowledge the original work
    // and advance the page without letting this worker consume it.
    assert_eq!(
        store.accept(&simulated).await?.receipt_id,
        fixture_ack.receipt_id
    );
    store
        .accept_page(
            source,
            property,
            None,
            "shared",
            std::slice::from_ref(&simulated),
        )
        .await?;
    let held = claim_shared().await?.unwrap();
    assert_eq!(held.inbox_id, shadow.receipt_id);
    assert!(claim_shared().await?.is_none());
    let queued = verified("queued-shadow")?;
    store.accept(&queued).await?;
    // Model an upgrade with a receipt already returned by the old listener.
    // Neither the old Anan assignment nor the envelope identifies that listener.
    let legacy = verified("legacy")?;
    let unlabelled = store.accept(&legacy).await?;
    let cleared=sqlx::query("UPDATE qintopia_agent_os.work_items w SET metadata=metadata-'arrival_mode'-'arrival_epoch'
        FROM qintopia_agent_os.welcome_inbox i WHERE i.id=$1 AND w.id=i.work_item_id AND i.status='queued'")
        .bind(unlabelled.receipt_id).execute(&store.pool).await?;
    assert_eq!(cleared.rows_affected(), 1);
    sqlx::query(
        "UPDATE qintopia_agent_os.welcome_sources SET mode='live' WHERE source_instance=$1",
    )
    .bind(source)
    .execute(&store.pool)
    .await?;
    conflict(
        store
            .accept_for(&old, Entry::ResidentArrival)
            .await
            .err()
            .expect("shadow receipt must not become live"),
    );
    assert_eq!(
        store.finish(&held, false).await.unwrap_err().to_string(),
        "arrival_source_changed"
    );
    conflict(
        store
            .accept_for(&legacy, Entry::ResidentArrival)
            .await
            .err()
            .expect("do not adopt ambiguous old work"),
    );
    let live = claim_live().await?.unwrap();
    assert_eq!(live.inbox_id, first.receipt_id);
    store.finish(&live, false).await?;
    assert!(claim_live().await?.is_none());
    assert!(sqlx::query_scalar::<_,bool>("SELECT s.cursor='shared' AND i.status='queued' AND w.target_agent='erhua' FROM qintopia_agent_os.welcome_sources s JOIN qintopia_agent_os.welcome_inbox i USING(source_instance,property_id) JOIN qintopia_agent_os.work_items w ON w.id=i.work_item_id WHERE i.id=$1")
        .bind(fixture_ack.receipt_id).fetch_one(&store.pool).await?);
    assert!(sqlx::query_scalar::<_,bool>("SELECT w.target_agent='anan' AND w.metadata->>'arrival_epoch'='7' FROM qintopia_agent_os.work_items w JOIN qintopia_agent_os.welcome_inbox i ON i.work_item_id=w.id WHERE i.id=$1")
        .bind(shadow.receipt_id).fetch_one(&store.pool).await?);

    // A switch must not reinterpret queued or lease-expired shadow work.
    sqlx::query("UPDATE qintopia_agent_os.work_items SET claim_expires_at=now()-interval '1 second' WHERE id=$1")
        .bind(held.work_item_id).execute(&store.pool).await?;
    sqlx::query(
        "UPDATE qintopia_agent_os.welcome_sources SET mode='synthetic' WHERE source_instance=$1",
    )
    .bind(source)
    .execute(&store.pool)
    .await?;
    let fixture = claim_shared().await?.unwrap();
    assert_eq!(fixture.inbox_id, fixture_ack.receipt_id);
    store.finish(&fixture, false).await?;
    conflict(store.accept(&legacy).await.err().expect("unknown listener"));
    assert!(claim_shared().await?.is_none());
    sqlx::query(
        "UPDATE qintopia_agent_os.welcome_sources SET mode='shadow' WHERE source_instance=$1",
    )
    .bind(source)
    .execute(&store.pool)
    .await?;
    assert_eq!(store.accept(&old).await?.receipt_id, shadow.receipt_id);
    let resumed = claim_shared().await?.unwrap();
    assert_eq!(resumed.inbox_id, held.inbox_id);
    assert!(resumed.fence > held.fence);
    store.finish(&resumed, false).await?;
    // A restart in the same mode cannot adopt old work, even after lease expiry.
    let expired = claim_shared().await?.unwrap();
    let waiting = verified("pending-shadow")?;
    let receipt = store.accept(&waiting).await?;
    sqlx::query("UPDATE qintopia_agent_os.work_items SET claim_expires_at=now()-interval '1 second' WHERE id=$1")
        .bind(expired.work_item_id).execute(&store.pool).await?;
    sqlx::query(
        "UPDATE qintopia_agent_os.welcome_sources SET execution_epoch=8 WHERE source_instance=$1",
    )
    .bind(source)
    .execute(&store.pool)
    .await?;
    assert_eq!(store.accept(&waiting).await?.receipt_id, receipt.receipt_id);
    assert!(claim_shared().await?.is_none());
    let fresh = store.accept(&verified("new-shadow")?).await?;
    assert_eq!(claim_shared().await?.unwrap().inbox_id, fresh.receipt_id);
    // The old dedicated listener also used an untagged Anan work item.
    sqlx::query(
        "UPDATE qintopia_agent_os.work_items SET metadata=metadata-'arrival_mode'-'arrival_epoch' WHERE id=$1",
    )
    .bind(resumed.work_item_id)
    .execute(&store.pool)
    .await?;
    conflict(
        store
            .accept(&old)
            .await
            .err()
            .expect("unknown completed listener"),
    );
    conflict(
        store
            .accept_page(
                source,
                property,
                Some("shared"),
                "invalid",
                std::slice::from_ref(&old),
            )
            .await
            .unwrap_err(),
    );
    assert!(sqlx::query_scalar::<_,bool>("SELECT s.cursor='shared' AND i.status='completed' FROM qintopia_agent_os.welcome_sources s JOIN qintopia_agent_os.welcome_inbox i USING(source_instance,property_id) WHERE i.id=$1")
       .bind(resumed.inbox_id).fetch_one(&store.pool).await?);
    Ok(())
}

// A fresh signature authenticates the delivery, not the time of the stay.
async fn signed_check_in_time(ahead: bool, historical: bool) -> Result<()> {
    use crate::resident_welcome::{
        ingress::Entry,
        protocol,
        tests::{headers, key},
    };
    let f = configured(false).await?;
    let store = &f.welcome;
    let mut snapshot: Snapshot = serde_json::from_value(stored_projection(&f, 0).await?)?;
    let version = snapshot.revision.parse::<u64>()? + 1;
    snapshot.revision = version.to_string();
    snapshot.state = StayState::InHouse;
    let now = Utc::now();
    sqlx::query(
        "UPDATE qintopia_agent_os.welcome_sources SET mode='live', enabled=true,rebuilding=false,
        execution_epoch=execution_epoch+1,admission_after=$2 WHERE source_instance=$1",
    )
    .bind(&snapshot.source)
    .bind(now - Duration::minutes(1))
    .execute(&store.pool)
    .await?;
    let mut fact = stay_event(&snapshot, "pms.stay.checked_in", "live")?.envelope;
    if historical {
        fact.recorded_at = now - Duration::days(1);
    }
    let raw = serde_json::to_vec(&fact)?;
    let k = key(&snapshot.source);
    let signed = protocol::verify(
        &raw,
        &headers(&raw, now.timestamp(), &k),
        &[k],
        now.timestamp(),
    )?;
    let mut events = vec![signed];
    if ahead {
        snapshot.revision = (version + 1).to_string();
        events.push(stay_event(&snapshot, "pms.order.context_changed", "live")?);
    }
    for event in events {
        let accepted = store.accept_for(&event, Entry::ResidentArrival).await?;
        let claim = store
            .claim_for(&snapshot.source, &snapshot.property, Uuid::new_v4(), true)
            .await?
            .unwrap();
        assert_eq!(accepted.receipt_id, claim.inbox_id);
        snapshot.observed_at = Utc::now();
        store.consume_snapshot(&claim, &snapshot).await?;
        if historical {
            let saved = stored_projection(&f, 0).await?;
            assert!(
                saved.get("arrival_check_in").is_none()
                    && saved.get("arrival_pending_check_in").is_none()
            );
        }
    }
    let saved = stored_projection(&f, 0).await?;
    assert_eq!(saved.get("arrival_check_in").is_some(), !historical);
    Ok(())
}

#[tokio::test]
#[ignore = "requires a disposable PostgreSQL"]
async fn resident_arrival_postgres_only_continuous_check_in_is_retained() -> Result<()> {
    for ahead in [false, true] {
        for historical in [false, true] {
            signed_check_in_time(ahead, historical).await?;
        }
    }

    // Both notifications can read the newer order. The original sign-in is
    // still needed; PMS alone determines the effective building.
    for reverse in [false, true] {
        for (kind, origin, state, expected) in [
            (
                "pms.order.context_changed",
                "live",
                StayState::InHouse,
                true,
            ),
            (
                "pms.stay.arrangement_changed",
                "live",
                StayState::InHouse,
                true,
            ),
            (
                "pms.stay.check_in_revoked",
                "historical_correction",
                StayState::Reserved,
                false,
            ),
            ("pms.stay.checked_out", "live", StayState::Terminated, false),
        ] {
            let f = configured(false).await?;
            let mut first: Snapshot = serde_json::from_value(stored_projection(&f, 0).await?)?;
            let v = first.revision.parse::<u64>()? + 1;
            first.revision = v.to_string();
            first.state = StayState::InHouse;
            first.observed_at = Utc::now();
            let check_in = stay_event(&first, "pms.stay.checked_in", "live")?;
            let mut latest = first.clone();
            latest.revision = (v + 1).to_string();
            latest.state = state;
            if kind == "pms.stay.arrangement_changed" {
                latest.building = "二栋".into();
            }
            latest.observed_at = Utc::now();
            let change = stay_event(&latest, kind, origin)?;
            let pair = if reverse {
                [(&change, &latest), (&check_in, &first)]
            } else {
                [(&check_in, &latest), (&change, &latest)]
            };
            for (index, (notice, read)) in pair.into_iter().enumerate() {
                consume(&f, notice, read).await?;
                let saved = stored_projection(&f, 0).await?;
                assert_eq!(saved["revision"], latest.revision);
                assert_eq!(saved["building"], latest.building);
                assert_eq!(saved["observed_at"], json!(latest.observed_at));
                assert_eq!(
                    saved.get("arrival_check_in").is_some(),
                    index == 1 && expected,
                    "{kind} reverse={reverse}"
                );
            }
            if kind == "pms.stay.checked_out" {
                // REVOKE_CHECK_OUT emits two corrections with the same revision.
                latest.revision = (v + 2).to_string();
                latest.state = StayState::InHouse;
                latest.observed_at = Utc::now();
                for correction in ["pms.stay.check_out_revoked", "pms.stay.arrangement_changed"] {
                    consume(
                        &f,
                        &stay_event(&latest, correction, "historical_correction")?,
                        &latest,
                    )
                    .await?;
                    assert!(stored_projection(&f, 0)
                        .await?
                        .get("arrival_check_in")
                        .is_none());
                }
            }
        }
    }
    Ok(())
}

#[tokio::test]
#[ignore = "requires a disposable PostgreSQL"]
async fn resident_arrival_postgres_current_stay_and_effective_move() -> Result<()> {
    let f = configured(false).await?;
    let mut snap: Snapshot = serde_json::from_value(stored_projection(&f, 0).await?)?;
    let v = snap.revision.parse::<u64>()? + 1;
    snap.revision = v.to_string();
    snap.state = StayState::InHouse;
    snap.observed_at = Utc::now();
    f.welcome.apply_snapshot(None, &snap).await?;
    assert!(stored_projection(&f, 0)
        .await?
        .get("arrival_check_in")
        .is_none());
    let check_in = stay_event(&snap, "pms.stay.checked_in", "live")?;
    consume(&f, &check_in, &snap).await?;
    let proof = stored_projection(&f, 0).await?["arrival_check_in"].clone();
    assert_eq!(proof["event"], check_in.envelope.event_id);

    // A future move is recorded today and becomes current tomorrow.
    snap.revision = (v + 1).to_string();
    snap.observed_at = Utc::now();
    consume(
        &f,
        &stay_event(&snap, "pms.stay.arrangement_changed", "live")?,
        &snap,
    )
    .await?;
    let before = stored_projection(&f, 0).await?;
    assert_eq!(before["building"], "一栋");
    assert_eq!(before["arrival_check_in"], proof);
    snap.business_date += Duration::days(1);
    snap.building = "二栋".into();
    snap.observed_at = Utc::now();
    f.welcome.apply_snapshot(None, &snap).await?;
    let after = stored_projection(&f, 0).await?;
    assert_eq!(after["building"], "二栋");
    assert_eq!(after["arrival_check_in"], proof);

    // A missing event might be a revocation. A GET alone cannot fill it.
    snap.revision = (v + 2).to_string();
    let missing = stay_event(&snap, "pms.order.context_changed", "live")?;
    snap.revision = (v + 3).to_string();
    snap.observed_at = Utc::now();
    consume(
        &f,
        &stay_event(&snap, "pms.order.context_changed", "live")?,
        &snap,
    )
    .await?;
    assert!(stored_projection(&f, 0)
        .await?
        .get("arrival_check_in")
        .is_none());
    consume(&f, &missing, &snap).await?;
    assert_eq!(stored_projection(&f, 0).await?["arrival_check_in"], proof);
    sqlx::query("UPDATE qintopia_agent_os.welcome_sources SET execution_epoch=execution_epoch+1 WHERE source_instance=$1 AND property_id=$2")
        .bind(&snap.source).bind(&snap.property).execute(&f.welcome.pool).await?;
    snap.observed_at = Utc::now();
    f.welcome.apply_snapshot(None, &snap).await?;
    assert!(stored_projection(&f, 0)
        .await?
        .get("arrival_check_in")
        .is_none());
    Ok(())
}
