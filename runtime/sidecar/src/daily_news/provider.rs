//! Sole network boundary for news. No fallback credentials, URLs from plans or retries.
use super::*;
use crate::bounded_http::HttpClient;
use crate::strict_json::{
    parse_strict_bounded_slice, parse_strict_bounded_str, registry_json_limits,
};
use std::{collections::HashSet, time::Duration as Timeout};
use url::Url;
use zeroize::Zeroizing;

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
    fn fetch(
        &self,
        s: &Settings,
        preview: bool,
        check: &dyn Fn() -> Result<()>,
    ) -> Result<Vec<Value>> {
        let mut result = vec![];
        let client =
            HttpClient::test_only_with_timeout(Timeout::from_secs(if preview { 2 } else { 5 }));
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
        preview: Option<usize>,
        check: &dyn Fn() -> Result<()>,
    ) -> Result<Value> {
        let client = HttpClient::test_only_with_timeout(Timeout::from_secs(if preview.is_some() {
            5
        } else {
            30
        }));
        let data = json!({"budget":editor::budget(preview),"category":s.category,"preference":s.preference,"exclude":s.exclude,
            "limit":s.limit,"template":{"title":s.template.title,"instructions":s.template.instructions,
            "reference":layout(&s.template.reference)},"exclusive":editor::exclusive(items),"candidates":items});
        let body = json!({"model":self.model,"messages":[{"role":"system","content":editor::RULES},
            {"role":"user","content":data.to_string()}],"response_format":{"type":"json_object"}});
        let auth = Zeroizing::new(format!("Bearer {}", self.model_key.as_str()));
        let body = serde_json::to_vec(&body)?;
        ensure!(body.len() <= 512 * 1024, "news_editor_input_too_large");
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
            && data["choices"][0]["finish_reason"] == "stop",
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

async fn produce_with(
    client: Client,
    s: Settings,
    clock: impl FnOnce() -> DateTime<Utc>,
    day: NaiveDate,
    history: HashSet<HistoryKey>,
    preview_chars: Option<usize>,
    gate: &mut impl RequestGate,
) -> Result<Edition> {
    s.validate()?;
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
            let selection = client.edit(&s, &candidates, preview_chars, check)?;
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
        ensure!(addr.ip().is_loopback(), "loopback required");
        Ok(Client {
            source: Url::parse(&format!("http://{addr}/news"))?,
            endpoint: Url::parse(&format!("http://{addr}/chat/completions"))?,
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
                move |check| editor.edit(&Settings::default(), &[], Some(3500), check),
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
        for preview in [Some(3500), None, Some(84), Some(6000)] {
            round_trip(preview).await?;
        }
        Ok(())
    }

    async fn round_trip(preview: Option<usize>) -> Result<()> {
        let pages = if preview.is_some() { 1 } else { 2 };
        let short = preview == Some(84);
        let idn = preview == Some(6000);
        let link = if idn {
            "https://新闻.中国/公告"
        } else {
            "https://example.invalid/n"
        };
        let origin = format!("模拟编辑部 {}", Url::parse(link)?);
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
                    let mut article=json!({"id":"sim","title":"模拟大模型应用发布 example.invalid/n",
                        "url":"https://example.invalid/n","publish_date":"2026-12-26 08:00:01",
                        "author_name":"模拟编辑部","chat_id":"sim-group","admin":"sim-actor","summary":"本期包含 3 个案例。原文见 EXAMPLE.invalid/公告/42，参考 other.invalid/93。"});
                    if idn {
                        article["url"]=json!(link);
                        article["summary"]=json!(format!("本期包含 3 个案例。原文见 新闻.中国/公告，参考 {}。", &origin.split_once("://").unwrap().1));
                    }
                    let future=json!({"id":"later","title":"模拟明日科技报道",
                        "url":"https://example.invalid/later","publish_date":"2026-12-26 08:00:03",
                        "author_name":"模拟资讯社","summary":"稍后发布。"});
                    let mut conflict=article.clone();
                    conflict["url"]=json!("https://example.invalid/alternate");
                    conflict["title"]=json!("模拟小模型应用发布");
                    conflict["summary"]=json!("本期包含 3 个案例。原文另见 mirror.example.invalid，涉及 Node.js。");
                    let rows=if stage<pages {vec![json!({});20]} else {vec![article,future,conflict]};
                    json!({"error_code":0,"result":{"list":rows}})
                }else{
                    assert!(head.starts_with("POST /chat/completions HTTP/1.1"));
                    assert!(head.contains("Authorization: Bearer sim-editor"));
                    assert!(!data.contains("sim-supplier") && !data.contains("example.invalid") && !data.contains("sim-editor"));
                    let payload:Value=serde_json::from_str(&data)?;
                    assert_eq!(payload["model"],"fixture");
                    assert!(payload["tools"].is_null());
                    let fields:Value=serde_json::from_str(payload["messages"][1]["content"].as_str().unwrap())?;
                    assert_eq!(fields["budget"],if short {84} else if preview==Some(3500){3500}else{4000});
                    assert_eq!(fields, json!({"budget":fields["budget"],"category":"ai","preference":"","exclude":[],"limit":15,
                        "template":Settings::default().template,
                        "exclusive":[["c1","c2"]],
                        "candidates":[{"id":"c1","title":"模拟大模型应用发布 □","summary":"本期包含 3 个案例。原文见 □，参考 □。",
                            "source_chars":origin.chars().count(),"title_chars":"模拟大模型应用发布 example.invalid/n".chars().count(),"published":"2026-12-26T00:00:01Z"},
                        {"id":"c2","title":"模拟小模型应用发布","summary":"本期包含 3 个案例。原文另见 □，涉及 Node.js。","source_chars":"模拟编辑部 https://example.invalid/alternate".chars().count(),"title_chars":"模拟小模型应用发布".chars().count(),"published":"2026-12-26T00:00:01Z"}]}));
                    assert!(!data.contains("sim-group") && !data.contains("sim-actor"));
                    assert_eq!(fields["candidates"][0]["id"],"c1");
                    assert_eq!(fields["limit"],15);
                    json!({"choices":[{"finish_reason":"stop","message":{"content":json!({"items":[if short{json!({"id":"c1"})}else{json!({"id":"c1","summary":"本次发布涵盖 3 个案例。"})}]}).to_string()}}]})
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
            preview,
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
        assert_eq!(edition.text.contains("本次发布涵盖 3 个案例。"), !short);
        assert!(edition
            .text
            .contains("模拟大模型应用发布 example.invalid/n"));
        if short {
            assert!(
                edition.text.chars().count() <= 84
                    && edition.text.chars().count() + "本次发布涵盖 3 个案例。".chars().count() + 1
                        > 84
            );
        }
        assert!(edition.text.contains(&origin));
        for bad in [
            json!({"choices":[{"message":{"content":"{}"}}]}),
            json!({"choices":[{"finish_reason":"stop","message":{"content":"{\"items\":[],\"items\":[]}"}}]}),
            json!({"choices":[{"finish_reason":"stop","message":{"content":"{}","tool_calls":[{}]}}]}),
            json!({"choices":[{"finish_reason":"length","message":{"content":"{}"}}]}),
            json!({"choices":[{"finish_reason":false,"message":{"content":"{}"}}]}),
            json!({"choices":[{"finish_reason":null,"message":{"content":"{}"}}]}),
            json!({"choices":[{"finish_reason":"stop","message":{"content":"{}","refusal":"declined"}}]}),
            json!({"error":{"message":"failed"},"choices":[{"finish_reason":"stop","message":{"content":"{}"}}]}),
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
        for sep in ["\r\n", "\r", "\n"] {
            assert_eq!(
                layout(&["1. 标题", "", "• 正文", ""].join(sep)),
                layout("1. 标题\n\n• 正文\n")
            );
        }
        assert_ne!(layout("1. 标题"), layout("- 标题"));
        assert_eq!(layout("1. 标题"), layout("32. 旧闻"));
        assert_eq!(layout("• 旧闻"), "• □");
        assert_eq!(layout("  72. 标题\n- 地名"), "  #. □\n- □");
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
    #[tokio::test]
    async fn offline_editions_and_rejected_responses() -> Result<()> {
        use tokio::io::{AsyncWriteExt, BufReader};
        // The listener accepts exactly the supplied responses. Unexpected requests must fail.
        async fn simulate(s: Settings, responses: Vec<(u16, String)>) -> Result<Result<Edition>> {
            let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
            let client = loopback(listener.local_addr()?)?;
            let at = "2026-12-28T00:00:00Z".parse()?;
            let count = responses.len();
            let expected = s.template.clone();
            let server = async {
                for (i, (status, body)) in responses.into_iter().enumerate() {
                    let (stream, _) = listener.accept().await?;
                    let mut reader = BufReader::new(stream);
                    let (head, input) = request(&mut reader).await?;
                    if i > 0 {
                        let body: Value = serde_json::from_str(&input)?;
                        let data: Value =
                            serde_json::from_str(body["messages"][1]["content"].as_str().unwrap())?;
                        assert!(
                            !input.contains("昨日旧闻")
                                && !input.contains("99999")
                                && !input.contains("old.invalid")
                        );
                        assert_eq!(data["template"]["instructions"], expected.instructions);
                        assert_eq!(data["template"]["reference"], layout(&expected.reference));
                        if !expected.reference.is_empty() {
                            let style = data["template"]["reference"].as_str().unwrap();
                            assert!(
                                style.contains("\n#. ")
                                    && style.contains("\n- ")
                                    && !style.contains("76")
                            );
                        }
                        assert!(body["tools"].is_null());
                    }
                    assert!(head.starts_with(if i == 0 {
                        "POST /news "
                    } else {
                        "POST /chat/completions "
                    }));
                    let reply=format!("HTTP/1.1 {status} Simulated\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",body.len());
                    reader.get_mut().write_all(reply.as_bytes()).await?;
                }
                Ok::<_, anyhow::Error>(())
            };
            let mut grants = 0;
            let mut gate = || {
                grants += 1;
                allowed()
            };
            let run = produce_with(
                client,
                s,
                || at,
                "2026-12-28".parse()?,
                HashSet::new(),
                None,
                &mut gate,
            );
            let (done, result) =
                tokio::time::timeout(Timeout::from_secs(8), async { tokio::join!(server, run) })
                    .await?;
            done?;
            assert_eq!(grants, count);
            assert_eq!(
                listener.into_std()?.accept().unwrap_err().kind(),
                std::io::ErrorKind::WouldBlock
            );
            Ok(result)
        }
        let data = [
            (
                "夜间公交延长运营",
                "周五起，河岸线末班车延至 23 时。",
                "城市交通报",
            ),
            (
                "图书馆开放声音档案",
                "首批上线 36 段街巷录音，可按年代检索。",
                "公共文化周刊",
            ),
            (
                "方言识别增加离线模式",
                "新版语音模型可在手机上完成转写，暂不支持多人对话。",
                "语言技术报",
            ),
            (
                "开源模型发布能耗评测",
                "评测同时报告每次推理的耗电量和响应时间。",
                "计算观察",
            ),
        ];
        let rows:Vec<_>=data.iter().enumerate().map(|(i,(title,summary,source))|json!({
        "id":format!("r{i}"),"title":title,"summary":summary,"author_name":format!("模拟{source}"),
        "url":format!("https://news.example.invalid/20261228/{i}"),"publish_date":"2026-12-28 07:30:00"
    })).collect();
        let feed = json!({"error_code":0,"result":{"list":rows}}).to_string();
        let answer = |selection: Value| {
            json!({"choices":[{"finish_reason":"stop","message":{"content":selection.to_string()}}]}).to_string()
        };
        let bus = "河岸线从周五起延长运营，末班车改为 23 时。";
        let library = "可按年代查找首批 36 段街巷录音。";
        let standard = json!({"numbered":true,"items":[{"id":"c1","summary":bus},{"id":"c2","summary":library}]});
        let mut samples = Vec::new();
        for (name, patch, selection, ids) in [
            (
                "综合",
                json!({"template":{"title":"综合新闻","instructions":"按顺序编号，逐条标源。"}}),
                standard.clone(),
                [0, 1],
            ),
            (
                "AI",
                json!({"category":"ai","preference":"关注端侧与推理成本","limit":2,"template":{"title":"AI 简报","instructions":"分组，来源集中放到最后。"}}),
                json!({"footer":true,"items":[{"id":"c3","section":"端侧应用","bullet":"◆","summary":"手机可离线转写方言，暂不支持多人对话。"},{"id":"c4","section":"推理成本","bullet":"◆","summary":"评测同时列出单次推理耗电量与响应时间。"}]}),
                [2, 3],
            ),
            (
                "同批换模板",
                json!({"template":{"title":"城市速读","instructions":"按栏目分组，摘要同行，分隔线，统一标源。"}}),
                json!({"footer":true,"separator":"──","items":[{"id":"c1","section":"出行","summary":bus,"inline":true},{"id":"c2","section":"文化","summary":library,"inline":true}]}),
                [0, 1],
            ),
            (
                "反馈后",
                json!({"template":{"title":"城市速读","reference":"昨日旧闻 99999\n76. 旧闻 https://old.invalid\n- 标题","instructions":"文化放前面，用圆点，标题清楚就不加摘要，来源放每条下面。"}}),
                json!({"items":[{"id":"c2","bullet":"•"},{"id":"c1","bullet":"•","summary":bus}]}),
                [1, 0],
            ),
        ] {
            let settings = Settings::default().changed(&patch)?;
            let edition = simulate(
                settings,
                vec![(200, feed.clone()), (200, answer(selection))],
            )
            .await??;
            for (i, (title, _, source)) in data.iter().enumerate() {
                let attribution = format!("模拟{source} https://news.example.invalid/20261228/{i}");
                assert_eq!(edition.text.contains(title), ids.contains(&i));
                assert_eq!(edition.text.contains(&attribution), ids.contains(&i));
            }
            assert!(
                edition.text.find(data[ids[0]].0).unwrap()
                    < edition.text.find(data[ids[1]].0).unwrap()
            );
            println!("--- SAMPLE {name} ---\n{}\n--- END ---", edition.text);
            samples.push(edition.text);
        }
        assert!(samples[0].contains("1. 夜间公交") && samples[0].contains(bus));
        assert!(samples[1].contains("暂不支持多人对话") && samples[1].contains("\n\n来源\n[1]"));
        assert!(
            samples[2].contains("──") && samples[2].contains(" — ") && samples[2].contains(bus)
        );
        assert!(
            samples[3].contains("• 图书馆开放声音档案\n来源：") && !samples[3].contains("99999")
        );
        let dupe = json!({"error_code":0,"result":{"list":[rows[0],rows[0]]}}).to_string();
        let single = simulate(
            Settings::default(),
            vec![
                (200, dupe.clone()),
                (200, answer(json!({"items":[{"id":"c1"}]}))),
            ],
        )
        .await??;
        assert_eq!(single.text.matches("来源：").count(), 1);
        assert!(!single.text.contains("23 时"));
        println!(
            "--- SAMPLE 供稿不足及重复 ---\n{}\n--- END ---",
            single.text
        );
        for (selection, reason) in [
            (json!({"items":[]}), "news_editor_empty"),
            (standard, "news_editor_invalid"),
        ] {
            let error = simulate(
                Settings::default(),
                vec![(200, dupe.clone()), (200, answer(selection))],
            )
            .await?
            .unwrap_err();
            assert_eq!(error.to_string(), reason);
        }
        for (status, body, reason) in [
            (503, feed.as_str(), "news_source_failed"),
            (
                200,
                r#"{"error_code":1,"result":{"list":[]}}"#,
                "news_source_failed",
            ),
            (
                200,
                r#"{"error_code":0,"error_code":0,"result":{"list":[]}}"#,
                "news_source_failed",
            ),
            (
                200,
                r#"{"error_code":0,"result":{"list":{}}}"#,
                "news_source_failed",
            ),
            (
                200,
                r#"{"error_code":0,"result":{"list":[]}}"#,
                "news_no_valid_candidates",
            ),
        ] {
            let error = simulate(Settings::default(), vec![(status, body.into())])
                .await?
                .unwrap_err();
            assert_eq!(error.to_string(), reason);
        }
        Ok(())
    }
}
