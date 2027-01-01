//! A projection over existing Space streams, never a second source of schedules.
use super::*;
use chrono::NaiveDate;
use sqlx::{Postgres, Row, Transaction};

pub(crate) type Tx<'a> = Transaction<'a, Postgres>;

#[cfg(all(test, feature = "postgres-integration-tests"))]
tokio::task_local! {
    // Only plan calculations. Authorization, leases and persistence use DB time.
    pub(crate) static PLAN_TIME: DateTime<Utc>;
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Plan {
    pub key: String,
    pub version: i32,
    pub settings: Settings,
    pub schedule: Schedule,
    pub paused: bool,
    pub next_run_at: Option<DateTime<Utc>>,
    pub skip_date: Option<NaiveDate>,
}

impl Plan {
    // The dispatcher advances this field without creating a plan revision.
    // Exclude it only from snapshots of existing configuration, never from
    // the proposed next delivery or a readback of the saved plan.
    pub(crate) fn configuration(mut self) -> Self {
        self.next_run_at = None;
        self
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
#[serde(deny_unknown_fields)]
pub(crate) struct Patch {
    pub time: Option<String>,
    pub days: Option<Vec<u8>>,
    pub timezone: Option<String>,
    pub settings: Option<Value>,
    pub restore_template: Option<i32>,
    pub skip_date: Option<NaiveDate>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub clear_skip_date: Option<bool>,
}
impl Patch {
    pub fn timing(&self) -> bool {
        self.time.is_some()
            || self.days.is_some()
            || self.timezone.is_some()
            || self.skip_date.is_some()
            || self.clear_skip_date.is_some()
            // The delivery window is a setting but also extends or shortens
            // the time authorized for an external send. Require both rights.
            || self.settings.as_ref().is_some_and(|s| s.get("window_minutes").is_some())
    }
    pub fn content(&self) -> bool {
        self.settings.is_some() || self.restore_template.is_some()
    }
}

impl Schedule {
    // After a clock change the same local time can occur twice. Skip the
    // entire business day, not just the first matching UTC instant.
    pub(super) fn eligible(
        &self,
        mut next: DateTime<Utc>,
        skip: Option<NaiveDate>,
        reserved: &[NaiveDate],
    ) -> Result<DateTime<Utc>> {
        let zone = self.zone()?;
        loop {
            let day = next.with_timezone(&zone).date_naive();
            if Some(day) != skip && !reserved.contains(&day) {
                return Ok(next);
            }
            next = self.next(next)?;
        }
    }
}

pub(crate) async fn list(
    tx: &mut Tx<'_>,
    space: Uuid,
    binding: Uuid,
    version: i64,
) -> Result<Vec<Plan>> {
    let rows=sqlx::query("SELECT DISTINCT ON (a.definition_key) a.definition_key,a.version,a.status,a.timezone,a.trigger_config,a.next_run_at,b.definition,statement_timestamp() AS projection_time,
            ARRAY(SELECT e.business_date FROM qintopia_agent_os.daily_news_editions e
                WHERE e.space_id=a.space_id AND e.plan_key=a.definition_key
                  AND e.business_date >= (a.next_run_at AT TIME ZONE a.timezone)::date) AS reserved
        FROM qintopia_agent_os.automation_definition_versions a
        JOIN qintopia_agent_os.business_definition_versions b ON b.id=a.business_definition_id AND b.space_id=a.space_id AND b.definition_key=a.definition_key
        WHERE a.space_id=$1 AND a.definition_key LIKE 'daily\\_news.%' AND a.trigger_kind='schedule'
          AND b.definition->>'capability_key'=$2 AND b.definition#>>'{input,binding}'=$3 AND b.definition#>>'{input,binding_version}'=$4
        ORDER BY a.definition_key,a.version DESC")
        .bind(space).bind(CAPABILITY).bind(binding.to_string()).bind(version.to_string()).fetch_all(&mut **tx).await?;
    let mut plans = Vec::new();
    for row in rows {
        let status: String = row.get("status");
        if !matches!(status.as_str(), "active" | "paused") {
            continue;
        }
        let trigger: Value = row.get("trigger_config");
        let definition: Value = row.get("definition");
        let input: Input = serde_json::from_value(definition["input"].clone())?;
        input.settings.validate()?;
        let schedule = Schedule::read(&trigger, row.get("timezone"))?;
        let skip_date: Option<NaiveDate> = serde_json::from_value(trigger["skip_date"].clone())?;
        // Show only a deliverable occurrence. The dispatcher owns its cursor.
        let reserved: Vec<NaiveDate> = row.try_get("reserved")?;
        let now: DateTime<Utc> = row.try_get("projection_time")?;
        #[cfg(all(test, feature = "postgres-integration-tests"))]
        let now = PLAN_TIME.try_with(|at| *at).unwrap_or(now);
        let next_run_at = row
            .try_get::<Option<DateTime<Utc>>, _>("next_run_at")?
            .map(|cursor| {
                // run_once dispatches the stored cursor at most once, then
                // advances from now. It does not replay intermediate dates.
                let next = if cursor <= now - Duration::minutes(input.settings.window_minutes) {
                    schedule.next(now)?
                } else {
                    cursor
                };
                schedule.eligible(next, skip_date, &reserved)
            })
            .transpose()?;
        plans.push(Plan {
            key: row.get("definition_key"),
            version: row.get("version"),
            paused: status == "paused",
            next_run_at,
            schedule,
            settings: input.settings,
            skip_date,
        });
    }
    Ok(plans)
}

pub(crate) fn find<'a>(plans: &'a [Plan], key: Option<&str>) -> Result<&'a Plan> {
    let mut choices = plans.iter().filter(|p| key.is_none_or(|k| k == p.key));
    let only = choices.next().context("news_plan_unavailable")?;
    ensure!(choices.next().is_none(), "news_plan_ambiguous");
    Ok(only)
}

// Distinct templates in reverse order of use. Changing only the clock does
// not hide a previous layout behind dozens of identical revisions.
pub(crate) async fn templates(tx: &mut Tx<'_>, space: Uuid, plan: &Plan) -> Result<Vec<Value>> {
    Ok(sqlx::query_scalar(
        "SELECT jsonb_build_object('version',max(a.version),'template',b.definition#>'{input,settings,template}')
         FROM qintopia_agent_os.automation_definition_versions a
         JOIN qintopia_agent_os.business_definition_versions b ON b.id=a.business_definition_id
          AND b.space_id=a.space_id AND b.definition_key=a.definition_key
         WHERE a.space_id=$1 AND a.definition_key=$2 AND a.version<=$3 AND b.definition->>'capability_key'=$4
         GROUP BY b.definition#>'{input,settings,template}' ORDER BY max(a.version) DESC LIMIT 10")
        .bind(space).bind(&plan.key).bind(plan.version).bind(CAPABILITY).fetch_all(&mut **tx).await?)
}

async fn template(tx: &mut Tx<'_>, space: Uuid, plan: &Plan, version: i32) -> Result<Template> {
    let value:Value=sqlx::query_scalar("SELECT b.definition#>'{input,settings,template}'
        FROM qintopia_agent_os.automation_definition_versions a
        JOIN qintopia_agent_os.business_definition_versions b ON b.id=a.business_definition_id AND b.space_id=a.space_id
        WHERE a.space_id=$1 AND a.definition_key=$2 AND a.version=$3 AND b.definition->>'capability_key'=$4")
        .bind(space).bind(&plan.key).bind(version).bind(CAPABILITY).fetch_optional(&mut **tx).await?.context("news_plan_unavailable")?;
    Ok(serde_json::from_value(value)?)
}

pub(crate) async fn revise(
    tx: &mut Tx<'_>,
    space: Uuid,
    previous: Option<&Plan>,
    key: String,
    operation: &str,
    patch: &Patch,
) -> Result<Plan> {
    let mut plan = if let Some(old) = previous {
        old.clone()
    } else {
        ensure!(operation == "create", "news_plan_unavailable");
        Plan {
            key,
            version: 0,
            paused: false,
            next_run_at: None,
            settings: Settings::default(),
            skip_date: None,
            schedule: Schedule {
                time: patch.time.clone().context("news_invalid_schedule")?,
                timezone: "Asia/Shanghai".into(),
                days: (1..=7).collect(),
            },
        }
    };
    match operation {
        "pause" | "resume" => {
            ensure!(!patch.content() && !patch.timing(), "invalid_arguments");
            plan.paused = operation == "pause";
        }
        "create" | "update" => {
            if let Some(t) = &patch.time {
                plan.schedule.time.clone_from(t)
            }
            if let Some(z) = &patch.timezone {
                plan.schedule.timezone.clone_from(z)
            }
            if let Some(d) = &patch.days {
                plan.schedule.days.clone_from(d);
                plan.schedule.days.sort_unstable()
            }
            if let Some(clear) = patch.clear_skip_date {
                ensure!(
                    clear && operation == "update" && patch.skip_date.is_none(),
                    "invalid_arguments"
                );
                plan.skip_date = None;
            } else if let Some(date) = patch.skip_date {
                plan.skip_date = Some(date)
            }
            if let Some(s) = &patch.settings {
                plan.settings = plan.settings.changed(s)?
            }
            if let Some(v) = patch.restore_template {
                ensure!(
                    previous.is_some()
                        && v > 0
                        && v <= plan.version
                        && patch
                            .settings
                            .as_ref()
                            .is_none_or(|p| p.get("template").is_none()),
                    "invalid_arguments"
                );
                plan.settings.template = template(tx, space, &plan, v).await?;
            }
        }
        _ => anyhow::bail!("invalid_arguments"),
    }
    ensure!(Some(&plan) != previous, "management_no_change");
    plan.settings.validate()?;
    plan.schedule.trigger()?;
    let zone = plan.schedule.zone()?;
    let now: DateTime<Utc> = sqlx::query_scalar("SELECT clock_timestamp()")
        .fetch_one(&mut **tx)
        .await?;
    #[cfg(all(test, feature = "postgres-integration-tests"))]
    let now = PLAN_TIME.try_with(|at| *at).unwrap_or(now);
    if let Some(date) = patch.skip_date {
        ensure!(
            date >= now.with_timezone(&zone).date_naive(),
            "news_invalid_schedule"
        );
    }
    plan.version += 1;
    plan.next_run_at = if plan.paused {
        None
    } else {
        let next = plan.schedule.next(now)?;
        let reserved: Vec<NaiveDate> = sqlx::query_scalar(
            "SELECT business_date FROM qintopia_agent_os.daily_news_editions
             WHERE space_id=$1 AND plan_key=$2 AND business_date >= $3",
        )
        .bind(space)
        .bind(&plan.key)
        .bind(next.with_timezone(&zone).date_naive())
        .fetch_all(&mut **tx)
        .await?;
        Some(plan.schedule.eligible(next, plan.skip_date, &reserved)?)
    };
    Ok(plan)
}

pub(crate) async fn result(
    tx: &mut Tx<'_>,
    space: Uuid,
    plan: &Plan,
    date: Option<NaiveDate>,
) -> Result<Value> {
    let row=sqlx::query_scalar::<_,Value>(
        "SELECT jsonb_build_object('work_item',w.id,'version',a.version,'state',w.status,
         'scheduled_for',w.payload#>>'{trigger,scheduled_for_utc}','edition',e.id,'attempt',e.attempt_id,
         'artifact',e.artifact_id,'text',x.content_text,'receipt_event',ev.id,
         'reason',coalesce(ev.data->>'failure_code',ev.data->>'action_status',w.last_error),
         'platform',coalesce(ev.data->>'external_send_outcome',CASE WHEN e.id IS NOT NULL THEN 'unknown' ELSE 'no_receipt' END),
         'group_visibility','unverified')
         FROM qintopia_agent_os.work_items w
         JOIN qintopia_agent_os.automation_definition_versions a ON a.id::text=w.payload->>'automation_definition_id' AND a.space_id=w.space_id
         LEFT JOIN qintopia_agent_os.daily_news_editions e ON e.work_item_id=w.id
         LEFT JOIN qintopia_agent_os.artifacts x ON x.id=e.artifact_id AND x.work_item_id=w.id
         LEFT JOIN LATERAL (SELECT id,data FROM qintopia_agent_os.work_item_events
            WHERE work_item_id=w.id AND event_type IN ('space_automation_execution_completed','space_automation_execution_failed','space_automation_execution_ambiguous')
            ORDER BY created_at DESC LIMIT 1) ev ON true
         WHERE w.space_id=$1 AND a.definition_key=$2 AND w.work_item_type='space_automation_run'
           AND w.source_type='space_automation_schedule'
           AND ($3::date IS NULL OR ((w.payload#>>'{trigger,scheduled_for_utc}')::timestamptz AT TIME ZONE a.timezone)::date=$3)
         ORDER BY ($3::date IS NOT NULL AND e.id IS NOT NULL) DESC, w.created_at DESC LIMIT 1")
        .bind(space).bind(&plan.key).bind(date).fetch_optional(&mut **tx).await?;
    Ok(row.unwrap_or_else(
        || json!({"state":"no_execution_evidence","group_visibility":"unverified"}),
    ))
}
