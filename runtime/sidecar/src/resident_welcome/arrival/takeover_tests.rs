//! Cutover checks for historical archives and per-room manual receipts.
use super::*;

pub(super) async fn manual_history() -> Result<()> {
    let f = configured(true).await?;
    scenarios::application(&f, 0).await?;
    let pool = &f.welcome.pool;
    let binding:Uuid=sqlx::query_scalar("SELECT binding_id FROM qintopia_agent_os.application_intake_states WHERE tenant_key=$1 AND record_ref='recArrival0'")
        .bind(&f.tenant).fetch_one(pool).await?;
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
    for phase in ["preview", "formal"] {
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
        for status in ["sending", "unknown", "sent", "not_sent"] {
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
                assert_eq!(result?["phase"], phase);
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
    }
    Ok(())
}

pub(super) async fn registered_before_renewal() -> Result<()> {
    for legacy in [false, true] {
        renew_completed_archive(legacy).await?;
    }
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
