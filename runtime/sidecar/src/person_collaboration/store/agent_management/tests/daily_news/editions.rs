//! News-specific private previews and scheduled delivery across real plan streams.
use super::*;
use crate::daily_news::{fixtures, AFTER_EDIT};
use crate::space_automation_execution::news::EDITION_TIME;

const STORY: &str =
    "模拟科技馆周末开放时间将延长两小时，新增三场科普讲座。每一场暂定开放 120 个预约名额。";

fn dispatch_source() -> Value {
    let mut rows = vec![];
    for (id, title, summary) in [
        ("city", "模拟科技馆延长开放时间", STORY),
        ("ai", "模拟开源人工智能模型发布", "本次共开放三个模型。"),
        ("bus", "模拟夜间公交线路调整", "两条线路延长运营。"),
    ] {
        let mut row = article(id)["result"]["list"][0].take();
        row["publish_date"] = json!("2025-01-06 06:35:00");
        row["title"] = json!(title);
        row["summary"] = json!(summary);
        rows.push(row);
    }
    json!({"error_code":0, "result":{"list":rows}})
}

// Pause the simulated editor while the management transaction is released.
async fn while_editing(
    preview: impl std::future::Future<Output = Result<Value>>,
    concurrent: impl std::future::Future<Output = Result<()>>,
) -> Result<Value> {
    let barrier = Arc::new(tokio::sync::Barrier::new(2));
    let editing = AFTER_EDIT.scope(barrier.clone(), preview);
    let other = async {
        barrier.wait().await;
        let result = concurrent.await;
        barrier.wait().await;
        result
    };
    let (result, changed) = tokio::time::timeout(std::time::Duration::from_secs(12), async {
        tokio::join!(editing, other)
    })
    .await?;
    changed?;
    result
}

impl News {
    async fn sample_lock_wait(self: Arc<Self>) -> Result<()> {
        use crate::person_collaboration::store::agent_management::news::SAMPLE_TIME;
        let s = &self.s;
        for (tool, lock_capability, expire) in [
            (QUERY, false, false),
            (QUERY, false, true),
            (PREPARE, false, true),
            (PREPARE, true, true),
        ] {
            let args = if tool == QUERY {
                json!({"view":"news_preview","group":"在地群"})
            } else {
                let mut action = create("在地群", "07:30");
                action["with_sample"] = json!(true);
                action
            };
            let event = s.message(OWNER, "预览每日新闻").await?;
            let mut source = article("edge");
            let deadline = Utc::now().with_nanosecond(0).unwrap() + Duration::minutes(10);
            source["result"]["list"][0]["publish_date"] = json!((deadline - Duration::hours(24))
                .with_timezone(&Shanghai)
                .format("%Y-%m-%d %H:%M:%S")
                .to_string());
            let barrier = Arc::new(tokio::sync::Barrier::new(2));
            let preview = AFTER_EDIT.scope(
                barrier.clone(),
                fixtures(source, pick("edge"), s.call(OWNER, &event, tool, args)),
            );
            let block = async {
                barrier.wait().await;
                let mut tx = if lock_capability {
                    let mut tx = s.store.pool.begin().await?;
                    sqlx::query("SELECT 1 FROM qintopia_agent_os.capabilities WHERE capability_key='erhua.daily_news' FOR UPDATE")
                        .fetch_one(&mut *tx).await?;
                    tx
                } else {
                    s.store.begin().await?.0
                };
                barrier.wait().await;
                loop {
                    let waiting: bool = sqlx::query_scalar(
                        "SELECT EXISTS (SELECT FROM pg_locks WHERE NOT granted
                         AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))",
                    )
                    .fetch_one(&mut *tx)
                    .await?;
                    if waiting {
                        break;
                    }
                    tokio::time::sleep(std::time::Duration::from_millis(10)).await;
                }
                // Advance only article freshness, never grants, leases or message time.
                SAMPLE_TIME.with(|at| at.set(deadline + Duration::microseconds(i64::from(expire))));
                // Dropping the transaction queues rollback without yielding to the preview.
                drop(tx);
                Ok::<_, anyhow::Error>(())
            };
            let result = SAMPLE_TIME.scope(std::cell::Cell::new(deadline - Duration::seconds(1)),
                tokio::time::timeout(std::time::Duration::from_secs(12), async {
                    tokio::pin!(preview);
                    tokio::select! {
                        biased;
                        blocked = block => blocked?,
                        early = &mut preview => bail!("preview ended before lock release: {early:?}"),
                    }
                    Ok::<_, anyhow::Error>(preview.await)
                })).await??;
            if expire {
                assert_eq!(result.unwrap_err().to_string(), "news_expired_content");
            } else {
                assert_eq!(result?["preview_only"], true);
            }
            let saved: bool = sqlx::query_scalar("SELECT EXISTS (SELECT FROM qintopia_agent_os.agent_management_proposals p
                JOIN qintopia_messages.messages m ON m.id=p.operation_id WHERE m.tenant_id=$1 AND m.event_id=$2)")
                .bind(&s.store.tenant).bind(&event).fetch_one(&s.store.pool).await?;
            assert!(!saved);
        }
        Ok(())
    }

    async fn preview_across_dispatch(&self, plan: &Value) -> Result<Value> {
        let pool = &self.s.store.pool;
        let cursor = || {
            sqlx::query_scalar::<_, DateTime<Utc>>(
                "SELECT next_run_at FROM qintopia_agent_os.automation_definition_versions
             WHERE space_id=$1 AND definition_key=$2 AND status='active'",
            )
            .bind(self.space)
            .bind(plan["key"].as_str().unwrap())
            .fetch_one(pool)
        };
        let next = cursor().await?;
        // A second eligible group is due at exactly the same simulated time.
        // The unscoped dispatcher would advance it and enqueue a second job.
        let other = self.save(create("AI 群", "07:30")).await?;
        let other_id: Uuid = sqlx::query_scalar(
            "UPDATE qintopia_agent_os.automation_definition_versions SET next_run_at=$3
             WHERE space_id=$1 AND definition_key=$2 AND status='active' RETURNING id",
        )
        .bind(self.ai)
        .bind(other["key"].as_str().unwrap())
        .bind(next)
        .fetch_one(pool)
        .await?;
        let other_state = || {
            sqlx::query_as::<_, (DateTime<Utc>, i64)>(
                "SELECT next_run_at, (SELECT count(*) FROM qintopia_agent_os.work_items
                 WHERE space_id=$1 AND work_item_type='space_automation_run')
                 FROM qintopia_agent_os.automation_definition_versions
                 WHERE id=$2 AND space_id=$1 AND status='active'",
            )
            .bind(self.ai)
            .bind(other_id)
            .fetch_one(pool)
        };
        let before = other_state().await?;
        assert_eq!(before, (next, 0));
        let view = json!({"view":"news_preview","group":"在地群","plan":plan["key"]});
        let sample =
            while_editing(self.s.ask(OWNER, QUERY, view.clone()), self.dispatch(next)).await?;
        assert_eq!(sample["preview_only"], true);
        assert!(sample["text"].as_str().unwrap().starts_with("在地要闻"));
        let advanced = cursor().await?;
        assert!(advanced > next);
        assert_eq!(other_state().await?, before);

        // An edition reserved after the proposal moves the proposed next
        // delivery. Even though the plan is unchanged, require a fresh preview.
        let work = serde_json::from_value(
            self.evidence("在地群", plan, next).await?["work_item"].clone(),
        )?;
        let requested = json!({"action":"news","operation":"update","group":"在地群","plan":plan["key"],
            "with_sample":true,"patch":{"settings":{"limit":14}}});
        let stale = self.presented(OWNER, requested.clone()).await?;
        assert_eq!(
            stale["preview"]["after"]["next_run_at"],
            plan["next_run_at"]
        );
        let mut source = article("n1");
        source["result"]["list"][0]["publish_date"] = json!((next - Duration::minutes(5))
            .with_timezone(&Shanghai)
            .format("%Y-%m-%d %H:%M:%S")
            .to_string());
        let run = run_fixture(pool, work, |_, _| Some(true));
        let status = EDITION_TIME
            .scope(next, fixtures(source, pick("n1"), run))
            .await?;
        assert_eq!(status, "news_platform_confirmed");
        assert_eq!(
            self.reply(OWNER, "确认修改").await.unwrap_err().to_string(),
            "management_preview_conflict"
        );

        // Keep the version and cursor fixed but change a real schedule exception.
        let changed = while_editing(self.s.ask(OWNER, QUERY, view), async {
            let rows = sqlx::query(
                "UPDATE qintopia_agent_os.automation_definition_versions
                 SET trigger_config=jsonb_set(trigger_config,'{skip_date}',to_jsonb((current_date+8)::text))
                 WHERE space_id=$1 AND definition_key=$2 AND status='active'")
                .bind(self.space).bind(plan["key"].as_str().unwrap()).execute(pool).await?;
            assert_eq!(rows.rows_affected(), 1);
            Ok(())
        }).await;
        assert_eq!(
            changed.unwrap_err().to_string(),
            "management_preview_conflict"
        );

        // The old cursor can also move while preparing a change and again
        // before the reply. The proposed next delivery must still match.
        let proposed =
            while_editing(self.presented(OWNER, requested), self.dispatch(advanced)).await?;
        assert_ne!(
            proposed["preview"]["after"]["next_run_at"],
            plan["next_run_at"]
        );
        let later = cursor().await?;
        assert!(later > advanced);
        self.dispatch(later).await?;
        assert!(cursor().await? > later);
        let saved = self.reply(OWNER, "确认修改").await?;
        assert_eq!(saved["plan"], proposed["preview"]["after"]);
        assert_eq!(saved["plan"]["settings"]["limit"], 14);
        assert_eq!(self.count().await?, 1);
        Ok(saved)
    }

    // Complete the second delivery while the first has already generated a
    // different sample for the same inbound message, outside the tenant lock.
    async fn race_sample(
        &self,
        event: &str,
        fast: Value,
        slow: Value,
    ) -> Result<(Value, Result<Value>)> {
        let mut first = None;
        let later = while_editing(
            fixtures(
                article("late"),
                pick("late"),
                self.s.call(OWNER, event, PREPARE, slow),
            ),
            async {
                first = Some(self.s.call(OWNER, event, PREPARE, fast).await?);
                Ok(())
            },
        )
        .await;
        Ok((first.context("concurrent proposal missing")?, later))
    }

    async fn sample_and_confirm(self: Arc<Self>) -> Result<()> {
        let s = &self.s;
        let pool = &s.store.pool;
        let mut action = create("在地群", "07:30");
        action["with_sample"] = json!(true);
        action["patch"]["settings"] =
            json!({"template":{"title":"在地要闻","sentences":2},"exclude":["娱乐"]});
        let read_only = s
            .ask(
                OWNER,
                QUERY,
                json!({"view":"news_preview","group":"在地群"}),
            )
            .await?;
        assert_eq!(read_only["preview_only"], true);
        assert!(self.reply(OWNER, "好的").await.is_err());

        // Only the visible scope changed. Keep the group, binding and version.
        let trial = self.presented(OWNER, action.clone()).await?;
        let rename = |name: String| {
            sqlx::query(
            "UPDATE qintopia_agent_os.collaboration_scopes SET label=$1
             WHERE tenant_key=$2 AND id=(SELECT scope_id FROM qintopia_agent_os.collaboration_scope_bindings
              WHERE tenant_key=$2 AND conversation_id=$3 AND revoked_at IS NULL)",
        ).bind(name).bind(&s.store.tenant).bind(self.space).execute(pool)
        };
        assert_eq!(rename("新范围".into()).await?.rows_affected(), 1);
        assert_eq!(
            self.reply(OWNER, "好的").await.unwrap_err().to_string(),
            "management_preview_conflict"
        );
        assert_eq!(
            rename(trial["preview"]["scope"].as_str().unwrap().to_owned())
                .await?
                .rows_affected(),
            1
        );

        // Account for the whole decision when displaying a long sample.
        let mut rows = vec![];
        let mut picks = vec![];
        for index in 1..=15 {
            let id = format!("item{index:02}");
            let mut row = article(&id)["result"]["list"][0].take();
            row["url"] = json!(format!("https://example.invalid/{}/{id}", "p".repeat(135)));
            row["summary"] = json!(format!("第{index}项{}。", "好".repeat(140)));
            rows.push(row);
            picks.push(pick(&id)["items"][0].take());
        }
        let source = json!({"error_code":0,"result":{"list":rows}});
        let selection = json!({"items":picks});
        let full = fixtures(
            source.clone(),
            selection.clone(),
            s.ask(
                OWNER,
                QUERY,
                json!({"view":"news_preview","group":"在地群"}),
            ),
        )
        .await?;
        let trial = fixtures(source, selection, self.presented(OWNER, action.clone())).await?;
        let prompt = trial["reply"].as_str().unwrap();
        let body = trial["sample"]["text"].as_str().unwrap();
        let count = body.matches("模拟资讯社").count();
        let sample = full["text"].as_str().unwrap();
        assert!(sample.chars().count() <= 3500);
        assert!(count > 0 && count < sample.matches("模拟资讯社").count());
        assert!(prompt.contains(body) && prompt.chars().count() <= 3500);
        assert!(prompt.contains("十分钟内") && prompt.contains("在地要闻"));
        assert!(body.ends_with(rows[count - 1]["url"].as_str().unwrap()));

        // An editor returning an unknown article must never leave a pending mutation.
        let failed = fixtures(
            article("n1"),
            pick("unavailable"),
            s.ask(OWNER, PREPARE, action.clone()),
        )
        .await;
        assert_eq!(failed.unwrap_err().to_string(), "news_editor_invalid");
        assert!(self.reply(OWNER, "就这样").await.is_err());
        assert_eq!(
            s.ask(OWNER, QUERY, json!({"view":"news","group":"在地群"}))
                .await?["plans"],
            json!([])
        );

        let event = s
            .message(
                OWNER,
                "在地群每天七点半发，标题用在地要闻，最多两句，不要娱乐，先看样。",
            )
            .await?;
        let (proposed, late) = self
            .race_sample(&event, action.clone(), action.clone())
            .await?;
        let late = late.context("same inbound message must reuse the first proposal")?;
        assert_eq!(late["receipt"], proposed["receipt"]);
        assert_eq!(late["expires_at"], proposed["expires_at"]);
        assert!(late.get("sample").is_none());
        assert!(!late["reply"].as_str().unwrap().contains("模拟资讯社"));
        let text = proposed["sample"]["text"]
            .as_str()
            .context("missing sample")?;
        assert!(text.starts_with("在地要闻") && text.contains("模拟资讯社"));
        assert!(!text.contains("late"));
        let display = proposed["reply"].as_str().unwrap();
        assert!(display.contains(text) && display.contains("07:30"));
        assert!(self
            .accept_preview(
                OWNER,
                &event,
                &display.replace(text, "其他样稿"),
                "wrong-sample"
            )
            .await
            .is_err());
        self.accept_preview(OWNER, &event, display, "complete-sample")
            .await?;
        assert_eq!(proposed["sample"]["external_send_executed"], false);
        let receipt: Uuid = serde_json::from_value(proposed["receipt"].clone())?;
        let stored: Value = sqlx::query_scalar(
            "SELECT change FROM qintopia_agent_os.agent_management_proposals
            WHERE tenant_key=$1 AND operation_id=$2 AND confirmed_by_message IS NULL",
        )
        .bind(&s.store.tenant)
        .bind(receipt)
        .fetch_one(pool)
        .await?;
        assert!(!stored.to_string().contains("模拟资讯社"));
        let plans: i64 = sqlx::query_scalar(
            "SELECT count(*) FROM qintopia_agent_os.automation_definition_versions
            WHERE space_id=$1 AND definition_key LIKE 'daily_news.%'",
        )
        .bind(self.space)
        .fetch_one(pool)
        .await?;
        assert_eq!(plans, 0);

        // Even a failed provider on redelivery/confirmation cannot trigger a refetch.
        let repeat = fixtures(
            Value::Null,
            Value::Null,
            s.call(OWNER, &event, PREPARE, action.clone()),
        )
        .await?;
        assert_eq!(repeat, late);
        assert_eq!(repeat["receipt"], proposed["receipt"]);
        assert_eq!(repeat["expires_at"], proposed["expires_at"]);
        assert!(repeat.get("sample").is_none());
        // Same sender and conversation, but neither row can prove that
        // the owner interrupted the decision after accepting this preview.
        for (verified, subject) in [
            (false, "qintopia.qiwe.raw.authenticated"),
            (true, "qintopia.qiwe.raw"),
        ] {
            let noise = s.message(OWNER, "等等").await?;
            let changed = sqlx::query(
                "UPDATE qintopia_messages.raw_events SET ingress_auth_verified=$2,subject=$3
                 WHERE event_id=$1 AND source='qiwe'",
            )
            .bind(&noise)
            .bind(verified)
            .bind(subject)
            .execute(pool)
            .await?;
            assert_eq!(changed.rows_affected(), 1);
        }
        // A different receiving account or device has its own direct conversation.
        for (key, value, encoded) in [
            ("userId", "another-receiver", false),
            ("guid", "another-device", true),
        ] {
            let event = s.message(OWNER, "等等").await?;
            let mut payload: Value = sqlx::query_scalar(
                "SELECT payload FROM qintopia_messages.raw_events WHERE source='qiwe' AND event_id=$1",
            )
            .bind(&event)
            .fetch_one(pool)
            .await?;
            payload["data"][key] = json!(value);
            if encoded {
                payload["data"] = json!(payload["data"].to_string());
            }
            let changed = sqlx::query(
                "UPDATE qintopia_messages.raw_events SET payload=$2 WHERE source='qiwe' AND event_id=$1 AND ingress_auth_verified",
            )
            .bind(event)
            .bind(payload)
            .execute(pool)
            .await?;
            assert_eq!(changed.rows_affected(), 1);
        }
        let saved = fixtures(
            Value::Null,
            Value::Null,
            self.reply(OWNER, "嗯，这个可以，以后就这么发。"),
        )
        .await?;
        assert_eq!(saved["plan"], proposed["preview"]["after"]);
        assert_eq!(repeat["status"], "receipt_only");
        assert!(repeat.get("preview").is_none());
        assert_eq!(saved["receipt"], proposed["receipt"]);
        assert_eq!(self.count().await?, 0);

        let replay = fixtures(
            Value::Null,
            Value::Null,
            s.call(OWNER, &event, PREPARE, action),
        )
        .await?;
        assert_eq!(replay["historical_receipt"], true);
        assert_eq!(replay["receipt"], saved["receipt"]);
        assert_eq!(replay["plan"], saved["plan"]);
        assert!(replay.get("sample").is_none());

        let saved = self.preview_across_dispatch(&saved["plan"]).await?;
        let update = json!({"action":"news","operation":"update","group":"在地群","with_sample":true,
            "plan":saved["plan"]["key"],"patch":{"settings":{"limit":12}}});
        let change_event = s.message(OWNER, "这份改成十二条，先给我看看。").await?;
        let mut different = update.clone();
        different["patch"]["settings"]["limit"] = json!(11);
        let (first, conflict) = self
            .race_sample(&change_event, update.clone(), different)
            .await?;
        assert_eq!(
            conflict.unwrap_err().to_string(),
            "management_preview_conflict"
        );
        assert_eq!(first["preview"]["after"]["settings"]["limit"], 12);
        self.accept_preview(
            OWNER,
            &change_event,
            first["reply"].as_str().unwrap(),
            "update-sample",
        )
        .await?;
        sqlx::query("UPDATE qintopia_agent_os.space_policy_versions SET policy_config=$2 WHERE space_id=$1 AND status='active'")
            .bind(self.space).bind(json!({"capability_grants":[]})).execute(pool).await?;
        assert!(self.reply(OWNER, "确认修改").await.is_err());
        assert_eq!(
            s.ask(OWNER, QUERY, json!({"view":"news","group":"在地群"}))
                .await?["plans"],
            json!([saved["plan"]])
        );
        Ok(())
    }

    pub(super) async fn evidence(
        &self,
        group: &str,
        plan: &Value,
        due: DateTime<Utc>,
    ) -> Result<Value> {
        let result = self
            .s
            .ask(
                OWNER,
                QUERY,
                json!({"view":"news_result","group":group,"plan":plan["key"],
            "date":due.with_timezone(&Shanghai).date_naive()}),
            )
            .await?;
        let execution = &result["execution"];
        let scheduled: DateTime<Utc> = serde_json::from_value(execution["scheduled_for"].clone())?;
        assert_eq!(scheduled, due);
        Ok(execution.clone())
    }

    // A late send belongs to its due day. Freshness still advances with the
    // actual clock, including the last few minutes before a day boundary.
    async fn overnight(self: Arc<Self>) -> Result<()> {
        use crate::daily_news::plans::PLAN_TIME;
        use chrono::Datelike;
        let today = self.start_minute.with_timezone(&Shanghai).date_naive();
        let sunday = today + Duration::days(7 - i64::from(today.weekday().num_days_from_sunday()));
        let due = sunday
            .and_hms_opt(23, 45, 0)
            .unwrap()
            .and_local_timezone(Shanghai)
            .single()
            .unwrap()
            .to_utc();
        let mut action = create("在地群", "23:45");
        action["patch"]["settings"] = json!({"lookback_hours":1,"monday_hours":48});
        let plan = PLAN_TIME
            .scope(due - Duration::minutes(5), self.save(action))
            .await?;
        assert_eq!(plan["next_run_at"], json!(due));
        let mut source = article("late");
        source["result"]["list"][0]["publish_date"] = json!(format!("{sunday} 22:55:00"));
        for day in [due, due + Duration::days(1)] {
            let at = day + Duration::minutes(20);
            self.dispatch(at).await?;
            let before = self.evidence("在地群", &plan, day).await?;
            let work = serde_json::from_value(before["work_item"].clone())?;
            let monday = day != due;
            let title = format!(
                "每日新闻 · {}",
                day.with_timezone(&Shanghai).format("%m月%d日")
            );
            let send = run_fixture(&self.s.store.pool, work, move |_, text| {
                assert!(monday && text.starts_with(&title), "{text}");
                Some(true)
            });
            let status = EDITION_TIME
                .scope(at, fixtures(source.clone(), pick("late"), send))
                .await?;
            let after = self.evidence("在地群", &plan, day).await?;
            if monday {
                assert_eq!(status, "news_platform_confirmed");
                assert_eq!(after["platform"], "sent");
                assert_eq!(self.count().await?, 1);
            } else {
                assert_eq!(status, "news_no_valid_candidates");
                assert!(after["edition"].is_null());
                assert_eq!(self.count().await?, 0);
            }
        }
        Ok(())
    }

    async fn separate_editions(self: Arc<Self>) -> Result<()> {
        let pool = &self.s.store.pool;
        let ai_target: String =
            sqlx::query_scalar("SELECT chat_id FROM qintopia_messages.conversations WHERE id=$1")
                .bind(self.ai)
                .fetch_one(pool)
                .await?;
        assert_ne!(self.target, ai_target);
        let monday: DateTime<Utc> = "2025-01-06T07:30:00+08:00".parse()?;
        let times = [
            (
                "在地群",
                self.space,
                self.target.clone(),
                "07:30",
                "社区晨间",
                "city",
                0,
            ),
            ("AI 群", self.ai, ai_target, "09:00", "开源动态", "ai", 90),
            (
                "在地群",
                self.space,
                self.target.clone(),
                "18:30",
                "出行晚报",
                "bus",
                660,
            ),
        ];
        let mut slots = Vec::new();
        for (group, space, target, time, title, id, offset) in times {
            let mut action = create(group, time);
            action["patch"]["settings"] = json!({"category":if id=="ai" {"ai"}else{"general"},
                "preference":title,"template":{"title":title}});
            if id == "ai" {
                action["patch"]["days"] = json!([1, 2, 3, 4, 5]);
            }
            let plan = self.save(action).await?;
            let due = monday + Duration::minutes(offset);
            // Seed the first Monday only. Subsequent dates have to come from
            // Space Automation's own persisted recurrence.
            let rows = sqlx::query(
                "UPDATE qintopia_agent_os.automation_definition_versions
                SET next_run_at=$3 WHERE space_id=$1 AND definition_key=$2 AND status='active'",
            )
            .bind(space)
            .bind(plan["key"].as_str().unwrap())
            .bind(due)
            .execute(pool)
            .await?;
            assert_eq!(rows.rows_affected(), 1);
            slots.push((group, plan, target, title, id, due, space));
        }

        let log = Arc::new(Mutex::new(Vec::new()));
        for (i, (group, plan, target, title, id, due, space)) in slots.iter().enumerate() {
            self.dispatch_space(*space, *due).await?;
            let before = self.evidence(group, plan, *due).await?;
            let work: Uuid = serde_json::from_value(before["work_item"].clone())?;
            let sent = log.clone();
            let run = run_fixture(pool, work, move |to, text| {
                sent.lock().unwrap().push((to.to_owned(), text.to_owned()));
                Some(true)
            });
            let now = if i == 2 {
                *due + Duration::seconds(3599)
            } else {
                *due
            };
            let status = EDITION_TIME
                .scope(now, fixtures(dispatch_source(), pick(id), run))
                .await?;
            assert_eq!(status, "news_platform_confirmed");
            let (to, text) = log.lock().unwrap()[i].clone();
            assert_eq!(&to, target);
            assert!(text.starts_with(title));
            assert!(text.contains(&format!("https://example.invalid/{id}")));
            assert_eq!(text.matches("https://").count(), 1);
            let after = self.evidence(group, plan, *due).await?;
            assert_eq!(after["text"], text);
            assert_eq!(after["platform"], "sent");
            assert_eq!(after["group_visibility"], "unverified");
            assert!(after["attempt"].is_string() && after["receipt_event"].is_string());
            assert_eq!(
                run_fixture(pool, work, |_, _| panic!("repeated edition")).await?,
                "no_claimable_space_automation_run"
            );
        }
        assert_eq!(log.lock().unwrap().len(), 3);
        let total:i64 = sqlx::query_scalar("SELECT count(DISTINCT (space_id,plan_key)) FROM qintopia_agent_os.daily_news_editions WHERE tenant_key=$1")
            .bind(&self.s.store.tenant).fetch_one(pool).await?;
        assert_eq!(total, 3);

        // The following morning, a retitled reprint must not generate a fourth edition.
        let mut reprint = article("reprint");
        let row = &mut reprint["result"]["list"][0];
        row["publish_date"] = json!("2025-01-07 07:10:00");
        row["title"] = json!("模拟科普基地推出周末活动");
        row["summary"] = json!(STORY);
        for (i, (group, plan, _, _, _, due, space)) in slots.iter().take(2).enumerate() {
            let next = *due + Duration::days(1);
            self.dispatch_space(*space, next).await?;
            let before = self.evidence(group, plan, next).await?;
            let work: Uuid = serde_json::from_value(before["work_item"].clone())?;
            let at = if i == 0 {
                next
            } else {
                next + Duration::minutes(60)
            };
            let run = run_fixture(pool, work, |_, _| panic!("duplicate or outside the window"));
            let outcome = EDITION_TIME
                .scope(at, fixtures(reprint.clone(), pick("reprint"), run))
                .await?;
            let expected = if i == 0 {
                "news_edition_duplicate"
            } else {
                "news_outside_window"
            };
            assert_eq!(outcome, expected);
            let after = self.evidence(group, plan, next).await?;
            assert_eq!(after["reason"], expected);
            assert!(after["edition"].is_null() && after["artifact"].is_null());
        }
        assert_eq!(self.count().await?, 2);
        Ok(())
    }
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn daily_news_sample_and_conversational_confirmation() -> Result<()> {
    isolated(News::sample_lock_wait).await?;
    isolated(News::sample_and_confirm).await
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn daily_news_two_groups_three_slots_and_following_morning() -> Result<()> {
    isolated(News::separate_editions).await?;
    isolated(News::overnight).await
}
