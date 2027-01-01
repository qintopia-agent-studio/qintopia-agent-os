//! Cutover checks for historical archives and per-room manual receipts.
use super::*;

pub(super) async fn manual_history() -> Result<()> {
    let f = configured(true).await?;
    let pool = &f.welcome.pool;
    // Both routes must keep the same application resource across the move.
    let binding:Uuid=sqlx::query_scalar("INSERT INTO qintopia_agent_os.business_property_bindings(tenant_key,scope_id,source_instance,property_id) VALUES($1,$2,$3,'fixture-property') RETURNING id")
        .bind(&f.tenant).bind(scope(&f,0)).bind(f.seed["source"].as_str()).fetch_one(pool).await?;
    let current = context(&f, 0).await?;
    let app = id(&current["destination"]["application"]);
    let target_ref = target(&f, 0);
    let mut tx = pool.begin().await?;
    let work = crate::resident_welcome::store::create_profile_work(
        &mut tx,
        &format!("manual-welcome/{binding}/{app}/{target_ref}/image"),
        "welcome_delivery",
        "silaoshi",
        "silaoshi",
        "awaiting_publish",
    )
    .await?;
    tx.commit().await?;
    let state="UPDATE qintopia_agent_os.work_items SET metadata=jsonb_set(metadata,'{manual_welcome}',$2) WHERE id=$1";
    for (stage, phase) in ["preview", "preview", "formal"].into_iter().enumerate() {
        if stage == 1 {
            // Leave a sent receipt on the original target before moving
            // this same stay. The unrelated stay already lives in building 2.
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
                "arrival_phase_conflict"
            );
        }
        if phase == "formal" {
            event(
                &f,
                0,
                "pms.stay.checked_in",
                "live",
                StayState::InHouse,
                None,
            )
            .await?;
        }
        for status in ["not_sent", "sending", "unknown", "sent"] {
            let prior = json!({"status":status,"part":"image","tenant":f.tenant,"binding":binding,
                "attempt":Uuid::new_v4(),"profile":"silaoshi","digest":digest(b"earlier"),
                "receipt":(status=="sent").then(||digest(b"manual"))});
            sqlx::query(state)
                .bind(work)
                .bind(&prior)
                .execute(pool)
                .await?;
            let result = context(&f, 0).await;
            if status == "not_sent" {
                let ready = result?;
                assert_eq!(ready["phase"], phase);
                assert_eq!(
                    ready["destination"]["target"],
                    json!(target(&f, usize::from(stage != 0)))
                );
            } else {
                assert!(matches!(result,Err(e) if e.to_string()=="arrival_phase_conflict"));
                assert_eq!(context(&f, 1).await?["phase"], "preview");
            }
            let unchanged: Value = sqlx::query_scalar(
                "SELECT metadata->'manual_welcome' FROM qintopia_agent_os.work_items WHERE id=$1",
            )
            .bind(work)
            .fetch_one(pool)
            .await?;
            assert_eq!(unchanged, prior);
        }
        if stage > 0 {
            for n in [1, 0] {
                sqlx::query(state)
                    .bind(work)
                    .bind(json!({"status":"sent","case_ref":case(&f,n)}))
                    .execute(pool)
                    .await?;
                let result = context(&f, 0).await;
                if n == 0 {
                    assert_eq!(result.unwrap_err().to_string(), "arrival_phase_conflict");
                } else {
                    assert_eq!(result?["phase"], phase);
                }
            }
        }
    }
    // The same application can later cover another stay. In that case
    // legacy records on another target need an attributable image digest.
    let artifact = card(&f, 0, false).await?;
    let hash: String =
        sqlx::query_scalar("SELECT content_hash FROM qintopia_agent_os.artifacts WHERE id=$1")
            .bind(artifact)
            .fetch_one(pool)
            .await?;
    let other: Uuid = sqlx::query_scalar(
        "INSERT INTO qintopia_agent_os.welcome_cases(source_instance,property_id,order_id,stay_id,occupant_id,person_id,application_id)
         SELECT source_instance,property_id,'other-order','other-stay',occupant_id,person_id,application_id
         FROM qintopia_agent_os.welcome_cases WHERE id=$1 RETURNING id")
        .bind(case(&f,0)).fetch_one(pool).await?;
    for image in [hash.as_str(), "unrelated"] {
        sqlx::query(state)
            .bind(work)
            .bind(json!({"status":"sent","digest":image}))
            .execute(pool)
            .await?;
        let result = context(&f, 0).await;
        if image == hash {
            assert_eq!(result.unwrap_err().to_string(), "arrival_phase_conflict");
        } else {
            assert_ne!(other, case(&f, 0));
            assert_eq!(result?["phase"], "formal");
        }
    }
    // The same photo may be bound to more than one stay. Another matching
    // stay does not exclude the current one from a legacy image receipt.
    let other_artifact = registered_card(&f, other, false).await?;
    let other_hash: String =
        sqlx::query_scalar("SELECT content_hash FROM qintopia_agent_os.artifacts WHERE id=$1")
            .bind(other_artifact)
            .fetch_one(pool)
            .await?;
    assert_eq!(other_hash, hash);
    for status in ["sent", "sending", "unknown", "not_sent"] {
        sqlx::query(state)
            .bind(work)
            .bind(json!({"status":status,"digest":hash}))
            .execute(pool)
            .await?;
        let result = context(&f, 0).await;
        if status == "not_sent" {
            assert_eq!(result?["phase"], "formal");
        } else {
            assert_eq!(result.unwrap_err().to_string(), "arrival_phase_conflict");
        }
    }
    // Old text-only delivery in the original building with multiple stays.
    let mut tx = pool.begin().await?;
    let text = crate::resident_welcome::store::create_profile_work(
        &mut tx,
        &format!("manual-welcome/{binding}/{app}/{target_ref}/text"),
        "welcome_delivery",
        "silaoshi",
        "silaoshi",
        "awaiting_publish",
    )
    .await?;
    tx.commit().await?;
    for (receipt, blocked) in [
        (json!({"status":"sent","part":"text"}), true),
        (json!({"status":"unknown","part":"text"}), true),
        (json!({"status":"sent","case_ref":other}), false),
        (json!({"status":"sent","case_ref":case(&f,0)}), true),
        (json!({"status":"not_sent"}), false),
    ] {
        sqlx::query(state)
            .bind(text)
            .bind(receipt)
            .execute(pool)
            .await?;
        let current = context(&f, 0).await;
        if blocked {
            assert_eq!(current.unwrap_err().to_string(), "arrival_phase_conflict");
        } else {
            assert_eq!(current?["phase"], "formal");
        }
    }
    let replacement: Uuid = sqlx::query_scalar(
        "INSERT INTO qintopia_agent_os.welcome_applications(source_instance,resource_ref,record_ref,person_id,revision,valid,consent_version,consent_active,field_hash)
         SELECT source_instance,resource_ref,'recReplacement',person_id,1,true,1,true,$2
         FROM qintopia_agent_os.welcome_applications WHERE id=$1 RETURNING id")
        .bind(app).bind(application_hash("recReplacement")).fetch_one(pool).await?;
    sqlx::query("UPDATE qintopia_agent_os.welcome_cases SET application_id=$2 WHERE id=$1")
        .bind(case(&f, 0))
        .bind(replacement)
        .execute(pool)
        .await?;
    for status in ["sending", "unknown", "sent", "not_sent"] {
        sqlx::query(state)
            .bind(work)
            .bind(json!({"status":status,"case_ref":case(&f,0)}))
            .execute(pool)
            .await?;
        let result = context(&f, 0).await;
        if status == "not_sent" {
            assert_eq!(result?["destination"]["application"], json!(replacement));
        } else {
            assert_eq!(result.unwrap_err().to_string(), "arrival_phase_conflict");
            assert_eq!(context(&f, 1).await?["phase"], "preview");
        }
    }
    Ok(())
}

pub(super) async fn registered_before_renewal() -> Result<()> {
    settle_pre_upgrade_upload().await?;
    for legacy in [false, true] {
        renew_completed_archive(legacy).await?;
    }
    Ok(())
}

async fn settle_pre_upgrade_upload() -> Result<()> {
    let f = configured(true).await?;
    scenarios::application(&f, 0).await?;
    let pool = &f.welcome.pool;
    let binding:Uuid=sqlx::query_scalar("SELECT binding_id FROM qintopia_agent_os.application_intake_states WHERE tenant_key=$1 AND record_ref='recArrival0'")
        .bind(&f.tenant).fetch_one(pool).await?;
    let mode = "UPDATE qintopia_agent_os.collaboration_tenants SET mode=$2 WHERE tenant_key=$1";
    sqlx::query(mode)
        .bind(&f.tenant)
        .bind("live")
        .execute(pool)
        .await?;
    let call = |v| crate::resident_welcome::shared::fixture_step(pool, &f.tenant, binding, v);
    let open = json!({"operation":"open","profile":"silaoshi","internal_only":true,"record":"recArrival0","template":"fixture-v10",
        "authorization":{"scope":"assigned_work","owner":"silaoshi"},"material":digest(b"legacy"),"resource":"2".repeat(64),"field_hash":application_hash("recArrival0")});
    let mut args = open.clone();
    args["work"] = call(open.clone()).await?["work"].clone();
    args["digest"] = json!(digest(b"original"));
    args["operation"] = json!("register");
    call(args.clone()).await?;
    args["operation"] = json!("begin_upload");
    let claim = call(args.clone()).await?;
    // The old host appended the original and stopped before recording its receipt.
    let old = id(&args["work"]);
    let changed = sqlx::query(
        "UPDATE qintopia_agent_os.work_items SET metadata=metadata #- '{internal_card,source}',
        idempotency_key=left(idempotency_key,-4) WHERE id=$1 AND right(idempotency_key,4)='/1/1'",
    )
    .bind(old)
    .execute(pool)
    .await?;
    assert_eq!(changed.rows_affected(), 1);
    assert!(call(args.clone()).await.is_err());
    let mut replaced = open.clone();
    replaced["material"] = json!(digest(b"replacement"));
    replaced["template"] = json!("next-template");
    let pending = call(replaced.clone()).await?;
    assert_eq!(pending["work"], args["work"]);
    assert_eq!(pending["receipt_material"], open["material"]);
    assert_eq!(pending["receipt_template_hash"], digest(b"fixture-v10"));
    assert_eq!(pending["attempt"], claim["attempt"]);
    assert_eq!(pending["receipt_only"], true);
    args["operation"] = json!("finish_upload");
    args["attachment"] = json!("simulated-old-card");
    assert!(call(args.clone()).await.is_err());
    args["attempt"] = claim["attempt"].clone();
    for (key, bad) in [
        ("work", json!(Uuid::new_v4())),
        ("profile", json!("intake")),
        ("attempt", json!(Uuid::new_v4())),
        ("digest", json!(digest(b"other"))),
        ("material", json!(digest(b"other"))),
        ("template", json!("other")),
    ] {
        let mut altered = args.clone();
        altered[key] = bad;
        assert!(call(altered).await.is_err());
    }
    let settled = call(args.clone()).await?;
    assert_eq!(settled["historical"], true);
    assert_eq!(call(args.clone()).await?, settled);
    args["attachment"] = json!("other-card");
    assert!(call(args).await.is_err());
    let next = call(replaced.clone()).await?;
    assert_ne!(id(&next["work"]), old);
    assert!(next["upload_status"].is_null());
    assert_eq!(
        next["known_attachments"],
        json!([digest(b"simulated-old-card")])
    );
    // Repeat on a versioned key with only a photo change. Consent
    // and application revisions remain unchanged throughout.
    replaced["work"] = next["work"].clone();
    replaced["digest"] = json!(digest(b"second-png"));
    replaced["operation"] = json!("register");
    call(replaced.clone()).await?;
    replaced["operation"] = json!("begin_upload");
    let issued = call(replaced.clone()).await?;
    let mut fresh = open.clone();
    fresh["template"] = replaced["template"].clone();
    let recovered = call(fresh.clone()).await?;
    assert_eq!(recovered["receipt_only"], true);
    assert_eq!(recovered["work"], next["work"]);
    assert_eq!(recovered["attempt"], issued["attempt"]);
    assert_eq!(recovered["receipt_material"], replaced["material"]);
    replaced["attempt"] = recovered["attempt"].clone();
    replaced["operation"] = json!("finish_upload");
    replaced["attachment"] = json!("simulated-second");
    replaced["receipt_only"] = json!(true);
    let done = call(replaced.clone()).await?;
    assert_eq!(done["historical"], true);
    assert_eq!(call(replaced.clone()).await?, done);
    let mut restored = open.clone();
    restored["template"] = replaced["template"].clone();
    restored["material"] = replaced["material"].clone();
    let successor = call(restored.clone()).await?;
    assert_ne!(successor["work"], replaced["work"]);
    assert!(successor["upload_status"].is_null());
    assert_eq!(call(restored.clone()).await?["work"], successor["work"]);
    restored["operation"] = json!("register");
    restored["work"] = successor["work"].clone();
    restored["digest"] = replaced["digest"].clone();
    assert_eq!(call(restored).await?["upload_status"], "prepared");
    assert_eq!(call(replaced).await?, done);
    let opened = call(fresh.clone()).await?;
    assert_ne!(opened["work"], next["work"]);
    assert!(opened["upload_status"].is_null());
    fresh["work"] = opened["work"].clone();
    fresh["digest"] = json!(digest(b"new-photo-card"));
    fresh["operation"] = json!("register");
    assert_eq!(call(fresh).await?["upload_status"], "prepared");
    sqlx::query(mode)
        .bind(&f.tenant)
        .bind("synthetic")
        .execute(pool)
        .await?;
    assert!(context(&f, 0).await?["card"].is_null());
    Ok(())
}

async fn renew_completed_archive(legacy: bool) -> Result<()> {
    let f = configured(true).await?;
    scenarios::application(&f, 0).await?;
    let material = digest(b"same material");
    let bytes = digest(b"same card");
    scenarios::original(&f, 0, &material, &bytes).await?;
    let prior = context(&f, 0).await?;
    let old = id(&prior["card"]["archive_work"]);
    if legacy {
        // The previous writer used a six-part key and no source marker.
        let changed = sqlx::query(
            "UPDATE qintopia_agent_os.work_items
             SET metadata=metadata #- '{internal_card,source}', idempotency_key=left(idempotency_key,-4)
             WHERE id=$1 AND right(idempotency_key,4)='/1/1'",
        )
        .bind(old)
        .execute(&f.welcome.pool)
        .await?;
        assert_eq!(changed.rows_affected(), 1);
        assert_eq!(context(&f, 0).await?["card"], prior["card"]);
    }
    let history = "SELECT metadata->'internal_card' FROM qintopia_agent_os.work_items WHERE id=$1 AND status='completed'";
    let before: Value = sqlx::query_scalar(history)
        .bind(old)
        .fetch_one(&f.welcome.pool)
        .await?;
    for active in [false, true] {
        sqlx::query("UPDATE qintopia_agent_os.welcome_applications SET consent_active=$2, consent_version=consent_version+1 WHERE id=$1")
            .bind(id(&prior["destination"]["application"])).bind(active).execute(&f.welcome.pool).await?;
    }
    assert!(context(&f, 0).await?["card"].is_null());
    scenarios::original_file(&f, 0, &material, &bytes, "renewed", "fixture-v10").await?;
    let new = context(&f, 0).await?;
    assert_ne!(id(&new["card"]["archive_work"]), old);
    assert_eq!(new["card"]["token_hash"], digest(b"renewed"));
    let old_state: Value = sqlx::query_scalar(history)
        .bind(old)
        .fetch_one(&f.welcome.pool)
        .await?;
    assert_eq!(old_state, before);
    assert_eq!(old_state.get("source").is_none(), legacy);
    assert_eq!(old_state["token_hash"], prior["card"]["token_hash"]);
    Ok(())
}

pub(super) async fn changed_photo() -> Result<()> {
    let f = configured(true).await?;
    scenarios::application(&f, 0).await?;
    let material = digest(b"current photo");
    let hash = digest(b"current PNG");
    // Archive the matching card *first*. A later write is not an authority.
    scenarios::original_file(&f, 0, &material, &hash, "current", "fixture-v10").await?;
    scenarios::original_file(
        &f,
        0,
        &digest(b"stale photo"),
        &digest(b"stale PNG"),
        "stale",
        "fixture-v10",
    )
    .await?;
    scenarios::original_file(
        &f,
        0,
        &digest(b"another input"),
        &digest(b"another PNG"),
        "older",
        "fixture-v10",
    )
    .await?;
    let unselected = context(&f, 0).await?;
    assert_eq!(unselected["card"], json!({"selection_required":true}));
    let proof = json!({"material":material,"attachments":[digest(b"current"),digest(b"stale"),digest(b"older")]});
    let selected = request(
        &f,
        0,
        json!({"operation":"context","archive_selection":proof}),
    )
    .await?;
    assert_eq!(selected["card"]["digest"], hash);
    assert_eq!(selected["card"]["token_hash"], digest(b"current"));
    for wrong in [
        json!({"material":material,"attachments":[digest(b"stale")]}),
        json!({"material":material,"attachments":[digest(b"current"),digest(b"current")]}),
        json!({"material":digest(b"unknown"),"attachments":[digest(b"current")]}),
    ] {
        assert!(
            matches!(request(&f,0,json!({"operation":"context","archive_selection":wrong})).await,
            Err(e) if e.to_string()=="card_version_ambiguous")
        );
    }
    let link = json!({"operation":"associate","phase":"preview","archive_selection":proof,
        "basis_hash":selected["basis_hash"],"content_hash":hash,"proof_hash":digest(b"current")});
    let new = request(&f, 0, link).await?;
    event(
        &f,
        0,
        "pms.stay.checked_in",
        "live",
        StayState::InHouse,
        None,
    )
    .await?;
    let formal = request(
        &f,
        0,
        json!({"operation":"context","archive_selection":proof}),
    )
    .await?;
    assert_eq!(formal["phase"], "formal");
    assert_eq!(formal["card"]["artifact"], new["artifact"]);
    // Two verified templates on identical material are still ambiguous.
    scenarios::original_file(
        &f,
        0,
        &material,
        &digest(b"another template"),
        "competing",
        "fixture-v11",
    )
    .await?;
    let ambiguous =
        json!({"material":material,"attachments":[digest(b"current"),digest(b"competing")]});
    let blocked = request(
        &f,
        0,
        json!({"operation":"context","archive_selection":ambiguous}),
    )
    .await;
    assert!(matches!(blocked,Err(e) if e.to_string()=="card_version_ambiguous"));
    Ok(())
}

// Fixture only: exercise the live-mode admission branch on loopback PostgreSQL.
// There is no preview event, no manual admission and no upstream group send.
pub(super) async fn checkin_only_archive() -> Result<()> {
    let f = configured(false).await?;
    let pool = &f.welcome.pool;
    let stay = case(&f, 0);
    scenarios::application(&f, 0).await?;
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
    sqlx::query("UPDATE qintopia_agent_os.welcome_cases SET admitted=false WHERE id=$1")
        .bind(stay)
        .execute(pool)
        .await?;
    sqlx::query(
        "UPDATE qintopia_agent_os.welcome_sources SET mode='live' WHERE source_instance=$1",
    )
    .bind(f.seed["source"].as_str())
    .execute(pool)
    .await?;
    sqlx::query(
        "UPDATE qintopia_agent_os.collaboration_tenants SET mode='live' WHERE tenant_key=$1",
    )
    .bind(&f.tenant)
    .execute(pool)
    .await?;
    let call = |mut input: Value| {
        input["profile"] = json!("erhua");
        input["case_ref"] = json!(stay);
        fixture_request(pool, &f.tenant, "live", input)
    };
    let before = call(json!({"operation":"context"})).await?;
    assert_eq!(before["phase"], "formal");
    assert!(before["card"].is_null());
    let preview = call(json!({"operation":"context","phase":"preview"})).await;
    assert!(matches!(preview,Err(e) if e.to_string()=="reservation_required"));
    let binding: Uuid = sqlx::query_scalar("SELECT binding_id FROM qintopia_agent_os.application_intake_states WHERE tenant_key=$1 AND record_ref='recArrival0'")
        .bind(&f.tenant).fetch_one(pool).await?;
    let archive = |r| crate::resident_welcome::shared::fixture_step(pool, &f.tenant, binding, r);
    // Issuing a card under the application's own assignment must not require
    // a publication grant, and must never restore either sender's permission.
    let publish: Uuid = sqlx::query_scalar(
        "UPDATE qintopia_agent_os.collaboration_grants g SET status='revoked',revoked_at=clock_timestamp()
        FROM qintopia_agent_os.agent_collaborations c JOIN qintopia_agent_os.collaboration_appointments a ON a.id=c.appointment_id
        WHERE g.collaboration_id=c.id AND g.tenant_key=$1 AND a.person_id=$2 AND g.action_key='publish' AND g.status='active'
        RETURNING g.id")
        .bind(&f.tenant).bind(f.stewards[0]).fetch_one(pool).await?;
    assert!(call(json!({"operation":"context"})).await.is_err());
    sqlx::query(
        "UPDATE qintopia_agent_os.resident_arrival_routes SET enabled=false WHERE target_id=$1",
    )
    .bind(target(&f, 0))
    .execute(pool)
    .await?;
    let mut r = json!({"operation":"open","profile":"silaoshi","record":"recArrival0","template":"fixture-v10",
        "authorization":{"scope":"assigned_work","owner":"silaoshi"},"material":digest(b"late card input"),
        "resource":"2".repeat(64),"field_hash":application_hash("recArrival0")});
    r["work"] = archive(r.clone()).await?["work"].clone();
    r["operation"] = json!("register");
    r["digest"] = json!(digest(b"late card"));
    let artifact = archive(r.clone()).await?["artifact"].clone();
    r["operation"] = json!("begin_upload");
    assert_eq!(archive(r.clone()).await?["started"], true);
    r["operation"] = json!("finish_upload");
    r["attachment"] = json!("simulated-recArrival0");
    archive(r.clone()).await?;
    r["operation"] = json!("begin_send");
    assert_eq!(archive(r).await.unwrap_err().to_string(), "case_not_ready");
    assert!(call(json!({"operation":"context"})).await.is_err());
    assert!(
        call(json!({"operation":"begin","phase":"formal","part":"image"}))
            .await
            .is_err()
    );
    sqlx::query(
        "UPDATE qintopia_agent_os.resident_arrival_routes SET enabled=true WHERE target_id=$1",
    )
    .bind(target(&f, 0))
    .execute(pool)
    .await?;
    sqlx::query("UPDATE qintopia_agent_os.collaboration_grants SET status='active',revoked_at=NULL WHERE id=$1")
        .bind(publish).execute(pool).await?;
    let current = call(json!({"operation":"context"})).await?;
    assert_eq!(current["card"]["artifact"], artifact);
    assert_eq!(current["phase"], "formal");
    let mut args = json!({"operation":"prepare_formal","phase":"formal","basis_hash":current["basis_hash"],
        "display_name":"模拟recArrival0","verification_fields":verification_fields("recArrival0"),
        "member_observed_at":Utc::now()});
    let mut draft = args.clone();
    draft["operation"] = json!("save_draft");
    draft["draft"] = json!("{name}{arrival}，欢迎成为邻居。");
    draft["content_hash"] = json!(digest("模拟recArrival0已经入住，欢迎成为邻居。".as_bytes()));
    call(draft.clone()).await?;
    call(draft.clone()).await?;
    draft["draft"] = json!("{name}{arrival}，换一稿。");
    draft["content_hash"] = json!(digest("模拟recArrival0已经入住，换一稿。".as_bytes()));
    assert!(call(draft).await.is_err());
    let pair = call(args.clone()).await?;
    assert_eq!(pair["text"], "模拟recArrival0已经入住，欢迎成为邻居。");
    assert_eq!(pair["status"], "ready");
    args["operation"] = json!("begin");
    args["proof_hash"] = pair["proof_hash"].clone();
    for part in ["image", "text"] {
        args["part"] = json!(part);
        args["artifact"] = if part == "image" {
            artifact.clone()
        } else {
            Value::Null
        };
        args["content_hash"] = if part == "image" {
            current["card"]["digest"].clone()
        } else {
            json!(digest(pair["text"].as_str().unwrap().as_bytes()))
        };
        let mut sent = call(args.clone()).await?;
        assert_eq!(sent["status"], "started");
        let mut verify = args.clone();
        verify["operation"] = json!("verify_formal");
        verify.as_object_mut().unwrap().remove("member_observed_at");
        verify["attempt"] = sent["attempt"].clone();
        assert_eq!(call(verify.clone()).await?, json!({"verified":true}));
        if part == "text" {
            call(json!({"operation":"finish","phase":"formal","part":part,
                "attempt":sent["attempt"],"outcome":"not_sent"}))
            .await?;
            // Both upstream archive reads and PMS wakeups call evaluation.
            // Legacy non-admission must not erase an explicit pre-channel result.
            assert_eq!(f.welcome.evaluate(stay).await?.reasons, ["not_admitted"]);
            let status: String = sqlx::query_scalar(
                "SELECT status FROM qintopia_agent_os.welcome_actions
                WHERE case_id=$1 AND part='text' AND phase='formal'",
            )
            .bind(stay)
            .fetch_one(pool)
            .await?;
            assert_eq!(status, "retryable");
            let mut hold = pool.begin().await?;
            sqlx::query("UPDATE qintopia_agent_os.welcome_cases SET manual_hold=true WHERE id=$1")
                .bind(stay)
                .execute(&mut *hold)
                .await?;
            crate::resident_welcome::state::evaluate_tx(&mut hold, stay).await?;
            let cancelled: String = sqlx::query_scalar(
                "SELECT status FROM qintopia_agent_os.welcome_actions
                WHERE case_id=$1 AND part='text' AND phase='formal'",
            )
            .bind(stay)
            .fetch_one(&mut *hold)
            .await?;
            assert_eq!(cancelled, "cancelled");
            hold.commit().await?;
            assert!(call(args.clone()).await.is_err());
            // This fixture clears only the hold. Rebinding a person would
            // advance the case version and is not equivalent to resuming.
            sqlx::query("UPDATE qintopia_agent_os.welcome_cases SET manual_hold=false WHERE id=$1")
                .bind(stay)
                .execute(pool)
                .await?;
            assert_eq!(
                call(json!({"operation":"context"})).await?["parts"],
                json!({"image":"sent"})
            );
            sent = call(args.clone()).await?;
            assert_eq!(sent["status"], "started");
            assert_ne!(sent["attempt"], verify["attempt"]);
            assert!(call(verify.clone()).await.is_err());
            verify["attempt"] = sent["attempt"].clone();
            assert_eq!(call(verify).await?, json!({"verified":true}));
        }
        call(
            json!({"operation":"finish","phase":"formal","part":part,"attempt":sent["attempt"],
            "outcome":"sent","receipt":digest(part.as_bytes())}),
        )
        .await?;
    }
    assert_eq!(
        call(json!({"operation":"context"})).await?["parts"],
        json!({"image":"sent","text":"sent"})
    );
    let preview: i64 = sqlx::query_scalar(
        "SELECT count(*) FROM qintopia_agent_os.resident_arrival_parts WHERE case_id=$1",
    )
    .bind(stay)
    .fetch_one(pool)
    .await?;
    assert_eq!(preview, 0);
    Ok(())
}
