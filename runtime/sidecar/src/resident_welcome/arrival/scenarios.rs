//! Additional assertions run through the four enrolled resident-arrival scenarios.
use super::*;

async fn prepare(f: &Fixture, n: usize) -> Result<Value> {
    let c = context(f, n).await?;
    assert_eq!(c["phase"], "formal");
    let record = format!("recArrival{n}");
    request(
        f,
        n,
        json!({"operation":"prepare_formal","phase":"formal","basis_hash":c["basis_hash"],
        "display_name":format!("模拟{record}"),"verification_fields":verification_fields(&record)}),
    )
    .await
}

async fn image_request(f: &Fixture, n: usize) -> Result<Value> {
    let c = context(f, n).await?;
    let pair = prepare(f, n).await?;
    assert_eq!(pair["status"], "ready");
    assert_eq!(
        pair["text"],
        format!("欢迎 模拟recArrival{n} 来到社区，一起从容生活。")
    );
    Ok(
        json!({"operation":"begin","phase":"formal","part":"image","basis_hash":c["basis_hash"],
        "display_name":format!("模拟recArrival{n}"),"verification_fields":verification_fields(&format!("recArrival{n}")),
        "proof_hash":pair["proof_hash"],"artifact":c["card"]["artifact"],"content_hash":c["card"]["digest"]}),
    )
}

pub(super) async fn formal_receipts(f: &Fixture) -> Result<()> {
    // Unknown preview receipt fences a later check-in, even with a valid card.
    for n in 0..2 {
        setting(f, n, "direct", &["text", "image"], None, 0).await?;
        event(
            f,
            n,
            "pms.stay.checked_in",
            "live",
            StayState::InHouse,
            None,
        )
        .await?;
    }
    assert!(
        request(f, 0, json!({"operation":"context","phase":"formal"}))
            .await
            .is_err()
    );
    let args = image_request(f, 1).await?;
    // An authorized caller still cannot substitute a group nickname, a
    // private registered name or a different application for the public alias.
    for wrong_name in ["模拟群昵称", "模拟登记名"] {
        let mut forged = args.clone();
        forged["operation"] = json!("prepare_formal");
        forged["display_name"] = json!(wrong_name);
        assert_eq!(
            request(f, 1, forged).await.unwrap_err().to_string(),
            "source_changed"
        );
    }
    let mut wrong_fields = args.clone();
    wrong_fields["verification_fields"]["phone"] = json!("different");
    assert_eq!(
        request(f, 1, wrong_fields).await.unwrap_err().to_string(),
        "source_changed"
    );
    let mut missing = args.clone();
    missing
        .as_object_mut()
        .unwrap()
        .remove("verification_fields");
    assert!(request(f, 1, missing).await.is_err());
    let mut text_first = args.clone();
    text_first["part"] = json!("text");
    assert_eq!(
        request(f, 1, text_first).await.unwrap_err().to_string(),
        "part_order_required"
    );
    let (a, b) = tokio::join!(request(f, 1, args.clone()), request(f, 1, args.clone()));
    let results = [a?, b?];
    let started = results.iter().find(|r| r["status"] == "started").unwrap();
    assert_eq!(
        results.iter().filter(|r| r["status"] == "unknown").count(),
        1
    );
    let refresh = json!({"operation":"refresh_route","phase":"formal","part":"image",
        "attempt":started["attempt"],"basis_hash":args["basis_hash"]});
    for (key, bad) in [
        ("part", json!("text")),
        ("attempt", json!(Uuid::new_v4())),
        ("basis_hash", json!(digest(b"wrong"))),
        ("phase", json!("preview")),
    ] {
        let mut forged = refresh.clone();
        forged[key] = bad;
        assert!(request(f, 1, forged).await.is_err(), "{key}");
    }
    let mut close = json!({"operation":"finish","phase":"formal","part":"image","attempt":started["attempt"],"outcome":"unknown"});
    request(f, 1, close.clone()).await?;
    assert!(request(f, 1, refresh).await.is_err());
    assert_eq!(request(f, 1, args).await?["status"], "unknown");
    close["outcome"] = json!("not_sent");
    assert!(request(f, 1, close).await.is_err());
    assert!(f.welcome.reconcile_case(case(f, 1)).await?.is_empty());
    bump_epoch(f).await?;
    // Neither an unresolved preview image nor an unresolved formal image may
    // be bypassed by a fresh check-in in another activation.
    for n in 0..2 {
        event(
            f,
            n,
            "pms.stay.checked_in",
            "live",
            StayState::InHouse,
            None,
        )
        .await?;
        assert!(context(f, n).await.is_err());
    }
    Ok(())
}

async fn ahead_of_check_in(out_of_order: bool) -> Result<()> {
    for next in [
        "pms.order.context_changed",
        "pms.stay.arrangement_changed",
        "pms.stay.check_in_revoked",
        "pms.stay.checked_in",
    ] {
        let f = configured(false).await?;
        let projection = "SELECT v.projection FROM qintopia_agent_os.welcome_cases c
            JOIN qintopia_agent_os.welcome_source_versions v ON v.source_instance=c.source_instance
              AND v.property_id=c.property_id AND v.aggregate_type='order' AND v.aggregate_id=c.order_id
            WHERE c.id=$1";
        let raw: Value = sqlx::query_scalar(projection)
            .bind(case(&f, 0))
            .fetch_one(&f.welcome.pool)
            .await?;
        let mut snap: Snapshot = serde_json::from_value(raw)?;
        snap.revision = "11".into();
        snap.state = StayState::InHouse;
        snap.arrival_date = Some(snap.business_date);
        snap.observed_at = Utc::now();
        let origin = if next == "pms.stay.checked_in" {
            "historical_correction"
        } else {
            "live"
        };
        if out_of_order {
            // The worker with revision 11 committed first. Completing the
            // older claim must not overwrite any of the newer PMS facts.
            submit_observed(&f, next, origin, &snap, None).await?;
            assert!(context(&f, 0).await.is_err());
            let mut earlier = snap.clone();
            earlier.revision = "10".into();
            earlier.observed_at -= Duration::seconds(3);
            submit_observed(&f, "pms.stay.checked_in", "live", &earlier, None).await?;
            let latest: Value = sqlx::query_scalar(projection)
                .bind(case(&f, 0))
                .fetch_one(&f.welcome.pool)
                .await?;
            assert_eq!(latest["revision"], "11");
            assert_eq!(latest["observed_at"], json!(snap.observed_at));
            assert_eq!(
                latest.get("arrival_check_in").is_some(),
                next == "pms.order.context_changed"
            );
        } else {
            submit_observed(&f, "pms.stay.checked_in", "live", &snap, Some("10")).await?;
            assert!(context(&f, 0).await.is_err());
            // The same readback cannot turn a missing revision into evidence.
            f.welcome.apply_snapshot(None, &snap).await?;
            assert!(context(&f, 0).await.is_err());
            submit_observed(&f, next, origin, &snap, Some("11")).await?;
        }
        if next == "pms.order.context_changed" {
            assert_eq!(context(&f, 0).await?["phase"], "formal");
            // A confirmed check-in also loses authority across a gap,
            // even if the two endpoints are indistinguishable.
            snap.revision = "13".into();
            submit_observed(&f, next, "live", &snap, Some("13")).await?;
            assert!(context(&f, 0).await.is_err());
            let mut middle = snap.clone();
            if out_of_order {
                middle.revision = "12".into();
            }
            submit_observed(&f, next, "live", &middle, Some("12")).await?;
            assert_eq!(context(&f, 0).await?["phase"], "formal");
            snap.revision = "16".into();
            submit_observed(&f, next, "live", &snap, Some("16")).await?;
            assert!(context(&f, 0).await.is_err());
            submit_observed(
                &f,
                "pms.stay.check_in_revoked",
                "historical_correction",
                &snap,
                Some("14"),
            )
            .await?;
            assert!(context(&f, 0).await.is_err());
            submit_observed(&f, "pms.stay.checked_in", "live", &snap, Some("15")).await?;
            // A fresh proof supersedes the old one, without releasing the
            // manual hold imposed by the revocation.
            let latest: Value = sqlx::query_scalar(projection)
                .bind(case(&f, 0))
                .fetch_one(&f.welcome.pool)
                .await?;
            assert_eq!(latest["arrival_check_in"]["revision"], "15");
            assert!(
                matches!(context(&f, 0).await, Err(e) if e.to_string() == "case_or_route_not_ready")
            );
        } else {
            assert!(context(&f, 0).await.is_err(), "{next}");
        }
    }
    Ok(())
}

pub(super) async fn current_check_in() -> Result<()> {
    ahead_of_check_in(true).await?;
    ahead_of_check_in(false).await?;
    let f = configured(false).await?;
    for n in 0..2 {
        event(
            &f,
            n,
            "pms.stay.checked_in",
            "live",
            StayState::InHouse,
            None,
        )
        .await?;
        event(
            &f,
            n,
            "pms.order.context_changed",
            "live",
            StayState::InHouse,
            None,
        )
        .await?;
        assert_eq!(context(&f, n).await?["phase"], "formal");
    }
    // No past sends or manual holds. Both routes were active before check-in.
    // Neither a return to Reserved nor a move and move back restores the old event.
    event(
        &f,
        0,
        "pms.stay.arrangement_changed",
        "historical_correction",
        StayState::Reserved,
        None,
    )
    .await?;
    event(
        &f,
        0,
        "pms.stay.checked_in",
        "historical_correction",
        StayState::InHouse,
        Some("二栋"),
    )
    .await?;
    event(
        &f,
        1,
        "pms.stay.arrangement_changed",
        "historical_correction",
        StayState::InHouse,
        Some("一栋"),
    )
    .await?;
    let pending = || {
        fixture_request(
            &f.welcome.pool,
            &f.tenant,
            "synthetic",
            json!({"profile":"erhua","operation":"pending"}),
        )
    };
    assert_eq!(pending().await?["cases"], json!([]));
    for n in 0..2 {
        assert!(context(&f, n).await.is_err());
    }
    event(
        &f,
        1,
        "pms.stay.arrangement_changed",
        "historical_correction",
        StayState::InHouse,
        Some("二栋"),
    )
    .await?;
    assert!(context(&f, 1).await.is_err());
    event(
        &f,
        0,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    // A delayed check-in with an ahead-of-event readback neither grants a new
    // admission nor replaces a more recent confirmed one.
    for n in 0..2 {
        // The delayed event reads the current revision. It does not
        // create a new, otherwise unexplained revision of its own.
        let current:Value=sqlx::query_scalar("SELECT v.projection FROM qintopia_agent_os.welcome_cases c JOIN qintopia_agent_os.welcome_source_versions v ON v.source_instance=c.source_instance AND v.property_id=c.property_id AND v.aggregate_type='order' AND v.aggregate_id=c.order_id WHERE c.id=$1")
            .bind(case(&f,n)).fetch_one(&f.welcome.pool).await?;
        submit_observed(
            &f,
            "pms.stay.checked_in",
            "live",
            &serde_json::from_value(current)?,
            Some("1"),
        )
        .await?;
    }
    assert_eq!(pending().await?["cases"], json!([case(&f, 0)]));
    assert_eq!(context(&f, 0).await?["building"], "二栋");
    Ok(())
}

// Start with an actual retryable formal image. The reread can finish its
// network phase, but must wait for this case before taking any write-side row locks.
pub(super) async fn refresh_during_retry(f: &Fixture, mut wire: Value) -> Result<()> {
    use crate::resident_welcome::arrival::{fixture_formal_begin, fixture_refresh};
    let pool = &f.welcome.pool;
    let case_ref = case(f, 0);
    let mut args = image_request(f, 0).await?;
    let started = request(f, 0, args.clone()).await?;
    assert_eq!(started["status"], "started");
    let stopped = request(
        f,
        0,
        json!({"operation":"finish","phase":"formal","part":"image",
        "attempt":started["attempt"],"outcome":"not_sent"}),
    )
    .await?;
    assert_eq!(stopped["status"], "prepared");
    let basis = request(f, 0, json!({"operation":"refresh_route","phase":"formal"})).await?;
    let (read, observed) = std::sync::mpsc::channel();
    let refresh = fixture_refresh(
        pool,
        &f.tenant,
        "synthetic",
        json!({"operation":"refresh","case_ref":case_ref,"profile":"erhua","phase":"formal","basis_hash":basis["basis_hash"]}),
        move |_, _, _| {
            wire["observed_at"] = json!(Utc::now());
            read.send(())?;
            Ok(wire)
        },
    );
    tokio::pin!(refresh);
    let mut claim = pool.begin().await?;
    sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1,0))")
        .bind(format!("resident-arrival/{case_ref}"))
        .execute(&mut *claim)
        .await?;
    let wait = async {
        loop {
            let waiting:bool=sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM pg_locks
                WHERE locktype='advisory' AND NOT granted AND pg_backend_pid()=ANY(pg_blocking_pids(pid)))")
                .fetch_one(&mut *claim).await?;
            if waiting {
                return Ok::<_, sqlx::Error>(());
            }
            tokio::time::sleep(std::time::Duration::from_millis(10)).await;
        }
    };
    tokio::select! {
        early=&mut refresh=>anyhow::bail!("refresh did not wait for retry: {early:?}"),
        waited=tokio::time::timeout(std::time::Duration::from_secs(4),wait)=>waited??,
    };
    observed.try_recv()?;
    args["profile"] = json!("erhua");
    args["case_ref"] = json!(case_ref);
    let next = fixture_formal_begin(pool, &mut claim, &f.tenant, &args).await?;
    assert_eq!(next["status"], "started");
    assert_ne!(next["attempt"], started["attempt"]);
    // Roll back the simulated claimant. The host will actually send later.
    claim.rollback().await?;
    assert_eq!(refresh.await?["refreshed"], true);
    Ok(())
}

pub(super) async fn conflicting_receipts() -> Result<()> {
    let f = configured(true).await?;
    setting(&f, 0, "direct", &["image", "text"], None, 0).await?;
    card(&f, 0, false).await?;
    let preview = start(&f, 0, "image").await?;
    let mut receipt = json!({"operation":"finish","part":"image","attempt":preview["attempt"],
        "outcome":"sent","receipt":digest(b"same-channel-id")});
    for _ in 0..2 {
        assert_eq!(request(&f, 0, receipt.clone()).await?["status"], "sent");
    }
    let text = start(&f, 0, "text").await?;
    finish(&f, 0, "text", &text, "sent").await?;
    event(
        &f,
        0,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    let mut args = image_request(&f, 0).await?;
    let formal = request(&f, 0, args.clone()).await?;
    assert_eq!(formal["status"], "started");
    assert_ne!(formal["attempt"], preview["attempt"]);
    receipt["phase"] = json!("formal");
    receipt["attempt"] = formal["attempt"].clone();
    for _ in 0..2 {
        assert_eq!(request(&f, 0, receipt.clone()).await?["status"], "unknown");
    }
    assert_eq!(context(&f, 0).await?["parts"], json!({"image":"unknown"}));
    args["part"] = json!("text");
    assert_eq!(request(&f, 0, args).await?["status"], "unknown");
    let confirmed: i64 = sqlx::query_scalar("SELECT count(*) FROM qintopia_agent_os.resident_arrival_parts WHERE case_id=$1 AND status='sent'")
       .bind(case(&f,0)).fetch_one(&f.welcome.pool).await?;
    assert_eq!(confirmed, 2);
    let conflicting = sqlx::query("INSERT INTO qintopia_identity.source_identity_links(namespace,subject_type,source_ref,person_id,status,evidence_ref,confirmed_by)
        SELECT namespace,subject_type,'second-account',person_id,'confirmed',gen_random_uuid(),confirmed_by
        FROM qintopia_identity.source_identity_links WHERE namespace=$1 AND subject_type='qiwe_sender' AND status='confirmed'")
        .bind(format!("{}/qiwe",f.seed["source"].as_str().unwrap())).execute(&f.welcome.pool).await?;
    assert_eq!(conflicting.rows_affected(), 1);
    let unresolved = request(&f, 0, json!({"operation":"context","phase":"formal"})).await?;
    assert_eq!(unresolved["parts"], json!({"image":"unknown"}));
    assert!(unresolved.get("member").is_none() && unresolved["basis_hash"].is_null());

    // Explicit non-submission permits only the original pair, even before
    // rotation and even if the newly selected card is otherwise approved.
    let f = configured(true).await?;
    setting(&f, 0, "direct", &["image", "text"], None, 0).await?;
    event(
        &f,
        0,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    let original = card(&f, 0, false).await?;
    let started = request(&f, 0, image_request(&f, 0).await?).await?;
    assert_eq!(started["status"], "started");
    request(&f,0,json!({"operation":"finish","phase":"formal","part":"image","attempt":started["attempt"],"outcome":"not_sent"})).await?;
    // Replacing the image must leave the valid text binding intact, or
    // the earlier content eligibility check would mask the retry guard.
    sqlx::query("UPDATE qintopia_agent_os.welcome_artifact_bindings SET revoked_at=clock_timestamp() WHERE artifact_id=$1")
        .bind(original).execute(&f.welcome.pool).await?;
    let replacement = card(&f, 0, false).await?;
    assert_ne!(original, replacement);
    let changed = image_request(&f, 0).await?;
    assert_eq!(changed["artifact"], json!(replacement));
    assert_eq!(
        request(&f, 0, changed).await.unwrap_err().to_string(),
        "arrival_phase_conflict"
    );

    // Two different cases do not share a case lock. Concurrent finishes
    // for one channel receipt must still result in a single confirmation.
    let f = configured(true).await?;
    let first = start(&f, 0, "text").await?;
    let second = start(&f, 1, "text").await?;
    let ack = |started: &Value| {
        json!({"operation":"finish","part":"text",
        "attempt":started["attempt"],"outcome":"sent","receipt":digest(b"concurrent-receipt")})
    };
    let (left, right) = tokio::join!(request(&f, 0, ack(&first)), request(&f, 1, ack(&second)));
    let outcomes = [left?, right?];
    for status in ["sent", "unknown"] {
        assert_eq!(outcomes.iter().filter(|v| v["status"] == status).count(), 1);
    }
    assert_eq!(request(&f, 0, ack(&first)).await?, outcomes[0]);
    assert_eq!(request(&f, 1, ack(&second)).await?, outcomes[1]);
    Ok(())
}

async fn missing_public_alias() -> Result<()> {
    let f = configured(false).await?;
    setting(&f, 1, "direct", &["image", "text"], None, 0).await?;
    event(
        &f,
        1,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    let mut fields = verification_fields("recArrival1");
    fields["nickname"] = json!("");
    let hash = digest(&serde_json::to_vec(&json!({"fields":fields,
        "valid":true,"consent_active":true}))?);
    sqlx::query("UPDATE qintopia_agent_os.welcome_applications a SET field_hash=$2 FROM qintopia_agent_os.welcome_cases c WHERE c.id=$1 AND a.id=c.application_id")
        .bind(case(&f,1)).bind(hash).execute(&f.welcome.pool).await?;
    card(&f, 1, false).await?;
    let c = context(&f, 1).await?;
    let mut args = json!({"operation":"prepare_formal","phase":"formal","basis_hash":c["basis_hash"],
        "display_name":"模拟登记名","verification_fields":fields});
    assert_eq!(
        request(&f, 1, args.clone()).await.unwrap_err().to_string(),
        "source_changed"
    );
    args["display_name"] = json!("新伙伴");
    let good = request(&f, 1, args).await?;
    assert_eq!(good["text"], "欢迎 新伙伴 来到社区，一起从容生活。");
    fields["name_public"] = json!(true);
    let hash = digest(&serde_json::to_vec(
        &json!({"fields":fields,"valid":true,"consent_active":true}),
    )?);
    sqlx::query("UPDATE qintopia_agent_os.welcome_applications a SET field_hash=$2 FROM qintopia_agent_os.welcome_cases c WHERE c.id=$1 AND a.id=c.application_id")
        .bind(case(&f,1)).bind(hash).execute(&f.welcome.pool).await?;
    let c = context(&f, 1).await?;
    let permitted = request(
        &f,
        1,
        json!({"operation":"prepare_formal","phase":"formal","basis_hash":c["basis_hash"],
        "display_name":"模拟登记名","verification_fields":fields}),
    )
    .await?;
    assert_eq!(
        permitted["text"],
        "欢迎 模拟登记名 来到社区，一起从容生活。"
    );
    Ok(())
}

pub(super) async fn approval_and_membership() -> Result<()> {
    missing_public_alias().await?;
    let f = configured(false).await?;
    setting(&f, 0, "review", &["image", "text"], None, 0).await?;
    event(
        &f,
        0,
        "pms.stay.checked_in",
        "baseline",
        StayState::InHouse,
        None,
    )
    .await?;
    assert!(context(&f, 0).await.is_err());
    event(
        &f,
        0,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    card(&f, 0, false).await?;
    let pool = &f.welcome.pool;
    sqlx::query("UPDATE qintopia_agent_os.welcome_members SET observed_at=clock_timestamp()-interval '2 minutes' WHERE target_id=$1")
        .bind(target(&f,0)).execute(pool).await?;
    assert_eq!(
        prepare(&f, 0).await.unwrap_err().to_string(),
        "current_target_membership_required"
    );
    let before = context(&f, 0).await?;
    let mut args = json!({"operation":"prepare_formal","phase":"formal","basis_hash":before["basis_hash"],
        "display_name":"模拟recArrival0","verification_fields":verification_fields("recArrival0"),
        "member_observed_at":Utc::now()-Duration::minutes(2)});
    assert_eq!(
        request(&f, 0, args.clone()).await.unwrap_err().to_string(),
        "current_target_membership_required"
    );
    args["member_observed_at"] = json!(Utc::now());
    assert_eq!(request(&f, 0, args).await?["status"], "awaiting_approval");
    assert_eq!(prepare(&f, 0).await?, json!({"status":"awaiting_approval"}));
    // Supply existing decisions via the shared test fixture, without a
    // handoff from the arrival host. Neither an incomplete nor a revoked
    // decision may allow a send or trigger a new review task.
    let items = artifacts(&f, 0).await?;
    assert_eq!(items.len(), 2);
    assert!(approve(&f, 0, &items[0], f.stewards[1]).await.is_err());
    let first = approve(&f, 0, &items[0], f.stewards[0]).await?;
    assert_eq!(prepare(&f, 0).await?["status"], "awaiting_approval");
    approve(&f, 0, &items[1], f.stewards[0]).await?;
    let args = image_request(&f, 0).await?;
    sqlx::query("UPDATE qintopia_agent_os.welcome_members SET current=false WHERE target_id=$1")
        .bind(target(&f, 0))
        .execute(pool)
        .await?;
    assert!(request(&f, 0, args.clone()).await.is_err());
    sqlx::query("UPDATE qintopia_agent_os.welcome_members SET current=true WHERE target_id=$1")
        .bind(target(&f, 0))
        .execute(pool)
        .await?;
    f.welcome
        .foundation_revoke_approval(&f.tenant, f.stewards[0], id(&first["approval_ref"]), 1)
        .await?;
    assert!(request(&f, 0, args).await.is_err());
    assert_eq!(prepare(&f, 0).await?["status"], "awaiting_approval");
    let count: i64 = sqlx::query_scalar(
        "SELECT count(*) FROM qintopia_agent_os.welcome_actions WHERE case_id=$1",
    )
    .bind(case(&f, 0))
    .fetch_one(pool)
    .await?;
    assert_eq!(count, 0);
    let review_created: bool = sqlx::query_scalar(
        "SELECT EXISTS(SELECT 1 FROM qintopia_agent_os.work_items
         WHERE work_item_type='welcome_review' AND payload->>'case_ref'=$1)",
    )
    .bind(case(&f, 0).to_string())
    .fetch_one(pool)
    .await?;
    assert!(!review_created);
    // Withdraw one approval after a valid in-flight image attempt. The host
    // must verify both original decisions again without refreshing membership.
    let replacement = approve(&f, 0, &items[0], f.stewards[0]).await?;
    let mut verify = image_request(&f, 0).await?;
    let claim = request(&f, 0, verify.clone()).await?;
    assert_eq!(claim["status"], "started");
    verify["operation"] = json!("verify_formal");
    assert!(request(&f, 0, verify.clone()).await.is_err());
    verify["attempt"] = json!(Uuid::new_v4());
    assert!(request(&f, 0, verify.clone()).await.is_err());
    verify["attempt"] = claim["attempt"].clone();
    assert_eq!(
        request(&f, 0, verify.clone()).await?,
        json!({"verified":true})
    );
    let mut forged = verify.clone();
    forged["proof_hash"] = json!(digest(b"different proof"));
    assert!(request(&f, 0, forged).await.is_err());
    f.welcome
        .foundation_revoke_approval(
            &f.tenant,
            f.stewards[0],
            id(&replacement["approval_ref"]),
            1,
        )
        .await?;
    assert!(request(&f, 0, verify).await.is_err());
    assert_eq!(
        request(
            &f,
            0,
            json!({"operation":"finish","part":"image","phase":"formal",
        "attempt":claim["attempt"],"outcome":"not_sent"})
        )
        .await?["status"],
        "prepared"
    );
    formal_without_preview(&f).await?;
    preview_before_resume(&["image", "text"], false).await?;
    preview_before_resume(&["image", "text"], true).await?;
    preview_before_resume(&["text"], true).await
}

// A departure and a capability revocation must both serialize with the
// actual claim. NO KEY UPDATE models changing a flag, not deleting the row.
async fn claim_locks(f: &Fixture, args: &Value) -> Result<()> {
    use crate::resident_welcome::arrival::fixture_formal_begin;
    let pool = &f.welcome.pool;
    let mut req = args.clone();
    req["case_ref"] = json!(case(f, 1));
    req["profile"] = json!("erhua");
    let mut tx = pool.begin().await?;
    let claim = fixture_formal_begin(pool, &mut tx, &f.tenant, &req).await?;
    assert_eq!(claim["status"], "started");
    let departure = "SELECT identity_link_id FROM qintopia_agent_os.welcome_members
        WHERE target_id=$1 AND current FOR NO KEY UPDATE NOWAIT";
    let revoke = "SELECT capability_key FROM qintopia_agent_os.capabilities
        WHERE capability_key='resident_arrival.forward' FOR NO KEY UPDATE NOWAIT";
    for err in [
        sqlx::query(departure)
            .bind(target(f, 1))
            .fetch_all(pool)
            .await
            .unwrap_err(),
        sqlx::query(revoke).fetch_one(pool).await.unwrap_err(),
    ] {
        assert_eq!(
            err.as_database_error().and_then(|db| db.code()).as_deref(),
            Some("55P03")
        );
    }
    tx.rollback().await?;
    sqlx::query(departure)
        .bind(target(f, 1))
        .fetch_one(pool)
        .await?;
    sqlx::query(revoke).fetch_one(pool).await?;

    // Keep the negative fixtures transaction-local. No other scenario
    // should observe the capability being switched off or its caller removed.
    let changes = [
        "UPDATE qintopia_agent_os.capabilities SET enabled=false
         WHERE capability_key='resident_arrival.forward'",
        "UPDATE qintopia_agent_os.capabilities SET allowed_callers=array_remove(allowed_callers,'erhua')
         WHERE capability_key='resident_arrival.forward'",
    ];
    for change in changes {
        let mut tx = pool.begin().await?;
        let result = sqlx::query(change).execute(&mut *tx).await?;
        assert_eq!(result.rows_affected(), 1);
        let err = fixture_formal_begin(pool, &mut tx, &f.tenant, &req)
            .await
            .unwrap_err();
        assert_eq!(err.to_string(), "case_or_route_not_ready");
        tx.rollback().await?;
    }
    Ok(())
}

async fn formal_without_preview(f: &Fixture) -> Result<()> {
    setting(f, 1, "direct", &["image", "text"], None, 0).await?;
    event(
        f,
        1,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    card(f, 1, false).await?;
    // A pre-commit cancellation can be retried. Its stale result cannot
    // finish the new attempt or overwrite its confirmed receipt.
    let args = image_request(f, 1).await?;
    claim_locks(f, &args).await?;
    let first = request(f, 1, args.clone()).await?;
    let mut cancelled = json!({"operation":"finish","phase":"formal","part":"image",
        "attempt":first["attempt"],"outcome":"not_sent"});
    assert_eq!(
        request(f, 1, cancelled.clone()).await?["status"],
        "prepared"
    );
    let retry = request(f, 1, args.clone()).await?;
    assert_ne!(retry["attempt"], first["attempt"]);
    cancelled["attempt"] = retry["attempt"].clone();
    assert_eq!(
        request(f, 1, cancelled.clone()).await?["status"],
        "prepared"
    );
    // A new epoch needs its own qualifying event. Neither the old request
    // nor the historical correction is an admissible retry.
    bump_epoch(f).await?;
    assert!(request(f, 1, args.clone()).await.is_err());
    event(
        f,
        1,
        "pms.stay.checked_in",
        "historical_correction",
        StayState::InHouse,
        None,
    )
    .await?;
    assert!(context(f, 1).await.is_err());
    event(
        f,
        1,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    assert!(request(f, 1, args).await.is_err());
    let args = image_request(f, 1).await?;
    // A retryable flag by itself is insufficient. Only the exact
    // previous attempt can supply evidence of a pre-channel stop.
    let pool = &f.welcome.pool;
    let mut tx = pool.begin().await?;
    let mut req = args.clone();
    req["case_ref"] = json!(case(f, 1));
    req["profile"] = json!("erhua");
    let changed = sqlx::query(
        "UPDATE qintopia_agent_os.welcome_actions SET attempt_id=gen_random_uuid()
        WHERE case_id=$1 AND status='retryable' AND part='image' AND phase='formal'",
    )
    .bind(case(f, 1))
    .execute(&mut *tx)
    .await?;
    assert_eq!(changed.rows_affected(), 1);
    let err =
        crate::resident_welcome::arrival::fixture_formal_begin(pool, &mut tx, &f.tenant, &req)
            .await
            .unwrap_err();
    assert_eq!(err.to_string(), "arrival_phase_conflict");
    tx.rollback().await?;
    let second = request(f, 1, args.clone()).await?;
    assert_eq!(second["status"], "started");
    assert_ne!(retry["attempt"], second["attempt"]);
    cancelled["outcome"] = json!("sent");
    cancelled["receipt"] = json!(digest(b"stale"));
    assert!(request(f, 1, cancelled).await.is_err());
    let sent = json!({"operation":"finish","phase":"formal","part":"image",
        "attempt":second["attempt"],"outcome":"sent","receipt":digest(b"confirmed")});
    request(f, 1, sent.clone()).await?;
    request(f, 1, sent).await?;
    // Simulate a stop after image confirmation but before the first text claim.
    bump_epoch(f).await?;
    assert!(context(f, 1).await.is_err());
    event(
        f,
        1,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    let restored = context(f, 1).await?;
    assert_eq!(restored["parts"], json!({"image":"sent"}));
    assert_eq!(request(f, 1, args.clone()).await?["status"], "sent");
    let changed = json!({"operation":"prepare_formal","phase":"formal",
        "basis_hash":restored["basis_hash"],"display_name":"新伙伴","verification_fields":args["verification_fields"]});
    assert_eq!(
        request(f, 1, changed).await.unwrap_err().to_string(),
        "source_changed"
    );
    // A new restriction between parts pauses only the outstanding text.
    setting(f, 1, "review", &["image", "text"], None, 1).await?;
    assert_eq!(prepare(f, 1).await?["status"], "awaiting_approval");
    assert_eq!(request(f, 1, args).await?["status"], "sent");
    let current = context(f, 1).await?;
    assert_eq!(current["parts"], json!({"image":"sent"}));
    resume_same_welcome(f, &current, id(&second["attempt"])).await?;
    let unexpected: bool = sqlx::query_scalar(
        "SELECT EXISTS(SELECT 1 FROM qintopia_agent_os.resident_arrival_parts WHERE case_id=$1
         UNION ALL SELECT 1 FROM qintopia_agent_os.work_items
         WHERE work_item_type='welcome_review' AND payload->>'case_ref'=$1::uuid::text)",
    )
    .bind(case(f, 1))
    .fetch_one(&f.welcome.pool)
    .await?;
    assert!(!unexpected);
    Ok(())
}

async fn resume_same_welcome(f: &Fixture, current: &Value, image_attempt: Uuid) -> Result<()> {
    let items = artifacts(f, 1).await?;
    let image = items.iter().find(|v| v["kind"] == "welcome_card").unwrap();
    let text = items.iter().find(|v| v["kind"] == "welcome_text").unwrap();
    let steward = f.stewards[1];
    approve(f, 1, image, steward).await?;
    assert_eq!(prepare(f, 1).await?["status"], "awaiting_approval");
    let approval = approve(f, 1, text, steward).await?;
    let ready = prepare(f, 1).await?;
    assert_eq!(ready["status"], "ready");
    let mut args = json!({"operation":"begin","phase":"formal","part":"text",
        "basis_hash":current["basis_hash"],"display_name":"模拟recArrival1","proof_hash":ready["proof_hash"],
        "verification_fields":verification_fields("recArrival1"),
        "content_hash":digest(ready["text"].as_str().unwrap().as_bytes())});
    f.welcome
        .foundation_revoke_approval(&f.tenant, steward, id(&approval["approval_ref"]), 1)
        .await?;
    assert_eq!(prepare(f, 1).await?["status"], "awaiting_approval");
    assert!(request(f, 1, args.clone()).await.is_err());
    approve(f, 1, text, steward).await?;
    let renewed = prepare(f, 1).await?;
    assert_eq!(renewed["status"], "ready");
    assert_ne!(renewed["proof_hash"], ready["proof_hash"]);
    assert!(request(f, 1, args.clone()).await.is_err());
    args["proof_hash"] = renewed["proof_hash"].clone();
    resume_text_after_epoch(f, args).await?;
    assert_eq!(
        context(f, 1).await?["parts"],
        json!({"image":"sent","text":"sent"})
    );
    let original: Uuid = sqlx::query_scalar(
        "SELECT attempt_id FROM qintopia_agent_os.welcome_actions
        WHERE case_id=$1 AND phase='formal' AND part='image' AND status='succeeded'",
    )
    .bind(case(f, 1))
    .fetch_one(&f.welcome.pool)
    .await?;
    assert_eq!(original, image_attempt);
    let leaked: bool = sqlx::query_scalar(
        "SELECT EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_actions a
         JOIN qintopia_agent_os.work_items w ON w.id=a.work_item_id
         JOIN qintopia_agent_os.artifacts art ON art.id=a.artifact_id
         LEFT JOIN qintopia_agent_os.work_item_events e ON e.work_item_id=w.id
         WHERE a.case_id=$1 AND concat_ws(' ',a.foundation_basis::text,w.payload::text,
            w.metadata::text,art.content_text,e.data::text) ~ '13800138000|模拟登记名|verification_fields')",
    )
    .bind(case(f, 1))
    .fetch_one(&f.welcome.pool)
    .await?;
    assert!(!leaked);
    bump_epoch(f).await?;
    event(
        f,
        1,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    assert!(context(f, 1).await.is_err());
    Ok(())
}

async fn resume_text_after_epoch(f: &Fixture, mut args: Value) -> Result<()> {
    let first = request(f, 1, args.clone()).await?;
    assert_eq!(first["status"], "started");
    let mut finish = json!({"operation":"finish","phase":"formal","part":"text",
        "attempt":first["attempt"],"outcome":"not_sent"});
    assert_eq!(request(f, 1, finish.clone()).await?["status"], "prepared");
    bump_epoch(f).await?;
    assert!(context(f, 1).await.is_err());
    event(
        f,
        1,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    let next = context(f, 1).await?;
    assert_eq!(next["parts"], json!({"image":"sent"}));
    assert!(request(f, 1, args.clone()).await.is_err());
    args["basis_hash"] = next["basis_hash"].clone();
    let current = prepare(f, 1).await?;
    assert_eq!(current["status"], "ready");
    args["proof_hash"] = current["proof_hash"].clone();
    let claim = request(f, 1, args.clone()).await?;
    assert_eq!(claim["status"], "started");
    assert_ne!(claim["attempt"], first["attempt"]);
    assert_eq!(
        context(f, 1).await?["parts"],
        json!({"image":"sent","text":"sending"})
    );
    finish["outcome"] = json!("sent");
    finish["receipt"] = json!(digest(b"confirmed-text"));
    assert!(request(f, 1, finish.clone()).await.is_err());
    finish["attempt"] = claim["attempt"].clone();
    assert_eq!(request(f, 1, finish).await?["status"], "sent");
    assert_eq!(request(f, 1, args).await?["status"], "sent");
    Ok(())
}

async fn preview_before_resume(parts: &[&str], renewed: bool) -> Result<()> {
    let f = configured(true).await?;
    let case_ref = case(&f, 1);
    setting(&f, 1, "direct", &["image", "text"], None, 0).await?;
    if parts.contains(&"image") {
        card(&f, 1, false).await?;
    }
    let mut attempts = vec![];
    for &part in parts {
        let claim = start(&f, 1, part).await?;
        finish(&f, 1, part, &claim, "sent").await?;
        attempts.push(id(&claim["attempt"]));
    }
    if renewed {
        bump_epoch(&f).await?;
        assert!(context(&f, 1).await.is_err());
        event(
            &f,
            1,
            "pms.stay.checked_in",
            "historical_correction",
            StayState::InHouse,
            None,
        )
        .await?;
        assert!(context(&f, 1).await.is_err());
    }
    event(
        &f,
        1,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    if renewed {
        assert!(
            request(&f, 1, json!({"operation":"context","phase":"preview"}))
                .await
                .is_err()
        );
        assert_eq!(context(&f, 1).await?["phase"], "formal");
    }
    if !parts.contains(&"image") {
        card(&f, 1, false).await?;
    }
    let mut args = image_request(&f, 1).await?;
    let image = request(&f, 1, args.clone()).await?;
    request(
        &f,
        1,
        json!({"operation":"finish","phase":"formal","part":"image",
        "attempt":image["attempt"],"outcome":"sent","receipt":digest(b"formal-image")}),
    )
    .await?;
    args["part"] = json!("text");
    args["artifact"] = Value::Null;
    args["content_hash"] = json!(digest(
        prepare(&f, 1).await?["text"].as_str().unwrap().as_bytes()
    ));
    resume_text_after_epoch(&f, args).await?;
    let prior: Vec<Uuid> = sqlx::query_scalar(
        "SELECT attempt_id FROM qintopia_agent_os.resident_arrival_parts
          WHERE case_id=$1 AND status='sent' ORDER BY part",
    )
    .bind(case_ref)
    .fetch_all(&f.welcome.pool)
    .await?;
    assert_eq!(prior, attempts);
    Ok(())
}

pub(super) async fn bump_epoch(f: &Fixture) -> Result<()> {
    sqlx::query("UPDATE qintopia_agent_os.welcome_sources SET execution_epoch=execution_epoch+1 WHERE source_instance=$1")
        .bind(f.seed["source"].as_str()).execute(&f.welcome.pool).await?;
    Ok(())
}

async fn confirmation_after_preview() -> Result<()> {
    let f = configured(true).await?;
    let pool = &f.welcome.pool;
    let steward = f.stewards[0];
    let reviewer = f.stewards[1];
    assign(&f.people, &f.owner, reviewer, scope(&f, 0), None).await?;
    setting(&f, 0, "direct", &["image", "text"], None, 0).await?;
    let preview = start(&f, 0, "text").await?;
    finish(&f, 0, "text", &preview, "sent").await?;
    card(&f, 0, false).await?;
    event(
        &f,
        0,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    assert_eq!(context(&f, 0).await?["phase"], "preview");
    // Change only publication, preserving the rule author's route binding.
    let update="UPDATE qintopia_agent_os.collaboration_grants g SET decision_mode=$3,reviewer_person_id=$4
        FROM qintopia_agent_os.agent_collaborations c JOIN qintopia_agent_os.collaboration_appointments a ON a.id=c.appointment_id
        WHERE g.collaboration_id=c.id AND g.tenant_key=$1 AND a.person_id=$2 AND g.action_key='publish' AND g.status='active'";
    let updated = sqlx::query(update)
        .bind(&f.tenant)
        .bind(steward)
        .bind("confirmation")
        .bind(reviewer)
        .execute(pool)
        .await?;
    assert_eq!(updated.rows_affected(), 1);
    assert!(
        request(&f, 0, json!({"operation":"context","phase":"preview"}))
            .await
            .is_err()
    );
    assert_eq!(prepare(&f, 0).await?["status"], "awaiting_approval");
    let pair = artifacts(&f, 0).await?;
    assert_eq!(pair.len(), 2);
    let card = pair
        .iter()
        .find(|item| item["kind"] == "welcome_card")
        .unwrap();
    let greeting = pair
        .iter()
        .find(|item| item["kind"] == "welcome_text")
        .unwrap();
    let approved = approve(&f, 0, card, reviewer).await?;
    assert_eq!(prepare(&f, 0).await?["status"], "awaiting_approval");
    approve(&f, 0, greeting, reviewer).await?;
    let original = image_request(&f, 0).await?;
    let prior = request(&f, 0, original.clone()).await?;
    request(
        &f,
        0,
        json!({"operation":"finish","phase":"formal","part":"image",
        "attempt":prior["attempt"],"outcome":"not_sent"}),
    )
    .await?;
    // Real revocation commits cancellation of the action and its work.
    f.welcome
        .foundation_revoke_approval(&f.tenant, reviewer, id(&approved["approval_ref"]), 1)
        .await?;
    assert_eq!(prepare(&f, 0).await?["status"], "awaiting_approval");
    let states: (String, String) = sqlx::query_as("SELECT a.status,w.status
        FROM qintopia_agent_os.welcome_actions a JOIN qintopia_agent_os.work_items w ON w.id=a.work_item_id
        WHERE a.case_id=$1 AND a.phase='formal' AND a.part='image'").bind(case(&f,0)).fetch_one(pool).await?;
    assert_eq!(states, ("cancelled".into(), "cancelled".into()));
    sqlx::query(update)
        .bind(&f.tenant)
        .bind(steward)
        .bind("autonomous")
        .bind(None::<Uuid>)
        .execute(pool)
        .await?;
    assert_eq!(context(&f, 0).await?["phase"], "formal");
    assert!(
        request(&f, 0, json!({"operation":"context","phase":"preview"}))
            .await
            .is_err()
    );
    assert!(request(&f, 0, original).await.is_err());
    let mut args = image_request(&f, 0).await?;
    // Neither a missing pre-channel proof nor different content can
    // reactivate cancelled work, even with fresh publication rights.
    for change in [
        "UPDATE qintopia_agent_os.welcome_actions SET attempt_id=gen_random_uuid()",
        "UPDATE qintopia_agent_os.welcome_actions SET foundation_basis=jsonb_set(foundation_basis,'{arrival_content}','{}')",
    ] {
        let mut tx = pool.begin().await?;
        let changed=sqlx::query(&format!("{change} WHERE case_id=$1 AND phase='formal' AND part='image' AND status='cancelled'"))
            .bind(case(&f,0)).execute(&mut *tx).await?;
        assert_eq!(changed.rows_affected(),1);
        let mut untrusted=args.clone();
        untrusted["case_ref"]=json!(case(&f,0));
        untrusted["profile"]=json!("erhua");
        let denied=crate::resident_welcome::arrival::fixture_formal_begin(pool,&mut tx,&f.tenant,&untrusted)
            .await.unwrap_err();
        assert_eq!(denied.to_string(),"arrival_phase_conflict");
        tx.rollback().await?;
    }
    let image = request(&f, 0, args.clone()).await?;
    assert_ne!(image["attempt"], prior["attempt"]);
    request(
        &f,
        0,
        json!({"operation":"finish","phase":"formal","part":"image","attempt":image["attempt"],
        "outcome":"sent","receipt":digest(b"confirmed")}),
    )
    .await?;
    let c = context(&f, 0).await?;
    assert_eq!(c["phase"], "formal");
    assert_eq!(c["parts"], json!({"image":"sent"}));
    let fresh = prepare(&f, 0).await?;
    args["part"] = json!("text");
    args["artifact"] = Value::Null;
    args["basis_hash"] = c["basis_hash"].clone();
    args["proof_hash"] = fresh["proof_hash"].clone();
    args["content_hash"] = json!(digest(fresh["text"].as_str().unwrap().as_bytes()));
    let text = request(&f, 0, args).await?;
    assert_eq!(text["status"], "started");
    request(
        &f,
        0,
        json!({"operation":"finish","phase":"formal","part":"text","attempt":text["attempt"],
        "outcome":"sent","receipt":digest(b"confirmed-text")}),
    )
    .await?;
    assert!(
        request(&f, 0, json!({"operation":"context","phase":"preview"}))
            .await
            .is_err()
    );
    let pending = request(&f, 0, json!({"operation":"pending"})).await?;
    assert!(!pending["cases"]
        .as_array()
        .unwrap()
        .contains(&json!(case(&f, 0))));
    let count: i64 = sqlx::query_scalar(
        "SELECT count(*) FROM qintopia_agent_os.resident_arrival_parts WHERE case_id=$1",
    )
    .bind(case(&f, 0))
    .fetch_one(pool)
    .await?;
    assert_eq!(count, 1);
    Ok(())
}

async fn prepared_before_cutover() -> Result<()> {
    let f = configured(false).await?;
    let pool = &f.welcome.pool;
    let case_ref = case(&f, 0);
    let target_ref = target(&f, 0);
    let saved:Value=sqlx::query_scalar("DELETE FROM qintopia_agent_os.resident_arrival_routes r WHERE target_id=$1 RETURNING to_jsonb(r)").bind(target_ref).fetch_one(pool).await?;
    sqlx::query("UPDATE qintopia_agent_os.collaboration_local_executors SET available=true WHERE tenant_key=$1 AND agent_key='anan'").bind(&f.tenant).execute(pool).await?;
    setting(&f, 0, "direct", &["image", "text"], None, 0).await?;
    card(&f, 0, false).await?;
    let before = f
        .welcome
        .foundation_prepare(case_ref, target_ref, "formal")
        .await?;
    assert_eq!(before["actions"].as_array().unwrap().len(), 2);
    let pending="SELECT count(*) FROM qintopia_agent_os.welcome_actions a JOIN qintopia_agent_os.work_items w ON a.work_item_id=w.id WHERE a.case_id=$1 AND a.phase='formal' AND a.status='prepared' AND a.attempt_id IS NULL AND a.receipt_hash IS NULL AND w.requester_agent='anan' AND w.target_agent='erhua' AND w.attempts=0 AND w.status='awaiting_publish'";
    let count: i64 = sqlx::query_scalar(pending)
        .bind(case_ref)
        .fetch_one(pool)
        .await?;
    assert_eq!(count, 2);

    sqlx::query("UPDATE qintopia_agent_os.collaboration_local_executors SET available=false WHERE tenant_key=$1 AND agent_key<>'erhua'").bind(&f.tenant).execute(pool).await?;
    sqlx::query("INSERT INTO qintopia_agent_os.resident_arrival_routes SELECT * FROM jsonb_populate_record(null::qintopia_agent_os.resident_arrival_routes,$1)").bind(saved).execute(pool).await?;
    let old = f
        .welcome
        .foundation_prepare(case_ref, target_ref, "formal")
        .await?;
    assert_eq!(old["waiting"][0]["reason"], "resident_arrival_owned");
    assert!(context(&f, 0).await.is_err());

    event(
        &f,
        0,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    let args = image_request(&f, 0).await?;

    // Even one previously claimed part makes the pair unsafe to adopt.
    let change="UPDATE qintopia_agent_os.welcome_actions SET fence=$2 WHERE case_id=$1 AND phase='formal' AND part='text'";
    sqlx::query(change)
        .bind(case_ref)
        .bind(1_i64)
        .execute(pool)
        .await?;
    assert!(request(&f, 0, args.clone()).await.is_err());
    sqlx::query(change)
        .bind(case_ref)
        .bind(0_i64)
        .execute(pool)
        .await?;
    let claim = request(&f, 0, args.clone()).await?;
    assert_eq!(claim["status"], "started");
    assert_eq!(request(&f, 0, args.clone()).await?["status"], "unknown");
    request(
        &f,
        0,
        json!({"operation":"finish","phase":"formal","part":"image",
        "attempt":claim["attempt"],"outcome":"not_sent"}),
    )
    .await?;
    let image = request(&f, 0, args.clone()).await?;
    assert_eq!(image["status"], "started");
    assert_ne!(image["attempt"], claim["attempt"]);
    request(
        &f,
        0,
        json!({"operation":"finish","phase":"formal","part":"image",
        "attempt":image["attempt"],"outcome":"sent","receipt":digest(b"image")}),
    )
    .await?;
    // A prepared legacy text is not a delivery attempt. Only the new
    // live check-in can allow it, and never after a prior claim.
    bump_epoch(&f).await?;
    assert!(context(&f, 0).await.is_err());
    event(
        &f,
        0,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    sqlx::query(change)
        .bind(case_ref)
        .bind(1_i64)
        .execute(pool)
        .await?;
    assert!(image_request(&f, 0).await.is_err());
    sqlx::query(change)
        .bind(case_ref)
        .bind(0_i64)
        .execute(pool)
        .await?;
    // Hold the first reader's shared lock on the confirmed image while
    // another connection resolves the same pair for a PMS reread.
    let mut reader = pool.begin().await?;
    sqlx::query("SELECT 1 FROM qintopia_agent_os.welcome_actions WHERE case_id=$1 AND phase='formal' AND part='image' FOR SHARE")
        .bind(case_ref).fetch_one(&mut *reader).await?;
    let read = tokio::time::timeout(
        std::time::Duration::from_secs(3),
        request(&f, 0, json!({"operation":"refresh_route","phase":"formal"})),
    )
    .await??;
    assert_eq!(read["phase"], "formal");
    reader.commit().await?;
    let mut text = image_request(&f, 0).await?;
    assert_eq!(request(&f, 0, text.clone()).await?["status"], "sent");
    text["part"] = json!("text");
    text["artifact"] = Value::Null;
    text["content_hash"] = json!(digest(
        prepare(&f, 0).await?["text"].as_str().unwrap().as_bytes()
    ));
    let started = request(&f, 0, text.clone()).await?;
    assert_eq!(started["status"], "started");
    request(
        &f,
        0,
        json!({"operation":"finish","phase":"formal","part":"text",
        "attempt":started["attempt"],"outcome":"unknown"}),
    )
    .await?;
    assert_eq!(request(&f, 0, text).await?["status"], "unknown");
    let original: Uuid = sqlx::query_scalar("SELECT attempt_id FROM qintopia_agent_os.welcome_actions
        WHERE case_id=$1 AND phase='formal' AND part='image' AND status='succeeded' AND receipt_hash=$2")
        .bind(case_ref).bind(digest(b"image")).fetch_one(pool).await?;
    assert_eq!(original, id(&image["attempt"]));
    let count:i64=sqlx::query_scalar("SELECT count(*) FROM qintopia_agent_os.welcome_actions a
       JOIN qintopia_agent_os.work_items w ON a.work_item_id=w.id WHERE a.case_id=$1 AND a.phase='formal'
       AND a.status IN ('succeeded','unknown') AND w.requester_agent='anan' AND w.target_agent='erhua'")
       .bind(case_ref).fetch_one(pool).await?;
    assert_eq!(count, 2);
    Ok(())
}

async fn legacy_preview_receipt(switched: bool) -> Result<()> {
    let f = configured(true).await?;
    let pool = &f.welcome.pool;
    let text = start(&f, 0, "text").await?;
    finish(&f, 0, "text", &text, "sent").await?;
    // Legacy ingestion lacked arrival_epoch. Only one of the two stays
    // actually has a confirmed preview in this execution epoch.
    sqlx::query(
        "UPDATE qintopia_agent_os.work_items w SET metadata=w.metadata-'arrival_epoch',
        requester_agent='anan',target_agent='anan' FROM qintopia_agent_os.welcome_inbox i
        WHERE i.source_instance=$1 AND i.work_item_id=w.id",
    )
    .bind(f.seed["source"].as_str())
    .execute(pool)
    .await?;
    let pending = || {
        fixture_request(
            pool,
            &f.tenant,
            "synthetic",
            json!({"profile":"erhua","operation":"pending"}),
        )
    };
    card(&f, 0, false).await?;
    assert!(context(&f, 1).await.is_err());
    if switched {
        bump_epoch(&f).await?;
        assert_eq!(pending().await?["cases"], json!([]));
        assert!(context(&f, 0).await.is_err());
        assert!(start(&f, 0, "image").await.is_err());
        return Ok(());
    }
    assert_eq!(pending().await?["cases"], json!([case(&f, 0)]));
    let current = context(&f, 0).await?;
    assert_eq!(current["phase"], "preview");
    assert_eq!(current["parts"]["text"], "sent");
    let image = start(&f, 0, "image").await?;
    finish(&f, 0, "image", &image, "sent").await?;
    assert_eq!(pending().await?["cases"], json!([]));
    let saved: Uuid = sqlx::query_scalar(
        "SELECT attempt_id FROM qintopia_agent_os.resident_arrival_parts
        WHERE case_id=$1 AND part='text' AND status='sent'",
    )
    .bind(case(&f, 0))
    .fetch_one(pool)
    .await?;
    assert_eq!(json!(saved), text["attempt"]);
    Ok(())
}

pub(super) async fn old_entry_and_epoch() -> Result<()> {
    legacy_preview_receipt(false).await?;
    legacy_preview_receipt(true).await?;
    prepared_before_cutover().await?;
    confirmation_after_preview().await?;
    let f = configured(true).await?;
    let pool = &f.welcome.pool;
    let case_ref = case(&f, 0);
    let target_ref = target(&f, 0);
    let old = f
        .welcome
        .foundation_prepare(case_ref, target_ref, "preview")
        .await?;
    assert_eq!(old["waiting"][0]["reason"], "resident_arrival_owned");
    let artifact = card(&f, 0, false).await?;
    let mut tx = pool.begin().await?;
    let work = crate::resident_welcome::store::create_work(
        &mut tx,
        &format!("welcome-v1/{case_ref}/preview/{target_ref}/image"),
        "welcome_delivery",
        "erhua",
        "completed",
    )
    .await?;
    sqlx::query("INSERT INTO qintopia_agent_os.welcome_actions(case_id,target_id,work_item_id,phase,part,target_version,execution_epoch,status,foundation_basis,artifact_id)
        VALUES ($1,$2,$3,'preview','image',1,1,'succeeded',$4,$5)")
        .bind(case_ref).bind(target_ref).bind(work).bind(json!({"tenant":f.tenant})).bind(artifact).execute(&mut *tx).await?;
    tx.commit().await?;
    assert_eq!(
        context(&f, 0).await.unwrap_err().to_string(),
        "arrival_phase_conflict"
    );
    bump_epoch(&f).await?;
    assert!(context(&f, 1).await.is_err());
    event(
        &f,
        1,
        "pms.stay.checked_in",
        "historical_correction",
        StayState::InHouse,
        None,
    )
    .await?;
    assert!(context(&f, 1).await.is_err());
    event(
        &f,
        1,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    assert_eq!(context(&f, 1).await?["phase"], "formal");
    assert!(
        request(&f, 1, json!({"operation":"context","phase":"preview"}))
            .await
            .is_err()
    );
    Ok(())
}

// Preserve the real application readback, assignment and internal archive
// contracts. Only fixture identifiers and the private channel boundary are simulated.
pub(super) async fn application(f: &Fixture, n: usize) -> Result<()> {
    let pool = &f.welcome.pool;
    let binding:Uuid=sqlx::query_scalar("INSERT INTO qintopia_agent_os.business_property_bindings(tenant_key,scope_id,source_instance,property_id) VALUES($1,$2,$3,'fixture-property') RETURNING id")
        .bind(&f.tenant).bind(scope(f,n)).bind(f.seed["source"].as_str()).fetch_one(pool).await?;
    let record = format!("recArrival{n}");
    let read = f
        .people
        .application_read_open(binding, "resident-application", &record)
        .await?;
    let saved=f.people.application_read_save(binding,"resident-application",&record,id(&read["read_token"]),
        &serde_json::from_value(json!({"field_hash":application_hash(&format!("recArrival{n}")),"identity_hash":digest(&serde_json::to_vec(&json!({"name":"模拟登记名","nickname":format!("模拟{record}"),"phone":"13800138000"}))?),"valid":true,"consent_active":true,"source_version":null}))?).await?;
    let app = id(&saved["application"]);
    let works: Vec<Uuid> = serde_json::from_value(saved["work_items"].clone())?;
    sqlx::query("UPDATE qintopia_agent_os.work_items SET purpose='application_review',metadata=metadata||jsonb_build_object('local_only',false) WHERE id=ANY($1)")
        .bind(&works).execute(pool).await?;
    sqlx::query("UPDATE qintopia_agent_os.welcome_applications SET person_id=(SELECT person_id FROM qintopia_agent_os.welcome_cases WHERE id=$2) WHERE id=$1")
        .bind(app).bind(case(f,n)).execute(pool).await?;
    sqlx::query("UPDATE qintopia_agent_os.welcome_cases SET application_id=$2 WHERE id=$1")
        .bind(case(f, n))
        .bind(app)
        .execute(pool)
        .await?;
    sqlx::query("UPDATE qintopia_agent_os.resident_arrival_routes SET resource_ref='resident-application' WHERE target_id=$1")
        .bind(target(f,n)).execute(pool).await?;
    Ok(())
}

pub(super) async fn original(f: &Fixture, n: usize, material: &str, hash: &str) -> Result<()> {
    original_file(
        f,
        n,
        material,
        hash,
        &format!("simulated-recArrival{n}"),
        "fixture-v10",
    )
    .await
}

pub(super) async fn original_file(
    f: &Fixture,
    n: usize,
    material: &str,
    hash: &str,
    token: &str,
    template: &str,
) -> Result<()> {
    let pool = &f.welcome.pool;
    let binding:Uuid=sqlx::query_scalar("SELECT binding_id FROM qintopia_agent_os.application_intake_states WHERE tenant_key=$1 AND record_ref=$2")
        .bind(&f.tenant).bind(format!("recArrival{n}")).fetch_one(pool).await?;
    sqlx::query(
        "UPDATE qintopia_agent_os.collaboration_tenants SET mode='live' WHERE tenant_key=$1",
    )
    .bind(&f.tenant)
    .execute(pool)
    .await?;
    let mut r = json!({"operation":"open","profile":"silaoshi","internal_only":true,"record":format!("recArrival{n}"),"template":template,
        "authorization":{"scope":"assigned_work","owner":"silaoshi"},"material":material,"resource":"2".repeat(64),"field_hash":application_hash(&format!("recArrival{n}"))});
    let call = |v| crate::resident_welcome::shared::fixture_step(pool, &f.tenant, binding, v);
    r["work"] = call(r.clone()).await?["work"].clone();
    r["digest"] = json!(hash);
    r["operation"] = json!("register");
    call(r.clone()).await?;
    r["operation"] = json!("begin_upload");
    let upload = call(r.clone()).await?;
    assert_eq!(upload["started"], true);
    r["operation"] = json!("finish_upload");
    r["attempt"] = upload["attempt"].clone();
    r["attachment"] = json!(token);
    call(r).await?;
    sqlx::query(
        "UPDATE qintopia_agent_os.collaboration_tenants SET mode='synthetic' WHERE tenant_key=$1",
    )
    .bind(&f.tenant)
    .execute(pool)
    .await?;
    Ok(())
}

// The previous internal archive stored only the work key, file token and
// content digest. It predates the stay, so there must be no case-bound upload.
pub(super) async fn historical_archive() -> Result<()> {
    prepared_before_consent_change().await?;
    let f = configured(false).await?;
    application(&f, 0).await?;
    let pool = &f.welcome.pool;
    let case_ref = case(&f, 0);
    let app: Uuid = sqlx::query_scalar(
        "SELECT application_id FROM qintopia_agent_os.welcome_cases WHERE id=$1",
    )
    .bind(case_ref)
    .fetch_one(pool)
    .await?;
    sqlx::query("UPDATE qintopia_agent_os.welcome_cases SET application_id=NULL WHERE id=$1")
        .bind(case_ref)
        .execute(pool)
        .await?;
    let material = digest(b"original public fields");
    let hash = digest(b"original card");
    original(&f, 0, &material, &hash).await?;
    let work: Uuid = sqlx::query_scalar(
        "UPDATE qintopia_agent_os.work_items SET metadata=metadata #- '{internal_card,source}'
        WHERE metadata->'internal_card'->>'application'=$1 AND status='completed'
          AND metadata->'internal_card'->'source'->>'material'=$2 RETURNING id",
    )
    .bind(app.to_string())
    .bind(&material)
    .fetch_one(pool)
    .await?;
    assert!(context(&f, 0).await.is_err());
    event(
        &f,
        0,
        "pms.order.created",
        "live",
        StayState::Reserved,
        None,
    )
    .await?;
    sqlx::query("UPDATE qintopia_agent_os.welcome_cases SET application_id=$2 WHERE id=$1")
        .bind(case_ref)
        .bind(app)
        .execute(pool)
        .await?;
    let first = context(&f, 0).await?;
    assert_eq!(first["card"]["archive_work"], json!(work));
    assert_eq!(first["card"]["material"], material);
    let mut link = json!({"operation":"associate","phase":"preview","basis_hash":first["basis_hash"],
        "content_hash":hash,"proof_hash":digest(b"other attachment")});
    assert!(request(&f, 0, link.clone()).await.is_err());
    link["proof_hash"] = json!(digest(b"simulated-recArrival0"));
    let (a, b) = tokio::join!(request(&f, 0, link.clone()), request(&f, 0, link));
    assert_ne!(a.is_ok(), b.is_ok());
    let linked = context(&f, 0).await?;
    assert_eq!(linked["card"]["artifact"], a.or(b)?["artifact"]);
    assert_eq!(linked["card"]["digest"], hash);
    assert_eq!(linked["card"]["material"], material);
    // The same application and original may remain current after the stay
    // changes version. Only its binding is new. The prior send is immutable.
    let issued = start(&f, 0, "image").await?;
    finish(&f, 0, "image", &issued, "sent").await?;
    sqlx::query("UPDATE qintopia_agent_os.welcome_cases SET version=version+1 WHERE id=$1")
        .bind(case_ref)
        .execute(pool)
        .await?;
    let newer = context(&f, 0).await?;
    assert_eq!(newer["card"]["archive_work"], json!(work));
    let new_link = json!({"operation":"associate","phase":"preview","basis_hash":newer["basis_hash"],
        "content_hash":hash,"proof_hash":digest(b"simulated-recArrival0")});
    let bound = request(&f, 0, new_link.clone()).await?;
    assert_ne!(bound["artifact"], linked["card"]["artifact"]);
    assert!(request(&f, 0, new_link).await.is_err());
    let fresh = context(&f, 0).await?;
    assert_eq!(fresh["card"]["artifact"], bound["artifact"]);
    assert_eq!(fresh["card"]["digest"], hash);
    assert_eq!(fresh["parts"], json!({"image":"sent"}));
    assert_eq!(start(&f, 0, "image").await?["status"], "sent");
    let old:Uuid=sqlx::query_scalar("SELECT p.attempt_id FROM qintopia_agent_os.resident_arrival_parts p
        JOIN qintopia_agent_os.welcome_artifact_bindings b ON b.artifact_id=p.artifact_id AND b.case_id=p.case_id
        WHERE p.case_id=$1 AND p.artifact_id=$2 AND p.part='image' AND p.status='sent'")
        .bind(case_ref).bind(id(&linked["card"]["artifact"])).fetch_one(pool).await?;
    assert_eq!(old, id(&issued["attempt"]));
    // Revoking and re-granting consent never revives an unversioned archive.
    sqlx::query("UPDATE qintopia_agent_os.welcome_applications SET consent_version=consent_version+2 WHERE id=$1")
        .bind(app).execute(pool).await?;
    assert!(context(&f, 0).await?["card"].is_null());
    let untouched:bool=sqlx::query_scalar("SELECT status='completed' AND target_agent='silaoshi'
        AND metadata->'internal_card'->'source' IS NULL FROM qintopia_agent_os.work_items WHERE id=$1")
        .bind(work).fetch_one(pool).await?;
    assert!(untouched);
    Ok(())
}

// The public material can be byte-identical after consent was withdrawn.
// No prior prepared intent can upload or be turned into a current registration.
async fn prepared_before_consent_change() -> Result<()> {
    let f = configured(false).await?;
    application(&f, 0).await?;
    let pool = &f.welcome.pool;
    let binding:Uuid=sqlx::query_scalar("SELECT binding_id FROM qintopia_agent_os.application_intake_states WHERE tenant_key=$1 AND record_ref='recArrival0'")
        .bind(&f.tenant).fetch_one(pool).await?;
    sqlx::query(
        "UPDATE qintopia_agent_os.collaboration_tenants SET mode='live' WHERE tenant_key=$1",
    )
    .bind(&f.tenant)
    .execute(pool)
    .await?;
    let call = |v| crate::resident_welcome::shared::fixture_step(pool, &f.tenant, binding, v);
    let open = json!({"operation":"open","profile":"silaoshi","internal_only":true,"record":"recArrival0","template":"fixture-v10",
        "authorization":{"scope":"assigned_work","owner":"silaoshi"},"material":digest(b"alias"),"resource":"2".repeat(64),"field_hash":application_hash("recArrival0")});
    let mut args = open.clone();
    args["work"] = call(open.clone()).await?["work"].clone();
    let old = id(&args["work"]);
    args["digest"] = json!(digest(b"prepared"));
    args["operation"] = json!("register");
    call(args.clone()).await?;
    let state = "SELECT metadata->'internal_card' FROM qintopia_agent_os.work_items WHERE id=$1";
    let before: Value = sqlx::query_scalar(state).bind(old).fetch_one(pool).await?;
    let change = "UPDATE qintopia_agent_os.welcome_applications SET consent_active=$2,consent_version=consent_version+1
       WHERE id=(SELECT application_id FROM qintopia_agent_os.welcome_cases WHERE id=$1)";
    for active in [false, true] {
        sqlx::query(change)
            .bind(case(&f, 0))
            .bind(active)
            .execute(pool)
            .await?;
    }
    args["operation"] = json!("begin_upload");
    assert_eq!(
        call(args.clone()).await.unwrap_err().to_string(),
        "source_changed"
    );
    let mut reconcile = args.clone();
    reconcile["operation"] = json!("finish_upload");
    reconcile["attachment"] = json!("simulated-not-authorized");
    assert!(call(reconcile).await.is_err());
    let current = call(open.clone()).await?;
    assert_ne!(id(&current["work"]), old);
    assert!(current["upload_status"].is_null());
    assert_eq!(call(open.clone()).await?["work"], current["work"]);
    let mut parallel = open.clone();
    parallel["template"] = json!("next-template");
    parallel["work"] = call(parallel.clone()).await?["work"].clone();
    parallel["digest"] = json!(digest(b"new-template"));
    parallel["operation"] = json!("register");
    call(parallel.clone()).await?;
    parallel["operation"] = json!("begin_upload");
    args["work"] = current["work"].clone();
    args["operation"] = json!("register");
    call(args.clone()).await?;
    args["operation"] = json!("begin_upload");
    let (a, b) = tokio::join!(call(args.clone()), call(args));
    let (started, blocked) = if a.is_ok() { (a, b) } else { (b, a) };
    let permit = started?;
    assert_eq!(permit["started"], true);
    assert_eq!(blocked.unwrap_err().to_string(), "artifact_conflict");
    let active: Value = sqlx::query_scalar(state)
        .bind(id(&current["work"]))
        .fetch_one(pool)
        .await?;
    assert_eq!(active["status"], "uploading");
    assert_eq!(active["attempt"], permit["attempt"]);
    assert_eq!(
        call(parallel).await.unwrap_err().to_string(),
        "source_changed"
    );
    assert_eq!(call(open.clone()).await?["upload_status"], "uploading");
    for (key, value) in [
        ("template", "next-template".to_owned()),
        ("material", digest(b"new-material")),
    ] {
        let mut other = open.clone();
        other[key] = json!(value);
        let pending = call(other.clone()).await?;
        assert_eq!(pending["receipt_only"], true);
        assert_eq!(pending["work"], current["work"]);
        assert_eq!(pending["attempt"], permit["attempt"]);
        other["profile"] = json!("intake");
        assert!(call(other).await.is_err());
    }
    // A restarted host knows only the application. It must recover the
    // same attempt from open, without gaining another upload or send.
    for active in [false, true] {
        sqlx::query(change)
            .bind(case(&f, 0))
            .bind(active)
            .execute(pool)
            .await?;
    }
    let mut other_host = open.clone();
    other_host["profile"] = json!("intake");
    assert!(call(other_host).await.is_err());
    let reopened = call(open.clone()).await?;
    assert_eq!(reopened["receipt_only"], true);
    assert_eq!(reopened["work"], current["work"]);
    assert_eq!(reopened["attempt"], permit["attempt"]);
    assert_eq!(reopened["digest"], active["digest"]);
    let mut receipt = open.clone();
    receipt["operation"] = json!("finish_upload");
    receipt["work"] = reopened["work"].clone();
    receipt["digest"] = reopened["digest"].clone();
    receipt["attempt"] = reopened["attempt"].clone();
    let mut again = receipt.clone();
    again["operation"] = json!("begin_upload");
    assert!(call(again).await.is_err());
    receipt["attachment"] = json!("simulated-original");
    for (key, bad) in [
        ("attempt", json!(Uuid::new_v4())),
        ("profile", json!("intake")),
        ("work", json!(old)),
        ("digest", json!(digest(b"wrong"))),
        ("template", json!("wrong")),
        ("record", json!("recArrival1")),
        ("field_hash", json!(digest(b"other"))),
    ] {
        let mut forged = receipt.clone();
        forged[key] = bad;
        assert!(call(forged).await.is_err(), "{key}");
    }
    assert_eq!(call(open.clone()).await?, reopened);
    let result = call(receipt.clone()).await?;
    assert_eq!(result["historical"], true);
    assert_eq!(result["artifact"], active["artifact"]);
    assert_eq!(call(receipt.clone()).await?, result);
    receipt["attachment"] = json!("simulated-different");
    assert!(call(receipt).await.is_err());
    let fresh = call(open).await?;
    assert_ne!(fresh["work"], current["work"]);
    assert!(fresh["upload_status"].is_null());
    let registered: Value = sqlx::query_scalar(state)
        .bind(id(&current["work"]))
        .fetch_one(pool)
        .await?;
    assert_eq!(registered["source"], active["source"]);
    assert_eq!(registered["status"], "registered");
    let after: Value = sqlx::query_scalar(state).bind(old).fetch_one(pool).await?;
    assert_eq!(before, after);
    Ok(())
}
