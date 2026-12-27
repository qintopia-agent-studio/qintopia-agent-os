//! Shared, non-routing news policy. Only the Space worker can publish an edition.
mod editor;
pub(crate) mod plans;
mod provider;
#[cfg(test)]
mod tests;

use anyhow::{ensure, Context, Result};
use chrono::{DateTime, Datelike, Duration, NaiveDate, NaiveTime, Timelike, Utc};
use chrono_tz::Tz;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use uuid::Uuid;

pub(crate) const CAPABILITY: &str = "erhua.daily_news";
pub(crate) const RECIPE: &str = "daily_news_v1";
pub(crate) const MAX_EDITION_CHARS: usize = 4000;
// Final approval cannot be delegated through the configurable plan rights.
pub(crate) const PUBLICATION_ACTIONS: [&str; 2] = ["approve_publish", "revoke_publish"];
pub(crate) const RIGHTS: &[&str] = &[
    "view",
    "create",
    "change_time",
    "edit_content",
    "pause",
    "resume",
    "preview",
    "result",
];

pub(crate) fn management_enabled() -> bool {
    std::env::var("QINTOPIA_ERHUA_DAILY_NEWS_MANAGEMENT").as_deref() == Ok("1")
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub(crate) struct Settings {
    pub category: String,
    pub preference: String,
    pub exclude: Vec<String>,
    pub provider: String,
    pub feed: String,
    pub limit: usize,
    pub lookback_hours: i64,
    pub monday_hours: i64,
    pub window_minutes: i64,
    pub template: Template,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub(crate) struct Template {
    pub title: String,
    pub style: String,
    pub sources: String,
    pub sentences: usize,
    pub highlights: usize,
    pub layout: String,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            category: "general".into(),
            preference: String::new(),
            exclude: Vec::new(),
            provider: provider::CATALOG[0].id.into(),
            feed: "default".into(),
            limit: 15,
            lookback_hours: 24,
            monday_hours: 0,
            window_minutes: 60,
            template: Template {
                title: "每日新闻".into(),
                style: "简洁、客观".into(),
                sources: "inline".into(),
                sentences: 1,
                highlights: 0,
                layout: "compact".into(),
            },
        }
    }
}

// Keep the approved labels and source attribution readable in the same order
// on screen as in the exact text bound to the receipt.
pub(crate) fn display_control(c: char) -> bool {
    c.is_control()
        || matches!(c,'\u{061c}' | '\u{200e}' | '\u{200f}' | '\u{2028}'..='\u{202e}' | '\u{2066}'..='\u{2069}')
}

fn clean(s: &str, max: usize) -> bool {
    s.chars().count() <= max
        && !s.chars().any(display_control)
        && !s.contains("://")
        && !s.contains("@")
        && !s.contains("www.")
}

impl Settings {
    pub fn validate(&self) -> Result<()> {
        let t = &self.template;
        provider::resolve(self)?;
        ensure!(
            matches!(self.category.as_str(), "general" | "ai")
                && (1..=20).contains(&self.limit)
                && (1..=168).contains(&self.lookback_hours)
                && (0..=168).contains(&self.monday_hours)
                && (1..=240).contains(&self.window_minutes)
                && clean(&self.preference, 300)
                && self.exclude.len() <= 20
                && self
                    .exclude
                    .iter()
                    .all(|s| !s.trim().is_empty() && clean(s, 40))
                && clean(&t.title, 40)
                && !t.title.trim().is_empty()
                && clean(&t.style, 120)
                && t.sentences <= 3
                && t.highlights <= 20
                && matches!(t.layout.as_str(), "compact" | "spaced")
                && matches!(t.sources.as_str(), "inline" | "footer"),
            "news_invalid_settings"
        );
        Ok(())
    }

    pub fn changed(&self, patch: &Value) -> Result<Self> {
        let mut v = serde_json::to_value(self)?;
        for (k, field) in patch.as_object().context("news_invalid_settings")? {
            if k == "template" {
                for (name, x) in field.as_object().context("news_invalid_settings")? {
                    v[k][name] = x.clone();
                }
            } else {
                v[k] = field.clone();
            }
        }
        let next: Self = serde_json::from_value(v).context("news_invalid_settings")?;
        next.validate()?;
        Ok(next)
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub(crate) struct Input {
    pub binding: Uuid,
    pub binding_version: i64,
    pub settings: Settings,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub(crate) struct Schedule {
    pub time: String,
    pub days: Vec<u8>, // ISO weekday, Monday = 1
    pub timezone: String,
}

impl Schedule {
    pub fn zone(&self) -> Result<Tz> {
        self.timezone
            .parse()
            .map_err(|_| anyhow::anyhow!("news_invalid_schedule"))
    }

    pub fn trigger(&self) -> Result<Value> {
        let t = NaiveTime::parse_from_str(&self.time, "%H:%M").context("news_invalid_schedule")?;
        ensure!(
            self.time == t.format("%H:%M").to_string()
                && !self.days.is_empty()
                && self.days.iter().all(|d| (1..=7).contains(d))
                && self.days.windows(2).all(|p| p[0] < p[1]),
            "news_invalid_schedule"
        );
        self.zone()?;
        let dow = self
            .days
            .iter()
            .map(|d| (d % 7).to_string())
            .collect::<Vec<_>>()
            .join(",");
        Ok(json!({"cron":format!("{} {} * * {}",t.minute(),t.hour(),dow)}))
    }

    pub fn read(trigger: &Value, timezone: String) -> Result<Self> {
        let parts = trigger["cron"]
            .as_str()
            .context("news_invalid_schedule")?
            .split_whitespace()
            .collect::<Vec<_>>();
        ensure!(parts.len() == 5, "news_invalid_schedule");
        let days = parts[4]
            .split(',')
            .map(|s| s.parse::<u8>().map(|n| if n == 0 { 7 } else { n }))
            .collect::<Result<Vec<_>, _>>()?;
        let schedule = Self {
            time: format!(
                "{:02}:{:02}",
                parts[1].parse::<u8>()?,
                parts[0].parse::<u8>()?
            ),
            days,
            timezone,
        };
        ensure!(
            schedule.trigger()?["cron"] == trigger["cron"],
            "news_invalid_schedule"
        );
        Ok(schedule)
    }

    pub fn next(&self, after: DateTime<Utc>) -> Result<DateTime<Utc>> {
        crate::automation_dispatcher::next_schedule_run(&self.trigger()?, &self.timezone, after)
    }
}

pub(crate) trait RequestGate: Send {
    fn authorize(&mut self) -> impl std::future::Future<Output = Result<RequestEnd>> + Send;
}

// Keep elapsed-time checks valid between the DB clock read and network I/O.
#[derive(Clone, Copy, Debug)]
pub(crate) struct RequestEnd {
    at: std::time::Instant,
    reason: &'static str,
}
impl RequestEnd {
    pub fn new(
        start: std::time::Instant,
        remaining: Duration,
        reason: &'static str,
    ) -> Result<Self> {
        let at = start
            .checked_add(remaining.to_std().context(reason)?)
            .context(reason)?;
        Ok(Self { at, reason })
    }
    pub fn earlier(self, other: Self) -> Self {
        if self.at <= other.at {
            self
        } else {
            other
        }
    }
    pub fn check(self) -> Result<()> {
        ensure!(std::time::Instant::now() < self.at, self.reason);
        Ok(())
    }
}

#[derive(Debug, Clone)]
pub(crate) struct Edition {
    pub text: String,
    pub keys: Vec<String>,
    pub oldest: DateTime<Utc>,
}

pub(crate) fn lookback(s: &Settings, day: NaiveDate) -> Duration {
    let hrs = if day.weekday().number_from_monday() == 1 && s.monday_hours > 0 {
        s.monday_hours
    } else {
        s.lookback_hours
    };
    Duration::hours(hrs)
}

pub(crate) fn cutoff(s: &Settings, now: DateTime<Utc>, day: NaiveDate) -> DateTime<Utc> {
    now - lookback(s, day)
}

#[cfg(all(test, feature = "postgres-integration-tests"))]
pub(crate) use provider::{fixtures, AFTER_EDIT};
pub(crate) use provider::{produce, ready, simulated, CATALOG};
