//! Offline sourcing and editing. No runtime entry point in this phase.
mod editor;
mod provider;
mod tests;

use anyhow::{ensure, Context, Result};
use chrono::{DateTime, Datelike, Duration, NaiveDate, Utc};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

const MAX_EDITION_CHARS: usize = 4000;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub(crate) struct Settings {
    pub category: String,
    pub preference: String,
    pub exclude: Vec<String>,
    pub provider: String,
    pub feed: String,
    pub limit: usize,
    pub lookback_hours: Option<i64>,
    pub monday_hours: i64,
    pub template: Template,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub(crate) struct Template {
    pub title: String,
    pub instructions: String,
    pub reference: String,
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
            lookback_hours: None,
            monday_hours: 0,
            template: Template {
                title: "每日新闻".into(),
                instructions: "重点在前，数字编号，每条一句话，不另列标题，来源名称集中放在最后。"
                    .into(),
                reference: String::new(),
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
    s.chars().count() <= max && safe_text(s)
}

fn safe_text(s: &str) -> bool {
    !s.chars().any(display_control)
        && !s.contains("://")
        && !s.contains("@")
        && !s.to_ascii_lowercase().contains("www.")
}

impl Settings {
    pub fn validate(&self) -> Result<()> {
        let t = &self.template;
        provider::resolve(self)?;
        ensure!(
            matches!(self.category.as_str(), "general" | "ai")
                && (1..=20).contains(&self.limit)
                && self.lookback_hours.is_none_or(|h| (1..=168).contains(&h))
                && (0..=168).contains(&self.monday_hours)
                && clean(&self.preference, 300)
                && self.exclude.len() <= 20
                && self
                    .exclude
                    .iter()
                    .all(|s| !s.trim().is_empty() && clean(s, 40))
                && clean(&t.title, 40)
                && !editor::WEB.is_match(&t.title)
                && !t.title.trim().is_empty()
                && clean(&t.instructions, 600)
                && t.reference.chars().count() <= MAX_EDITION_CHARS
                && !t
                    .reference
                    .chars()
                    .any(|c| display_control(c) && !matches!(c, '\n' | '\r' | '\t')),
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

pub(crate) trait RequestGate: Send {
    fn authorize(&mut self) -> impl std::future::Future<Output = Result<RequestEnd>> + Send;
}

// Keep elapsed-time checks valid between authorization and network I/O.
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
    pub fn check(self) -> Result<()> {
        ensure!(std::time::Instant::now() < self.at, self.reason);
        Ok(())
    }
}

// Content evidence only. A source can publish multiple dated revisions.
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub(crate) struct HistoryKey {
    id: String,
    link: Option<String>,
    content: String,
    published: DateTime<Utc>,
}

impl HistoryKey {
    fn same_source(&self, other: &Self) -> bool {
        self.id == other.id || (self.link.is_some() && self.link == other.link)
    }
}

// Only this content projection crosses the model boundary. Never serialize
// the edition itself (it contains the delivery text and source evidence).
#[derive(Debug, Clone, Serialize)]
struct Comparison {
    day: NaiveDate,
    items: Vec<Story>,
}

#[derive(Debug, Clone, Serialize)]
struct Story {
    title: String,
    text: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct Attribution {
    pub title: String,
    pub source: String,
    pub link: String,
    pub published: DateTime<Utc>,
}

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(crate) struct Reference {
    pub id: String,
    pub line: usize,
    pub end: Option<usize>,
}

#[derive(Debug, Clone)]
pub(crate) struct Edition {
    pub references: Vec<Reference>,
    comparison: Comparison,
    pub text: String,
    pub keys: Vec<HistoryKey>,
    pub origins: Vec<Attribution>,
    pub oldest: DateTime<Utc>,
}

pub(crate) fn lookback(s: &Settings, day: NaiveDate) -> Duration {
    let hrs = if day.weekday().number_from_monday() == 1 && s.monday_hours > 0 {
        s.monday_hours
    } else {
        s.lookback_hours
            .unwrap_or(if s.category == "ai" { 48 } else { 24 })
    };
    Duration::hours(hrs)
}

pub(crate) fn cutoff(s: &Settings, now: DateTime<Utc>, day: NaiveDate) -> DateTime<Utc> {
    now - lookback(s, day)
}
