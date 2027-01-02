//! Sole network boundary for news. No fallback credentials, URLs from plans or retries.
use super::*;
use crate::bounded_http::HttpClient;
use crate::strict_json::{
    parse_strict_bounded_slice, parse_strict_bounded_str, registry_json_limits,
};
use std::time::Duration as Timeout;
use url::Url;
use zeroize::Zeroizing;

const MAX_EDIT_RESPONSE_BYTES: usize = 64 * 1024;

// Service names are data. URLs, headers and credentials never come from a plan.
#[derive(Serialize)]
pub(crate) struct Provider {
    pub id: &'static str,
    pub(crate) name: &'static str,
    pub feeds: &'static [&'static str],
}

pub(crate) const CATALOG: &[Provider] = &[Provider {
    id: "juhe_850",
    name: "聚合数据 850",
    feeds: &[
        "default", "all", "hot", "tech", "sports", "money", "ent", "auto", "war", "game", "mobile",
        "digi",
    ],
}];

pub(super) fn resolve(s: &Settings) -> Result<&'static Provider> {
    CATALOG
        .iter()
        .find(|p| p.id == s.provider && p.feeds.contains(&s.feed.as_str()))
        .context("news_provider_unavailable")
}

// One supplier allocation for the whole batch, never per plan or preview.
const PAGES: [(&str, u8); 8] = [
    ("all", 1),
    ("all", 2),
    ("all", 3),
    ("hot", 1),
    ("hot", 2),
    ("money", 1),
    ("tech", 1),
    ("tech", 2),
];

fn form_body(key: &str, feed: &str, page: u8) -> Zeroizing<String> {
    let mut form = url::form_urlencoded::Serializer::new(String::new());
    form.append_pair("key", key)
        .append_pair("page_size", "20")
        .append_pair("page", &page.to_string());
    if feed != "all" {
        form.append_pair("type", feed);
    }
    Zeroizing::new(form.finish())
}

// The budget includes time spent waiting for a blocking worker. A dropped
// caller closes the result channel. Check it again before every HTTP request,
// including each supplier page. Never retry in-flight requests.
async fn within<T: Send + 'static>(
    budget: Timeout,
    failure: &'static str,
    gate: &mut impl RequestGate,
    run: impl FnOnce(&dyn Fn() -> Result<()>) -> Result<T> + Send + 'static,
) -> Result<T> {
    use tokio::time::{timeout_at, Instant};
    let deadline = Instant::now() + budget;
    // The HTTP worker asks the async caller to reauthorize each request.
    // Never hold a transaction while waiting for a worker or for the network.
    use tokio::sync::{mpsc, oneshot};
    let (ask, mut requests) = mpsc::channel::<oneshot::Sender<Result<RequestEnd>>>(1);
    let (reply, response) = oneshot::channel();
    let task = tokio::task::spawn_blocking(move || {
        let check = || -> Result<()> {
            ensure!(!reply.is_closed() && Instant::now() < deadline, failure);
            let (ready, permission) = oneshot::channel();
            ask.blocking_send(ready)
                .map_err(|_| anyhow::anyhow!(failure))?;
            let end = permission.blocking_recv().context(failure)??;
            ensure!(!reply.is_closed() && Instant::now() < deadline, failure);
            end.check()
        };
        let result = run(&check);
        let _ = reply.send(result);
    });
    let wait = async {
        while let Some(ready) = requests.recv().await {
            let _ = ready.send(gate.authorize().await);
        }
        response.await
    };
    match timeout_at(deadline, wait).await {
        Ok(Ok(result)) if Instant::now() < deadline => result,
        _ => {
            task.abort();
            anyhow::bail!(failure)
        }
    }
}

struct Client {
    source: Url,
    key: Zeroizing<String>,
    model_key: Zeroizing<String>,
    endpoint: Url,
    model: String,
}

// Only layout crosses the example boundary, never last issue's facts or URLs.
fn layout(reference: &str) -> String {
    let mut out = String::new();
    let mut mask = None;
    let reference = reference.replace("\r\n", "\n").replace('\r', "\n");
    for ch in reference.chars() {
        // Preserve typography, never the value of an old number or word.
        let next = if ch.is_numeric() {
            Some('#')
        } else if "\n \t•·—─|｜【】[]。：*◆○●★▪.-、)）".contains(ch) {
            None
        } else {
            Some('□')
        };
        if next.is_none() || next != mask {
            out.push(next.unwrap_or(ch));
        }
        mask = next;
    }
    out
}

impl Client {
    fn fetch(&self, preview: bool, check: &dyn Fn() -> Result<()>) -> Result<Vec<Value>> {
        let mut result = vec![];
        let client =
            HttpClient::test_only_with_timeout(Timeout::from_secs(if preview { 2 } else { 5 }));
        for (feed, page) in PAGES {
            let body = form_body(&self.key, feed, page);
            check()?;
            let response = client
                .request(
                    "POST",
                    &self.source,
                    &[("Content-Type", "application/x-www-form-urlencoded".into())],
                    body.as_bytes(),
                    512 * 1024,
                )
                .map_err(|_| anyhow::anyhow!("news_source_failed"))?;
            ensure!(response.status == 200, "news_source_failed");
            let data: Value =
                parse_strict_bounded_slice(&response.body, registry_json_limits(512 * 1024))
                    .context("news_source_failed")?;
            let rows = list(&data)?;
            result.extend_from_slice(rows);
        }
        Ok(result)
    }

    fn edit(
        &self,
        s: &Settings,
        day: NaiveDate,
        items: &mut [editor::Candidate],
        previous: Option<&Comparison>,
        preview: Option<usize>,
        check: &dyn Fn() -> Result<()>,
    ) -> Result<Value> {
        let client = HttpClient::test_only_with_timeout(Timeout::from_secs(if preview.is_some() {
            5
        } else {
            30
        }));
        const MAX_INPUT: usize = 512 * 1024;
        let (date, weekday) = editor::calendar(day);
        let encode = |items: &[editor::Candidate]| {
            let data = json!({"date":date,"weekday":weekday,"previous":previous,"budget":editor::budget(preview),"category":s.category,"preference":s.preference,"exclude":s.exclude,
                "limit":s.limit,"template":{"title":s.template.title,"instructions":s.template.instructions,
                "reference":layout(&s.template.reference)},"exclusive":editor::exclusive(items),"candidates":items});
            serde_json::to_vec(
                &json!({"model":self.model,"messages":[{"role":"system","content":editor::RULES},
                {"role":"user","content":data.to_string()}],"response_format":{"type":"json_object"}}),
            )
        };
        let mut body = encode(items)?;
        if body.len() > MAX_INPUT {
            // The candidate JSON is itself a string in the request. Remove whole
            // summaries oldest first, from the exact view later used by verify.
            let size = |s: &str| -> Result<usize> {
                Ok(serde_json::to_vec(&serde_json::to_string(s)?)?.len())
            };
            let empty = size("")?;
            let mut excess = body.len() - MAX_INPUT;
            for item in items.iter_mut().rev() {
                excess = excess.saturating_sub(size(&item.summary)? - empty);
                item.summary.clear();
                if excess == 0 {
                    break;
                }
            }
            body = encode(items)?;
            ensure!(body.len() <= MAX_INPUT, "news_editor_input_too_large");
        }
        let auth = Zeroizing::new(format!("Bearer {}", self.model_key.as_str()));
        check()?;
        let response = client
            .request(
                "POST",
                &self.endpoint,
                &[
                    ("Content-Type", "application/json".into()),
                    ("Authorization", auth.to_string()),
                ],
                &body,
                MAX_EDIT_RESPONSE_BYTES,
            )
            .map_err(|_| anyhow::anyhow!("news_editor_failed"))?;
        ensure!(response.status == 200, "news_editor_failed");
        parse_edit(&response.body)
    }
}

fn parse_edit(body: &[u8]) -> Result<Value> {
    // message.content holds the entire encoded edition, including JSON escapes.
    let mut envelope = registry_json_limits(MAX_EDIT_RESPONSE_BYTES);
    envelope.max_string_bytes = MAX_EDIT_RESPONSE_BYTES;
    let data = parse_strict_bounded_slice(body, envelope).context("news_editor_invalid")?;
    let message = &data["choices"][0]["message"];
    ensure!(
        data["error"].is_null()
            && data["choices"].as_array().is_some_and(|c| c.len() == 1)
            && message["tool_calls"].is_null()
            && message["function_call"].is_null()
            && message["refusal"].is_null()
            && data["choices"][0]["finish_reason"] == "stop",
        "news_editor_invalid"
    );
    parse_strict_bounded_str(
        message["content"].as_str().context("news_editor_invalid")?,
        registry_json_limits(MAX_EDIT_RESPONSE_BYTES),
    )
    .context("news_editor_invalid")
}

fn list(data: &Value) -> Result<&[Value]> {
    ensure!(data["error_code"] == 0, "news_source_failed");
    match &data["result"]["list"] {
        Value::Array(rows) if rows.len() <= 20 => Ok(rows),
        Value::Null if data["result"].get("list").is_some() => Ok(&[]),
        _ => anyhow::bail!("news_source_failed"),
    }
}

// Trusted caller context, never user settings or model arguments. P1 uses
// in-memory records only. Only a confirmed publication has a timestamp.
#[derive(Clone, Copy, PartialEq, Eq)]
struct Scope<'a> {
    tenant: &'a str,
    group: &'a str,
    plan: &'a str,
}

struct Publication<'a> {
    scope: Scope<'a>,
    confirmed_at: Option<DateTime<Utc>>,
    edition: &'a Edition,
}

struct History<'a> {
    scope: Scope<'a>,
    records: &'a [Publication<'a>],
}

impl History<'_> {
    fn latest(&self, now: DateTime<Utc>) -> Option<&Edition> {
        if [self.scope.tenant, self.scope.group, self.scope.plan]
            .iter()
            .any(|v| v.trim().is_empty())
        {
            return None;
        }
        self.records
            .iter()
            .filter(|row| row.scope == self.scope && row.confirmed_at.is_some_and(|at| at <= now))
            .max_by_key(|row| row.confirmed_at)
            .map(|row| row.edition)
    }
}

// Trusted access to a single collection, separate from group and plan history.
// The execution layer will own durable quota accounting, never the editor.
#[derive(Clone, Copy, PartialEq, Eq)]
struct SupplyScope<'a> {
    tenant: &'a str,
    grant: &'a str,
    day: NaiveDate,
}

struct Supply<'a> {
    scope: SupplyScope<'a>,
    rows: Vec<Value>,
}

impl<'a> Supply<'a> {
    async fn collect(
        scope: SupplyScope<'a>,
        client: Client,
        preview: bool,
        gate: &mut impl RequestGate,
    ) -> Result<(Self, Client)> {
        ensure!(
            !scope.tenant.trim().is_empty() && !scope.grant.trim().is_empty(),
            "news_supply_scope"
        );
        let (client, rows) = within(
            Timeout::from_secs(if preview { 2 } else { 12 }),
            "news_source_failed",
            gate,
            move |check| client.fetch(preview, check).map(|rows| (client, rows)),
        )
        .await?;
        Ok((Self { scope, rows }, client))
    }

    fn for_plan<'b>(&'b self, access: SupplyScope<'_>, history: History<'b>) -> Result<Batch<'b>> {
        ensure!(
            self.scope == access
                && history.scope.tenant == access.tenant
                && !history.scope.group.trim().is_empty()
                && !history.scope.plan.trim().is_empty(),
            "news_supply_scope"
        );
        Ok(Batch {
            rows: &self.rows,
            day: access.day,
            history,
        })
    }
}

// A preview can re-edit the same supplied material. Recheck freshness and
// authorization for every round; do not carry over yesterday's candidates.
struct Batch<'a> {
    rows: &'a [Value],
    day: NaiveDate,
    history: History<'a>,
}
impl Batch<'_> {
    // The private-chat owner supplies the last draft (or saved settings)
    // and the editor's partial changes. There is no plan write here.
    async fn preview(
        &self,
        client: Client,
        base: &Settings,
        patch: &Value,
        now: DateTime<Utc>,
        cap: usize,
        gate: &mut impl RequestGate,
    ) -> Result<(Settings, Edition)> {
        let mut draft = base.changed(patch)?;
        let edition = self
            .compose(client, draft.clone(), now, Some(cap), gate)
            .await?;
        draft.template.reference = edition.text.clone();
        draft.validate()?;
        Ok((draft, edition))
    }

    async fn compose(
        &self,
        client: Client,
        s: Settings,
        now: DateTime<Utc>,
        preview_chars: Option<usize>,
        gate: &mut impl RequestGate,
    ) -> Result<Edition> {
        let day = self.day;
        let latest = self.history.latest(now);
        let evidence = latest
            .into_iter()
            .flat_map(|e| e.keys.iter().cloned())
            .collect();
        let mut candidates = editor::select(self.rows, &s, now, day, &evidence)?;
        let previous = latest.map(|e| e.comparison.clone());
        within(
            Timeout::from_secs(if preview_chars.is_some() { 5 } else { 35 }),
            "news_editor_failed",
            gate,
            move |check| {
                let response = client.edit(
                    &s,
                    day,
                    &mut candidates,
                    previous.as_ref(),
                    preview_chars,
                    check,
                )?;
                editor::verify(preview_chars, &s, day, &candidates, response)
            },
        )
        .await
    }
}

#[cfg(test)]
#[path = "provider_tests.rs"]
mod tests;
