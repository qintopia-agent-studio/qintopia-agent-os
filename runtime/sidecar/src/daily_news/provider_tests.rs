use super::*;
use crate::local_http::respond;
use tokio::io::BufReader;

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

fn empty_history<'a>() -> History<'a> {
    History {
        scope: Scope {
            tenant: "sim-tenant",
            group: "sim-group",
            plan: "sim-plan",
        },
        records: &[],
    }
}

// Isolated round trip fixture. Real consumers share one Supply across plans.
async fn produce_with(
    client: Client,
    s: Settings,
    clock: impl FnOnce() -> DateTime<Utc>,
    day: NaiveDate,
    history: Option<History<'_>>,
    preview_chars: Option<usize>,
    gate: &mut impl RequestGate,
) -> Result<Edition> {
    s.validate()?;
    let history = history.unwrap_or_else(empty_history);
    let access = SupplyScope {
        tenant: history.scope.tenant,
        grant: "sim-grant",
        day,
    };
    let (supply, client) = Supply::collect(access, client, preview_chars.is_some(), gate).await?;
    supply
        .for_plan(access, history)?
        .compose(client, s, clock(), preview_chars, gate)
        .await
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
            None,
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
            move |check| {
                editor.edit(
                    &Settings::default(),
                    "2026-12-26".parse()?,
                    &mut [],
                    None,
                    Some(3500),
                    check,
                )
            },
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
            move |check| late.fetch(false, check)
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
    ensure!(length <= 512 * 1024, "unexpected request size");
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
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
    let client = loopback(listener.local_addr()?)?;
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
                let result = client.fetch(false, &|| {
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
    assert_eq!(data, "key=sim-supplier&page_size=20&page=1");
    if cancel {
        caller.abort();
    }
    // Complete page one after cancellation or before receiving an expired grant.
    if cancel {
        assert!(caller.await.unwrap_err().is_cancelled());
    }
    let page = json!({"error_code":0,"result":{"list":vec![json!({});20]}}).to_string();
    respond(
        stream.get_mut(),
        200,
        "application/json",
        page.as_bytes(),
        None,
    )
    .await?;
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

const EXPECTED_PAGES: [&str; 8] = [
    "1",
    "2",
    "3",
    "1&type=hot",
    "2&type=hot",
    "1&type=money",
    "1&type=tech",
    "2&type=tech",
];

async fn round_trip(preview: Option<usize>) -> Result<()> {
    let pages = 8;
    let short = preview == Some(84);
    let idn = preview == Some(6000);
    let link = if idn {
        "https://新闻.中国/公告"
    } else {
        "https://example.invalid/n"
    };
    let summary = if idn {
        "本期包含 3 个案例。原文见 新闻.中国/公告。"
    } else {
        "本期包含 3 个案例。原文见 EXAMPLE.invalid/公告/42，参考 other.invalid/93。"
    };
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
                assert_eq!(data,format!("key=sim-supplier&page_size=20&page={}", EXPECTED_PAGES[stage-1]));
                if stage == pages { clock.set(start + Duration::seconds(2)); }
                let article=json!({"id":"sim","title":"模拟大模型应用发布 example.invalid/n",
                    "url":link,"publish_date":"2026-12-26 08:00:01",
                    "author_name":"模拟编辑部","chat_id":"sim-group","admin":"sim-actor","summary":summary});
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
                assert!(!data.contains("sim-supplier") && !data.contains(link) && !data.contains("sim-editor"));
                let payload:Value=serde_json::from_str(&data)?;
                assert_eq!(payload["model"],"fixture");
                assert!(payload["tools"].is_null());
                let fields:Value=serde_json::from_str(payload["messages"][1]["content"].as_str().unwrap())?;
                assert_eq!(fields["budget"],if short {84} else if preview==Some(3500){3500}else{4000});
                assert_eq!(fields, json!({"date":"12月26日","weekday":"星期六","previous":null,"budget":fields["budget"],"category":"ai","preference":"","exclude":[],"limit":15,
                    "template":Settings::default().template,
                    "exclusive":[["c1","c2"]],
                    "candidates":[{"id":"c1","title":"模拟大模型应用发布 example.invalid/n","summary":summary,
                        "source":"模拟编辑部","published":"2026-12-26T00:00:01Z"},
                    {"id":"c2","title":"模拟小模型应用发布","summary":"本期包含 3 个案例。原文另见 mirror.example.invalid，涉及 Node.js。","source":"模拟编辑部","published":"2026-12-26T00:00:01Z"}]}));
                assert!(!data.contains("sim-group") && !data.contains("sim-actor"));
                assert_eq!(fields["candidates"][0]["id"],"c1");
                assert_eq!(fields["limit"],15);
                let story=if short{"模拟大模型应用发布"}else{"本次发布涵盖 3 个案例。"};
                let reply=json!({"text":format!("每日新闻 · 12月26日 星期六\n{story}\n来源：模拟编辑部\n🌸 秦托邦 · 二花编辑"),"references":[{"id":"c1","line":2}]});
                json!({"choices":[{"finish_reason":"stop","message":{"content":reply.to_string()}}]})
            }.to_string();
            respond(
                stream.get_mut(),
                200,
                "application/json",
                response.as_bytes(),
                None,
            )
            .await?;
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
        None,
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
    assert_eq!(edition.origins[0].link, link);
    assert_eq!(
        edition.origins[0].title,
        "模拟大模型应用发布 example.invalid/n"
    );
    assert!(edition.text.contains("来源：模拟编辑部") && !edition.text.contains("example.invalid"));
    assert_eq!(edition.text.contains("模拟大模型应用发布"), short);
    assert!(edition.text.chars().count() <= preview.unwrap_or(4000).min(4000));
    for bad in [
        json!({"choices":[{"message":{"content":"{}"}}]}),
        json!({"choices":[{"finish_reason":"stop","message":{"content":"{\"text\":\"\",\"text\":\"\"}"}}]}),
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
        form_body("sim&key", "all", 1).as_str(),
        "key=sim%26key&page_size=20&page=1"
    );
    let ai = s.changed(&json!({"category":"ai","preference":"模型应用"}))?;
    assert_eq!(
        form_body("sim", "tech", 2).as_str(),
        "key=sim&page_size=20&page=2&type=tech"
    );
    let custom = ai.changed(&json!({"feed":"money"}))?;
    assert!(form_body("sim", &custom.feed, 1).ends_with("&type=money"));
    let public = json!({"providers":CATALOG,"plan":custom}).to_string();
    assert!(!public.contains("https://") && !public.contains("JUHE_KEY"));
    Ok(())
}
#[tokio::test]
async fn offline_editions_and_rejected_responses() -> Result<()> {
    // The listener accepts exactly the supplied responses. Unexpected requests must fail.
    async fn simulate(s: Settings, responses: Vec<(u16, String)>) -> Result<Result<Edition>> {
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
        let client = loopback(listener.local_addr()?)?;
        let at = "2026-12-28T00:00:00Z".parse()?;
        let mut responses = responses;
        let pages = if responses.len() == 2
            || responses[0].1 == r#"{"error_code":0,"result":{"list":[]}}"# {
            responses.splice(
                1..1,
                vec![(200, r#"{"error_code":0,"result":{"list":[]}}"#.into()); 7],
            );
            8
        } else {
            1
        };
        let count = responses.len();
        let expected = s.template.clone();
        let server = async {
            for (i, (status, body)) in responses.into_iter().enumerate() {
                let (stream, _) = listener.accept().await?;
                let mut reader = BufReader::new(stream);
                let (head, input) = request(&mut reader).await?;
                if i >= pages {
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
                assert!(head.starts_with(if i < pages {
                    "POST /news "
                } else {
                    "POST /chat/completions "
                }));
                respond(
                    reader.get_mut(),
                    status,
                    "application/json",
                    body.as_bytes(),
                    None,
                )
                .await?;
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
            None,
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
        json!({"choices":[{"finish_reason":"stop","message":{"content":selection.to_string()}}]})
            .to_string()
    };
    let bus = "河岸线从周五起延长运营，末班车改为 23 时。";
    let library = "可按年代查找首批 36 段街巷录音。";
    let standard = json!({"text":format!("综合新闻 · 12月28日 星期一\n1. 夜间公交延长运营\n{bus}\n来源：模拟城市交通报\n\n2. 图书馆开放声音档案\n{library}\n来源：模拟公共文化周刊\n🌸 秦托邦 · 二花编辑"),"references":[{"id":"c1","line":2,"end":3},{"id":"c2","line":6,"end":7}]});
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
            json!({"text":"AI 简报｜12月28日 星期一\n端侧应用\n◆ 方言识别增加离线模式\n手机可离线转写方言，暂不支持多人对话。\n\n推理成本\n◆ 开源模型发布能耗评测\n评测同时列出单次推理耗电量与响应时间。\n\n来源：模拟语言技术报 / 模拟计算观察\n🌸 秦托邦 · 二花编辑","references":[{"id":"c3","line":2,"end":4},{"id":"c4","line":6,"end":8}]}),
            [2, 3],
        ),
        (
            "同批换模板",
            json!({"template":{"title":"城市速读","instructions":"按栏目分组，摘要同行，分隔线，统一标源。"}}),
            json!({"text":format!("城市速读 · 12月28日 星期一\n出行\n夜间公交延长运营 — {bus}\n──\n文化\n图书馆开放声音档案 — {library}\n来源：模拟城市交通报、模拟公共文化周刊\n🌸 秦托邦 · 二花编辑"),"references":[{"id":"c1","line":2,"end":3},{"id":"c2","line":4,"end":6}]}),
            [0, 1],
        ),
        (
            "反馈后",
            json!({"template":{"title":"城市速读","reference":"昨日旧闻 99999\n76. 旧闻 https://old.invalid\n- 标题","instructions":"文化放前面，用圆点，标题清楚就不加摘要，来源放每条下面。"}}),
            json!({"text":format!("城市速读｜12月28日 星期一\n• 图书馆开放声音档案\n来源：模拟公共文化周刊\n\n• 夜间公交延长运营\n{bus}\n来源：模拟城市交通报\n🌸 秦托邦 · 二花编辑"),"references":[{"id":"c2","line":2},{"id":"c1","line":5,"end":6}]}),
            [1, 0],
        ),
    ] {
        let settings = Settings::default().changed(&patch)?;
        let original = selection["text"].clone();
        let edition = simulate(
            settings,
            vec![(200, feed.clone()), (200, answer(selection))],
        )
        .await??;
        assert_eq!(edition.text, original);
        for (i, (title, _, source)) in data.iter().enumerate() {
            let attribution = format!("模拟{source}");
            assert_eq!(
                edition.origins.iter().any(|o| o.title == *title
                    && o.source == attribution
                    && o.link == format!("https://news.example.invalid/20261228/{i}")),
                ids.contains(&i)
            );
            assert!(!edition.text.contains("https://"));
            assert_eq!(edition.text.contains(title), ids.contains(&i));
            assert_eq!(edition.text.contains(&attribution), ids.contains(&i));
        }
        assert!(
            edition.text.find(data[ids[0]].0).unwrap() < edition.text.find(data[ids[1]].0).unwrap()
        );
        println!("--- SAMPLE {name} ---\n{}\n--- END ---", edition.text);
        samples.push(edition.text);
    }
    assert!(samples[0].contains("1. 夜间公交") && samples[0].contains(bus));
    assert!(samples[1].contains("暂不支持多人对话") && samples[1].contains("\n\n来源："));
    assert!(samples[2].contains("──") && samples[2].contains(" — ") && samples[2].contains(bus));
    assert!(samples[3].contains("• 图书馆开放声音档案\n来源：") && !samples[3].contains("99999"));
    let mut swapped = standard.clone();
    swapped["text"] = json!(samples[0].replace("模拟城市交通报", "模拟公共文化周刊"));
    let displayed = swapped["text"].clone();
    let edition = simulate(
        Settings::default().changed(&json!({"template":{"title":"综合新闻"}}))?,
        vec![(200, feed.clone()), (200, answer(swapped))],
    )
    .await??;
    assert_eq!(edition.text, displayed);
    assert_eq!(edition.origins[0].source, "模拟城市交通报");
    assert_eq!(edition.origins[1].source, "模拟公共文化周刊");
    assert_eq!(edition.origins[0].link, rows[0]["url"]);
    let dupe = json!({"error_code":0,"result":{"list":[rows[0],rows[0]]}}).to_string();
    let text = "新".repeat(4000);
    let copy = json!({"text":text,"references":[{"id":"c1","line":1}]});
    let escaped = copy.to_string().replace('新', r"\u65b0");
    assert!(escaped.len() > 16 * 1024);
    let wire =
        json!({"choices":[{"finish_reason":"stop","message":{"content":escaped}}]}).to_string();
    for body in [answer(copy), wire] {
        let edition =
            simulate(Settings::default(), vec![(200, dupe.clone()), (200, body)]).await??;
        assert_eq!(edition.text, text);
    }
    let mut oversized = answer(json!({"text":"新闻","references":[]})).into_bytes();
    oversized.resize(64 * 1024 + 1, b' ');
    assert!(parse_edit(&oversized).is_err());
    let single = simulate(
        Settings::default(),
        vec![
            (200, dupe.clone()),
            (200, answer(json!({"text":"每日新闻 · 12月28日 星期一\n夜间公交延长运营\n来源：模拟城市交通报\n🌸 秦托邦 · 二花编辑","references":[{"id":"c1","line":2}]}))),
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
        (json!({"text":"","references":[]}), "news_editor_empty"),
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
// One simulated editor response per invocation. Read the actual request.
async fn dialogue(
    listener: &tokio::net::TcpListener,
    feed: Option<&[Value]>,
    selection: Value,
) -> Result<Value> {
    let mut responses = Vec::new();
    if let Some(rows) = feed {
        assert!(rows.len() <= 160);
        for page in 0..8 {
            let start = (page * 20).min(rows.len());
            let end = (start + 20).min(rows.len());
            responses.push(json!({"error_code":0,"result":{"list":&rows[start..end]}}));
        }
    }
    responses.push(
        json!({"choices":[{"finish_reason":"stop","message":{"content":selection.to_string()}}]}),
    );
    for reply in responses {
        let (stream, _) = listener.accept().await?;
        let mut io = BufReader::new(stream);
        let (header, body) = request(&mut io).await?;
        respond(
            io.get_mut(),
            200,
            "application/json",
            reply.to_string().as_bytes(),
            None,
        )
        .await?;
        if reply.get("choices").is_some() {
            assert!(header.starts_with("POST /chat/completions "));
            let input: Value = serde_json::from_str(&body)?;
            return Ok(serde_json::from_str(
                input["messages"][1]["content"].as_str().unwrap(),
            )?);
        }
        assert!(header.starts_with("POST /news "));
    }
    unreachable!()
}

fn one(id: &str, body: &str) -> Value {
    json!({"text":format!("每日新闻｜12月28日 星期一\n{body}\n来源：模拟资讯\n🌸 秦托邦 · 二花编辑"),"references":[{"id":id,"line":2}]})
}

fn story(i: usize, title: &str, summary: &str) -> Value {
    json!({"id":format!("test{i}"),"title":title,"summary":summary,
        "author_name":"模拟资讯","url":format!("https://news.example.invalid/s/{i}"),
        "publish_date":"2026-12-28 07:20:00"})
}

#[tokio::test]
async fn full_pages_keep_all_titles_in_one_bounded_edit() -> Result<()> {
    let now: DateTime<Utc> = "2026-12-28T00:00:00Z".parse()?;
    let rows: Vec<_> = (1..=160)
        .map(|i| {
            let mut row = story(
                i,
                &format!("第{i}项公告"),
                &format!("{}，共 98765 份。", "文".repeat(1200)),
            );
            if i == 160 {
                row["publish_date"] = json!("2026-12-28 06:00:00");
            }
            row
        })
        .collect();
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
    for (category, title_only) in [("general", false), ("ai", false), ("ai", true)] {
        let settings = Settings::default().changed(&json!({"category":category}))?;
        let selection = if title_only {
            one("c160", "第160项公告")
        } else {
            json!({"text":"每日新闻｜12月28日 星期一\n第160项公告\n共 98765 份。\n来源：模拟资讯\n🌸 秦托邦 · 二花编辑","references":[{"id":"c160","line":2},{"id":"c1","line":3}]})
        };
        let mut calls = 0;
        let mut gate = || {
            calls += 1;
            allowed()
        };
        let run = produce_with(
            loopback(listener.local_addr()?)?,
            settings,
            || now,
            now.date_naive(),
            None,
            None,
            &mut gate,
        );
        let (received, edition) = tokio::time::timeout(Timeout::from_secs(8), async {
            tokio::try_join!(dialogue(&listener, Some(&rows), selection), run)
        })
        .await??;
        assert_eq!(calls, 9);
        let candidates = received["candidates"].as_array().unwrap();
        assert_eq!(candidates.len(), 160);
        assert_eq!(candidates[0]["summary"], rows[0]["summary"]);
        assert_eq!(candidates[159]["summary"], "");
        for (index, (view, row)) in candidates.iter().zip(&rows).enumerate() {
            assert_eq!(view["title"], row["title"]);
            assert_eq!(view["id"], format!("c{}", index + 1));
            assert!(view["summary"] == row["summary"] || view["summary"] == "");
        }
        assert!(!candidates[159].to_string().contains("98765"));
        assert_eq!(
            edition.oldest,
            "2026-12-27T22:00:00Z".parse::<DateTime<Utc>>()?
        );
        assert_eq!(edition.origins[0].link, rows[159]["url"]);
        assert_eq!(edition.origins[0].published, edition.oldest);
        assert!(edition.text.contains("第160项公告"));
        assert_eq!(edition.text.contains("共 98765 份。"), !title_only);
    }
    Ok(())
}

#[tokio::test]
async fn shared_supply_two_editions_and_revision() -> Result<()> {
    let now: DateTime<Utc> = "2027-01-01T11:35:34Z".parse()?;
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
    let addr = listener.local_addr()?;
    let access = SupplyScope {
        tenant: "sim-tenant",
        grant: "sim-provider-account",
        day: now.date_naive(),
    };
    // Simulate the observed counts, not the provider's real articles.
    let server = async {
        for (page, suffix) in EXPECTED_PAGES.iter().enumerate() {
            let (stream, _) = listener.accept().await?;
            let mut io = BufReader::new(stream);
            let (header, body) = request(&mut io).await?;
            assert!(header.starts_with("POST /news "));
            assert_eq!(body, format!("key=sim-supplier&page_size=20&page={suffix}"));
            let rows = (page * 20..page * 20 + 20)
                .map(|i| {
                    let (id, date) = match i {
                        0..=108 => (i % 63, "2026-12-31 19:35:34"),
                        109..=135 => (i, "2026-12-30 19:35:34"),
                        _ => (i, "2026-12-30 19:35:33"),
                    };
                    let mut row = match id {
                        0 => story(id, "城市图书馆延长开放时间", "周五闭馆时间延至 21 时。"),
                        1 => story(id, "河岸步道开放", "北段本周开放。"),
                        2 => story(id, "夜班公交加密", "周末增开夜班车。"),
                        109 => story(id, "语音模型新增离线功能", "手机断网也可转写方言。"),
                        _ => story(id, &format!("模拟报道第 {id} 条"), "本周公布。"),
                    };
                    if id == 2 {
                        row["author_name"] = json!("模拟交通报");
                    }
                    row["publish_date"] = json!(date);
                    row
                })
                .collect::<Vec<_>>();
            let response = json!({"error_code":0,"result":{"list":rows}}).to_string();
            respond(
                io.get_mut(),
                200,
                "application/json",
                response.as_bytes(),
                None,
            )
            .await?;
        }
        Ok::<_, anyhow::Error>(())
    };
    let mut requests = 0;
    let mut gate = || {
        requests += 1;
        allowed()
    };
    let fetch = Supply::collect(access, loopback(addr)?, false, &mut gate);
    let (_, (supply, client)) = tokio::try_join!(server, fetch)?;
    assert_eq!(supply.rows.len(), 160);
    for wrong in [
        SupplyScope {
            grant: "other",
            ..access
        },
        SupplyScope {
            tenant: "other",
            ..access
        },
        SupplyScope {
            day: access.day.succ_opt().unwrap(),
            ..access
        },
    ] {
        assert!(supply.for_plan(wrong, empty_history()).is_err());
    }
    let mut foreign = empty_history();
    foreign.scope.tenant = "other";
    assert!(supply.for_plan(access, foreign).is_err());
    let general = supply.for_plan(access, empty_history())?;
    let mut history = empty_history();
    history.scope.group = "ai-group";
    history.scope.plan = "ai-plan";
    let ai = supply.for_plan(access, history)?;
    let settings = Settings::default().changed(&json!({"template":{"title":"综合新闻"}}))?;
    let selection = json!({"text":"综合新闻 · 01月01日 星期五\n1. 城市图书馆周五闭馆时间延至 21 时。\n\n2. 河岸步道北段本周开放。\n\n3. 周末增开夜班车。\n\n来源：模拟资讯 / 模拟交通报\n🌸 秦托邦 · 二花编辑","references":[{"id":"c1","line":2},{"id":"c2","line":4},{"id":"c3","line":6}]});
    let (input, edition) = tokio::try_join!(
        dialogue(&listener, None, selection),
        general.compose(client, settings.clone(), now, None, &mut gate)
    )?;
    assert_eq!(input["candidates"].as_array().unwrap().len(), 63);
    assert_eq!(input["limit"], 15);
    assert!(!input.to_string().contains("语音模型"));
    assert_eq!(edition.text,"综合新闻 · 01月01日 星期五\n1. 城市图书馆周五闭馆时间延至 21 时。\n\n2. 河岸步道北段本周开放。\n\n3. 周末增开夜班车。\n\n来源：模拟资讯 / 模拟交通报\n🌸 秦托邦 · 二花编辑");
    assert_eq!(edition.origins.len(), 3);
    for (i, origin) in edition.origins.iter().enumerate() {
        let raw = &supply.rows[i];
        assert_eq!(origin.title, raw["title"]);
        assert_eq!(origin.source, raw["author_name"]);
        assert_eq!(origin.link, raw["url"]);
    }
    println!("--- SHARED GENERAL ---\n{}", edition.text);
    let ai_settings = settings.changed(&json!({"category":"ai","template":{"title":"AI 新闻"}}))?;
    let pick = json!({"text":"AI 新闻 · 01月01日 星期五\n1. 手机断网也可用语音模型转写方言。\n\n来源：模拟资讯\n🌸 秦托邦 · 二花编辑","references":[{"id":"c64","line":2}]});
    let (input, edition) = tokio::try_join!(
        dialogue(&listener, None, pick),
        ai.compose(loopback(addr)?, ai_settings.clone(), now, None, &mut gate)
    )?;
    assert_eq!(input["candidates"].as_array().unwrap().len(), 90);
    assert_eq!(input["candidates"][63]["title"], "语音模型新增离线功能");
    assert_eq!(
        edition.origins[0].link,
        "https://news.example.invalid/s/109"
    );
    assert_eq!(edition.text,"AI 新闻 · 01月01日 星期五\n1. 手机断网也可用语音模型转写方言。\n\n来源：模拟资讯\n🌸 秦托邦 · 二花编辑");
    println!("--- SHARED AI ---\n{}", edition.text);
    let patch = json!({"limit":8,"template":{"instructions":"改成圆点，保留一句话。"}});
    let revised = json!({"text":"AI 新闻 · 01月01日 星期五\n• 手机断网也可用语音模型转写方言。\n\n来源：模拟资讯\n🌸 秦托邦 · 二花编辑","references":[{"id":"c64","line":2}]});
    let (again, (draft, new)) = tokio::try_join!(
        dialogue(&listener, None, revised),
        ai.preview(loopback(addr)?, &ai_settings, &patch, now, 3500, &mut gate)
    )?;
    assert_eq!(again["candidates"], input["candidates"]);
    assert_eq!(draft.limit, 8);
    assert_eq!(ai_settings.limit, 15);
    assert_eq!(new.text, edition.text.replace("1. ", "• "));
    assert_eq!(requests, 11); // Eight pages and three independent edits.
    let mut revoked = || -> Result<RequestEnd> { anyhow::bail!("news_authorization_revoked") };
    assert_eq!(
        ai.compose(loopback(addr)?, ai_settings, now, None, &mut revoked)
            .await
            .unwrap_err()
            .to_string(),
        "news_authorization_revoked"
    );
    assert_eq!(
        listener.into_std()?.accept().unwrap_err().kind(),
        std::io::ErrorKind::WouldBlock
    );
    Ok(())
}

#[tokio::test]
async fn last_confirmed_issue_is_context_only() -> Result<()> {
    let now: DateTime<Utc> = "2026-12-28T00:00:00Z".parse()?;
    let friday = now - Duration::days(3);
    let settings = Settings::default();
    let past = |title: &str| -> Result<Edition> {
        let mut row = story(1, title, "仅限成人，共 76 个名额。");
        row["publish_date"] = json!("2026-12-25 07:20:00");
        let choices = editor::select(
            &[row],
            &settings,
            friday,
            friday.date_naive(),
            &Default::default(),
        )?;
        editor::verify(
            None,
            &settings,
            friday.date_naive(),
            &choices,
            json!({"text":"每日新闻｜12月25日 星期五\n仅成人可预约，共 76 个名额。\n来源：模拟资讯\n🌸 秦托邦 · 二花编辑","references":[{"id":"c1","line":2}]}),
        )
    };
    let last = past("图书馆开放预约")?;
    let hidden = past("不得带入的试稿")?;
    let scope = Scope {
        tenant: "sim-tenant",
        group: "sim-group",
        plan: "sim-plan",
    };
    let unrelated = |scope| Publication {
        scope,
        confirmed_at: Some(friday + Duration::days(1)),
        edition: &hidden,
    };
    let records = [
        Publication {
            scope,
            confirmed_at: Some(friday),
            edition: &last,
        },
        Publication {
            scope,
            confirmed_at: Some(friday - Duration::days(1)),
            edition: &hidden,
        },
        unrelated(Scope {
            tenant: "other",
            ..scope
        }),
        unrelated(Scope {
            group: "other",
            ..scope
        }),
        unrelated(Scope {
            plan: "other",
            ..scope
        }),
        Publication {
            scope,
            confirmed_at: None,
            edition: &hidden,
        },
        Publication {
            scope,
            confirmed_at: Some(now + Duration::minutes(1)),
            edition: &hidden,
        },
    ];
    assert!(History {
        scope,
        records: &records[2..]
    }
    .latest(now)
    .is_none());
    let rows = [
        story(1, "图书馆开放预约", "仅限成人，共 76 个名额。"),
        story(2, "市图书馆推出预约服务", "成年人可预约。"),
        story(1, "预约扩大范围", "本周起青少年也可以预约。"),
    ];
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
    let mut calls = 0;
    let mut gate = || {
        calls += 1;
        allowed()
    };
    let selection = one("c2", "青少年本周起也可以预约。");
    let run = produce_with(
        loopback(listener.local_addr()?)?,
        settings.clone(),
        || now,
        now.date_naive(),
        Some(History {
            scope,
            records: &records,
        }),
        None,
        &mut gate,
    );
    let (sent, edition) = tokio::try_join!(dialogue(&listener, Some(&rows), selection), run)?;
    assert_eq!(calls, 9);
    assert_eq!(
        sent["previous"],
        json!({"day":"2026-12-25","items":[{"title":"图书馆开放预约","text":"仅成人可预约，共 76 个名额。"}]})
    );
    assert_eq!(sent["candidates"].as_array().unwrap().len(), 2);
    assert_eq!(sent["candidates"][0]["title"], rows[1]["title"]);
    assert_eq!(sent["candidates"][1]["title"], rows[2]["title"]);
    let text = sent.to_string();
    for secret in [
        "sim-plan",
        "sim-tenant",
        "sim-group",
        "不得带入",
        "example.invalid",
    ] {
        assert!(!text.contains(secret));
    }
    assert!(edition.text.contains("青少年本周起也可以预约。") && !edition.text.contains("76"));
    assert_eq!(sent["candidates"][1]["source"], "模拟资讯");
    assert!(!sent["previous"].to_string().contains("模拟资讯"));
    assert_eq!(edition.comparison.items.len(), 1);
    let c = editor::select(
        &rows,
        &settings,
        now,
        now.date_naive(),
        &last.keys.iter().cloned().collect(),
    )?;
    assert!(!sent["candidates"].to_string().contains("76"));
    assert!(editor::verify(
        None,
        &settings,
        now.date_naive(),
        &c,
        one("previous:1", "仅限成人")
    )
    .is_err());
    Ok(())
}

#[tokio::test]
async fn preview_rounds_keep_saved_settings_separate() -> Result<()> {
    let now: DateTime<Utc> = "2026-12-28T00:00:00Z".parse()?;
    let rows: Vec<_> = [
        (
            "手机方言转写新增离线模式",
            "断网时也能转文字，暂不支持多人对话。",
        ),
        (
            "代码助手开放本地索引",
            "索引保存在开发者电脑上，可按项目关闭。",
        ),
        (
            "文档问答增加原页定位",
            "点击引文即可查看对应页，扫描件暂不支持。",
        ),
        ("视频编辑器支持按说话人检索片段", ""),
        ("市图书馆试用语音检索地方志", ""),
        ("博物馆为听障观众试行实时字幕", ""),
        ("开源小模型公布端侧能耗评测", ""),
        ("高校开放古籍手写字识别样本", ""),
        ("离线翻译工具开始测试术语表", ""),
        ("公共数据问答新增可追溯引文", ""),
        ("本地模型增加低功耗选项", ""),
        ("开源社区公布多语种评测集", ""),
    ]
    .into_iter()
    .enumerate()
    .map(|(i, (title, summary))| story(i + 1, title, summary))
    .collect();
    let summaries = [
        "断网也能转写，暂不支持多人对话。",
        "索引留在本机，可按项目关闭。",
        "点引文可查看原页，暂不支持扫描件。",
    ];
    let batch = Batch {
        rows: &rows,
        day: now.date_naive(),
        history: empty_history(),
    };
    let saved = Settings::default().changed(&json!({"category":"ai"}))?;
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
    let mut draft = saved.clone();
    let mut confirmed = None;
    let mut original = None;
    let mut calls = 0;
    let mut gate = || {
        calls += 1;
        allowed()
    };
    for (round,(patch,limit)) in [
        (json!({"limit":12,"preference":"工具优先","template":{"title":"AI 早间版"}}),12),
        (json!({"template":{"title":"早上好，今天看看 AI","instructions":"朋友般问候，圆点、无编号，短摘要。"}}),12),
        (json!({"limit":8,"template":{"instructions":"朋友般问候，圆点、无编号，仅前三条写短摘要。"}}),8),
        (json!({"limit":5}),5)
    ].into_iter().enumerate(){
        let mut lines=vec![format!("{}｜12月28日 星期一",if round==0{"AI 早间版"}else{"早上好，今天看看 AI"})];
        let mut refs=Vec::new();
        for (i,row) in rows.iter().take(limit).enumerate(){
            let start=lines.len()+1;
            let mark=if round==0{format!("{}. ",i+1)}else{"• ".into()};
            let title=row["title"].as_str().unwrap();
            let summary=summaries.get(i).copied().unwrap_or("");
            lines.push(if summary.is_empty(){format!("{mark}{title}")}else{format!("{mark}{title} — {summary}")});
            refs.push(json!({"id":format!("c{}",i+1),"line":start}));
        }
        lines.push("来源：模拟资讯".into());
        lines.push("🌸 秦托邦 · 二花编辑".into());
        let selection=json!({"text":lines.join("\n"),"references":refs});
        let run=batch.preview(loopback(listener.local_addr()?)?,&draft,&patch,now,3500,&mut gate);
        let (input,(next,edition))=tokio::try_join!(dialogue(&listener,None,selection),run)?;
        assert_eq!(input["limit"],limit);
        assert_eq!(input["preference"],"工具优先");
        assert_eq!(input["template"]["reference"],layout(&draft.template.reference));
        assert_eq!(input["template"]["instructions"],next.template.instructions);
        assert_eq!(original.get_or_insert(input["candidates"].clone()),&input["candidates"]);
        assert_eq!(edition.comparison.items.len(),limit);
        assert_eq!(next.template.reference,edition.text);
        if round>=1 {assert!(edition.text.starts_with("早上好") && edition.text.contains("• ") && !edition.text.contains("1. "));}
        if round>=2 {
            assert_eq!(edition.text.matches(" — ").count(),3);
            for (n,story) in edition.comparison.items.iter().enumerate(){
                assert_eq!(story.text,lines[n+1]);
                if n<3 {assert!(story.text.ends_with(summaries[n]));}
                else {assert_eq!(story.text,format!("• {}",story.title));}
            }
        }
        assert_eq!(saved,Settings::default().changed(&json!({"category":"ai"}))?);
        draft=next;
        if round==2 {
            // Simulated handoff of the latest preview, not a plan write.
            confirmed=Some(draft.clone());
            println!("--- V02 PREVIEW ---\n{}\n--- END ---",edition.text);
        }
    }
    assert_eq!(calls, 4);
    drop(draft);
    let final_settings = confirmed.unwrap();
    assert_eq!(final_settings.limit, 8);
    assert!(final_settings.template.instructions.contains("前三条"));
    assert_eq!(final_settings.template.reference.matches("• ").count(), 8);
    assert_eq!(
        final_settings
            .template
            .reference
            .matches("来源：模拟资讯")
            .count(),
        1
    );
    let fresh = vec![story(111, "社区模型开放试用", "自愿参加。")];
    let response = json!({"text":"早上好，今天看看 AI｜12月28日 星期一\n• 社区模型开放试用\n来源：模拟资讯\n🌸 秦托邦 · 二花编辑","references":[{"id":"c1","line":2}]});
    let mut next_gate = allowed;
    let run = produce_with(
        loopback(listener.local_addr()?)?,
        final_settings.clone(),
        || now,
        now.date_naive(),
        None,
        None,
        &mut next_gate,
    );
    let (input, next) = tokio::try_join!(dialogue(&listener, Some(&fresh), response), run)?;
    assert_eq!(input["limit"], 8);
    assert_eq!(
        input["template"]["instructions"],
        final_settings.template.instructions
    );
    assert!(!input.to_string().contains("方言转写") && !next.text.contains("方言转写"));
    assert_eq!(next.comparison.items.len(), 1);
    let mut denied = || -> Result<RequestEnd> { panic!("no edit before refresh") };
    let expired = batch
        .preview(
            loopback(listener.local_addr()?)?,
            &final_settings,
            &json!({}),
            now + Duration::days(2),
            3500,
            &mut denied,
        )
        .await;
    assert!(matches!(expired,Err(e) if e.to_string()=="news_no_valid_candidates"));
    Ok(())
}
