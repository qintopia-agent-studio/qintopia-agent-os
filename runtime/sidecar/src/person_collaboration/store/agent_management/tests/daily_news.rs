//! Isolated path from a trusted inbound turn to the real dispatcher and claim.
//! Only the source, model and one-way QiWe boundary are substituted.
use super::*;

mod editions;
mod publication;
use crate::automation_dispatcher::{dispatch_space_for_integration_test, DispatcherOptions};
use crate::space_automation_execution::news::run_fixture;
use chrono::Timelike;
use chrono_tz::Asia::Shanghai;
use std::sync::{Arc, Mutex};

// Serialize process-wide settings even while a socket child inherits them.
static SERIAL: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());

const NEWS_FLAG: &str = "QINTOPIA_ERHUA_DAILY_NEWS_MANAGEMENT";
const CAPS: &[&str] = &[
    "erhua.manage_space_configuration",
    "erhua.execute_space_business",
    "erhua.daily_news",
];

struct News {
    s: Scenario,
    space: Uuid,
    target: String,
    ai: Uuid,
    start_minute: DateTime<Utc>,
    last_preview: Mutex<std::collections::HashMap<String, String>>,
}

fn article(id: &str) -> Value {
    json!({"error_code":0,"result":{"list":[{
        "id":id,"title":format!("模拟人工智能产业进展 {id}"),"author_name":"模拟资讯社",
        "url":format!("https://example.invalid/{id}"),
        "publish_date":(Utc::now()-Duration::minutes(5)).with_timezone(&Shanghai).format("%Y-%m-%d %H:%M:%S").to_string(),
        "summary":"模拟资料公布了 15 个项目。"
    }]}})
}

fn pick(id: &str) -> Value {
    json!({"items":[{"id":id,"sentences":[0]}]})
}

fn create(group: &str, time: &str) -> Value {
    json!({"action":"news","operation":"create","group":group,"patch":{"time":time}})
}

impl News {
    async fn setup() -> Result<Self> {
        enable_fixture();
        let s = Scenario::new().await?;
        s.enroll(OWNER, true).await?;
        let mut groups = Vec::new();
        for name in ["在地群", "AI 群"] {
            let row: (Uuid, String) = sqlx::query_as(
                "SELECT c.id,c.chat_id FROM qintopia_messages.conversations c
                 JOIN qintopia_agent_os.collaboration_scope_bindings b ON b.conversation_id=c.id
                 WHERE b.tenant_key=$1 AND c.display_name=$2",
            )
            .bind(&s.store.tenant)
            .bind(name)
            .fetch_one(&s.store.pool)
            .await?;
            // No extra Space role or news grant. Only the established
            // appointment and an explicit private approval may authorize it.
            groups.push(row);
        }
        Ok(Self {
            s,
            space: groups[0].0,
            target: groups[0].1.clone(),
            ai: groups[1].0,
            start_minute: Utc::now()
                .with_second(0)
                .unwrap()
                .with_nanosecond(0)
                .unwrap(),
            last_preview: Mutex::default(),
        })
    }

    async fn quoted_message(&self, who: &str, text: &str) -> Result<String> {
        let reference = self.last_preview.lock().unwrap().get(who).cloned();
        self.s
            .message_with_reference(who, text, reference.as_deref())
            .await
    }

    async fn reply(&self, who: &str, text: &str) -> Result<Value> {
        let msg = self.quoted_message(who, text).await?;
        self.s
            .call(who, &msg, PREPARE, json!({"action":"check_reply"}))
            .await
    }

    async fn preview_publication(&self, group: &str, allow: bool) -> Result<Value> {
        let op = if allow {
            "approve_publish"
        } else {
            "revoke_publish"
        };
        let msg = self
            .s
            .message(
                OWNER,
                &format!(
                    "请{}在{group}发布每日新闻",
                    if allow { "允许" } else { "撤销" }
                ),
            )
            .await?;
        let p = self
            .s
            .call(
                OWNER,
                &msg,
                PREPARE,
                json!({"action":"news","group":group,"operation":op}),
            )
            .await?;
        assert_eq!(p["status"], "awaiting_confirmation");
        assert_eq!(p["preview"]["group"], group);
        assert_eq!(p["preview"]["impact"]["operation"], op);
        let text = p["reply"].as_str().context("missing preview")?;
        assert!(text.contains(group) && text.contains("每日新闻") && text.contains("计划"));
        assert!(!text.contains("确认管理"));
        self.accept_preview(OWNER, &msg, text, &Uuid::new_v4().to_string())
            .await?;
        Ok(p)
    }

    async fn publish(&self, group: &str, allow: bool) -> Result<Value> {
        self.preview_publication(group, allow).await?;
        let saved = self
            .reply(
                OWNER,
                if allow {
                    "可以。"
                } else {
                    "确认撤销发布。"
                },
            )
            .await?;
        assert_eq!(saved["publication_allowed"], allow);
        assert_eq!(saved["external_send_executed"], false);
        Ok(saved)
    }

    async fn presented(&self, who: &str, action: Value) -> Result<Value> {
        let msg = self.s.message(who, "请展示本次新闻变更的影响。").await?;
        let preview = self
            .s
            .call(who, &msg, PREPARE, action)
            .await
            .context("prepare news")?;
        let text = preview["reply"].as_str().context("missing news preview")?;
        self.accept_preview(who, &msg, text, &Uuid::new_v4().to_string())
            .await?;
        Ok(preview)
    }

    async fn save(&self, action: Value) -> Result<Value> {
        let preview = self.presented(OWNER, action).await?;
        assert_eq!(preview["status"], "awaiting_confirmation");
        assert!(!preview["reply"].as_str().unwrap().contains("确认管理"));
        let event = self.quoted_message(OWNER, "好的。").await?;
        let confirm = json!({"action":"check_reply"});
        let saved = self
            .s
            .call(OWNER, &event, PREPARE, confirm.clone())
            .await
            .context("confirm news")?;
        assert_eq!(saved["status"], "saved");
        assert_eq!(saved["external_send_executed"], false);
        assert_eq!(saved["plan"], preview["preview"]["after"]);
        let repeat = self.s.call(OWNER, &event, PREPARE, confirm).await?;
        assert_eq!(repeat["receipt"], saved["receipt"]);
        Ok(saved["plan"].clone())
    }

    async fn dispatch(&self, now: DateTime<Utc>) -> Result<()> {
        self.dispatch_space(self.space, now).await
    }

    async fn dispatch_space(&self, space: Uuid, now: DateTime<Utc>) -> Result<()> {
        let options = DispatcherOptions {
            once: true,
            apply: true,
            dry_run: false,
            batch_size: 100,
            poll_seconds: 1,
        };
        for _ in 0..2 {
            dispatch_space_for_integration_test(&self.s.store.pool, now, &options, space).await?;
        }
        Ok(())
    }

    async fn due(&self, plan: &Value, due: DateTime<Utc>) -> Result<Uuid> {
        let key = plan["key"].as_str().unwrap();
        let automation:Uuid=sqlx::query_scalar("UPDATE qintopia_agent_os.automation_definition_versions
            SET next_run_at=$3 WHERE space_id=$1 AND definition_key=$2 AND status='active' RETURNING id")
            .bind(self.space).bind(key).bind(due).fetch_one(&self.s.store.pool).await?;
        self.dispatch(Utc::now()).await?;
        let ids: Vec<Uuid> = sqlx::query_scalar(
            "SELECT id FROM qintopia_agent_os.work_items
            WHERE space_id=$1 AND work_item_type='space_automation_run' AND idempotency_key=$2",
        )
        .bind(self.space)
        .bind(crate::automation_dispatcher::schedule_idempotency_key(
            automation, due,
        ))
        .fetch_all(&self.s.store.pool)
        .await?;
        ensure!(ids.len() == 1, "dispatcher must create exactly one item");
        Ok(ids[0])
    }

    async fn count(&self) -> Result<i64> {
        Ok(sqlx::query_scalar(
            "SELECT count(*) FROM qintopia_agent_os.daily_news_editions WHERE space_id=$1",
        )
        .bind(self.space)
        .fetch_one(&self.s.store.pool)
        .await?)
    }

    async fn reschedule(self: Arc<Self>) -> Result<()> {
        let s = &self.s;
        let selected = self.save(create("在地群", "07:30")).await?;
        let mut second = create("在地群", "07:30");
        second["patch"]["settings"] = json!({"limit": 8});
        let other = self.save(second).await?;
        let read = |key: Value| {
            s.ask(
                OWNER,
                QUERY,
                json!({"view":"news","group":"在地群","plan":key}),
            )
        };
        let change = |time: &str| {
            json!({"action":"news","group":"在地群","operation":"update",
            "plan":selected["key"],"patch":{"time":time}})
        };
        let direct = |text: &'static str| async move {
            // A whole-second platform timestamp must strictly follow acceptance.
            let db_now = || {
                sqlx::query_scalar::<_, DateTime<Utc>>("SELECT clock_timestamp()")
                    .fetch_one(&s.store.pool)
            };
            let next = db_now().await?.timestamp() + 1;
            tokio::time::timeout(std::time::Duration::from_secs(5), async {
                while db_now().await?.timestamp() < next || Utc::now().timestamp() < next {
                    tokio::time::sleep(std::time::Duration::from_millis(20)).await;
                }
                Ok::<_, anyhow::Error>(())
            })
            .await??;
            let event = s.message(OWNER, text).await?;
            s.call(OWNER, &event, PREPARE, json!({"action":"check_reply"}))
                .await
        };
        let mut current = selected.clone();
        for (time, text) in [
            ("08:15", "确认修改在地群08:15的每日新闻"),
            ("07:30", "确认修改在地群07:30的每日新闻"),
        ] {
            let preview = self.presented(OWNER, change(time)).await?;
            assert_eq!(
                direct(text).await.unwrap_err().to_string(),
                "explicit_reply_required"
            );
            assert!(!preview["reply"].as_str().unwrap().contains("也可直接回复"));
            let previous = self.last_preview.lock().unwrap()[OWNER].clone();
            assert_eq!(read(selected["key"].clone()).await?["plan"], current);
            assert_eq!(read(other["key"].clone()).await?["plan"], other);
            self.presented(OWNER, change(time)).await?;
            let wrong = s
                .message_with_reference(OWNER, "可以", Some(&previous))
                .await?;
            assert_eq!(
                s.call(OWNER, &wrong, PREPARE, json!({"action":"check_reply"}))
                    .await
                    .unwrap_err()
                    .to_string(),
                "news_preview_reference_required"
            );
            assert_eq!(read(selected["key"].clone()).await?["plan"], current);
            assert_eq!(read(other["key"].clone()).await?["plan"], other);
            current = self.save(change(time)).await?;
            assert_eq!(current["key"], selected["key"]);
            assert_eq!(current["schedule"]["time"], time);
            assert_eq!(read(other["key"].clone()).await?["plan"], other);
        }
        self.save(change("08:15")).await?;
        let preview = self.presented(OWNER, change("09:15")).await?;
        let saved = direct("确认修改在地群09:15的每日新闻").await?;
        assert_eq!(saved["plan"], preview["preview"]["after"]);
        assert_eq!(read(other["key"].clone()).await?["plan"], other);
        Ok(())
    }

    async fn conversation(self: Arc<Self>) -> Result<()> {
        let s = &self.s;
        let sample=s.ask(OWNER,QUERY,json!({"view":"news_preview","group":"在地群","settings":{"template":{"title":"在地简讯"}}})).await?;
        assert_eq!(sample["draft"], true);
        assert!(sample["text"].as_str().unwrap().starts_with("在地简讯"));
        assert_eq!(
            s.ask(OWNER, QUERY, json!({"view":"news","group":"在地群"}))
                .await?["plans"],
            json!([])
        );
        let action = create("在地群", "07:30");
        self.publish("在地群", false).await?;
        assert_eq!(
            s.ask(OWNER, PREPARE, action.clone())
                .await
                .unwrap_err()
                .to_string(),
            "news_publish_not_authorized"
        );
        self.publish("在地群", true).await?;
        assert!(s
            .ask(OWNER, PREPARE, create("无权群", "07:30"))
            .await
            .is_err());
        assert!(s
            .ask(OWNER, PREPARE, create(&self.target, "07:30"))
            .await
            .is_err());
        s.ask(OWNER, PREPARE, action.clone()).await?;
        assert_eq!(
            self.reply(OWNER, "可以").await.unwrap_err().to_string(),
            "news_preview_delivery_required"
        );
        let p = self.presented(OWNER, action.clone()).await?;
        assert_eq!(
            self.reply(OWNER, "先不确认，别发")
                .await
                .unwrap_err()
                .to_string(),
            "explicit_reply_required"
        );
        assert_eq!(
            self.reply(OWNER, "好的").await.unwrap_err().to_string(),
            "management_reply_invalid"
        );
        assert_eq!(
            s.ask(
                OWNER,
                QUERY,
                json!({"view":"receipt","receipt":p["receipt"]})
            )
            .await?["status"],
            "not_confirmed"
        );
        let p = self.presented(OWNER, action.clone()).await?;
        sqlx::query("UPDATE qintopia_agent_os.agent_management_proposals SET created_at=clock_timestamp()-interval '11 minutes',news_preview_accepted_at=clock_timestamp()-interval '10 minutes',expires_at=clock_timestamp()-interval '1 minute' WHERE operation_id=$1")
            .bind(serde_json::from_value::<Uuid>(p["receipt"].clone())?).execute(&s.store.pool).await?;
        assert_eq!(
            self.reply(OWNER, "可以").await.unwrap_err().to_string(),
            "management_reply_invalid"
        );
        self.presented(OWNER, action.clone()).await?;
        assert_eq!(
            self.reply(OWNER, "确认暂停").await.unwrap_err().to_string(),
            "explicit_reply_required"
        );
        let morning = self.save(action.clone()).await?;
        assert!(s.ask(OWNER, PREPARE, action).await.is_err());
        let second = self.save(create("在地群", "18:30")).await?;
        let ai=self.save(json!({"action":"news","operation":"create","group":"AI 群","patch":{
            "time":"09:00","days":[1,2,3,4,5],"settings":{"category":"ai","preference":"开源模型和应用",
                "exclude":["娱乐"],"template":{"title":"AI 每日速读"}}}})).await?;
        assert_eq!(ai["settings"]["limit"], 15);
        assert_eq!(ai["schedule"]["days"], json!([1, 2, 3, 4, 5]));
        let list = json!({"view":"news","group":"在地群"});
        let plans = s.ask(OWNER, QUERY, list.clone()).await?;
        assert_eq!(plans["plans"].as_array().unwrap().len(), 2);
        let pause = json!({"action":"news","operation":"pause","group":"在地群"});
        assert!(s.ask(OWNER, PREPARE, pause.clone()).await.is_err());
        assert!(s
            .ask(
                OWNER,
                QUERY,
                json!({"view":"news_result","group":"在地群","plan":ai["key"]})
            )
            .await
            .is_err());
        let mut single = pause;
        single["plan"] = morning["key"].clone();
        let paused = self.save(single.clone()).await?;
        assert_eq!(paused["paused"], true);
        assert!(paused["next_run_at"].is_null());
        single["operation"] = json!("resume");
        let active = self.save(single).await?;
        assert_eq!(active["paused"], false);
        assert!(active["next_run_at"].is_string());
        let update = |patch: Value| json!({"action":"news","operation":"update","group":"在地群","plan":morning["key"],"patch":patch});
        let updated=self.save(update(json!({"time":"08:15","days":[1,2,3,4,5],
            "settings":{"limit":12,"template":{"title":"今日要闻","sources":"footer","highlights":3}}}))).await?;
        assert_eq!(updated["schedule"]["time"], "08:15");
        assert_eq!(updated["settings"]["template"]["title"], "今日要闻");
        assert_eq!(updated["settings"]["template"]["layout"], "compact");
        let selected = s
            .ask(
                OWNER,
                QUERY,
                json!({"view":"news","group":"在地群","plan":morning["key"]}),
            )
            .await?;
        let templates = selected["templates"].as_array().unwrap();
        assert_eq!(templates.len(), 2);
        assert_eq!(templates[0]["template"]["title"], "今日要闻");
        assert_eq!(templates[1]["template"], morning["settings"]["template"]);
        let restored = self
            .save(update(
                json!({"restore_template":templates[1]["version"],"days":[1,2,3,4,5,6,7]}),
            ))
            .await?;
        assert_eq!(
            restored["settings"]["template"],
            morning["settings"]["template"]
        );
        assert_eq!(restored["settings"]["limit"], 12);
        assert_eq!(restored["schedule"]["days"], json!([1, 2, 3, 4, 5, 6, 7]));
        let skip: DateTime<Utc> = serde_json::from_value(restored["next_run_at"].clone())?;
        let skipped = self
            .save(update(
                json!({"skip_date":skip.with_timezone(&Shanghai).date_naive()}),
            ))
            .await?;
        assert_eq!(
            serde_json::from_value::<DateTime<Utc>>(skipped["next_run_at"].clone())?,
            skip + Duration::days(1)
        );
        // A later dispatcher advance may point at the exception date. A
        // read-only inquiry must still report the next eligible edition.
        sqlx::query(
            "UPDATE qintopia_agent_os.automation_definition_versions SET next_run_at=$3
            WHERE space_id=$1 AND definition_key=$2 AND status='active'",
        )
        .bind(self.space)
        .bind(skipped["key"].as_str().unwrap())
        .bind(skip)
        .execute(&s.store.pool)
        .await?;
        assert!(s.ask(OWNER, QUERY, list.clone()).await?["plans"]
            .as_array()
            .unwrap()
            .contains(&skipped));
        assert!(s
            .ask(
                OWNER,
                PREPARE,
                update(json!({"clear_skip_date":true,
            "skip_date":skip.with_timezone(&Shanghai).date_naive()}))
            )
            .await
            .is_err());
        let normal = self.save(update(json!({"clear_skip_date":true}))).await?;
        assert!(normal["skip_date"].is_null());
        assert_eq!(normal["next_run_at"], restored["next_run_at"]);
        assert_eq!(normal["schedule"], restored["schedule"]);
        assert_eq!(normal["settings"], restored["settings"]);

        // Crossing the real slot between preview and approval *must* invalidate
        // the promise. Exercise both sides explicitly instead of waiting for it.
        use crate::daily_news::plans::PLAN_TIME;
        // A stale cursor is projected exactly like run_once, without advancing it.
        let cutoff =
            skip + Duration::minutes(normal["settings"]["window_minutes"].as_i64().unwrap());
        for (at, expected) in [
            (cutoff - Duration::microseconds(1), skip),
            (cutoff, skip + Duration::days(1)),
            (
                skip + Duration::hours(24) + Duration::minutes(1),
                skip + Duration::days(2),
            ),
        ] {
            let view = PLAN_TIME
                .scope(at, s.ask(OWNER, QUERY, list.clone()))
                .await?;
            let current = view["plans"]
                .as_array()
                .unwrap()
                .iter()
                .find(|p| p["key"] == normal["key"])
                .unwrap();
            assert_eq!(current["next_run_at"], json!(expected));
        }
        let cursor: DateTime<Utc> = sqlx::query_scalar(
            "SELECT next_run_at FROM qintopia_agent_os.automation_definition_versions
             WHERE space_id=$1 AND definition_key=$2 AND status='active'",
        )
        .bind(self.space)
        .bind(normal["key"].as_str().unwrap())
        .fetch_one(&s.store.pool)
        .await?;
        assert_eq!(cursor, skip);
        let patch = update(json!({"settings":{"limit":11}}));
        let before = PLAN_TIME
            .scope(
                skip - Duration::milliseconds(1),
                self.presented(OWNER, patch.clone()),
            )
            .await?;
        assert_eq!(
            before["preview"]["after"]["next_run_at"],
            normal["next_run_at"]
        );
        let stale = PLAN_TIME.scope(skip, self.reply(OWNER, "确认修改")).await;
        assert_eq!(
            stale.unwrap_err().to_string(),
            "management_preview_conflict"
        );
        let after = PLAN_TIME.scope(skip, s.ask(OWNER, PREPARE, patch)).await?;
        assert_eq!(
            serde_json::from_value::<DateTime<Utc>>(
                after["preview"]["after"]["next_run_at"].clone()
            )?,
            skip + Duration::days(1)
        );
        let listed = s.ask(OWNER, QUERY, list.clone()).await?;
        assert!(listed["plans"].as_array().unwrap().contains(&normal));
        assert!(listed["plans"].as_array().unwrap().contains(&second));
        assert_eq!(
            s.ask(OWNER, QUERY, json!({"view":"news","group":"AI 群"}))
                .await?["plans"],
            json!([ai])
        );
        let exclusions = |terms: Value| {
            json!({"action":"news","operation":"update","group":"AI 群",
             "plan":ai["key"],"patch":{"settings":{"exclude":terms}}})
        };
        let phrase = self.save(exclusions(json!(["科技、生活"]))).await?;
        assert_eq!(phrase["settings"]["exclude"], json!(["科技、生活"]));
        let split = self
            .presented(OWNER, exclusions(json!(["科技", "生活"])))
            .await?;
        let difference = split["reply"]
            .as_str()
            .unwrap()
            .lines()
            .find(|line| line.contains("排除") && line.contains('→'))
            .context("missing exclusion change")?;
        let (old, new) = difference.split_once('→').unwrap();
        assert!(old.contains(r#""科技、生活""#));
        assert!(new.contains(r#""科技"、"生活""#));
        let saved = self.reply(OWNER, "确认修改").await?;
        assert_eq!(
            saved["plan"]["settings"]["exclude"],
            json!(["科技", "生活"])
        );
        sqlx::query("UPDATE qintopia_messages.conversations SET display_name='在地群' WHERE id=$1")
            .bind(self.ai)
            .execute(&s.store.pool)
            .await?;
        assert!(s.ask(OWNER, QUERY, list).await.is_err());
        let groups = s.ask(OWNER, QUERY, json!({"view":"groups"})).await?;
        let choices = groups["groups"].as_array().unwrap();
        assert_eq!(choices.len(), 2);
        for group in choices {
            s.ask(OWNER, QUERY, json!({"view":"news","group":group["choice"]}))
                .await?;
        }
        // The actor can distinguish the two rooms by scope, until that
        // visible distinction disappears. The selected room never changes.
        let target = &choices.iter().find(|g| g["scope"] == "二栋").unwrap()["choice"];
        let revoke = json!({"action":"news","operation":"revoke_publish","group":target});
        let distinct = self.presented(OWNER, revoke.clone()).await?;
        let reply = distinct["reply"].as_str().unwrap();
        assert!(reply.contains("范围「二栋」") && !reply.contains("直接回复"));
        let rename = sqlx::query(
            "UPDATE qintopia_agent_os.collaboration_scopes SET label='二栋'
          WHERE tenant_key=$1 AND label='一栋'",
        )
        .bind(&s.store.tenant)
        .execute(&s.store.pool)
        .await?;
        assert_eq!(rename.rows_affected(), 1);
        assert_eq!(
            self.reply(OWNER, "确认撤销发布")
                .await
                .unwrap_err()
                .to_string(),
            "management_group_ambiguous"
        );
        assert_eq!(
            s.ask(OWNER, PREPARE, revoke).await.unwrap_err().to_string(),
            "management_group_ambiguous"
        );
        // Try both the plain and the visually identical name as the target.
        let hidden = "在地\u{200b}群";
        sqlx::query("UPDATE qintopia_messages.conversations SET display_name=$2 WHERE id=$1")
            .bind(self.ai)
            .bind(hidden)
            .execute(&s.store.pool)
            .await?;
        for name in ["在地群", hidden] {
            let intent = json!({"action":"news","operation":"revoke_publish","group":name});
            assert_eq!(
                s.ask(OWNER, PREPARE, intent).await.unwrap_err().to_string(),
                "management_group_ambiguous"
            );
        }
        // Restore exactly equal names. The only difference is now in the scope.
        sqlx::query("UPDATE qintopia_messages.conversations SET display_name='在地群' WHERE id=$1")
            .bind(self.ai)
            .execute(&s.store.pool)
            .await?;
        let renamed = sqlx::query(
            "UPDATE qintopia_agent_os.collaboration_scopes s SET label=$2
             FROM qintopia_agent_os.collaboration_scope_bindings b
             WHERE b.conversation_id=$1 AND s.id=b.scope_id AND b.revoked_at IS NULL",
        )
        .bind(self.ai)
        .bind("二\u{2060}栋")
        .execute(&s.store.pool)
        .await?;
        assert_eq!(renamed.rows_affected(), 1);
        for g in choices {
            let intent = json!({"action":"news","operation":"revoke_publish","group":g["choice"]});
            assert_eq!(
                s.ask(OWNER, PREPARE, intent).await.unwrap_err().to_string(),
                "management_group_ambiguous"
            );
        }
        assert_eq!(
            s.ask(OWNER, QUERY, json!({"view":"news","group":target}))
                .await?["publication_allowed"],
            true
        );
        assert_eq!(self.count().await?, 0);
        Ok(())
    }

    async fn delegation(self: Arc<Self>) -> Result<()> {
        let s = &self.s;
        let peer = s.enroll(PEER, false).await?;
        let p = self.save(create("在地群", "07:30")).await?;
        let query = json!({"view":"news","group":"在地群"});
        assert!(s.ask(PEER, QUERY, query.clone()).await.is_err());
        self.presented(
            OWNER,
            json!({"action":"grant","application":peer,"group":"在地群",
            "capability":"daily_news","permissions":["view","change_time"]}),
        )
        .await?;
        let grant = self.reply(OWNER, "可以").await?;
        assert_eq!(grant["status"], "granted");
        assert_eq!(
            s.ask(PEER, QUERY, query.clone()).await?["plans"],
            json!([p])
        );
        assert!(s
            .ask(PEER, QUERY, json!({"view":"news_preview","group":"在地群"}))
            .await
            .is_err());
        assert!(s
            .ask(PEER, QUERY, json!({"view":"news","group":"AI 群"}))
            .await
            .is_err());
        let update = |patch: Value| json!({"action":"news","operation":"update","group":"在地群","patch":patch});
        let change = update(json!({"time":"06:30"}));
        // Management rights alone do not grant Space administration.
        assert_eq!(
            s.ask(PEER, PREPARE, change.clone())
                .await
                .unwrap_err()
                .to_string(),
            "news_space_approval_required"
        );
        sqlx::query(
            "INSERT INTO qintopia_identity.person_memberships(person_id,community_key,role)
            VALUES($1,$2,'business_admin')",
        )
        .bind(s.colleague)
        .bind(format!("space:{}", self.space))
        .execute(&s.store.pool)
        .await?;
        // With the local role present, the time alone is permitted, but a
        // mixed request must not silently grant content editing rights.
        assert_eq!(
            s.ask(PEER, PREPARE, change.clone()).await?["status"],
            "awaiting_confirmation"
        );
        assert_eq!(
            s.ask(
                PEER,
                PREPARE,
                update(json!({"time":"06:30","settings":{"limit":11}}))
            )
            .await
            .unwrap_err()
            .to_string(),
            "management_scope_denied"
        );
        for op in ["approve_publish", "revoke_publish"] {
            assert_eq!(
                s.ask(
                    PEER,
                    PREPARE,
                    json!({"action":"news","group":"在地群","operation":op})
                )
                .await
                .unwrap_err()
                .to_string(),
                "management_scope_denied"
            );
        }
        let mut with_sample = change.clone();
        with_sample["with_sample"] = json!(true);
        assert_eq!(
            s.ask(PEER, PREPARE, with_sample)
                .await
                .unwrap_err()
                .to_string(),
            "management_scope_denied"
        );
        let due = self.time_before(4);
        let time = due.with_timezone(&Shanghai).format("%H:%M").to_string();
        self.presented(
            PEER,
            update(
                json!({"time":time,"days":[1,2,3,4,5,6,7],"timezone":"Asia/Shanghai",
            "skip_date":(Utc::now()+Duration::days(2)).with_timezone(&Shanghai).date_naive()}),
            ),
        )
        .await?;
        let delegated = self.reply(PEER, "好的").await?["plan"].clone();
        let work = self.due(&delegated, due).await?;
        let window = update(json!({"settings":{"window_minutes":240}}));
        for denied in [
            window.clone(),
            update(json!({"settings":{"window_minutes":1}})),
        ] {
            assert_eq!(
                s.ask(PEER, PREPARE, denied).await.unwrap_err().to_string(),
                "management_scope_denied"
            );
        }
        let revoke = json!({"action":"revoke","grant":grant["grant"]["id"]});
        s.ask(OWNER, PREPARE, revoke.clone()).await?;
        assert_eq!(
            self.reply(OWNER, "同意").await.unwrap_err().to_string(),
            "news_preview_delivery_required"
        );
        assert!(s.ask(PEER, QUERY, query.clone()).await.is_ok());
        self.presented(PEER, update(json!({"days":[1,2,3,4,5]})))
            .await?;
        self.presented(OWNER, revoke).await?;
        self.reply(OWNER, "确认撤销委派").await?;
        assert!(self.reply(PEER, "好的").await.is_err());
        assert!(s.ask(PEER, QUERY, query.clone()).await.is_err());
        assert_eq!(
            run_fixture(&s.store.pool, work, |_, _| panic!("revoked delegation")).await?,
            "news_authorization_revoked"
        );
        let visible = s.ask(OWNER, QUERY, query).await?;
        assert_eq!(visible["plans"][0]["version"], delegated["version"]);
        assert_eq!(visible["plans"][0]["paused"], false);
        assert_eq!(
            visible["plans"][0]["schedule"]["days"],
            json!([1, 2, 3, 4, 5, 6, 7])
        );
        assert_eq!(self.count().await?, 0);

        let delegate = |permissions: Value| {
            json!({"action":"grant","application":peer,"group":"在地群",
            "capability":"daily_news","permissions":permissions})
        };
        self.presented(OWNER, delegate(json!(["view", "edit_content"])))
            .await?;
        self.reply(OWNER, "确认委派").await?;
        let content = update(json!({"settings":{"limit":11}}));
        let draft = s.ask(PEER, PREPARE, content).await?;
        assert_eq!(draft["preview"]["after"]["settings"]["limit"], 11);
        for denied in [
            window.clone(),
            update(json!({"settings":{"window_minutes":1,"limit":11}})),
        ] {
            assert_eq!(
                s.ask(PEER, PREPARE, denied).await.unwrap_err().to_string(),
                "management_scope_denied"
            );
        }
        let renewed = self
            .presented(
                OWNER,
                delegate(json!(["view", "edit_content", "change_time"])),
            )
            .await?;
        let impact = renewed["reply"].as_str().unwrap();
        assert!(impact.contains("发送窗口") && impact.contains("依赖原委派的计划将停止播报"));
        self.reply(OWNER, "确认委派").await?;
        let change = self.presented(PEER, window).await?;
        assert_eq!(
            change["preview"]["before"]["settings"]["window_minutes"],
            60
        );
        let applied = self.reply(PEER, "确认修改").await?;
        assert_eq!(applied["plan"]["settings"]["window_minutes"], 240);
        assert_eq!(applied["plan"]["schedule"], delegated["schedule"]);
        let current = s
            .ask(OWNER, QUERY, json!({"view":"news","group":"在地群"}))
            .await?;
        assert_eq!(current["plans"][0], applied["plan"]);
        Ok(())
    }

    // Distinct offsets must stay distinct even when a case crosses a minute boundary.
    fn time_before(&self, minutes: i64) -> DateTime<Utc> {
        self.start_minute - Duration::minutes(minutes)
    }

    async fn prepare_due(&self, minutes: i64) -> Result<(Value, Uuid)> {
        let due = self.time_before(minutes);
        let p = self
            .save(create(
                "在地群",
                &due.with_timezone(&Shanghai).format("%H:%M").to_string(),
            ))
            .await?;
        let id = self.due(&p, due).await?;
        Ok((p, id))
    }

    async fn failures(self: Arc<Self>) -> Result<()> {
        let pool = &self.s.store.pool;
        let (_, late) = self.prepare_due(61).await?;
        assert_eq!(
            run_fixture(pool, late, |_, _| panic!("late send")).await?,
            "news_outside_window"
        );
        // The request has passed the first gate but has not entered the supplier.
        // A malformed response would produce a different reason if reached.
        use crate::space_automation_execution::news::BEFORE_READ;
        let (_, waiting) = self.prepare_due(13).await?;
        let barrier = Arc::new(tokio::sync::Barrier::new(2));
        let execution = BEFORE_READ.scope(
            barrier.clone(),
            crate::daily_news::fixtures(
                Value::Null,
                Value::Null,
                run_fixture(pool, waiting, |_, _| panic!("expired work")),
            ),
        );
        let expire = async {
            barrier.wait().await;
            let count = sqlx::query("UPDATE qintopia_agent_os.work_items SET claim_expires_at=clock_timestamp()
                WHERE id=$1 AND status='processing' AND EXISTS(SELECT FROM qintopia_agent_os.work_item_events
                WHERE work_item_id=$1 AND event_type='news_fetch_started')")
                .bind(waiting).execute(pool).await?.rows_affected();
            assert_eq!(count, 1);
            barrier.wait().await;
            Ok::<_, anyhow::Error>(())
        };
        let (reason, ()) = tokio::time::timeout(std::time::Duration::from_secs(12), async {
            tokio::try_join!(execution, expire)
        })
        .await??;
        assert_eq!(reason, "news_authorization_revoked");
        let (stale, work) = self.prepare_due(10).await?;
        self.save(
            json!({"action":"news","operation":"pause","group":"在地群","plan":stale["key"]}),
        )
        .await?;
        let _ = run_fixture(pool, work, |_, _| panic!("paused send")).await?;
        assert_eq!(self.count().await?, 0);
        let (plan, work) = self.prepare_due(3).await?;
        assert_eq!(
            run_fixture(pool, work, |_, _| None).await?,
            "news_delivery_unknown"
        );
        assert_eq!(
            run_fixture(pool, work, |_, _| panic!("replayed")).await?,
            "no_claimable_space_automation_run"
        );
        let result = self
            .s
            .ask(
                OWNER,
                QUERY,
                json!({"view":"news_result","group":"在地群","plan":plan["key"]}),
            )
            .await?;
        assert_eq!(result["execution"]["group_visibility"], "unverified");
        assert_ne!(result["execution"]["platform"], "sent");
        assert_eq!(self.count().await?, 1);
        let due: DateTime<Utc> =
            serde_json::from_value(result["execution"]["scheduled_for"].clone())?;
        let revised = self
            .save(
                json!({"action":"news","operation":"update","group":"在地群","plan":plan["key"],
            "patch":{"settings":{"limit":11}}}),
            )
            .await?;
        let duplicate = self.due(&revised, due).await?;
        assert_eq!(
            run_fixture(pool, duplicate, |_, _| panic!("duplicate edition")).await?,
            "news_already_reserved"
        );
        assert_eq!(self.count().await?, 1);
        // The newer rejected work item is useful operationally, but cannot
        // replace the original edition or turn an unknown receipt into a skip.
        let latest = self
            .s
            .ask(
                OWNER,
                QUERY,
                json!({"view":"news_result","group":"在地群","plan":revised["key"]}),
            )
            .await?;
        assert_eq!(latest["execution"]["work_item"], json!(duplicate));
        let dated = self.evidence("在地群", &revised, due).await?;
        assert_eq!(dated["work_item"], json!(work));
        assert!(dated["edition"].is_string() && dated["receipt_event"].is_string());
        assert_eq!(dated, result["execution"]);
        let (_, no_feed) = self.prepare_due(4).await?;
        let status = crate::daily_news::fixtures(
            json!({"error_code":10012}),
            pick("n1"),
            run_fixture(pool, no_feed, |_, _| panic!("invalid feed")),
        )
        .await?;
        assert_eq!(status, "news_source_failed");
        let (_, bad_editor) = self.prepare_due(5).await?;
        let status = crate::daily_news::fixtures(
            article("n1"),
            pick("other"),
            run_fixture(pool, bad_editor, |_, _| panic!("invalid editor")),
        )
        .await?;
        assert_eq!(status, "news_editor_invalid");
        // An old scheduled item alone cannot replace proof of an accepted plan preview.
        let (unproven, item) = self.prepare_due(8).await?;
        let erased = sqlx::query(
            "UPDATE qintopia_agent_os.agent_management_proposals
          SET news_preview_accepted_at=NULL, news_delivery_hash=NULL
          WHERE tenant_key=$1 AND change#>>'{after,key}'=$2 AND confirmed_at IS NOT NULL",
        )
        .bind(&self.s.store.tenant)
        .bind(unproven["key"].as_str().unwrap())
        .execute(pool)
        .await?;
        assert_eq!(erased.rows_affected(), 1);
        assert_eq!(
            crate::daily_news::fixtures(
                Value::Null,
                Value::Null,
                run_fixture(pool, item, |_, _| panic!("unverified plan"))
            )
            .await?,
            "news_authorization_revoked"
        );
        assert_eq!(self.count().await?, 1);
        let (_, disabled) = self.prepare_due(6).await?;
        sqlx::query("UPDATE qintopia_agent_os.capabilities SET enabled=false WHERE capability_key='erhua.daily_news'")
            .execute(pool).await?;
        let _ = run_fixture(pool, disabled, |_, _| panic!("capability disabled")).await?;
        assert_eq!(self.count().await?, 1);
        Ok(())
    }

    async fn socket_turns(self: Arc<Self>) -> Result<()> {
        self.s.enroll(PEER, false).await?;
        let store = &self.s.store;
        let broker_store = Store {
            pool: store.pool.clone(),
            tenant: store.tenant.clone(),
            identity_namespace: store.identity_namespace.clone(),
            mode: store.mode,
        };
        super::socket::exercise_client(broker_store, Some((article("n1"), pick("n1")))).await?;
        let plans = self
            .s
            .ask(OWNER, QUERY, json!({"view":"news","group":"在地群"}))
            .await?;
        assert_eq!(plans["plans"][0]["settings"]["limit"], 12);
        assert_eq!(self.count().await?, 0);
        Ok(())
    }

    async fn interruptions(self: Arc<Self>) -> Result<()> {
        use crate::daily_news::AFTER_EDIT;
        use crate::space_automation_execution::news::abandoned_after_commit;
        let pool = &self.s.store.pool;
        let (abandoned, work) = self.prepare_due(2).await?;
        abandoned_after_commit(pool, work, false).await?;
        let outcome = self
            .s
            .ask(
                OWNER,
                QUERY,
                json!({"view":"news_result","group":"在地群","plan":abandoned["key"]}),
            )
            .await?;
        assert_eq!(outcome["execution"]["platform"], "unknown");
        assert_eq!(
            run_fixture(pool, work, |_, _| panic!("replayed after restart")).await?,
            "no_claimable_space_automation_run"
        );
        let events = |id: Uuid| async move {
            sqlx::query_as::<_, (i64, i64, i64, i64)>(
                "SELECT count(*) FILTER(WHERE event_type='news_fetch_started'),
                        count(*) FILTER(WHERE event_type='news_edition_reserved'),
                        count(*) FILTER(WHERE event_type='space_automation_send_committed'),
                        count(*) FILTER(WHERE event_type='space_automation_execution_ambiguous'
                            AND data->>'automatic_retry_allowed'='false')
                 FROM qintopia_agent_os.work_item_events WHERE work_item_id=$1",
            )
            .bind(id)
            .fetch_one(pool)
            .await
        };
        assert_eq!(events(work).await?, (1, 1, 1, 1));
        let (pending, interrupted) = self.prepare_due(9).await?;
        abandoned_after_commit(pool, interrupted, true).await?;
        assert_eq!(
            run_fixture(pool, interrupted, |_, _| panic!("replayed before handoff")).await?,
            "no_claimable_space_automation_run"
        );
        let outcome = self
            .evidence("在地群", &pending, self.time_before(9))
            .await?;
        assert!(outcome["edition"].is_string());
        assert_eq!(outcome["platform"], "unknown");
        assert_eq!(events(interrupted).await?, (1, 1, 0, 1));
        let (stopped, work) = self.prepare_due(6).await?;
        let barrier = Arc::new(tokio::sync::Barrier::new(2));
        let edit = AFTER_EDIT.scope(
            barrier.clone(),
            run_fixture(pool, work, |_, _| panic!("revoked mid-edit")),
        );
        let pause = async {
            barrier.wait().await;
            let result=self.save(json!({"action":"news","group":"在地群","operation":"pause","plan":stopped["key"]})).await;
            barrier.wait().await;
            result
        };
        let (status, paused) = tokio::time::timeout(std::time::Duration::from_secs(10), async {
            tokio::join!(edit, pause)
        })
        .await?;
        assert_eq!(paused?["paused"], true);
        assert_eq!(status?, "news_authorization_revoked");
        assert_eq!(self.count().await?, 2);
        // The transaction can start inside the window and commit too late.
        // The reservation remains definitive, but the transport is never called.
        use crate::space_automation_execution::news::{EDITION_TIME, HANDOFF_TIME};
        let (reserved, expired) = self.prepare_due(7).await?;
        let due = self.time_before(7);
        let end = due + Duration::minutes(60);
        let run = run_fixture(pool, expired, |_, _| panic!("late handoff"));
        assert_eq!(
            EDITION_TIME
                .scope(end - Duration::seconds(1), HANDOFF_TIME.scope(end, run))
                .await?,
            "news_outside_window"
        );
        let receipt = self.evidence("在地群", &reserved, due).await?;
        assert!(receipt["edition"].is_string() && receipt["receipt_event"].is_string());
        assert_eq!(receipt["platform"], "not_sent");
        assert_eq!(receipt["reason"], "news_outside_window");
        assert_eq!(
            run_fixture(pool, expired, |_, _| panic!("replayed expired edition")).await?,
            "no_claimable_space_automation_run"
        );
        assert_eq!(self.count().await?, 3);
        let (_, failed) = self.prepare_due(8).await?;
        assert_eq!(
            run_fixture(pool, failed, |_, _| Some(false)).await?,
            "news_before_send_failed"
        );
        assert_eq!(
            run_fixture(pool, failed, |_, _| panic!("replayed failure")).await?,
            "no_claimable_space_automation_run"
        );
        Ok(())
    }

    async fn scenario(self: Arc<Self>) -> Result<()> {
        use crate::daily_news::{fixtures, plans::PLAN_TIME};
        use crate::space_automation_execution::news::EDITION_TIME;
        let s = &self.s;
        // Use a future morning to keep the real database write guard active.
        // Both proposals occur at 08:02 on the day of the 08:00 edition.
        let due = (self.start_minute.with_timezone(&Shanghai).date_naive() + Duration::days(1))
            .and_hms_opt(8, 0, 0)
            .unwrap()
            .and_local_timezone(Shanghai)
            .single()
            .unwrap()
            .to_utc();
        let now = due + Duration::minutes(2);
        let later = due + Duration::minutes(12);
        let plan = PLAN_TIME
            .scope(
                due - Duration::minutes(5),
                self.save(create("在地群", "08:00")),
            )
            .await?;
        assert_eq!(plan["next_run_at"], json!(due));
        assert_eq!(plan["settings"]["limit"], 15);
        assert_eq!(plan["settings"]["provider"], "juhe_850");
        assert_eq!(plan["settings"]["window_minutes"], 60);
        assert_eq!(plan["settings"]["lookback_hours"], 24);
        let query = json!({"view":"news_result","group":"在地群"});
        let before = s.ask(OWNER, QUERY, query.clone()).await?;
        assert_eq!(before["execution"]["state"], "no_execution_evidence");
        let preview = s
            .ask(
                OWNER,
                QUERY,
                json!({"view":"news_preview","group":"在地群",
            "settings":{"template":{"title":"只看样稿"}}}),
            )
            .await?;
        assert_eq!(preview["preview_only"], true);
        assert!(preview["text"].as_str().unwrap().starts_with("只看样稿"));
        assert_eq!(self.count().await?, 0);
        self.dispatch(now).await?;
        let work: Uuid = serde_json::from_value(
            self.evidence("在地群", &plan, due).await?["work_item"].clone(),
        )?;
        let job_count = || {
            sqlx::query_scalar::<_, i64>(
                "SELECT count(*) FROM qintopia_agent_os.work_items
                 WHERE space_id=$1 AND work_item_type='space_automation_run'",
            )
            .bind(self.space)
            .fetch_one(&s.store.pool)
        };
        assert_eq!(job_count().await?, 1);
        let update = json!({"action":"news","operation":"update","group":"在地群",
            "plan":plan["key"],"patch":{"time":"08:12"}});
        let pending = PLAN_TIME
            .scope(now, s.ask(OWNER, PREPARE, update.clone()))
            .await?;
        assert_eq!(pending["preview"]["after"]["next_run_at"], json!(later));
        let mut source = article("n1");
        source["result"]["list"][0]["publish_date"] = json!((due - Duration::minutes(5))
            .with_timezone(&Shanghai)
            .format("%Y-%m-%d %H:%M:%S")
            .to_string());
        let log = Arc::new(Mutex::new(vec![]));
        let run = || {
            let log = log.clone();
            let send = run_fixture(&s.store.pool, work, move |target, text| {
                log.lock()
                    .unwrap()
                    .push((target.to_owned(), text.to_owned()));
                Some(true)
            });
            EDITION_TIME.scope(now, fixtures(source.clone(), pick("n1"), send))
        };
        let (first, second) = tokio::join!(run(), run());
        let statuses = [first?, second?];
        assert!(
            statuses.iter().any(|v| v == "news_platform_confirmed"),
            "{statuses:?}"
        );
        assert!(statuses
            .iter()
            .any(|v| v == "no_claimable_space_automation_run"));
        assert_eq!(run().await?, "no_claimable_space_automation_run");
        let sent = log.lock().unwrap().clone();
        assert_eq!(sent.len(), 1);
        assert_eq!(sent[0].0, self.target);
        assert!(sent[0].1.starts_with("每日新闻"));
        assert_eq!(self.count().await?, 1);
        let after = s.ask(OWNER, QUERY, query).await?;
        assert_eq!(after["execution"]["text"], sent[0].1);
        assert_eq!(after["execution"]["group_visibility"], "unverified");
        assert!(after["execution"]["attempt"].is_string());
        assert!(after["execution"]["receipt_event"].is_string());
        assert_eq!(after["execution"]["platform"], "sent");
        // Only the reservation changed. The same proposed time must now
        // resolve to exactly 08:12 tomorrow, not just any later calendar date.
        let changed = PLAN_TIME.scope(now, self.save(update)).await?;
        assert_eq!(changed["next_run_at"], json!(later + Duration::days(1)));
        self.dispatch(later).await?;
        assert_eq!(job_count().await?, 1);
        assert_eq!(self.count().await?, 1);
        Ok(())
    }
}

async fn isolated<F: std::future::Future<Output = Result<()>> + Send + 'static>(
    case: fn(Arc<News>) -> F,
) -> Result<()> {
    isolated_with_policy(case, true).await
}

async fn isolated_with_policy<F: std::future::Future<Output = Result<()>> + Send + 'static>(
    case: fn(Arc<News>) -> F,
    approve: bool,
) -> Result<()> {
    let _guard = SERIAL.lock().await;
    // Exact test selectors may run in separate binaries against the same
    // disposable database. Guard global switches from setup through restore.
    let database = crate::foundation_test_support::database_url("QINTOPIA_COLLABORATION_TEST")?;
    let test_pool = crate::person_collaboration::connect_local(&database).await?;
    let mut exclusive = test_pool.begin().await?;
    sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended('daily_news_test_switches',0))")
        .execute(&mut *exclusive)
        .await?;
    let f = Arc::new(News::setup().await?);
    let pool = &f.s.store.pool;
    let original:Vec<(String,bool)>=sqlx::query_as(
        "SELECT capability_key,enabled FROM qintopia_agent_os.capabilities WHERE capability_key=ANY($1)")
        .bind(CAPS).fetch_all(pool).await?;
    ensure!(
        original.len() == CAPS.len(),
        "missing news capability registration"
    );
    sqlx::query(
        "UPDATE qintopia_agent_os.capabilities SET enabled=true WHERE capability_key=ANY($1)",
    )
    .bind(CAPS)
    .execute(pool)
    .await?;
    let old = env::var_os(NEWS_FLAG);
    env::set_var(NEWS_FLAG, "1");
    let fixture = f.clone();
    let result = tokio::spawn(crate::daily_news::fixtures(
        article("n1"),
        pick("n1"),
        async move {
            if approve {
                fixture.publish("在地群", true).await?;
                fixture.publish("AI 群", true).await?;
            }
            case(fixture).await
        },
    ))
    .await;
    if let Some(value) = old {
        env::set_var(NEWS_FLAG, value)
    } else {
        env::remove_var(NEWS_FLAG)
    }
    for (capability, enabled) in original {
        sqlx::query("UPDATE qintopia_agent_os.capabilities SET enabled=$2 WHERE capability_key=$1")
            .bind(capability)
            .bind(enabled)
            .execute(pool)
            .await?;
    }
    sqlx::query("UPDATE qintopia_agent_os.automation_definition_versions SET status='paused',next_run_at=NULL
        WHERE space_id=ANY($1) AND status='active'").bind([f.space,f.ai].as_slice()).execute(pool).await?;
    exclusive.commit().await?;
    result?
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn daily_news_private_schedule_and_delivery() -> Result<()> {
    isolated(News::scenario).await
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn daily_news_conversational_changes_and_ambiguity() -> Result<()> {
    isolated(News::reschedule).await?;
    isolated(News::conversation).await
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn daily_news_owner_grants_and_revocation() -> Result<()> {
    isolated(News::delegation).await
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn daily_news_window_pause_replay_and_unknown() -> Result<()> {
    isolated(News::failures).await
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn daily_news_restart_and_mid_edit_revocation() -> Result<()> {
    isolated(News::interruptions).await
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
#[ignore = "explicit disposable PostgreSQL and QiWe test Python required"]
async fn daily_news_profile_through_broker() -> Result<()> {
    const CHILD: &str = "QINTOPIA_NEWS_SOCKET_FIXTURE_CHILD";
    if env::var(CHILD).as_deref() != Ok("1") {
        // Hold the parent process lock until the child has restored the
        // database. Only the child enters isolated_with_policy.
        let _guard = SERIAL.lock().await;
        let name = concat!(module_path!(), "::daily_news_profile_through_broker")
            .split_once("::")
            .unwrap()
            .1;
        let status = std::process::Command::new(env::current_exe()?)
            .arg(name)
            .args(["--ignored", "--exact", "--nocapture"])
            .env(CHILD, "1")
            .status()?;
        ensure!(status.success(), "news_socket_smoke_failed");
        return Ok(());
    }
    isolated_with_policy(News::socket_turns, false).await
}
