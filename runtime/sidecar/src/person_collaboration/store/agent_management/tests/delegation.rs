use super::*;

impl Scenario {
    async fn ordered(
        &self,
        previous: Option<&str>,
        text: &str,
        quote: Option<&str>,
    ) -> Result<String> {
        let event = self.message(OWNER, text).await?;
        sqlx::query("UPDATE qintopia_messages.raw_events SET management_turn_id=$2,
            management_previous_turn_id=(SELECT management_turn_id FROM qintopia_messages.raw_events WHERE event_id=$3),
            payload=jsonb_set(payload,'{data,msgData,reply}',$4) WHERE event_id=$1")
            .bind(&event).bind(Uuid::new_v4()).bind(previous).bind(json!(quote.map(|id|json!({"msgServerId":id}))))
            .execute(&self.store.pool).await?;
        Ok(event)
    }

    async fn accepted(&self, event: &str, display: &str, id: &str) -> Result<Value> {
        self.invoke(OWNER,event,PREPARE,json!({"display_hash":digest(display.as_bytes()),
            "source_hash":source_hash()?,"delivery_hash":digest(format!("sim-device\nsim-receiver\n{id}").as_bytes())}),
            "person_foundation_management_delivery").await
    }
}

// The model call is simulated. Only evidence, access and state changes are asserted.
#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn news_delegation_requires_same_private_turn_and_accepted_preview() -> Result<()> {
    enable_fixture();
    let _guard = REGISTRATION.lock().await;
    let mut s = Scenario::new().await?;
    s.enroll(OWNER, true).await?;
    let peer = s.enroll(PEER, false).await?;
    sqlx::query(
        "UPDATE qintopia_agent_os.collaboration_tenants SET mode='live' WHERE tenant_key=$1",
    )
    .bind(&s.store.tenant)
    .execute(&s.store.pool)
    .await?;
    s.store.mode = StoreMode::Live;
    sqlx::query("UPDATE qintopia_agent_os.capabilities SET enabled=true,updated_at=clock_timestamp() WHERE capability_key='daily_news'").execute(&s.store.pool).await?;
    let grant = json!({"action":"grant","application":peer,"group":"AI 群","capability":"daily_news","permissions":["view","preview"],"duration_days":7});
    let mut invalid = grant.clone();
    for actions in [
        json!(["view", "publish"]),
        json!(["configure"]),
        json!(["view", "grant"]),
    ] {
        invalid["permissions"] = actions;
        assert!(s.ask(OWNER, PREPARE, invalid.clone()).await.is_err());
    }
    // Even a single open proposal does not identify an unquoted reply.
    let request = s.ordered(None, "给同事开试稿", None).await?;
    let original = s.call(OWNER, &request, PREPARE, grant.clone()).await?;
    s.accepted(&request, original["display"].as_str().unwrap(), "100")
        .await?;
    tokio::time::sleep(std::time::Duration::from_millis(1050)).await;
    let unquoted = s.ordered(Some(&request), "可以", None).await?;
    assert_eq!(
        s.call(
            OWNER,
            &unquoted,
            PREPARE,
            json!({"action":"check_reply","receipt":original["receipt"]})
        )
        .await
        .unwrap_err()
        .to_string(),
        "management_preview_reference_required"
    );
    assert_eq!(
        s.ask(PEER, QUERY, json!({"view":"groups"})).await?["groups"],
        json!([])
    );
    let event = s.ordered(None, "试稿权限给同事一周", None).await?;
    let preview = s.call(OWNER, &event, PREPARE, grant.clone()).await?;
    let display = preview["display"].as_str().context("missing display")?;
    assert!(
        display.contains("AI 群")
            && display.contains("7 天")
            && display.contains("试稿")
            && preview.get("reply").is_none()
    );
    let confirm = json!({"action":"check_reply","receipt":preview["receipt"]});
    assert!(s
        .call(OWNER, &event, PREPARE, confirm.clone())
        .await
        .is_err());
    assert!(s.accepted(&event, "改过的预览", "101").await.is_err());
    assert_eq!(s.accepted(&event, display, "101").await?["recorded"], true);
    let reply = s
        .ordered(Some(&event), "照你列的办，权限到期就结束", Some("101"))
        .await?;
    let result = s.call(OWNER, &reply, PREPARE, confirm.clone()).await?;
    assert!(result["grant"]["id"].is_string());
    assert_eq!(
        s.call(OWNER, &reply, PREPARE, confirm).await?["historical_receipt"],
        true
    );
    for (capability, actions) in [
        ("daily_news", vec!["view", "edit"]),
        ("unregistered", vec!["view"]),
        ("daily_news", vec!["preview"]),
    ] {
        let error=sqlx::query("UPDATE qintopia_agent_os.agent_management_grants SET capability=$2,actions=$3 WHERE id=$1")
          .bind(serde_json::from_value::<Uuid>(result["grant"]["id"].clone())?).bind(capability).bind(actions).execute(&s.store.pool).await.unwrap_err();
        assert_eq!(
            error.as_database_error().and_then(|e| e.code()).as_deref(),
            Some("23514")
        );
    }
    let groups = json!({"view":"groups"});
    let visible = s.ask(PEER, QUERY, groups.clone()).await?;
    assert_eq!(visible["groups"].as_array().unwrap().len(), 1);
    assert_eq!(
        visible["groups"][0]["permissions"],
        json!({"daily_news":["view","preview"]})
    );
    assert!(s.ask(PEER, PREPARE, grant.clone()).await.is_err());
    let revoke = json!({"action":"revoke","grant":result["grant"]["id"]});
    // Another proposal lacks an acknowledgement. It may still have been shown.
    let missing = s.ordered(None, "再委派一次", None).await?;
    let other = s.call(OWNER, &missing, PREPARE, grant.clone()).await?;
    let unanswered = s
        .ordered(Some(&missing), "就照这个办理", Some("111"))
        .await?;
    assert_eq!(
        s.call(
            OWNER,
            &unanswered,
            PREPARE,
            json!({"action":"check_reply","receipt":other["receipt"]})
        )
        .await
        .unwrap_err()
        .to_string(),
        "management_preview_delivery_required"
    );
    let next = s.ordered(Some(&unanswered), "收回刚才的授权", None).await?;
    let preview = s.call(OWNER, &next, PREPARE, revoke.clone()).await?;
    let confirm = json!({"action":"check_reply","receipt":preview["receipt"]});
    let display = preview["display"].as_str().unwrap();
    assert!(display.contains("收回"));
    s.accepted(&next, display, "102").await?;
    let reply = s.ordered(Some(&next), "按这份执行", None).await?;
    assert!(s
        .call(
            OWNER,
            &reply,
            PREPARE,
            json!({"action":"check_reply","receipt":other["receipt"]})
        )
        .await
        .is_err());
    assert_eq!(
        s.call(OWNER, &reply, PREPARE, confirm.clone())
            .await
            .unwrap_err()
            .to_string(),
        "management_preview_reference_required"
    );
    let interrupted = s.ordered(Some(&reply), "沿用上一条", Some("102")).await?;
    assert_eq!(
        s.call(OWNER, &interrupted, PREPARE, confirm.clone())
            .await
            .unwrap_err()
            .to_string(),
        "management_reply_expired"
    );
    let expired = s.ordered(None, "再次提交", None).await?;
    let exp = s.call(OWNER, &expired, PREPARE, revoke.clone()).await?;
    s.accepted(&expired, exp["display"].as_str().unwrap(), "105")
        .await?;
    sqlx::query("UPDATE qintopia_agent_os.agent_management_proposals SET expires_at=clock_timestamp() WHERE operation_id=$1")
      .bind(serde_json::from_value::<Uuid>(exp["receipt"].clone())?).execute(&s.store.pool).await?;
    let late = s.ordered(Some(&expired), "按这份执行", Some("105")).await?;
    assert_eq!(
        s.call(
            OWNER,
            &late,
            PREPARE,
            json!({"action":"check_reply","receipt":exp["receipt"]})
        )
        .await
        .unwrap_err()
        .to_string(),
        "management_reply_expired"
    );
    for (delivery, quoted) in [("103", "101"), ("104", "104")] {
        let event = s.ordered(None, "重新预览收回权限", None).await?;
        let preview = s.call(OWNER, &event, PREPARE, revoke.clone()).await?;
        s.accepted(&event, preview["display"].as_str().unwrap(), delivery)
            .await?;
        let reply = s
            .ordered(Some(&event), "请执行引用的变更", Some(quoted))
            .await?;
        let r = s
            .call(
                OWNER,
                &reply,
                PREPARE,
                json!({"action":"check_reply","receipt":preview["receipt"]}),
            )
            .await;
        if quoted != delivery {
            assert!(r.is_err());
        } else {
            r?;
        }
    }
    assert_eq!(s.ask(PEER, QUERY, groups).await?["groups"], json!([]));
    let event = s.ordered(None, "再给他试稿权限", None).await?;
    let preview = s.call(OWNER, &event, PREPARE, grant).await?;
    s.accepted(&event, preview["display"].as_str().unwrap(), "106")
        .await?;
    sqlx::query(
        "UPDATE qintopia_agent_os.collaboration_appointments SET status='revoked' WHERE id=$1",
    )
    .bind(s.appointment)
    .execute(&s.store.pool)
    .await?;
    let reply = s.ordered(Some(&event), "按刚才的执行", Some("106")).await?;
    assert!(s
        .call(
            OWNER,
            &reply,
            PREPARE,
            json!({"action":"check_reply","receipt":preview["receipt"]})
        )
        .await
        .is_err());
    sqlx::query("UPDATE qintopia_agent_os.capabilities SET enabled=false,updated_at=clock_timestamp() WHERE capability_key='daily_news'").execute(&s.store.pool).await?;
    Ok(())
}
