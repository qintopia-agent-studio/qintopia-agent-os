//! Sole network boundary for news. No fallback credentials, URLs from plans or retries.
use super::*;
use crate::bounded_http::HttpClient;
use crate::strict_json::{
    parse_strict_bounded_slice, parse_strict_bounded_str, registry_json_limits,
};
use std::{collections::HashSet, env, time::Duration as Timeout};
use url::Url;
use zeroize::Zeroizing;

// Service names are data. URLs, headers and credentials never come from a plan.
#[derive(Serialize)]
pub(crate) struct Provider {
    pub id: &'static str,
    pub(crate) name: &'static str,
    pub feeds: &'static [&'static str],
    #[serde(skip)]
    endpoint: &'static str,
    #[serde(skip)]
    key_variable: &'static str,
}

pub(crate) const CATALOG: &[Provider] = &[Provider {
    id: "juhe_850",
    name: "聚合数据 850",
    feeds: &[
        "default", "all", "hot", "tech", "sports", "money", "ent", "auto", "war", "game", "mobile",
        "digi",
    ],
    endpoint: "https://apis.juhe.cn/fapigw/aibrief/list",
    key_variable: "QINTOPIA_DAILY_NEWS_JUHE_KEY",
}];

pub(super) fn resolve(s: &Settings) -> Result<&'static Provider> {
    CATALOG
        .iter()
        .find(|p| p.id == s.provider && p.feeds.contains(&s.feed.as_str()))
        .context("news_provider_unavailable")
}

fn form_body(key: &str, s: &Settings, page: u8) -> Zeroizing<String> {
    let mut form = url::form_urlencoded::Serializer::new(String::new());
    form.append_pair("key", key)
        .append_pair("page_size", "20")
        .append_pair("page", &page.to_string());
    match s.feed.as_str() {
        "default" if s.category == "ai" => {
            form.append_pair("type", "tech");
        }
        "all" | "default" => {}
        feed => {
            form.append_pair("type", feed);
        }
    }
    Zeroizing::new(form.finish())
}

// The budget includes time spent waiting for a blocking worker. A dropped
// caller closes the result channel. Check it again before every HTTP request,
// including a potential second supplier page. Never retry in-flight requests.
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
    transport: fn(Timeout) -> HttpClient,
    source: Url,
    key: Zeroizing<String>,
    model_key: Zeroizing<String>,
    endpoint: Url,
    model: String,
}

fn variable(key: &str) -> Result<String> {
    env::var(key)
        .ok()
        .filter(|s| !s.trim().is_empty() && !s.chars().any(char::is_control))
        .context("news_not_ready")
}

impl Client {
    fn load(provider: &Provider) -> Result<Self> {
        ensure!(
            variable("QINTOPIA_DAILY_NEWS_ENABLED")? == "1"
                && variable("QINTOPIA_DAILY_NEWS_APPROVAL")?
                    == "approved-daily-news-reads-and-editing",
            "news_not_ready"
        );
        let endpoint =
            Url::parse(&variable("QINTOPIA_DAILY_NEWS_MODEL_URL")?).context("news_not_ready")?;
        ensure!(
            endpoint.scheme() == "https"
                && endpoint.domain() == Some(variable("QINTOPIA_DAILY_NEWS_MODEL_HOST")?.as_str())
                && endpoint.username().is_empty()
                && endpoint.password().is_none()
                && endpoint.port().is_none()
                && endpoint.query().is_none()
                && endpoint.fragment().is_none()
                && endpoint.path().ends_with("/chat/completions"),
            "news_not_ready"
        );
        Ok(Self {
            endpoint,
            transport: HttpClient::production_with_timeout,
            source: Url::parse(provider.endpoint)?,
            key: Zeroizing::new(variable(provider.key_variable)?),
            model_key: Zeroizing::new(variable("QINTOPIA_DAILY_NEWS_MODEL_KEY")?),
            model: variable("QINTOPIA_DAILY_NEWS_MODEL")?,
        })
    }

    fn fetch(
        &self,
        s: &Settings,
        preview: bool,
        check: &dyn Fn() -> Result<()>,
    ) -> Result<Vec<Value>> {
        let mut result = vec![];
        let client = (self.transport)(Timeout::from_secs(if preview { 2 } else { 5 }));
        let pages = if s.category == "ai" && !preview { 2 } else { 1 };
        for page in 1..=pages {
            let body = form_body(&self.key, s, page);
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
            if rows.len() < 20 {
                break;
            }
        }
        Ok(result)
    }

    fn edit(
        &self,
        s: &Settings,
        items: &[editor::Candidate],
        preview: bool,
        check: &dyn Fn() -> Result<()>,
    ) -> Result<Value> {
        let client = (self.transport)(Timeout::from_secs(if preview { 5 } else { 30 }));
        let data = json!({"category":s.category,"preference":s.preference,"exclude":s.exclude,
            "limit":s.limit,"template":s.template,"candidates":items});
        let body = json!({"model":self.model,"messages":[{"role":"system","content":editor::RULES},
            {"role":"user","content":data.to_string()}],"response_format":{"type":"json_object"}});
        let auth = Zeroizing::new(format!("Bearer {}", self.model_key.as_str()));
        let body = serde_json::to_vec(&body)?;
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
                64 * 1024,
            )
            .map_err(|_| anyhow::anyhow!("news_editor_failed"))?;
        ensure!(response.status == 200, "news_editor_failed");
        parse_edit(&response.body)
    }
}

fn parse_edit(body: &[u8]) -> Result<Value> {
    let data = parse_strict_bounded_slice(body, registry_json_limits(64 * 1024))
        .context("news_editor_invalid")?;
    let message = &data["choices"][0]["message"];
    ensure!(
        data["error"].is_null()
            && data["choices"].as_array().is_some_and(|c| c.len() == 1)
            && message["tool_calls"].is_null()
            && message["function_call"].is_null()
            && message["refusal"].is_null()
            && data["choices"][0]
                .get("finish_reason")
                .is_none_or(|reason| reason == "stop"),
        "news_editor_invalid"
    );
    parse_strict_bounded_str(
        message["content"].as_str().context("news_editor_invalid")?,
        registry_json_limits(16 * 1024),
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

#[cfg(all(test, feature = "postgres-integration-tests"))]
tokio::task_local! {
    pub(crate) static SIMULATED:(Value,Value);
    pub(crate) static AFTER_EDIT:std::sync::Arc<tokio::sync::Barrier>;
}
#[cfg(all(test, feature = "postgres-integration-tests"))]
pub(crate) async fn fixtures<T>(
    source: Value,
    editor: Value,
    future: impl std::future::Future<Output = T>,
) -> T {
    // Keep one clock across preview, confirmation and nested editor fixtures.
    // Allow for the real DB guard against writing elapsed schedules.
    let at = plans::PLAN_TIME
        .try_with(|at| *at)
        .unwrap_or_else(|_| Utc::now() + Duration::minutes(5));
    plans::PLAN_TIME
        .scope(at, SIMULATED.scope((source, editor), future))
        .await
}

pub(crate) fn simulated() -> bool {
    #[cfg(all(test, feature = "postgres-integration-tests"))]
    return SIMULATED.try_with(|_| ()).is_ok();
    #[cfg(not(all(test, feature = "postgres-integration-tests")))]
    false
}

pub(crate) fn ready(settings: &Settings) -> bool {
    let Ok(provider) = resolve(settings) else {
        return false;
    };
    simulated()
        || (env::var("QINTOPIA_DAILY_NEWS_PUBLISH_APPROVAL").as_deref()
            == Ok("approved-production-daily-news")
            && Client::load(provider).is_ok())
}

pub(crate) async fn produce(
    s: Settings,
    _fixture_at: DateTime<Utc>,
    day: NaiveDate,
    history: HashSet<String>,
    preview_chars: Option<usize>,
    mut gate: impl RequestGate,
) -> Result<Edition> {
    s.validate()?;
    #[cfg(all(test, feature = "postgres-integration-tests"))]
    if let Ok((source, selection)) = SIMULATED.try_with(Clone::clone) {
        gate.authorize().await?.check()?;
        let candidates = editor::select(list(&source)?, &s, _fixture_at, day, &history)?;
        gate.authorize().await?.check()?;
        let edition = editor::render(preview_chars, &s, day, &candidates, selection)?;
        if let Ok(barrier) = AFTER_EDIT.try_with(Clone::clone) {
            barrier.wait().await;
            barrier.wait().await;
        }
        return Ok(edition);
    }
    let client = Client::load(resolve(&s)?)?;
    produce_with(client, s, Utc::now, day, history, preview_chars, &mut gate).await
}

async fn produce_with(
    client: Client,
    s: Settings,
    clock: impl FnOnce() -> DateTime<Utc>,
    day: NaiveDate,
    history: HashSet<String>,
    preview_chars: Option<usize>,
    gate: &mut impl RequestGate,
) -> Result<Edition> {
    let preview = preview_chars.is_some();
    let read = s.clone();
    let (client, raw) = within(
        Timeout::from_secs(if preview { 2 } else { 12 }),
        "news_source_failed",
        gate,
        move |check| client.fetch(&read, preview, check).map(|r| (client, r)),
    )
    .await?;
    // Freshness is measured after the final page. The scheduled date still
    // determines the title and the Monday lookback if the read crosses midnight.
    let candidates = editor::select(&raw, &s, clock(), day, &history)?;
    within(
        Timeout::from_secs(if preview { 5 } else { 35 }),
        "news_editor_failed",
        gate,
        move |check| {
            let selection = client.edit(&s, &candidates, preview, check)?;
            editor::render(preview_chars, &s, day, &candidates, selection)
        },
    )
    .await
}

#[cfg(test)]
mod tests {
    use super::*;

    impl<F: FnMut() -> Result<RequestEnd> + Send> RequestGate for F {
        async fn authorize(&mut self) -> Result<RequestEnd> {
            self()
        }
    }

    fn allowed() -> Result<RequestEnd> {
        RequestEnd::new(
            std::time::Instant::now(),
            Duration::seconds(30),
            "news_outside_window",
        )
    }

    fn loopback(addr: std::net::SocketAddr) -> Result<Client> {
        Ok(Client {
            source: Url::parse(&format!("http://{addr}/news"))?,
            endpoint: Url::parse(&format!("http://{addr}/chat/completions"))?,
            transport: HttpClient::test_only_with_timeout,
            key: Zeroizing::new("sim-supplier".into()),
            model_key: Zeroizing::new("sim-editor".into()),
            model: "fixture".into(),
        })
    }

    #[test]
    fn queued_request_cannot_start_after_timeout() -> Result<()> {
        use std::sync::mpsc;
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .max_blocking_threads(1)
            .build()?;
        let listener = std::net::TcpListener::bind("127.0.0.1:0")?;
        listener.set_nonblocking(true)?;
        let client = loopback(listener.local_addr()?)?;
        let (started, ready) = tokio::sync::oneshot::channel();
        let (release, hold) = mpsc::channel();
        runtime.block_on(async {
            let busy = tokio::task::spawn_blocking(move || {
                started.send(()).unwrap();
                hold.recv_timeout(Timeout::from_secs(12))
            });
            ready.await?;
            let result = produce_with(
                client,
                Settings::default(),
                || panic!("read never started"),
                "2026-12-26".parse()?,
                HashSet::new(),
                Some(3500),
                &mut allowed,
            )
            .await;
            assert!(matches!(result,Err(err) if err.to_string()=="news_source_failed"));
            let editor = loopback(listener.local_addr()?)?;
            let result = within(
                Timeout::from_millis(25),
                "news_editor_failed",
                &mut allowed,
                move |check| editor.edit(&Settings::default(), &[], true, check),
            )
            .await;
            assert!(matches!(result,Err(err) if err.to_string()=="news_editor_failed"));
            // Poll while the only worker is occupied. Advance the simulated
            // business deadline without consuming the twelve-second phase.
            let window = std::sync::Mutex::new(allowed()?);
            window.lock().unwrap().check()?;
            let mut authorize = || Ok(*window.lock().unwrap());
            let late = loopback(listener.local_addr()?)?;
            let mut pending = std::pin::pin!(within(
                Timeout::from_secs(12),
                "news_source_failed",
                &mut authorize,
                move |check| late.fetch(&Settings::default(), false, check)
            ));
            assert!(futures::poll!(&mut pending).is_pending());
            *window.lock().unwrap() = RequestEnd::new(
                std::time::Instant::now(),
                Duration::zero(),
                "news_outside_window",
            )?;
            release.send(())?;
            busy.await??;
            assert_eq!(
                pending.await.unwrap_err().to_string(),
                "news_outside_window"
            );
            // A sentinel queued last drains the single worker, also on a busy runner.
            tokio::task::spawn_blocking(|| ()).await?;
            assert_eq!(
                listener.accept().unwrap_err().kind(),
                std::io::ErrorKind::WouldBlock
            );
            Ok(())
        })
    }

    async fn request(
        stream: &mut tokio::io::BufReader<tokio::net::TcpStream>,
    ) -> Result<(String, String)> {
        use tokio::io::{AsyncBufReadExt, AsyncReadExt};
        let mut head = String::new();
        while !head.ends_with("\r\n\r\n") {
            ensure!(
                head.len() < 4096 && stream.read_line(&mut head).await? > 0,
                "missing HTTP headers"
            );
        }
        let length: usize = head
            .lines()
            .find_map(|l| l.strip_prefix("Content-Length: "))
            .context("missing length")?
            .parse()?;
        ensure!(length < 16384, "unexpected request size");
        let mut body = vec![0u8; length];
        stream.read_exact(&mut body).await?;
        let data = String::from_utf8(body)?;
        Ok((head, data))
    }

    #[tokio::test]
    async fn cancelling_in_flight_stops_pagination() -> Result<()> {
        for cancel in [true, false] {
            second_page(cancel).await?;
        }
        Ok(())
    }

    async fn second_page(cancel: bool) -> Result<()> {
        use tokio::io::{AsyncWriteExt, BufReader};
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
        let client = loopback(listener.local_addr()?)?;
        let ai = Settings::default().changed(&json!({"category":"ai"}))?;
        let (done, completed) = tokio::sync::oneshot::channel();
        let caller = tokio::spawn(async move {
            let mut page = 0;
            let mut authorize = || {
                page += 1;
                if page == 1 {
                    allowed()
                } else {
                    RequestEnd::new(
                        std::time::Instant::now(),
                        Duration::zero(),
                        "news_authorization_revoked",
                    )
                }
            };
            within(
                Timeout::from_secs(12),
                "news_source_failed",
                &mut authorize,
                move |check| {
                    let checks = std::cell::Cell::new(0);
                    let result = client.fetch(&ai, false, &|| {
                        checks.set(checks.get() + 1);
                        check()
                    });
                    let _ = done.send((checks.get(), result));
                    Ok(())
                },
            )
            .await
        });
        let (stream, _) = tokio::time::timeout(Timeout::from_secs(4), listener.accept()).await??;
        let mut stream = BufReader::new(stream);
        let (_, data) = request(&mut stream).await?;
        assert!(data.contains("&page=1&"));
        if cancel {
            caller.abort();
        }
        // Complete page one after cancellation or before receiving an expired grant.
        if cancel {
            assert!(caller.await.unwrap_err().is_cancelled());
        }
        let page = json!({"error_code":0,"result":{"list":vec![json!({});20]}}).to_string();
        let reply = format!(
            "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{page}",
            page.len()
        );
        stream.get_mut().write_all(reply.as_bytes()).await?;
        drop(stream); // The HTTP client reads a Connection: close response to EOF.
        let (checks, result) = tokio::time::timeout(Timeout::from_secs(4), completed).await??;
        assert_eq!(
            checks, 2,
            "first page must parse and reach the second request gate"
        );
        assert_eq!(
            result.unwrap_err().to_string(),
            if cancel {
                "news_source_failed"
            } else {
                "news_authorization_revoked"
            }
        );
        assert_eq!(
            listener.into_std()?.accept().unwrap_err().kind(),
            std::io::ErrorKind::WouldBlock
        );
        Ok(())
    }

    #[tokio::test]
    async fn source_and_editor_round_trip_over_loopback() -> Result<()> {
        for pages in [1, 2] {
            round_trip(pages).await?;
        }
        Ok(())
    }

    async fn round_trip(pages: usize) -> Result<()> {
        use tokio::io::{AsyncWriteExt, BufReader};
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
        let addr = listener.local_addr()?;
        let client = loopback(addr)?;
        let start: DateTime<Utc> = "2026-12-26T00:00:00Z".parse()?;
        let clock = std::cell::Cell::new(start);
        let server = async {
            for stage in 1..=pages + 1 {
                let (stream, _) = listener.accept().await?;
                let mut stream = BufReader::new(stream);
                let (head, data) = request(&mut stream).await?;
                let response=if stage<=pages{
                    assert!(head.starts_with("POST /news HTTP/1.1"));
                    assert!(!head.contains("Authorization") && !head.contains("sim-editor"));
                    assert_eq!(data,format!("key=sim-supplier&page_size=20&page={stage}&type=tech"));
                    if stage == pages { clock.set(start + Duration::seconds(2)); }
                    let article=json!({"id":"sim","title":"模拟大模型应用发布",
                        "url":"https://example.invalid/n","publish_date":"2026-12-26 08:00:01",
                        "author_name":"模拟编辑部","summary":"本期包含 3 个案例。"});
                    let future=json!({"id":"later","title":"模拟明日科技报道",
                        "url":"https://example.invalid/later","publish_date":"2026-12-26 08:00:03",
                        "author_name":"模拟资讯社","summary":"稍后发布。"});
                    let rows=if stage<pages {vec![json!({});20]} else {vec![article,future]};
                    json!({"error_code":0,"result":{"list":rows}})
                }else{
                    assert!(head.starts_with("POST /chat/completions HTTP/1.1"));
                    assert!(head.contains("Authorization: Bearer sim-editor"));
                    assert!(!data.contains("sim-supplier") && !data.contains("example.invalid") && !data.contains("sim-editor"));
                    let payload:Value=serde_json::from_str(&data)?;
                    assert_eq!(payload["model"],"fixture");
                    assert!(payload["tools"].is_null());
                    let fields:Value=serde_json::from_str(payload["messages"][1]["content"].as_str().unwrap())?;
                    assert_eq!(fields["candidates"].as_array().unwrap().len(),1);
                    assert_eq!(fields["candidates"][0]["id"],"sim");
                    assert_eq!(fields["limit"],15);
                    json!({"choices":[{"finish_reason":"stop","message":{"content":json!({"items":[{"id":"sim","sentences":[0]}]}).to_string()}}]})
                }.to_string();
                let response=format!("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{response}",response.len());
                stream.get_mut().write_all(response.as_bytes()).await?;
            }
            Ok::<_, anyhow::Error>(())
        };
        let mut gates = 0;
        let mut authorize = || {
            gates += 1;
            allowed()
        };
        let production = produce_with(
            client,
            Settings::default().changed(&json!({"category":"ai"}))?,
            || clock.get(),
            "2026-12-26".parse()?,
            HashSet::new(),
            (pages == 1).then_some(3500),
            &mut authorize,
        );
        let (_, edition) = tokio::time::timeout(Timeout::from_secs(6), async {
            tokio::try_join!(server, production)
        })
        .await??;
        assert_eq!(
            gates,
            pages + 1,
            "each page and the editor need distinct grants"
        );
        assert!(edition.text.contains("12月26日"));
        assert!(edition.text.contains("本期包含 3 个案例。"));
        assert!(edition
            .text
            .contains("模拟编辑部 https://example.invalid/n"));
        for bad in [
            json!({"choices":[{"message":{"content":"{\"items\":[],\"items\":[]}"}}]}),
            json!({"choices":[{"message":{"content":"{}","tool_calls":[{}]}}]}),
            json!({"choices":[{"finish_reason":"length","message":{"content":"{}"}}]}),
            json!({"choices":[{"finish_reason":false,"message":{"content":"{}"}}]}),
            json!({"choices":[{"finish_reason":null,"message":{"content":"{}"}}]}),
            json!({"choices":[{"message":{"content":"{}","refusal":"declined"}}]}),
            json!({"error":{"message":"failed"},"choices":[{"message":{"content":"{}"}}]}),
        ] {
            assert!(parse_edit(&serde_json::to_vec(&bad)?).is_err());
        }
        Ok(())
    }

    #[test]
    fn source_contract_denies_error_payload_and_shape_drift() -> Result<()> {
        assert!(list(&json!({"error_code":10012,"result":{"list":[]}})).is_err());
        assert!(list(&json!({"error_code":0,"result":{}})).is_err());
        assert!(list(&json!({"error_code":0,"result":{"list":vec![0;21]}})).is_err());
        assert!(list(&json!({"error_code":0,"result":{"list":null}}))?.is_empty());
        assert_eq!(
            list(&json!({"error_code":0,"result":{"list":[{"id":"sim"}]}}))?.len(),
            1
        );
        Ok(())
    }

    #[test]
    fn source_paging_and_credentials_never_enter_catalog_or_plan() -> Result<()> {
        let s = Settings::default();
        assert_eq!(
            form_body("sim&key", &s, 1).as_str(),
            "key=sim%26key&page_size=20&page=1"
        );
        let ai = s.changed(&json!({"category":"ai","preference":"模型应用"}))?;
        assert_eq!(
            form_body("sim", &ai, 2).as_str(),
            "key=sim&page_size=20&page=2&type=tech"
        );
        let custom = ai.changed(&json!({"feed":"money"}))?;
        assert!(form_body("sim", &custom, 1).ends_with("&type=money"));
        let public = json!({"providers":CATALOG,"plan":custom}).to_string();
        assert!(!public.contains("https://") && !public.contains("JUHE_KEY"));
        Ok(())
    }
}
