//! Explicit publication decisions, live scope and revocation at both worker gates.
use super::*;
use crate::daily_news::AFTER_EDIT;

fn permission(group: &str, grant: bool) -> Value {
    json!({"action":"news","operation":if grant{"approve_publish"}else{"revoke_publish"},"group":group})
}

impl News {
    pub(super) async fn accept_preview(
        &self,
        sender: &str,
        event: &str,
        text: &str,
        receipt: &str,
    ) -> Result<()> {
        let payload = json!({"operation":"person_foundation_news_delivery","schema_version":1,"agent":"erhua",
            "tool":PREPARE,"token":"fixture","trusted_context":{
                "platform":"qiwe","chat_type":"direct","chat_id":sender,"sender_id":sender,
                "message_id":event,"gateway_id":GATEWAY},
            "arguments":{"display_hash":digest(text.as_bytes()),"source_hash":source_hash()?,
                "delivery_hash":digest(format!("sim-device\nsim-receiver\n{receipt}").as_bytes())}});
        let saved = broker_invoke(
            &self.s.store,
            GATEWAY,
            "erhua",
            parse_broker_request(&serde_json::to_vec(&payload)?)?,
        )
        .await?;
        assert_eq!(saved, json!({"recorded":true}));
        self.last_preview
            .lock()
            .unwrap()
            .insert(sender.to_owned(), receipt.to_owned());
        Ok(())
    }

    async fn direct_timing<const SECONDS: i64>(self: Arc<Self>) -> Result<()> {
        let s = &self.s;
        let request = s.message(OWNER, "开通在地群每日新闻").await?;
        let p = s
            .call(OWNER, &request, PREPARE, permission("在地群", true))
            .await?;
        self.accept_preview(OWNER, &request, p["reply"].as_str().unwrap(), "accepted")
            .await?;
        // Keep the inbound callback later than the receipt in every case.
        // The authenticated QiWe clock distinguishes whole seconds only.
        let pool = &s.store.pool;
        let accepted: DateTime<Utc> = sqlx::query_scalar(
            "SELECT p.news_preview_accepted_at FROM qintopia_agent_os.agent_management_proposals p
             JOIN qintopia_messages.messages m ON m.id=p.operation_id
             WHERE m.tenant_id=$1 AND m.event_id=$2",
        )
        .bind(&s.store.tenant)
        .bind(&request)
        .fetch_one(pool)
        .await?;
        if SECONDS > 0 {
            tokio::time::sleep(std::time::Duration::from_secs(2)).await;
        }
        let reply = s.message(OWNER, "同意在地群发布每日新闻").await?;
        let sent = accepted.timestamp() + SECONDS;
        let delayed = sqlx::query(
            "WITH original AS (
                UPDATE qintopia_messages.raw_events
                SET payload=jsonb_set(payload,'{data,timestamp}',to_jsonb($2::bigint))
                WHERE source='qiwe' AND event_id=$1
                  AND received_at > $3 AND received_at > to_timestamp($2::bigint) RETURNING id)
             UPDATE qintopia_messages.messages m SET sent_at=to_timestamp($2::bigint)
             FROM original r WHERE m.raw_event_id=r.id",
        )
        .bind(&reply)
        .bind(sent)
        .bind(accepted)
        .execute(pool)
        .await?;
        assert_eq!(delayed.rows_affected(), 1);
        let confirm = || s.call(OWNER, &reply, PREPARE, json!({"action":"check_reply"}));
        if SECONDS <= 0 {
            assert_eq!(
                confirm().await.unwrap_err().to_string(),
                "news_preview_reference_required"
            );
            assert!(self.news_policy().await?.is_null());
        } else {
            let saved = confirm().await?;
            assert_eq!(saved["publication_allowed"], true);
            let repeated = confirm().await?;
            assert_eq!(repeated["receipt"], saved["receipt"]);
            assert_eq!(repeated["historical_receipt"], true);
        }
        Ok(())
    }

    async fn preview_evidence(&self, approve: &Value) -> Result<()> {
        let s = &self.s;
        let start = || s.message(OWNER, "开通在地群每日新闻");
        let event = start().await?;
        let p = s.call(OWNER, &event, PREPARE, approve.clone()).await?;
        let text = p["reply"].as_str().unwrap();
        assert!(text.contains("开通") && text.contains("不会立即发送"));
        assert!(self
            .accept_preview(PEER, &event, text, "wrong-owner")
            .await
            .is_err());
        assert!(self
            .accept_preview(OWNER, &event, &text.replace("在地群", "AI 群"), "altered")
            .await
            .is_err());
        assert!(s
            .call(
                OWNER,
                &event,
                PREPARE,
                json!({"action":"check_reply","display_hash":digest(text.as_bytes())})
            )
            .await
            .is_err());
        assert_eq!(
            self.reply(OWNER, "好的").await.unwrap_err().to_string(),
            "news_preview_delivery_required"
        );

        // A receipt that arrived after the confirmation cannot legitimize it.
        let event = start().await?;
        let p = s.call(OWNER, &event, PREPARE, approve.clone()).await?;
        let text = p["reply"].as_str().unwrap();
        let answer = s.message(OWNER, "可以").await?;
        self.accept_preview(OWNER, &event, text, "late").await?;
        assert!(self
            .accept_preview(OWNER, &event, text, "overwrite")
            .await
            .is_err());
        assert_eq!(
            s.call(OWNER, &answer, PREPARE, json!({"action":"check_reply"}))
                .await
                .unwrap_err()
                .to_string(),
            "news_preview_delivery_required"
        );

        let event = start().await?;
        let p = s.call(OWNER, &event, PREPARE, approve.clone()).await?;
        let text = p["reply"].as_str().unwrap();
        assert!(self
            .accept_preview(OWNER, &event, text, "late")
            .await
            .is_err());
        self.accept_preview(OWNER, &event, text, "accepted").await?;
        s.message(OWNER, "先等一下").await?;
        assert_eq!(
            self.reply(OWNER, "可以").await.unwrap_err().to_string(),
            "management_reply_invalid"
        );
        assert!(self.news_policy().await?.is_null());

        // A string envelope must identify a distinct origin unambiguously.
        for data in [
            r#"{"guid":"sim-device","userId":"sim-receiver"}"#,
            r#"{"guid":"another-device"}"#,
            r#"{"guid":"sim-device","guid":"other","userId":"sim-receiver"}"#,
            r#"{"guid":"sim-device","userId":"other","receiverId":"sim-receiver"}"#,
        ] {
            self.presented(OWNER, approve.clone()).await?;
            let noise = s.message(OWNER, "先等一下").await?;
            let changed = sqlx::query(
                "UPDATE qintopia_messages.raw_events SET payload=jsonb_set(payload,'{data}',to_jsonb($2::text))
                 WHERE source='qiwe' AND event_id=$1 AND ingress_auth_verified",
            )
            .bind(noise)
            .bind(data)
            .execute(&s.store.pool)
            .await?;
            assert_eq!(changed.rows_affected(), 1);
            assert_eq!(
                self.reply(OWNER, "可以").await.unwrap_err().to_string(),
                "management_reply_invalid"
            );
            assert!(self.news_policy().await?.is_null());
        }

        // A batched arrival cannot prove the reply followed the accepted
        // preview, or that a competing turn did not interrupt consent. Never
        // break an inbound tie using insertion order or a random message ID.
        for interrupted in [false, true] {
            let event = start().await?;
            let p = s.call(OWNER, &event, PREPARE, approve.clone()).await?;
            self.accept_preview(
                OWNER,
                &event,
                p["reply"].as_str().unwrap(),
                &Uuid::new_v4().to_string(),
            )
            .await?;
            let same_time = if interrupted {
                s.message(OWNER, "先等一下").await?
            } else {
                event
            };
            let answer = s.message(OWNER, "可以").await?;
            let tied = sqlx::query(
                "UPDATE qintopia_messages.raw_events answer SET received_at=other.received_at
                 FROM qintopia_messages.raw_events other
                 WHERE answer.source='qiwe' AND answer.event_id=$1
                   AND other.source='qiwe' AND other.event_id=$2",
            )
            .bind(&answer)
            .bind(&same_time)
            .execute(&s.store.pool)
            .await?;
            assert_eq!(tied.rows_affected(), 1);
            assert_eq!(
                s.call(OWNER, &answer, PREPARE, json!({"action":"check_reply"}))
                    .await
                    .unwrap_err()
                    .to_string(),
                "management_reply_invalid"
            );
            assert!(self.news_policy().await?.is_null());
        }
        Ok(())
    }

    async fn news_policy(&self) -> Result<Value> {
        let row = sqlx::query_scalar::<_, Value>(
            "SELECT policy_config FROM qintopia_agent_os.space_policy_versions
             WHERE space_id=$1 AND definition_key='default' AND status='active'",
        )
        .bind(self.space)
        .fetch_optional(&self.s.store.pool)
        .await?;
        Ok(row.unwrap_or(Value::Null))
    }

    async fn generic_policy_attempt(&self) -> Result<()> {
        let current = self.news_policy().await?;
        let mut tx = self.s.store.pool.begin().await?;
        crate::space_configuration::news::check_generic_policy_isolation(
            &mut tx, self.space, &current,
        )
        .await?;
        tx.rollback().await?;
        assert_eq!(self.news_policy().await?, current);
        Ok(())
    }

    async fn explicit_publication(self: Arc<Self>) -> Result<()> {
        let s = &self.s;
        let pool = &s.store.pool;
        let memberships = || {
            sqlx::query_scalar::<_, i64>(
                "SELECT count(*) FROM qintopia_identity.person_memberships
             WHERE person_id=$1 AND role IN ('space_admin','business_admin')",
            )
            .bind(s.person)
            .fetch_one(pool)
        };
        assert_eq!(memberships().await?, 0);
        let listing = json!({"view":"news","group":"在地群"});
        let plan = create("在地群", "07:30");
        let approve = permission("在地群", true);
        assert_eq!(
            s.ask(OWNER, QUERY, listing.clone()).await?["publication_allowed"],
            false
        );
        assert_eq!(
            s.ask(OWNER, PREPARE, plan.clone())
                .await
                .unwrap_err()
                .to_string(),
            "news_publish_not_authorized"
        );
        assert!(self.news_policy().await?.is_null());
        self.preview_evidence(&approve).await?;
        let mut mixed = approve.clone();
        mixed["patch"] = json!({"time":"08:00"});
        assert_eq!(
            s.ask(OWNER, PREPARE, mixed).await.unwrap_err().to_string(),
            "invalid_arguments"
        );
        // Each answer directly quotes a new accepted preview. No missing
        // delivery or intervening turn can mask an operation mismatch.
        for wrong in ["确认修改", "确认撤销发布", "确认委派", "确认启用"] {
            let p = self.preview_publication("在地群", true).await?;
            assert_eq!(p["preview"]["before"]["publication_allowed"], false);
            assert_eq!(p["preview"]["impact"]["active_plans"], 0);
            assert_eq!(
                self.reply(OWNER, wrong).await.unwrap_err().to_string(),
                "explicit_reply_required",
                "{wrong}"
            );
            assert!(self.news_policy().await?.is_null());
        }

        // A generic policy entry alone is not a confirmed decision by this owner.
        let other =
            json!({"identity":"本群原有设置","capability_grants":["erhua.qiwe_text_template"]});
        let mut raw = other.clone();
        raw["capability_grants"]
            .as_array_mut()
            .unwrap()
            .push(json!("erhua.daily_news"));
        sqlx::query("INSERT INTO qintopia_agent_os.space_policy_versions
                (space_id,definition_key,version,policy_config,status,definition_digest,created_by_person_id,activated_at)
                VALUES($1,'default',1,$2,'active',repeat('a',64),$3,now())")
            .bind(self.space).bind(&raw).bind(s.person).execute(pool).await?;
        assert_eq!(
            s.ask(OWNER, PREPARE, plan.clone())
                .await
                .unwrap_err()
                .to_string(),
            "news_publish_not_authorized"
        );
        // The owner's explicit permission never enables the machine.
        let set_machine = |enabled: bool| {
            sqlx::query("UPDATE qintopia_agent_os.capabilities SET enabled=$1 WHERE capability_key='erhua.daily_news'")
            .bind(enabled).execute(pool)
        };
        assert_eq!(set_machine(false).await?.rows_affected(), 1);
        let event = s.message(OWNER, "确认开通在地群的发布许可").await?;
        let prepare = || s.call(OWNER, &event, PREPARE, approve.clone());
        let original = prepare().await?;
        let text = original["reply"].as_str().unwrap();
        assert!(text.contains("引用") && text.contains("尚未变更"));
        self.accept_preview(OWNER, &event, text, "first-approval")
            .await?;
        let duplicate = prepare().await?;
        assert_eq!(duplicate["receipt"], original["receipt"]);
        assert_eq!(duplicate["expires_at"], original["expires_at"]);
        let note = duplicate["reply"].as_str().unwrap();
        assert!(!note.contains("引用") && !note.contains("直接回复"));
        assert_eq!(duplicate["status"], "receipt_only");
        assert!(duplicate.get("preview").is_none());
        // Sending the receipt or repeating the original display under another
        // platform ID cannot displace the accepted private preview.
        for other in [note, text] {
            assert!(self
                .accept_preview(OWNER, &event, other, "later-approval")
                .await
                .is_err());
        }
        let message = self.quoted_message(OWNER, "同意发布。").await?;
        // A subsequent message already persisted by the time the tool runs
        // does not interrupt the original confirmation.
        s.message(OWNER, "谢谢").await?;
        let confirm = json!({"action":"check_reply"});
        let saved = s.call(OWNER, &message, PREPARE, confirm.clone()).await?;
        assert_eq!(saved["policy_version"], 2);
        self.generic_policy_attempt().await?;
        assert_eq!(saved["publication_allowed"], true);
        let repeated = s.call(OWNER, &message, PREPARE, confirm).await?;
        assert_eq!(repeated["receipt"], saved["receipt"]);
        assert_eq!(repeated["historical_receipt"], true);
        assert_eq!(
            s.ask(OWNER, QUERY, listing.clone()).await?["plans"],
            json!([])
        );
        assert_eq!(
            s.ask(OWNER, PREPARE, approve)
                .await
                .unwrap_err()
                .to_string(),
            "management_no_change"
        );
        assert_eq!(
            s.ask(OWNER, PREPARE, plan).await.unwrap_err().to_string(),
            "news_not_ready"
        );
        assert_eq!(
            s.ask(OWNER, QUERY, listing.clone()).await?["publication_allowed"],
            true
        );
        assert!(!sqlx::query_scalar::<_,bool>("SELECT enabled FROM qintopia_agent_os.capabilities WHERE capability_key='erhua.daily_news'")
            .fetch_one(pool).await?);
        set_machine(true).await?;
        assert_eq!(
            s.ask(OWNER, QUERY, json!({"view":"news","group":"AI 群"}))
                .await?["publication_allowed"],
            false
        );
        let (_, work) = self.prepare_due(2).await?;
        assert_eq!(
            run_fixture(pool, work, |_, _| Some(true)).await?,
            "news_platform_confirmed"
        );
        // A refusal leaves the existing grant and plan untouched.
        let proposal = s.ask(OWNER, PREPARE, permission("在地群", false)).await?;
        assert_eq!(proposal["preview"]["impact"]["active_plans"], 1);
        assert_eq!(
            self.reply(OWNER, "确认撤销发布")
                .await
                .unwrap_err()
                .to_string(),
            "news_preview_delivery_required"
        );
        let active_policy = self.news_policy().await?;
        for wrong in ["先不撤销", "同意发布", "确认撤销委派"] {
            self.preview_publication("在地群", false).await?;
            assert_eq!(
                self.reply(OWNER, wrong).await.unwrap_err().to_string(),
                "explicit_reply_required",
                "{wrong}"
            );
            assert_eq!(self.news_policy().await?, active_policy);
        }
        assert_eq!(
            s.ask(OWNER, QUERY, listing.clone()).await?["publication_allowed"],
            true
        );
        // An actual plan change should still invalidate a publication preview,
        // even when the number of affected plans is unchanged.
        self.preview_publication("在地群", false).await?;
        let next:DateTime<Utc> = sqlx::query_scalar(
            "UPDATE qintopia_agent_os.automation_definition_versions
              SET trigger_config=jsonb_set(trigger_config,'{skip_date}',to_jsonb((current_date+8)::text))
              WHERE space_id=$1 AND status='active' AND definition_key LIKE 'daily_news.%'
              RETURNING next_run_at").bind(self.space).fetch_one(pool).await?;
        assert_eq!(
            self.reply(OWNER, "确认撤销").await.unwrap_err().to_string(),
            "management_preview_conflict"
        );
        assert_eq!(
            s.ask(OWNER, QUERY, listing.clone()).await?["publication_allowed"],
            true
        );

        // The shared dispatcher, in contrast, only advances the cursor.
        self.preview_publication("在地群", false).await?;
        self.dispatch(next).await?;
        let advanced: DateTime<Utc> = sqlx::query_scalar(
            "SELECT next_run_at FROM qintopia_agent_os.automation_definition_versions
             WHERE space_id=$1 AND status='active' AND definition_key LIKE 'daily_news.%'",
        )
        .bind(self.space)
        .fetch_one(pool)
        .await?;
        assert!(advanced > next);
        let result = self.reply(OWNER, "确认撤销发布").await?;
        assert_eq!(result["policy_version"], 3);
        assert_eq!(self.news_policy().await?, other);
        self.generic_policy_attempt().await?;
        assert_eq!(
            s.ask(OWNER, QUERY, listing).await?["publication_allowed"],
            false
        );
        let update = json!({"action":"news","operation":"update","group":"在地群","patch":{"settings":{"limit":11}}});
        assert_eq!(
            s.ask(OWNER, PREPARE, update).await.unwrap_err().to_string(),
            "news_publish_not_authorized"
        );
        assert_eq!(self.count().await?, 1);
        assert_eq!(memberships().await?, 0);
        Ok(())
    }

    async fn delegated_due(&self, minutes: i64) -> Result<Uuid> {
        let due = self.time_before(minutes);
        let time = due.with_timezone(&Shanghai).format("%H:%M").to_string();
        let change = create("在地群", &time);
        self.presented(PEER, change).await?;
        let plan = self.reply(PEER, "可以").await?["plan"].clone();
        self.due(&plan, due).await
    }

    // Model the same verified candidates that the owner sees. The visible
    // name must distinguish the grantee, even when an internal ID is known.
    fn check_recipient_labels(&self, peer: Uuid, preview: &Value) -> Result<()> {
        let name = preview["applicant_name"].as_str().unwrap();
        let member = |id, person| access::Member {
            id,
            person,
            name: name.into(),
            owner_scope: None,
        };
        let mut access = Access {
            applications: vec![member(peer, self.s.colleague)],
            groups: vec![access::Group {
                binding: self.space,
                space: self.space,
                version: 1,
                name: preview["group"].as_str().unwrap().into(),
                scope: preview["scope"].as_str().unwrap().into(),
                choice: "choice".into(),
                grants: vec![],
            }],
            ..Default::default()
        };
        let display = |access: &Access| {
            let mut p = changes::Proposal {
                preview: preview.clone(),
                change: json!({"action":"grant","intent":{"capability":"daily_news","application":peer},"binding":self.space}),
            };
            news::attach_display(&mut p, access, None, None)
        };
        assert!(display(&access)?.unwrap().contains(name));
        access
            .applications
            .push(member(Uuid::new_v4(), Uuid::new_v4()));
        assert_eq!(
            display(&access).unwrap_err().to_string(),
            "management_verified_applicant_required"
        );
        // A different internal ID and an invisible suffix are not a
        // distinction the owner can make in a messaging client.
        for hidden in ['\u{200b}', '\u{feff}', '\u{2060}', '\u{034f}', '\u{e0100}'] {
            access.applications[1].name = format!("{name}{hidden}");
            assert_eq!(
                display(&access).unwrap_err().to_string(),
                "management_verified_applicant_required"
            );
        }
        Ok(())
    }

    async fn delegated_limits(self: Arc<Self>) -> Result<()> {
        let s = &self.s;
        let pool = &s.store.pool;
        let peer = s.enroll(PEER, false).await?;
        let delegate = |rights: Value| {
            json!({"action":"grant","application":peer,"group":"在地群",
            "capability":"daily_news","permissions":rights,"duration_days":1})
        };
        for op in ["approve_publish", "revoke_publish"] {
            assert_eq!(
                s.ask(OWNER, PREPARE, delegate(json!(["view", op])))
                    .await
                    .unwrap_err()
                    .to_string(),
                "invalid_arguments"
            );
        }
        let membership: Uuid = sqlx::query_scalar(
            "INSERT INTO qintopia_identity.person_memberships(person_id,community_key,role)
             VALUES($1,$2,'business_admin') RETURNING id",
        )
        .bind(s.colleague)
        .bind(format!("space:{}", self.space))
        .fetch_one(pool)
        .await?;
        let request = delegate(json!(["view", "create"]));
        s.ask(OWNER, PREPARE, request.clone()).await?;
        assert_eq!(
            self.reply(OWNER, "好的").await.unwrap_err().to_string(),
            "news_preview_delivery_required"
        );
        assert!(s
            .ask(PEER, QUERY, json!({"view":"news","group":"在地群"}))
            .await
            .is_err());
        let p = self.presented(OWNER, request).await?;
        self.check_recipient_labels(peer, &p["preview"])?;
        let preview = p["reply"].as_str().unwrap();
        for field in [
            p["preview"]["applicant_name"].as_str().unwrap(),
            "在地群",
            "查看计划",
            "新建计划",
            "1 天",
            "不能转授",
        ] {
            assert!(preview.contains(field));
        }
        // Even quoting the exact same accepted preview cannot transfer the
        // approving identity. The owner can still accept it afterwards.
        let owner_preview = self.last_preview.lock().unwrap()[OWNER].clone();
        let other = s
            .message_with_reference(PEER, "同意", Some(&owner_preview))
            .await?;
        assert_eq!(
            s.call(PEER, &other, PREPARE, json!({"action":"check_reply"}))
                .await
                .unwrap_err()
                .to_string(),
            "management_reply_invalid"
        );
        let grant = self.reply(OWNER, "同意").await?;
        let id: Uuid = serde_json::from_value(grant["grant"]["id"].clone())?;
        let live = self.delegated_due(2).await?;
        assert_eq!(
            run_fixture(pool, live, |_, _| Some(true)).await?,
            "news_platform_confirmed"
        );
        let role = self.delegated_due(4).await?;
        let term = self.delegated_due(6).await?;
        sqlx::query(
            "UPDATE qintopia_identity.person_memberships SET status='inactive' WHERE id=$1",
        )
        .bind(membership)
        .execute(pool)
        .await?;
        assert_eq!(
            run_fixture(pool, role, |_, _| panic!("inactive local administrator")).await?,
            "news_authorization_revoked"
        );
        sqlx::query("UPDATE qintopia_identity.person_memberships SET status='active' WHERE id=$1")
            .bind(membership)
            .execute(pool)
            .await?;
        sqlx::query("UPDATE qintopia_agent_os.agent_management_grants SET expires_at=clock_timestamp()-interval '1 second'
            WHERE id=$1").bind(id).execute(pool).await?;
        assert!(s
            .ask(PEER, QUERY, json!({"view":"news","group":"在地群"}))
            .await
            .is_err());
        assert_eq!(
            run_fixture(pool, term, |_, _| panic!("expired delegation")).await?,
            "news_authorization_revoked"
        );
        assert_eq!(self.count().await?, 1);
        assert_eq!(
            s.ask(OWNER, QUERY, json!({"view":"news","group":"在地群"}))
                .await?["publication_allowed"],
            true
        );
        Ok(())
    }

    async fn appointment_boundary(self: Arc<Self>) -> Result<()> {
        let s = &self.s;
        let pool = &s.store.pool;
        let (_, outside) = self.prepare_due(3).await?;
        let (_, expired) = self.prepare_due(4).await?;
        let original:Uuid=sqlx::query_scalar(
            "SELECT scope_id FROM qintopia_identity.person_identity_gateways WHERE tenant_key=$1 AND gateway_key=$2")
            .bind(&s.store.tenant).bind(GATEWAY).fetch_one(pool).await?;
        sqlx::query(
            "UPDATE qintopia_identity.person_identity_gateways SET scope_id=(
                SELECT scope_id FROM qintopia_agent_os.collaboration_scope_bindings
                WHERE tenant_key=$1 AND conversation_id=$3 AND revoked_at IS NULL)
             WHERE tenant_key=$1 AND gateway_key=$2",
        )
        .bind(&s.store.tenant)
        .bind(GATEWAY)
        .bind(self.ai)
        .execute(pool)
        .await?;
        let groups = s.ask(OWNER, QUERY, json!({"view":"groups"})).await?;
        assert_eq!(groups["groups"].as_array().unwrap().len(), 1);
        assert_eq!(groups["groups"][0]["name"], "AI 群");
        for op in [
            permission("在地群", false),
            permission("在地群", true),
            create("在地群", "08:00"),
        ] {
            assert_eq!(
                s.ask(OWNER, PREPARE, op).await.unwrap_err().to_string(),
                "management_scope_denied"
            );
        }
        assert_eq!(
            crate::daily_news::fixtures(
                Value::Null,
                Value::Null,
                run_fixture(pool, outside, |_, _| panic!("outside current scope"))
            )
            .await?,
            "news_authorization_revoked"
        );
        sqlx::query("UPDATE qintopia_identity.person_identity_gateways SET scope_id=$3 WHERE tenant_key=$1 AND gateway_key=$2")
            .bind(&s.store.tenant).bind(GATEWAY).bind(original).execute(pool).await?;
        self.preview_publication("在地群", false).await?;
        sqlx::query("UPDATE qintopia_agent_os.collaboration_appointments
            SET valid_from=clock_timestamp()-interval '1 day',valid_until=clock_timestamp()-interval '1 second'
            WHERE id=$1").bind(s.appointment).execute(pool).await?;
        assert!(self.reply(OWNER, "确认撤销发布").await.is_err());
        assert!(s
            .ask(OWNER, QUERY, json!({"view":"news","group":"在地群"}))
            .await
            .is_err());
        assert_eq!(
            crate::daily_news::fixtures(
                Value::Null,
                Value::Null,
                run_fixture(pool, expired, |_, _| panic!("expired approver"))
            )
            .await?,
            "news_authorization_revoked"
        );
        assert_eq!(self.count().await?, 0);
        Ok(())
    }

    async fn check_handoff(&self) -> Result<()> {
        use crate::space_automation_execution::news::AFTER_RESERVE;
        let pool = &self.s.store.pool;
        for (minutes, action) in [(3, "revoke"), (4, "pause"), (5, "expire")] {
            let (plan, work) = self.prepare_due(minutes).await?;
            let barrier = Arc::new(tokio::sync::Barrier::new(2));
            let execution = AFTER_RESERVE.scope(
                barrier.clone(),
                run_fixture(pool, work, |_, _| panic!("unauthorized handoff")),
            );
            let change = async {
                barrier.wait().await;
                // Read from a different connection before changing authority.
                let reserved:bool = sqlx::query_scalar(
                    "SELECT EXISTS(SELECT 1 FROM qintopia_agent_os.daily_news_editions WHERE work_item_id=$1)")
                    .bind(work).fetch_one(pool).await?;
                assert!(reserved);
                match action {
                    "revoke" => {
                        assert_eq!(
                            self.publish("在地群", false).await?["publication_allowed"],
                            false
                        );
                    }
                    "pause" => {
                        let saved = self.save(json!({"action":"news","group":"在地群","operation":"pause","plan":plan["key"]})).await?;
                        assert_eq!(saved["paused"], true);
                    }
                    _ => {
                        let changed = sqlx::query("UPDATE qintopia_agent_os.work_items
                        SET claim_expires_at=clock_timestamp()-interval '1 second' WHERE id=$1 AND status='processing'")
                        .bind(work).execute(pool).await?;
                        assert_eq!(changed.rows_affected(), 1);
                    }
                }
                barrier.wait().await;
                Ok::<_, anyhow::Error>(())
            };
            let (reason, ()) = tokio::time::timeout(std::time::Duration::from_secs(12), async {
                tokio::try_join!(execution, change)
            })
            .await??;
            assert_eq!(reason, "news_authorization_revoked");
            if action == "revoke" {
                self.publish("在地群", true).await?;
            }
            let receipt = self
                .evidence("在地群", &plan, self.time_before(minutes))
                .await?;
            assert_eq!(receipt["work_item"], json!(work));
            assert!(receipt["edition"].is_string() && receipt["receipt_event"].is_string());
            assert_eq!(receipt["platform"], "not_sent");
            assert_eq!(receipt["reason"], "news_authorization_revoked");
            assert_eq!(
                run_fixture(pool, work, |_, _| panic!("replayed stopped handoff")).await?,
                "no_claimable_space_automation_run"
            );
        }
        Ok(())
    }

    async fn revoke_in_flight(self: Arc<Self>) -> Result<()> {
        let pool = &self.s.store.pool;
        let (first, work) = self.prepare_due(2).await?;
        let barrier = Arc::new(tokio::sync::Barrier::new(2));
        let edit = AFTER_EDIT.scope(
            barrier.clone(),
            run_fixture(pool, work, |_, _| panic!("sent after revocation")),
        );
        let revoke = async {
            barrier.wait().await;
            let result = self.publish("在地群", false).await;
            barrier.wait().await;
            result
        };
        let (status, revoked) = tokio::time::timeout(std::time::Duration::from_secs(12), async {
            tokio::join!(edit, revoke)
        })
        .await?;
        assert_eq!(revoked?["publication_allowed"], false);
        assert_eq!(status?, "news_authorization_revoked");
        let latest = self
            .s
            .ask(OWNER, QUERY, json!({"view":"news","group":"在地群"}))
            .await?;
        assert_eq!(latest["publication_allowed"], false);
        assert_eq!(latest["plans"][0]["key"], first["key"]);
        assert_eq!(
            self.s
                .ask(OWNER, QUERY, json!({"view":"news","group":"AI 群"}))
                .await?["publication_allowed"],
            true
        );
        assert_eq!(self.count().await?, 0);
        self.publish("在地群", true).await?;
        assert_eq!(
            run_fixture(pool, work, |_, _| panic!("replayed on approval")).await?,
            "no_claimable_space_automation_run"
        );
        // This second item has never been claimed, even once. A new grant
        // cannot replace the one recorded by the dispatcher for this item.
        let (_, queued) = self.prepare_due(9).await?;
        let bound = || {
            sqlx::query_scalar::<_, bool>(
                "SELECT w.payload->>'space_policy_version_id'=p.id::text
             FROM qintopia_agent_os.work_items w JOIN qintopia_agent_os.space_policy_versions p
               ON w.space_id=p.space_id AND p.definition_key='default' AND p.status='active'
             WHERE w.id=$1 AND w.status='queued' AND w.attempts=0
               AND NOT EXISTS (SELECT FROM qintopia_agent_os.work_item_events
                 WHERE work_item_id=w.id AND event_type='news_fetch_started')",
            )
            .bind(queued)
            .fetch_one(pool)
        };
        assert!(bound().await?);
        assert_eq!(
            self.publish("在地群", false).await?["publication_allowed"],
            false
        );
        assert_eq!(
            self.publish("在地群", true).await?["publication_allowed"],
            true
        );
        assert_eq!(
            run_fixture(pool, queued, |_, _| panic!("restored old authorization")).await?,
            "no_claimable_space_automation_run"
        );
        assert!(!bound().await?);
        assert_eq!(self.count().await?, 0);
        self.check_handoff().await?;
        assert_eq!(self.count().await?, 3);
        // Revoke the actual appointment between selection and reservation.
        let (_, work) = self.prepare_due(6).await?;
        let edit = AFTER_EDIT.scope(
            barrier.clone(),
            run_fixture(pool, work, |_, _| panic!("expired while editing")),
        );
        let revoke_role = async {
            barrier.wait().await;
            let result=sqlx::query("UPDATE qintopia_agent_os.collaboration_appointments SET status='revoked' WHERE id=$1")
                .bind(self.s.appointment).execute(pool).await;
            barrier.wait().await;
            result
        };
        let (status, changed) = tokio::time::timeout(std::time::Duration::from_secs(12), async {
            tokio::join!(edit, revoke_role)
        })
        .await?;
        assert_eq!(changed?.rows_affected(), 1);
        assert_eq!(status?, "news_authorization_revoked");
        assert_eq!(self.count().await?, 3);
        Ok(())
    }
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn daily_news_delayed_direct_reply() -> Result<()> {
    isolated_with_policy(News::direct_timing::<-1>, false).await?;
    isolated_with_policy(News::direct_timing::<0>, false).await?;
    isolated_with_policy(News::direct_timing::<1>, false).await
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn daily_news_owner_publication_without_local_roles() -> Result<()> {
    isolated_with_policy(News::explicit_publication, false).await
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn daily_news_delegation_limits_at_execution() -> Result<()> {
    isolated(News::delegated_limits).await
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn daily_news_scope_and_appointment_expiry() -> Result<()> {
    isolated(News::appointment_boundary).await
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn daily_news_revoke_publication_and_owner_during_edit() -> Result<()> {
    isolated(News::revoke_in_flight).await
}
