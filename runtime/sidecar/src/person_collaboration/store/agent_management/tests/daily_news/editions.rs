//! News-specific private previews and scheduled delivery across real plan streams.
use super::*;
use crate::daily_news::fixtures;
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

impl News {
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
        let proposed = s.call(OWNER, &event, PREPARE, action.clone()).await?;
        let text = proposed["sample"]["text"]
            .as_str()
            .context("missing sample")?;
        assert!(text.starts_with("在地要闻") && text.contains("模拟资讯社"));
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
            s.call(OWNER, &event, PREPARE, action),
        )
        .await?;
        assert_eq!(repeat["receipt"], proposed["receipt"]);
        assert_eq!(repeat["expires_at"], proposed["expires_at"]);
        assert!(repeat.get("sample").is_none());
        let saved = fixtures(
            Value::Null,
            Value::Null,
            self.reply(OWNER, "嗯，这个可以，以后就这么发。"),
        )
        .await?;
        assert_eq!(saved["plan"], proposed["preview"]["after"]);
        assert_eq!(saved["receipt"], proposed["receipt"]);
        assert_eq!(self.count().await?, 0);

        let update = json!({"action":"news","operation":"update","group":"在地群","with_sample":true,
            "plan":saved["plan"]["key"],"patch":{"settings":{"limit":12}}});
        self.presented(OWNER, update).await?;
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

    async fn evidence(&self, group: &str, plan: &Value, due: DateTime<Utc>) -> Result<Value> {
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
            slots.push((group, plan, target, title, id, due));
        }

        let log = Arc::new(Mutex::new(Vec::new()));
        for (i, (group, plan, target, title, id, due)) in slots.iter().enumerate() {
            self.dispatch(*due).await?;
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
        for (i, (group, plan, _, _, _, due)) in slots.iter().take(2).enumerate() {
            let next = *due + Duration::days(1);
            self.dispatch(next).await?;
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
    isolated(News::sample_and_confirm).await
}

#[tokio::test]
#[ignore = "explicit disposable PostgreSQL required"]
async fn daily_news_two_groups_three_slots_and_following_morning() -> Result<()> {
    isolated(News::separate_editions).await
}
