use super::*;
use chrono_tz::Asia::Shanghai;
use std::collections::HashSet;

fn now() -> DateTime<Utc> {
    "2026-12-28T00:00:00Z".parse().unwrap()
}

fn day() -> NaiveDate {
    now().with_timezone(&Shanghai).date_naive()
}

fn article(n: usize) -> Value {
    json!({"id":format!("n{n}"),"title":format!("模拟进展：第 {n} 项公共服务"),
        "author_name":"模拟新闻台","url":format!("https://example.invalid/n/{n}"),
        "publish_date":"2026-12-28 07:15:56","summary":"已公布 12 项服务。\n另有 2 项待评估。"})
}

fn pick(n: usize) -> Value {
    json!({"id":format!("n{n}"),"sentences":[0]})
}

#[test]
fn everyday_settings_are_partial_and_bounded() -> Result<()> {
    let s = Settings::default().changed(
        &json!({"category":"ai","limit":10,"template":{"style":"聚焦实用案例","title":"科技速读"}}),
    )?;
    let changed = s.changed(&json!({"template":{"sources":"footer"},"feed":"mobile"}))?;
    assert_eq!(changed.limit, 10);
    assert_eq!(changed.template.style, "聚焦实用案例");
    assert_eq!(changed.template.title, "科技速读");
    for limit in [1, 20] {
        assert_eq!(
            s.changed(&json!({"limit":limit,"lookback_hours":168,"template":{"sentences":3}}))?
                .limit,
            limit
        );
    }
    for patch in [
        json!({"provider":"missing"}),
        json!({"lookback_hours":0}),
        json!({"template":{"sentences":4}}),
        json!({"limit":21}),
        json!({"limit":0}),
        json!({"lookback_hours":169}),
        json!({"template":{"title":"@所有人"}}),
        json!({"provider":"https://example.invalid"}),
        json!({"template":{"sources":"none"}}),
        json!({"template":{"raw":"override"}}),
        json!({"exclude":[""]}),
        json!({"preference":"x\u{202e}y"}),
        json!({"template":{"title":"a\u{2028}b"}}),
        json!({"chat_id":"other"}),
        json!({"feed":"unknown"}),
    ] {
        assert!(s.changed(&patch).is_err(), "{patch}");
    }
    Ok(())
}

#[test]
fn candidate_checks_time_origin_ai_and_exclusions() -> Result<()> {
    let base = Settings::default();
    let history = HashSet::new();
    let valid = |v: &Value, s: &Settings| {
        editor::select(std::slice::from_ref(v), s, now(), day(), &history).is_ok()
    };
    for (key, value) in [
        ("url", "https://example.invalid/a\u{202e}b"),
        ("url", "http://example.invalid"),
        ("url", "https://127.0.0.1/x"),
        ("url", "https://a:b@example.invalid"),
        ("publish_date", "2026-12-28 08:00:01"),
        ("publish_date", "2026-12-27 07:59:59"),
        ("publish_date", "invalid"),
        ("title", ""),
        ("author_name", ""),
        ("summary", "@所有人"),
        ("author_name", "来源\u{2067}伪装"),
        ("title", "模拟\u{202e}来源与标题"),
        ("id", "n/1"),
    ] {
        let mut row = article(1);
        row[key] = json!(value);
        assert!(!valid(&row, &base), "{key}={value}");
    }
    assert!(valid(&article(1), &base));
    let mut row = article(2);
    for separator in ['\u{2028}', '\u{2029}', '\u{0085}', '\u{000b}', '\u{000c}'] {
        row["summary"] = json!(format!("模拟摘要{separator}第二行。"));
        assert!(!valid(&row, &base), "accepted U+{:04X}", separator as u32);
    }
    row["summary"] = json!("模拟摘要\r\n\t第二行。");
    assert!(valid(&row, &base));
    let money = base.changed(&json!({"feed":"money"}))?;
    assert!(!valid(&row, &money));
    row["type"] = json!("money");
    assert!(valid(&row, &money));
    row["publish_date"] = json!("2026-12-27 08:00:00");
    assert!(valid(&row, &base));
    row["publish_date"] = json!("2026-12-26 08:00:00");
    assert!(valid(&row, &base.changed(&json!({"monday_hours":72}))?));
    let monday = base.changed(&json!({"monday_hours":72}))?;
    let sunday = day().pred_opt().unwrap();
    assert!(editor::select(&[row.clone()], &monday, now(), sunday, &history).is_err());
    let choices = editor::select(&[article(1)], &monday, now(), sunday, &history)?;
    assert!(
        editor::render(None, &monday, sunday, &choices, json!({"items":[pick(1)]}))?
            .text
            .contains("12月27日")
    );
    let ai = base.changed(&json!({"category":"ai","exclude":["娱乐"]}))?;
    // Simulate semantic selection over eligible articles. No topic keyword,
    // fallback enumeration, or incidental substring should decide the edition.
    let mut batch = [article(1), article(2), article(3)];
    batch[0]["title"] = json!("模拟 railway 交通资讯");
    batch[1]["title"] = json!("New reagent for water sampling");
    batch[2]["title"] = json!("稀疏专家网络量化后可在手机上离线作答");
    let choices = editor::select(&batch, &ai, now(), day(), &HashSet::new())?;
    let edited = editor::render(None, &ai, day(), &choices, json!({"items":[pick(3)]}))?;
    assert!(edited.text.contains("稀疏专家网络"));
    assert!(!edited.text.contains("railway") && !edited.text.contains("reagent"));
    assert!(
        matches!(editor::render(None, &ai,day(),&choices,json!({"items":[]})),
             Err(e) if e.to_string()=="news_editor_empty")
    );
    let mut row = article(1);
    for headline in [
        "开源小模型公布端侧推理配置",
        "小语言模型发布本地运行指南",
        "AI Agent 评测加入撤权场景",
    ] {
        row["title"] = json!(headline);
        assert!(valid(&row, &ai), "{headline}");
    }
    row["title"] = json!("模拟开源 AI 工具发布");
    assert!(valid(&row, &ai));
    row["summary"] = json!("娱乐游戏专用。");
    assert!(!valid(&row, &ai));
    let phrase = base.changed(&json!({"exclude":["Open Source"]}))?;
    let spaced = base.changed(&json!({"exclude":["Open  Source"]}))?;
    row["title"] = json!("模拟项目 Open");
    row["summary"] = json!("source materials available.");
    assert!(valid(&row, &phrase), "phrase crossed a field boundary");
    row["summary"] = json!("An open  source release.");
    assert!(!valid(&row, &spaced));
    assert!(valid(&row, &phrase));
    row["summary"] = json!("An OPEN SOURCE release.");
    assert!(!valid(&row, &phrase));
    assert!(valid(&row, &spaced));
    row["title"] = json!("模拟 Open Source 项目");
    row["summary"] = json!("正常发布。");
    assert!(!valid(&row, &phrase));
    Ok(())
}

#[test]
fn source_identity_title_and_history_are_independent() -> Result<()> {
    let s = Settings::default();
    let mut id = article(2);
    id["id"] = json!("n1");
    let mut title = article(3);
    title["title"] = json!("模拟进展！第1项公共服务");
    let mut url = article(4);
    url["url"] = json!("https://example.invalid/n/1?utm_source=sim#fragment");
    let choices = editor::select(
        &[article(1), id, title, url],
        &s,
        now(),
        day(),
        &HashSet::new(),
    )?;
    assert_eq!(choices.len(), 1);
    let edition = editor::render(None, &s, day(), &choices, json!({"items":[pick(1)]}))?;
    assert_eq!(edition.keys.len(), 3);
    let history = edition.keys.into_iter().collect();
    assert!(
        matches!(editor::select(&[article(1)],&s,now(),day(),&history),Err(e) if e.to_string()=="news_edition_duplicate")
    );
    assert!(editor::select(&[article(2)], &s, now(), day(), &history).is_ok());
    Ok(())
}

#[test]
fn syndicated_articles_match_across_titles_and_editions_without_merging_corrections() -> Result<()>
{
    let s = Settings::default();
    let summary =
        "模拟科技馆周末开放时间将延长两小时，新增三场科普讲座。每一场暂定开放 120 个预约名额。";
    let mut original = article(1);
    original["summary"] = json!(summary);
    let mut reprint = article(2);
    reprint["summary"] = json!(summary.replace("。每", "。\n每"));
    reprint["author_name"] = json!("模拟地方报");
    let mut corrected = article(3);
    corrected["summary"] = json!(summary.replace("120", "102"));
    let choices = editor::select(
        &[original, reprint.clone(), corrected.clone()],
        &s,
        now(),
        day(),
        &HashSet::new(),
    )?;
    let edition = editor::render(
        None,
        &s,
        day(),
        &choices,
        json!({"items":[pick(1),pick(3)]}),
    )?;
    assert_eq!(choices.len(), 2);
    assert!(edition.text.contains("第 3 项"));
    assert!(!edition.text.contains("模拟地方报"));
    let first = editor::render(None, &s, day(), &choices, json!({"items":[pick(1)]}))?;
    let history = first.keys.into_iter().collect();
    assert!(
        matches!(editor::select(&[reprint], &s, now(), day(), &history), Err(e) if e.to_string()=="news_edition_duplicate")
    );
    assert!(editor::select(&[corrected], &s, now(), day(), &history).is_ok());

    let numeric = |index, value: &str| {
        let mut row = article(index);
        row["title"] = json!(format!("模拟本月变化 {value}"));
        row["summary"] = json!(format!("本次修订为 {value}。"));
        row
    };
    let revisions = [
        numeric(1, "+5%"),
        numeric(2, "-5%"),
        numeric(3, "＋5％"),
        numeric(4, "−5%"),
        numeric(5, "1.5%"),
        numeric(6, "15%"),
    ];
    let same = editor::select(&revisions, &s, now(), day(), &HashSet::new())?;
    assert_eq!(same.len(), 4);
    let first = editor::render(None, &s, day(), &same, json!({"items":[pick(1),pick(5)]}))?;
    let history = first.keys.into_iter().collect();
    let next = editor::select(&revisions[1..], &s, now(), day(), &history)?;
    assert_eq!(next.len(), 2);
    let next = editor::render(None, &s, day(), &next, json!({"items":[pick(2),pick(6)]}))?;
    assert!(next.text.contains("-5%") && next.text.contains("15%"));
    Ok(())
}

#[test]
fn english_summary_keeps_complete_sentences() -> Result<()> {
    let first =
        "Dr. Lee measured a 3.14 percent change during the trial at the U.S. research center.";
    let second = "The researchers used an AI model to check the results against independent field measurements.";
    let mut a = article(1);
    a["summary"] = json!(format!("{first} {second} Is it final? No!"));
    let s = Settings::default().changed(&json!({"category":"ai","template":{"sentences":3}}))?;
    a["type"] = json!(s.feed);
    let c = editor::select(&[a], &s, now(), day(), &HashSet::new())?;
    assert_eq!(
        json!(c)[0]["sentences"],
        json!([first, second, "Is it final?", "No!"])
    );
    let selected = json!({"items":[{"id":"n1","sentences":[0,1,2]}]});
    let edition = editor::render(None, &s, day(), &c, selected)?;
    assert!(edition
        .text
        .contains(&format!("{first} {second} Is it final?")));
    assert!(!edition.text.contains("No!"));
    Ok(())
}

#[test]
fn editor_cannot_add_words_numbers_links_or_targets() -> Result<()> {
    let s = Settings::default();
    let choices = editor::select(&[article(1)], &s, now(), day(), &HashSet::new())?;
    for selection in [
        json!({"items":[]}),
        json!({"items":[pick(2)]}),
        json!({"items":[pick(1),pick(1)]}),
        json!({"items":[pick(1)],"group":"other"}),
        json!({"items":[{"id":"n1","sentences":[2]}]}),
        json!({"items":[{"id":"n1","sentences":[0],"text":"变成 99 项"}]}),
        json!({"items":[{"id":"n1","sentences":[1,0]}]}),
    ] {
        assert!(editor::render(None, &s, day(), &choices, selection).is_err());
    }
    let edition = editor::render(None, &s, day(), &choices, json!({"items":[pick(1)]}))?;
    assert!(edition.text.contains("已公布 12 项服务。"));
    assert!(!edition.text.contains("另有"));
    assert!(edition
        .text
        .contains("来源：模拟新闻台 https://example.invalid/n/1"));
    let external = serde_json::to_string(&choices)?;
    assert!(!external.contains("example.invalid") && !external.contains("模拟新闻台"));
    Ok(())
}

#[test]
fn full_fifteen_item_template_and_short_edition() -> Result<()> {
    let s = Settings::default()
        .changed(&json!({"template":{"highlights":3,"layout":"spaced","sources":"footer"}}))?;
    let choices = editor::select(
        &(1..=16).map(article).collect::<Vec<_>>(),
        &s,
        now(),
        day(),
        &HashSet::new(),
    )?;
    let render = |n| {
        editor::render(
            None,
            &s,
            day(),
            &choices,
            json!({"items":(1..=n).map(pick).collect::<Vec<_>>()}),
        )
    };
    let edition = render(15)?;
    assert_eq!(edition.text.matches("https://example.invalid/").count(), 15);
    assert!(
        edition.text.contains("重点新闻")
            && edition.text.contains("其他新闻")
            && edition.text.contains("\n\n来源\n01 ")
    );
    assert!(render(16).is_err());
    assert_eq!(render(3)?.text.matches("模拟新闻台").count(), 3);

    let long = (1..=15)
        .map(|i| {
            let mut row = article(i);
            row["url"] = json!(format!("https://example.invalid/{}/{i}", "a".repeat(150)));
            row["summary"] = json!(format!("第{i}项{}。", "好".repeat(140)));
            row["publish_date"] = json!(format!("2026-12-28 07:{:02}:00", 30 - i));
            row
        })
        .collect::<Vec<_>>();
    let choices = editor::select(&long, &s, now(), day(), &HashSet::new())?;
    let selection = json!({"items": (1..=15).map(pick).collect::<Vec<_>>()});
    for sources in ["inline", "footer"] {
        let settings = s.changed(&json!({"template":{"sources":sources}}))?;
        let edited = editor::render(None, &settings, day(), &choices, selection.clone())?;
        let count = edited.text.matches("模拟新闻台").count();
        assert!((1..15).contains(&count));
        assert!(edited.text.chars().count() <= 4000);
        let expected = editor::render(
            None,
            &settings,
            day(),
            &choices,
            json!({"items":(1..=count).map(pick).collect::<Vec<_>>()}),
        )?;
        assert_eq!(edited.text, expected.text);
        assert_eq!(edited.keys, expected.keys);
        assert_eq!(edited.oldest, expected.oldest);
        let remaining = editor::select(
            &long,
            &settings,
            now(),
            day(),
            &edited.keys.into_iter().collect(),
        )?;
        assert_eq!(remaining.len(), 15 - count);
        assert!(edited
            .text
            .contains(long[count - 1]["url"].as_str().unwrap()));
        assert!(edited
            .text
            .contains(long[count - 1]["summary"].as_str().unwrap()));
        assert!(!edited.text.contains(long[count]["url"].as_str().unwrap()));
        let exact = edited.text.chars().count();
        let same = editor::render(Some(exact), &settings, day(), &choices, selection.clone())?;
        assert_eq!(same.text, edited.text);
        let less = editor::render(
            Some(exact - 1),
            &settings,
            day(),
            &choices,
            selection.clone(),
        )?;
        assert_eq!(less.text.matches("模拟新闻台").count(), count - 1);
        assert!(
            matches!(editor::render(Some(1), &settings, day(), &choices, selection.clone()),
            Err(e) if e.to_string()=="news_preview_too_long")
        );
        let mut invalid = selection.clone();
        invalid["items"][14]["sentences"] = json!([99]);
        assert!(
            matches!(editor::render(None, &settings, day(), &choices, invalid),
            Err(e) if e.to_string()=="news_editor_invalid")
        );
    }
    Ok(())
}

#[test]
fn numeric_boundaries_survive_normalization() -> Result<()> {
    let s = Settings::default();
    let mut rows = Vec::new();
    for (i, change) in ["+.5%", "-.5%", "＋．5％", "1～5", "1–5", "15", "1 5"]
        .iter()
        .enumerate()
    {
        let mut row = article(i);
        row["title"] = json!(format!("本月价格变化 {change}"));
        rows.push(row);
    }
    let select = |r: &[Value]| editor::select(r, &s, now(), day(), &HashSet::new());
    assert_eq!(select(&rows)?.len(), 5);
    for (left, right) in [(0, 1), (3, 5), (4, 5), (5, 6)] {
        let choices = select(&[rows[left].clone()])?;
        let first = editor::render(None, &s, day(), &choices, json!({"items":[pick(left)]}))?;
        assert_eq!(
            editor::select(
                &rows[right..=right],
                &s,
                now(),
                day(),
                &first.keys.into_iter().collect()
            )?
            .len(),
            1
        );
    }
    Ok(())
}

#[test]
fn distinct_number_groups_are_not_reprints() -> Result<()> {
    let mut rows = [article(1), article(2)];
    for (row, code) in rows.iter_mut().zip(["12 3", "1 23"]) {
        row["summary"] = json!(format!(
            "本周交通枢纽更新现场服务指引，候车区与服务窗口的对应编号为 {code}，详情请查阅公告。"
        ));
    }
    assert_eq!(
        editor::select(&rows, &Settings::default(), now(), day(), &HashSet::new())?.len(),
        2
    );
    Ok(())
}

#[test]
fn attribution_keeps_article_routes() -> Result<()> {
    let s = Settings::default();
    let mut rows = [article(1), article(2)];
    for (i, row) in rows.iter_mut().enumerate() {
        row["url"] = json!(format!("https://example.invalid/#/news/{i}"));
    }
    let choices = editor::select(&rows, &s, now(), day(), &HashSet::new())?;
    assert_eq!(choices.len(), 2);
    let edition = editor::render(
        None,
        &s,
        day(),
        &choices,
        json!({"items":[pick(1),pick(2)]}),
    )?;
    for row in rows {
        assert!(edition.text.contains(row["url"].as_str().unwrap()));
    }
    Ok(())
}

#[test]
fn only_object_records_and_ordered_excerpts_are_valid() -> Result<()> {
    let s = Settings::default().changed(&json!({"template":{"sentences":2}}))?;
    let choices = editor::select(&[article(1)], &s, now(), day(), &HashSet::new())?;
    let render = |v| editor::render(None, &s, day(), &choices, v);
    let mut selection = json!({"items":[{"id":"n1","sentences":[0,1]}]});
    assert!(render(selection.clone())?.text.contains("服务。另有"));
    for bad in [json!([1, 0]), json!([0, 0]), json!([0, 2])] {
        selection["items"][0]["sentences"] = bad;
        assert!(render(selection.clone()).is_err());
    }
    for bad in [
        json!({"items":[["n1",[0]]]}),
        json!([[pick(1)]]),
        json!({"items":[{"id":"n1","sentences":[0],"source":"伪造来源"}]}),
    ] {
        assert!(render(bad.clone()).is_err(), "{bad}");
    }
    let titles = s.changed(&json!({"template":{"sentences":0}}))?;
    let title = editor::render(
        None,
        &titles,
        day(),
        &choices,
        json!({"items":[{"id":"n1","sentences":[]}]}),
    )?;
    assert!(!title.text.contains("已公布") && title.text.contains("来源："));
    assert!(editor::render(None, &titles, day(), &choices, json!({"items":[pick(1)]})).is_err());
    let a = article(1);
    let array = json!([
        a["id"],
        a["title"],
        a["author_name"],
        a["url"],
        a["publish_date"],
        "tech",
        a["summary"]
    ]);
    assert!(editor::select(&[array], &s, now(), day(), &HashSet::new()).is_err());
    Ok(())
}

#[test]
fn quoted_claims_keep_their_qualification() -> Result<()> {
    let s = Settings::default();
    for claim in [
        "“项目已经获批！”的说法不实。",
        "消息（“项目已经获批！明天开工。”）未经证实。",
        "“首批完成。二期呢？”仍有争议。",
        "所谓「项目获批！」缺少依据。",
        "“所谓‘已经完成’等说法！”不实。",
        r#"The claim "Approved!" is false."#,
        "The agency's claim 'Approved!' is false.",
    ] {
        let mut row = article(1);
        row["summary"] = json!(format!("先看通报。{claim} 下一次公示在周五。"));
        let choices = editor::select(&[row], &s, now(), day(), &HashSet::new())?;
        assert_eq!(
            json!(choices)[0]["sentences"],
            json!(["先看通报。", claim, "下一次公示在周五。"])
        );
        let edition = editor::render(
            None,
            &s,
            day(),
            &choices,
            json!({"items":[{"id":"n1","sentences":[1]}]}),
        )?;
        assert!(edition.text.contains(claim) && !edition.text.contains("下一次公示"));
    }
    Ok(())
}

#[test]
fn corrections_survive_shared_headlines_ids_and_links() -> Result<()> {
    let s = Settings::default();
    let row = |id, quantity: &str| {
        let mut r = article(id);
        r["title"] = json!("市图书馆公布预约安排");
        r["summary"] = json!(format!(
            "本周起市图书馆开放预约，每天向公众提供 {quantity} 个名额，详情以当日预约界面为准。"
        ));
        r
    };
    let select = |rows: &[Value], history: &HashSet<HistoryKey>| {
        editor::select(rows, &s, now(), day(), history)
    };
    let first = row(1, "120");
    let choices = select(std::slice::from_ref(&first), &HashSet::new())?;
    let original = editor::render(None, &s, day(), &choices, json!({"items":[pick(1)]}))?;
    let history = original.keys.into_iter().collect();
    assert!(select(&[row(2, "120")], &history).is_err());
    for correction in ["102", "12.0", "-120", "+120", "-.5"] {
        let mut newer = row(2, correction);
        for same_url in [false, true] {
            if same_url {
                newer["url"] = first["url"].clone();
            }
            let batch = select(&[first.clone(), newer.clone()], &HashSet::new())?;
            assert_eq!(batch.len(), 2);
            let revised = select(std::slice::from_ref(&newer), &history)?;
            let published = editor::render(None, &s, day(), &revised, json!({"items":[pick(2)]}))?;
            assert!(published.text.contains(&format!(" {correction} 个名额")));
            assert!(select(&[newer.clone()], &published.keys.into_iter().collect()).is_err());
        }
    }
    let tied = select(&[first.clone(), row(1, "102")], &history)?;
    assert_eq!(tied.len(), 1);
    assert!(json!(tied)[0]["sentences"][0]
        .as_str()
        .unwrap()
        .contains("102 个名额"));
    let mut update = row(1, "102");
    update["publish_date"] = json!("2026-12-28 07:16:00");
    for batch in [
        vec![first.clone(), update.clone()],
        vec![update.clone(), first.clone()],
    ] {
        for previous in [&HashSet::new(), &history] {
            let revised = select(&batch, previous)?;
            assert_eq!(revised.len(), 1);
            let edition = editor::render(None, &s, day(), &revised, json!({"items":[pick(1)]}))?;
            assert!(edition.text.contains("102 个名额"));
        }
    }
    Ok(())
}

#[test]
fn article_query_bytes_survive_tracking_removal() -> Result<()> {
    let s = Settings::default();
    let row = |id, suffix: &str| {
        let mut r = article(id);
        r["url"] = json!(format!("https://example.invalid/news?{suffix}"));
        r
    };
    let a = row(1, "utm_source=x&article=%B0%A1");
    let b = row(2, "article=%B0%A2&%75tm_campaign=y");
    let copy = row(3, "article=%B0%A1");
    let second_copy = row(4, "article=%B0%A2");
    let choices = editor::select(
        &[a, b.clone(), copy.clone(), second_copy],
        &s,
        now(),
        day(),
        &HashSet::new(),
    )?;
    assert_eq!(json!(choices)[1]["id"], "n2");
    assert_eq!(choices.len(), 2);
    let edition = editor::render(None, &s, day(), &choices, json!({"items":[pick(1)]}))?;
    assert!(edition.text.contains("utm_source=x&article=%B0%A1"));
    let history = edition.keys.into_iter().collect();
    let next = editor::select(&[copy, b], &s, now(), day(), &history)?;
    assert_eq!(json!(next)[0]["id"], "n2");
    assert_eq!(next.len(), 1);
    Ok(())
}

#[test]
fn possessives_do_not_hide_english_sentences() -> Result<()> {
    let s = Settings::default();
    let second = "The team repeated the experiment using several independent instruments.";
    let third = "Reviewers checked all the measurements against the published results.";
    for first in [
        "The researchers' measurements confirmed the initial result.",
        "The researchers’ measurements confirmed the initial result.",
        "The children's measurements confirmed the initial result.",
        "The claim 'Approved!' is incorrect.",
        "The claim ‘Approved!’ is incorrect.",
        "The team recorded 6' 2\" for the maximum height.",
    ] {
        let mut row = article(1);
        let summary = format!("{first} {second} {third}");
        assert!(summary.chars().count() > 160);
        row["summary"] = json!(summary);
        let choices = editor::select(&[row], &s, now(), day(), &HashSet::new())?;
        assert_eq!(
            json!(choices)[0]["sentences"],
            json!([first, second, third])
        );
    }
    Ok(())
}

#[test]
fn revised_headlines_and_chinese_numbers_survive_history() -> Result<()> {
    let s = Settings::default();
    for (field, before, after) in [
        ("title", "120", "102"),
        ("title", "+5%", "-5%"),
        ("title", "1.5", "15"),
        ("summary", "一百二十", "一百零二"),
        ("summary", "负三点五", "正三点五"),
        ("summary", "120", "102"),
        ("title", "一百二十", "一百零二"),
    ] {
        for description in [
            "详情以预约页面为准。",
            "本周起市图书馆开放公共阅览室预约，未成年人需由家长陪同。详情以当日预约页面为准。",
        ] {
            let row = |n: &str, t: &str| {
                let mut r = article(1);
                r["title"] = json!("市图书馆公布预约安排");
                r["summary"] = json!(description);
                r["publish_date"] = json!(format!("2026-12-28 07:{t}:00"));
                r[field] = json!(format!("图书馆开放 {n} 个预约名额"));
                r
            };
            let old = row(before, "10");
            let new = row(after, "15");
            let c = editor::select(
                std::slice::from_ref(&old),
                &s,
                now(),
                day(),
                &HashSet::new(),
            )?;
            let history = editor::render(None, &s, day(), &c, json!({"items":[pick(1)]}))?
                .keys
                .into_iter()
                .collect();
            for batch in [
                vec![new.clone()],
                vec![old.clone(), new.clone()],
                vec![new.clone(), old.clone()],
            ] {
                let next = editor::select(&batch, &s, now(), day(), &history)?;
                let edition = editor::render(None, &s, day(), &next, json!({"items":[pick(1)]}))?;
                assert!(edition.text.contains(after));
                let seen = edition.keys.into_iter().collect();
                assert!(
                    editor::select(&[old.clone(), new.clone()], &s, now(), day(), &seen).is_err()
                );
                assert!(
                    editor::select(std::slice::from_ref(&old), &s, now(), day(), &seen).is_err()
                );
            }
        }
    }
    Ok(())
}

#[test]
fn the_latest_source_version_supersedes_previous_ids() -> Result<()> {
    let s = Settings::default();
    let mut old = article(1);
    old["title"] = json!("市图书馆公布预约安排");
    old["summary"] = json!("开放 120 个名额。");
    let mut new = old.clone();
    new["id"] = json!("n2");
    new["url"] = json!("https://example.invalid/n/1?utm_source=test");
    new["summary"] = json!("开放 102 个名额。");
    new["publish_date"] = json!("2026-12-28 07:20:00");
    for batch in [
        vec![old.clone(), new.clone()],
        vec![new.clone(), old.clone()],
    ] {
        let next = editor::select(&batch, &s, now(), day(), &HashSet::new())?;
        assert_eq!(next.len(), 1);
        assert!(editor::render(None, &s, day(), &next, json!({"items":[pick(1)]})).is_err());
        let edition = editor::render(None, &s, day(), &next, json!({"items":[pick(2)]}))?;
        assert!(edition.text.contains("102 个名额"));
        let history = edition.keys.into_iter().collect();
        assert!(editor::select(&batch, &s, now(), day(), &history).is_err());
        assert!(editor::select(std::slice::from_ref(&old), &s, now(), day(), &history).is_err());
    }
    Ok(())
}

fn version_row(minute: u8, summary: &str) -> Value {
    let mut r = article(1);
    r["title"] = json!("图书馆公布开放安排");
    r["summary"] = json!(summary);
    r["publish_date"] = json!(format!("2026-12-28 07:{minute:02}:00"));
    r
}

fn one_version(rows: &[Value], history: &HashSet<HistoryKey>) -> Result<Edition> {
    let s = Settings::default();
    let c = editor::select(rows, &s, now(), day(), history)?;
    assert_eq!(c.len(), 1);
    editor::render(None, &s, day(), &c, json!({"items":[pick(1)]}))
}

#[test]
fn restored_quantities_follow_the_latest_version() -> Result<()> {
    let mut seen = HashSet::new();
    for (i, num) in [120, 102, 120, 102].into_iter().enumerate() {
        let summary = format!(
            "每天提供 {num} 个名额，预约后可在当日入馆。请提前准备好预约凭证，在入口处出示。"
        );
        let row = version_row(10 + i as u8, &summary);
        let edition = one_version(std::slice::from_ref(&row), &seen)?;
        assert!(edition.text.contains(&num.to_string()));
        seen.extend(edition.keys);
        assert!(one_version(&[row], &seen).is_err());
        assert!(one_version(&[version_row(30, &summary)], &seen).is_err());
    }
    assert!(one_version(&[version_row(9, "最早公布 90 个名额。")], &seen).is_err());
    Ok(())
}

#[test]
fn same_second_revisions_do_not_depend_on_page_order() -> Result<()> {
    let a = version_row(10, "开放 120 个名额。");
    let b = version_row(10, "开放 102 个名额。");
    let original = one_version(std::slice::from_ref(&a), &HashSet::new())?;
    let mut history = original.keys.into_iter().collect();
    for rows in [[a.clone(), b.clone()], [b.clone(), a.clone()]] {
        let next = one_version(&rows, &history)?;
        assert!(next.text.contains("102 个名额"));
    }
    for rows in [[a.clone(), b.clone()], [b.clone(), a.clone()]] {
        assert!(one_version(&rows, &HashSet::new()).is_err());
    }
    let mut renamed = b.clone();
    renamed["title"] = json!("图书馆更正开放安排");
    renamed["url"] = json!("https://example.invalid/new");
    for rows in [[a.clone(), renamed.clone()], [renamed, a.clone()]] {
        assert!(one_version(&rows, &HashSet::new()).is_err());
        assert!(one_version(&rows, &history)?.text.contains("102 个名额"));
    }
    history.extend(one_version(std::slice::from_ref(&b), &history)?.keys);
    assert!(one_version(&[a, b], &history).is_err());
    Ok(())
}

#[test]
fn numeric_context_distinguishes_ranges_and_lists() -> Result<()> {
    for (before, after) in [
        ("1、5", "1～5"),
        ("一、五", "一至五"),
        ("1:5", "1/5"),
        ("1 5", "1.5"),
        ("5万元", "5亿元"),
        ("5千米", "5米"),
        ("超过 5", "不足 5"),
        ("1～5", "1、5"),
    ] {
        let old = version_row(10, &format!("公布的安排为 {before}。"));
        let new = version_row(20, &format!("公布的安排为 {after}。"));
        let history = one_version(&[old], &HashSet::new())?
            .keys
            .into_iter()
            .collect();
        let next = one_version(&[new], &history)?;
        assert!(next.text.contains(after));
    }
    Ok(())
}

#[test]
fn quoted_possessives_cannot_drop_a_denial() -> Result<()> {
    for text in [
        "The claim 'The researchers' results are final. No review is needed' is false.",
        "The claim ‘The researchers’ results are final. No review is needed’ is false.",
        "The claim 'The team's results are final. No review is needed' is false.",
        "The claim 'It is 6 feet 2 inches. This is the minimum' is false.",
    ] {
        let row = version_row(10, &format!("{text} Another report will follow."));
        let s = Settings::default();
        let c = editor::select(&[row], &s, now(), day(), &HashSet::new())?;
        assert_eq!(
            json!(c)[0]["sentences"],
            json!([text, "Another report will follow."])
        );
        let edition = editor::render(None, &s, day(), &c, json!({"items":[pick(1)]}))?;
        assert!(edition.text.contains(text));
    }
    for pair in [
        [
            "The statement 'Yes' is false.",
            "The researchers' report is due tomorrow.",
        ],
        [
            "The statement ‘Yes’ is false.",
            "The researchers’ report is due tomorrow.",
        ],
        [
            "The statement 'Safe' is false.",
            "The team's report is due tomorrow.",
        ],
        [
            "The statement 'Safe' is false.",
            "The word 'Late' is incorrect.",
        ],
        [
            "The statement ‘Safe’ is false.",
            "The word ‘Late’ is incorrect.",
        ],
        [
            "The statement 'Safe' is false.",
            "The researchers' report is due tomorrow.",
        ],
    ] {
        let row = version_row(10, &pair.join(" "));
        let s = Settings::default();
        let choices = editor::select(&[row], &s, now(), day(), &HashSet::new())?;
        assert_eq!(json!(choices)[0]["sentences"], json!(pair));
    }
    Ok(())
}

#[test]
fn changing_supplier_identity_keeps_headline_corrections() -> Result<()> {
    let summary = "进馆时请出示预约凭证，并遵守现场秩序。预约记录可在开放日当天于个人中心查看。";
    let s = Settings::default();
    for (from, to) in [
        ("120", "102"),
        ("+5", "-5"),
        ("1.5", "15"),
        ("一百", "两百"),
        ("超过5", "不足5"),
        ("5米", "5千米"),
    ] {
        let mut old = version_row(1, summary);
        old["title"] = json!(format!("图书馆开放 {from} 个名额"));
        let history = one_version(std::slice::from_ref(&old), &HashSet::new())?
            .keys
            .into_iter()
            .collect();
        for link in [
            "https://example.invalid/n/1",
            "https://example.invalid/second",
        ] {
            let mut row = old.clone();
            row["id"] = json!("n2");
            row["url"] = json!(link);
            assert!(editor::select(&[row.clone()], &s, now(), day(), &history).is_err());
            for headline in [
                format!("开放在即：图书馆提供 {from} 个名额"),
                "预约说明有更新".to_owned(),
            ] {
                row["title"] = json!(headline);
                assert!(editor::select(&[row.clone()], &s, now(), day(), &history).is_err());
                let mut later = row.clone();
                later["publish_date"] = json!("2026-12-28 07:02:00");
                assert!(editor::select(&[later], &s, now(), day(), &history).is_err());
            }
            row["title"] = json!(format!("图书馆开放 {to} 个名额"));
            let next = editor::select(&[row.clone()], &s, now(), day(), &history)?;
            assert!(
                editor::render(None, &s, day(), &next, json!({"items":[pick(2)]}))?
                    .text
                    .contains(to)
            );
            assert_eq!(
                editor::select(&[old.clone(), row], &s, now(), day(), &HashSet::new())?.len(),
                2
            );
        }
    }
    Ok(())
}

#[test]
fn prior_source_identities_follow_only_included_stories() -> Result<()> {
    let first = version_row(1, "开放 120 个名额。");
    let mut second = version_row(2, "开放 102 个名额。");
    second["id"] = json!("n2");
    let mut last = version_row(3, "开放 90 个名额。");
    last["id"] = json!("n2");
    last["url"] = json!("https://example.invalid/new");
    let s = Settings::default();
    for batch in [
        vec![first.clone(), second.clone(), last.clone()],
        vec![last.clone(), second.clone(), first.clone()],
        vec![second.clone(), first.clone(), last.clone()],
    ] {
        let mut batch = batch;
        batch.push(article(9));
        let selected = editor::select(&batch, &s, now(), day(), &HashSet::new())?;
        assert_eq!(selected.len(), 2);
        let chosen = editor::render(None, &s, day(), &selected, json!({"items":[pick(2)]}))?;
        let skipped = editor::render(None, &s, day(), &selected, json!({"items":[pick(9)]}))?;
        assert!(chosen.text.contains("90 个名额"));
        let history = chosen.keys.into_iter().collect();
        for item in [&first, &second, &last] {
            assert!(
                editor::select(std::slice::from_ref(item), &s, now(), day(), &history).is_err()
            );
        }
        assert!(one_version(
            std::slice::from_ref(&first),
            &skipped.keys.into_iter().collect()
        )
        .is_ok());
        assert!(one_version(&[version_row(4, "开放 180 个名额。")], &history).is_ok());
    }
    Ok(())
}

#[test]
fn quotes_include_units_and_their_context() -> Result<()> {
    for text in [
        "The claim 'The wall is 6' tall. No reinforcement is needed' is false.",
        r#"The claim "The wall is 6" thick. No reinforcement is needed" is false."#,
        r#"The claim "The wall is 6' 2" tall. No work is needed" is false."#,
        "The claim 'The researchers' team's report is final. It is closed' is false.",
    ] {
        let row = version_row(10, &format!("{text} Another report will follow."));
        let s = Settings::default();
        let c = editor::select(&[row], &s, now(), day(), &HashSet::new())?;
        assert_eq!(
            json!(c)[0]["sentences"],
            json!([text, "Another report will follow."])
        );
        assert!(
            editor::render(None, &s, day(), &c, json!({"items":[pick(1)]}))?
                .text
                .contains(text)
        );
    }
    Ok(())
}

#[test]
fn terminal_runs_stay_with_their_sentence() -> Result<()> {
    let s = Settings::default();
    for (first, second) in [
        ("项目真的获批了吗？！", "目前尚未获批。"),
        ("项目获批了！？！", "仍在审核。"),
        ("Is it ready?!", "No, not yet."),
        ("项目获批了……？", "未获批。"),
    ] {
        let row = version_row(1, &format!("{first} {second}"));
        let choices = editor::select(&[row], &s, now(), day(), &HashSet::new())?;
        assert_eq!(json!(choices)[0]["sentences"], json!([first, second]));
        let edition = editor::render(
            None,
            &s,
            day(),
            &choices,
            json!({"items":[{"id":"n1","sentences":[1]}]}),
        )?;
        assert!(edition.text.contains(second));
    }
    let c = editor::select(
        &[version_row(2, "？！。 !!! ...")],
        &s,
        now(),
        day(),
        &HashSet::new(),
    )?;
    assert_eq!(json!(c)[0]["sentences"], json!([]));
    assert!(editor::render(None, &s, day(), &c, json!({"items":[pick(1)]})).is_err());
    Ok(())
}

#[test]
fn same_origin_revisions_preserve_meaning() -> Result<()> {
    for (original, corrected) in [
        ("项目获批。", "项目未获批。"),
        ("暂未批准。", "已正式批准。"),
        ("成人票120元，儿童票102元。", "儿童票120元，成人票102元。"),
    ] {
        for field in ["summary", "title"] {
            let row = |minute, claim: &str| {
                let mut r = version_row(minute, "详情以预约页面为准。");
                r["title"] = json!("市政项目审批进展");
                r[field] = json!(claim);
                r
            };
            let old = row(1, original);
            let new = row(2, corrected);
            let mut history: HashSet<_> = one_version(std::slice::from_ref(&old), &HashSet::new())?
                .keys
                .into_iter()
                .collect();
            for batch in [
                vec![old.clone(), new.clone()],
                vec![new.clone(), old.clone()],
                vec![new.clone()],
            ] {
                let e = one_version(&batch, &history)?;
                assert!(e.text.contains(corrected));
            }
            history.extend(one_version(std::slice::from_ref(&new), &history)?.keys);
            for row in [old, new, row(3, corrected)] {
                assert!(one_version(&[row], &history).is_err());
            }
            assert!(one_version(&[row(4, original)], &history)?
                .text
                .contains(original));
        }
    }
    let first = version_row(1, "本周上涨 +5%。");
    let history = one_version(&[first], &HashSet::new())?
        .keys
        .into_iter()
        .collect();
    assert!(one_version(&[version_row(2, "本周上涨 ＋5％。")], &history).is_err());
    assert!(one_version(&[version_row(3, "本周未上涨 ＋5％。")], &history).is_ok());
    Ok(())
}

#[test]
fn same_second_aliases_survive_either_order() -> Result<()> {
    let first = version_row(10, "预约开放。");
    let mut other = first.clone();
    other["url"] = json!("https://example.invalid/alternate");
    let s = Settings::default();
    for batch in [
        [first.clone(), other.clone()],
        [other.clone(), first.clone()],
    ] {
        let edition = one_version(&batch, &HashSet::new())?;
        assert_eq!(edition.text.matches("来源：").count(), 1);
        let history = edition.keys.into_iter().collect();
        for mut copy in batch {
            copy["id"] = json!("new-id");
            copy["title"] = json!("市图书馆新预约通告");
            assert!(
                editor::select(std::slice::from_ref(&copy), &s, now(), day(), &history).is_err()
            );
            copy["url"] = json!("https://example.invalid/unrelated");
            assert!(editor::select(&[copy], &s, now(), day(), &history).is_ok());
        }
    }
    other["summary"] = json!("预约取消。");
    for batch in [[first.clone(), other.clone()], [other, first]] {
        assert!(one_version(&batch, &HashSet::new()).is_err());
    }
    Ok(())
}

#[test]
fn prices_stay_with_their_subject() -> Result<()> {
    let mut old = version_row(1, "详情以预约页面为准。");
    old["title"] = json!("成人票120元，儿童票102元");
    let history = one_version(std::slice::from_ref(&old), &HashSet::new())?
        .keys
        .into_iter()
        .collect();
    let mut next = old.clone();
    next["publish_date"] = json!("2026-12-28 07:02:00");
    next["title"] = json!("儿童票120元，成人票102元");
    assert!(one_version(&[next], &history)?.text.contains("儿童票120元"));
    old["title"] = json!("本周票价：成人票120元，儿童票102元");
    old["id"] = json!("n2");
    assert!(editor::select(&[old], &Settings::default(), now(), day(), &history).is_err());
    Ok(())
}

#[test]
fn broad_headlines_cannot_hide_specific_updates() -> Result<()> {
    let s = Settings::default();
    let row = |i, title: &str| {
        let mut r = article(i);
        r["title"] = json!(title);
        r["summary"] =
            json!("进馆时请出示预约凭证，并遵守现场秩序。预约记录可在开放日当天于个人中心查看。");
        r
    };
    let rows = [
        row(1, "预约安排有更新"),
        row(2, "图书馆开放120个名额"),
        row(3, "图书馆开放102个名额"),
    ];
    let earlier = one_version(&rows[..1], &HashSet::new())?
        .keys
        .into_iter()
        .collect();
    for order in [
        [0, 1, 2],
        [0, 2, 1],
        [1, 0, 2],
        [1, 2, 0],
        [2, 0, 1],
        [2, 1, 0],
    ] {
        let batch = order.map(|i| rows[i].clone());
        for history in [&HashSet::new(), &earlier] {
            let c = editor::select(&batch, &s, now(), day(), history)?;
            assert_eq!(c.len(), 2);
            let e = editor::render(None, &s, day(), &c, json!({"items":[pick(2),pick(3)]}))?;
            assert!(e.text.contains("120") && e.text.contains("102"));
            assert!(
                editor::select(&batch, &s, now(), day(), &e.keys.into_iter().collect()).is_err()
            );
        }
    }
    Ok(())
}

#[test]
fn absent_body_cannot_prove_syndication() -> Result<()> {
    let s = Settings::default();
    for body in [None, Some(""), Some(" \n ")] {
        let row = |minute, id: &str, title: &str| {
            let mut r = version_row(minute, "");
            r["id"] = json!(id);
            r["title"] = json!(title);
            if let Some(text) = body {
                r["summary"] = json!(text);
            } else {
                r.as_object_mut().unwrap().remove("summary");
            }
            r
        };
        let old = row(1, "n1", "市政项目获批");
        let new = row(2, "n2", "市政项目未获批");
        let c = editor::select(
            std::slice::from_ref(&old),
            &s,
            now(),
            day(),
            &HashSet::new(),
        )?;
        let history = editor::render(
            None,
            &s,
            day(),
            &c,
            json!({"items":[{"id":"n1","sentences":[]}]}),
        )?
        .keys
        .into_iter()
        .collect();
        assert!(
            editor::select(&[row(2, "n2", "市政项目获批")], &s, now(), day(), &history).is_err()
        );
        for batch in [[old.clone(), new.clone()], [new.clone(), old.clone()]] {
            for (rows, h) in [
                (&batch[..], &HashSet::new()),
                (&batch[..], &history),
                (std::slice::from_ref(&new), &history),
            ] {
                let c = editor::select(rows, &s, now(), day(), h)?;
                assert_eq!(c.len(), 1);
                assert!(editor::render(
                    None,
                    &s,
                    day(),
                    &c,
                    json!({"items":[{"id":"n2","sentences":[]}]})
                )?
                .text
                .contains("未获批"));
            }
        }
    }
    Ok(())
}

#[test]
fn same_second_numbers_follow_the_selected_link() -> Result<()> {
    let first = version_row(10, "开放预约。");
    let mut second = first.clone();
    second["id"] = json!("n2");
    let s = Settings::default();
    for batch in [[first.clone(), second.clone()], [second, first]] {
        let c = editor::select(&batch, &s, now(), day(), &HashSet::new())?;
        assert_eq!(c.len(), 1);
        let pick = json!({"id":batch[0]["id"],"sentences":[0]});
        let history = editor::render(None, &s, day(), &c, json!({"items":[pick]}))?
            .keys
            .into_iter()
            .collect();
        for mut copy in batch {
            copy["url"] = json!("https://example.invalid/other");
            copy["title"] = json!("本市图书馆开放预约");
            assert!(
                matches!(editor::select(std::slice::from_ref(&copy),&s,now(),day(),&history),Err(e) if e.to_string()=="news_edition_duplicate")
            );
            copy["summary"] = json!("预约取消。");
            assert!(editor::select(&[copy], &s, now(), day(), &history).is_ok());
        }
    }
    Ok(())
}

#[test]
fn english_word_boundaries_survive_comparison() -> Result<()> {
    let s = Settings::default();
    for field in ["summary", "title"] {
        let mut old = article(1);
        let mut new = article(2);
        for (r, phrase) in [(&mut old, "now here"), (&mut new, "nowhere")] {
            r[field] = json!(format!(
                "According to the report, the missing item is {phrase}."
            ));
        }
        let history = one_version(std::slice::from_ref(&old), &HashSet::new())?
            .keys
            .into_iter()
            .collect();
        assert_eq!(
            editor::select(&[old, new.clone()], &s, now(), day(), &HashSet::new())?.len(),
            2
        );
        assert_eq!(editor::select(&[new], &s, now(), day(), &history)?.len(), 1);
    }
    let mut old = version_row(
        10,
        "本周起市图书馆开放公共阅览室预约，未成年人需由家长陪同。详情以当日预约页面为准。",
    );
    let history = one_version(std::slice::from_ref(&old), &HashSet::new())?
        .keys
        .into_iter()
        .collect();
    old["id"] = json!("other");
    old["url"] = json!("https://example.invalid/other");
    old["title"] = json!("预约安排有更新");
    old["summary"] = json!(old["summary"]
        .as_str()
        .unwrap()
        .replace("图书馆", "图\n书馆"));
    assert!(
        matches!(editor::select(&[old],&s,now(),day(),&history),Err(e) if e.to_string()=="news_edition_duplicate")
    );
    Ok(())
}

#[test]
fn tied_sources_share_a_single_latest_time() -> Result<()> {
    let first = version_row(1, "暂定开放。");
    let mut other = version_row(1, "暂停开放。");
    other["id"] = json!("n2");
    let mut newest = version_row(2, "已经开放。");
    newest["url"] = json!("https://example.invalid/new");
    let rows = [first, other, newest];
    for order in [
        [0, 1, 2],
        [0, 2, 1],
        [1, 0, 2],
        [1, 2, 0],
        [2, 0, 1],
        [2, 1, 0],
    ] {
        let batch = order.map(|i| rows[i].clone());
        let edition = one_version(&batch, &HashSet::new())?;
        assert!(edition.text.contains("已经开放"));
        let history = edition.keys.into_iter().collect();
        assert!(
            matches!(editor::select(&batch,&Settings::default(),now(),day(),&history),Err(e) if e.to_string()=="news_edition_duplicate")
        );
    }
    let tied = editor::select(
        &rows[..2],
        &Settings::default(),
        now(),
        day(),
        &HashSet::new(),
    )?;
    assert_eq!(tied.len(), 2);
    Ok(())
}

#[test]
fn quantities_include_their_units() -> Result<()> {
    let s = Settings::default();
    for (before, after) in [
        ("5天", "5周"),
        ("5个月", "5个季度"),
        ("5 mL", "5 L"),
        ("5小时", "5分钟"),
        ("5公里", "5英里"),
        ("<5天", ">5天"),
    ] {
        let mut a = version_row(
            1,
            "本次调整适用于所有预约服务，调整期间请不要前往现场。最新信息请关注后续通知。",
        );
        a["title"] = json!(format!("服务暂停{before}"));
        let h = one_version(std::slice::from_ref(&a), &HashSet::new())?
            .keys
            .into_iter()
            .collect();
        for link in [a["url"].clone(), json!("https://example.invalid/other")] {
            let mut b = a.clone();
            b["id"] = json!("n2");
            b["url"] = link;
            b["title"] = json!(format!("公告：服务暂停{before}"));
            assert!(
                matches!(editor::select(std::slice::from_ref(&b),&s,now(),day(),&h),Err(e) if e.to_string()=="news_edition_duplicate")
            );
            b["title"] = json!(format!("服务暂停{after}"));
            for batch in [[a.clone(), b.clone()], [b.clone(), a.clone()]] {
                assert_eq!(
                    editor::select(&batch, &s, now(), day(), &HashSet::new())?.len(),
                    2
                );
                let c = editor::select(&batch, &s, now(), day(), &h)?;
                assert_eq!(c.len(), 1);
                assert!(
                    editor::render(None, &s, day(), &c, json!({"items":[pick(2)]}))?
                        .text
                        .contains(after)
                );
            }
        }
    }
    Ok(())
}

#[test]
fn closing_quotes_can_end_english_sentences() -> Result<()> {
    let s = Settings::default();
    for (start, end) in [('“', '”'), ('"', '"'), ('‘', '’'), ('\'', '\'')] {
        for extra in [
            "",
            " for the public programme at our main office during the holiday period",
        ] {
            let first = format!("The editor said {start}Applications are open{extra}.{end}");
            let second = format!("The office closes at noon{extra}.");
            if !extra.is_empty() {
                assert!(first.len() + second.len() > 160);
            }
            let c = editor::select(
                &[version_row(1, &format!("{first} {second}"))],
                &s,
                now(),
                day(),
                &HashSet::new(),
            )?;
            assert_eq!(json!(c)[0]["sentences"], json!([first, second]));
            let text = editor::render(
                None,
                &s,
                day(),
                &c,
                json!({"items":[{"id":"n1","sentences":[1]}]}),
            )?
            .text;
            assert!(text.contains(&second) && !text.contains(&first));
        }
        let claim = format!("The claim {start}Applications are open.{end} is false.");
        let c = editor::select(&[version_row(1, &claim)], &s, now(), day(), &HashSet::new())?;
        assert_eq!(json!(c)[0]["sentences"], json!([claim]));
    }
    Ok(())
}

#[test]
fn amounts_keep_their_subject_and_direction() -> Result<()> {
    let s = Settings::default();
    for (from, to) in [
        ("Adult tickets cost $120", "Child tickets cost $120"),
        ("Adult tickets: $120", "Child tickets: $120"),
        ("Over 5 days", "Under 5 days"),
        ("票价上涨5元", "票价下降5元"),
        ("成人票120元", "儿童票120元"),
    ] {
        let mut a = version_row(
            1,
            "本次调整适用于所有预约服务，调整期间请不要前往现场。最新信息请关注后续通知。",
        );
        a["title"] = json!(from);
        let h = one_version(std::slice::from_ref(&a), &HashSet::new())?
            .keys
            .into_iter()
            .collect();
        for link in [a["url"].clone(), json!("https://example.invalid/other")] {
            let mut b = a.clone();
            b["id"] = json!("n2");
            b["url"] = link;
            b["title"] = json!(format!("News: {from}"));
            assert!(
                matches!(editor::select(std::slice::from_ref(&b),&s,now(),day(),&h),Err(e) if e.to_string()=="news_edition_duplicate")
            );
            b["title"] = json!(to);
            assert_eq!(
                editor::select(&[a.clone(), b.clone()], &s, now(), day(), &HashSet::new())?.len(),
                2
            );
            let c = editor::select(&[b], &s, now(), day(), &h)?;
            assert!(
                editor::render(None, &s, day(), &c, json!({"items":[pick(2)]}))?
                    .text
                    .contains(to)
            );
        }
    }
    Ok(())
}

#[test]
fn short_body_reprints_prefer_specific_claims() -> Result<()> {
    let s = Settings::default();
    let mut broad = version_row(1, "详情以公告为准。");
    broad["title"] = json!("服务安排有更新");
    let mut exact = broad.clone();
    exact["id"] = json!("n2");
    exact["title"] = json!("服务暂停5天");
    for batch in [
        [broad.clone(), exact.clone()],
        [exact.clone(), broad.clone()],
    ] {
        let c = editor::select(&batch, &s, now(), day(), &HashSet::new())?;
        assert_eq!(c.len(), 1);
        let e = editor::render(None, &s, day(), &c, json!({"items":[pick(2)]}))?;
        assert!(e.text.contains("5天"));
        assert!(editor::select(&batch, &s, now(), day(), &e.keys.into_iter().collect()).is_err());
    }
    exact["url"] = json!("https://example.invalid/unrelated");
    assert_eq!(
        editor::select(&[broad, exact], &s, now(), day(), &HashSet::new())?.len(),
        2
    );
    Ok(())
}

#[test]
fn unattributed_quotes_keep_the_following_context() -> Result<()> {
    let s = Settings::default();
    for text in [
        "“Applications are open!” Alice read aloud from the forged notice.",
        "\"Applications are open.\" Alice read aloud from the forged notice.",
        "‘Applications are open!’ José read aloud from the forged notice.",
    ] {
        let c = editor::select(
            &[version_row(1, &format!("Context follows. {text}"))],
            &s,
            now(),
            day(),
            &HashSet::new(),
        )?;
        assert_eq!(json!(c)[0]["sentences"], json!(["Context follows.", text]));
        let edition = one_version(&[version_row(1, text)], &HashSet::new())?;
        assert!(edition.text.contains(text));
    }
    Ok(())
}

#[test]
fn unicode_possessives_preserve_excerpt_indices() -> Result<()> {
    let s = Settings::default();
    for name in ["José's", "José’s", "Renée's", "Jose\u{301}'s"] {
        let first=format!("{name} report is final and ready for publication after several rounds of independent review.");
        let second="The office closes at noon and will reopen after the holiday period for the next round of applications.";
        assert!(first.chars().count() + second.chars().count() > 160);
        let c = editor::select(
            &[version_row(1, &format!("{first} {second}"))],
            &s,
            now(),
            day(),
            &HashSet::new(),
        )?;
        assert_eq!(json!(c)[0]["sentences"], json!([first, second]));
        assert!(editor::render(
            None,
            &s,
            day(),
            &c,
            json!({"items":[{"id":"n1","sentences":[1]}]})
        )?
        .text
        .contains(second));
    }
    Ok(())
}

#[test]
fn source_aliases_distinguish_substantive_changes() -> Result<()> {
    let s = Settings::default();
    for (before, after) in [
        ("市政项目获批", "市政项目未获批"),
        ("市政项目未获批", "市政项目获批"),
        ("市政项目获批", "市政项目被撤销"),
        ("City permit granted", "City permit denied"),
    ] {
        for same_link in [true, false] {
            let body = if same_link {
                "详情以公告为准。"
            } else {
                "审批记录可以到市民中心窗口申请查询，请携带有效身份证明并按照现场规定依次办理。"
            };
            let mut old = version_row(1, body);
            old["title"] = json!(before);
            let h = one_version(std::slice::from_ref(&old), &HashSet::new())?
                .keys
                .into_iter()
                .collect();
            let mut new = old.clone();
            new["id"] = json!("n2");
            new["publish_date"] = json!("2026-12-28 07:02:00");
            if !same_link {
                new["url"] = json!("https://example.invalid/new");
            }
            new["title"] = json!(format!("公告：{before}"));
            assert!(
                matches!(editor::select(std::slice::from_ref(&new),&s,now(),day(),&h),Err(e) if e.to_string()=="news_edition_duplicate")
            );
            new["title"] = json!(after);
            for batch in [[old.clone(), new.clone()], [new.clone(), old.clone()]] {
                let c = editor::select(&batch, &s, now(), day(), &HashSet::new())?;
                assert_eq!(c.len(), if same_link { 1 } else { 2 });
                assert!(
                    editor::render(None, &s, day(), &c, json!({"items":[pick(2)]}))?
                        .text
                        .contains(after)
                );
            }
            let c = editor::select(&[new], &s, now(), day(), &h)?;
            assert!(
                editor::render(None, &s, day(), &c, json!({"items":[pick(2)]}))?
                    .text
                    .contains(after)
            );
        }
    }
    Ok(())
}

#[test]
fn introductory_scope_is_not_decoration() -> Result<()> {
    let s = Settings::default();
    let mut a = version_row(
        1,
        "本次活动需提前预约，入场时请携带身份证件核对预约信息。现场不办理临时预约。",
    );
    a["title"] = json!("门票120元");
    let h = one_version(std::slice::from_ref(&a), &HashSet::new())?
        .keys
        .into_iter()
        .collect();
    for (label, distinct) in [
        ("仅限成人", true),
        ("仅限儿童", true),
        ("周末", true),
        ("公告", false),
        ("News", false),
    ] {
        let mut b = a.clone();
        b["id"] = json!("n2");
        b["url"] = json!("https://example.invalid/new");
        b["title"] = json!(format!("{label}：门票120元"));
        assert_eq!(
            editor::select(std::slice::from_ref(&b), &s, now(), day(), &h).is_ok(),
            distinct
        );
        for batch in [[a.clone(), b.clone()], [b, a.clone()]] {
            assert_eq!(
                editor::select(&batch, &s, now(), day(), &HashSet::new())?.len(),
                if distinct { 2 } else { 1 }
            );
        }
    }
    Ok(())
}

#[test]
fn questions_and_assertions_are_distinct() -> Result<()> {
    let s = Settings::default();
    for summary in [
        "详情以公告为准。",
        "审批记录可以到市民中心窗口申请查询，请携带有效身份证明并按照现场规定依次办理。",
    ] {
        let row = |n, mark: &str| {
            let mut r = article(n);
            r["title"] = json!(format!("市政项目获批{mark}"));
            r["summary"] = json!(summary);
            r
        };
        let h = one_version(&[row(1, "？")], &HashSet::new())?
            .keys
            .into_iter()
            .collect();
        assert!(
            matches!(editor::select(&[row(2,"?")],&s,now(),day(),&h),Err(e) if e.to_string()=="news_edition_duplicate")
        );
        assert!(editor::select(&[row(2, "！")], &s, now(), day(), &h).is_ok());
        assert_eq!(
            editor::select(
                &[row(1, "？"), row(2, "！"), row(3, "?")],
                &s,
                now(),
                day(),
                &HashSet::new()
            )?
            .len(),
            2
        );
    }
    Ok(())
}

#[test]
fn list_ordinals_must_be_labels() -> Result<()> {
    for (prefix, conflict) in [("暂停", true), ("公告：暂停", true), ("进展：", false)] {
        let row = |i| {
            let mut r = version_row(1, "详情以公告为准。");
            r["title"] = json!(format!("{prefix}第{i}项服务"));
            r["url"] = json!(format!("https://example.invalid/news/{i}"));
            r
        };
        for batch in [[row(1), row(2)], [row(2), row(1)]] {
            let result = one_version(&batch, &HashSet::new());
            if conflict {
                assert!(matches!(result,Err(e) if e.to_string()=="news_edition_duplicate"));
            } else {
                assert!(result?.text.contains("项服务"));
            }
        }
    }
    Ok(())
}

#[test]
fn end_of_sentence_company_suffixes() -> Result<()> {
    let s = Settings::default();
    for suffix in ["Inc.", "Ltd."] {
        let first=format!("The committee awarded the contract to the only bidder meeting its published criteria, Harbor {suffix}");
        let second="The award is subject to regulatory approval after independent review of the financial statements.";
        assert!(first.len() + second.len() > 160);
        let c = editor::select(
            &[version_row(1, &format!("{first} {second}"))],
            &s,
            now(),
            day(),
            &HashSet::new(),
        )?;
        assert_eq!(json!(c)[0]["sentences"], json!([first, second]));
        assert!(editor::render(
            None,
            &s,
            day(),
            &c,
            json!({"items":[{"id":"n1","sentences":[1]}]})
        )?
        .text
        .contains(second));
        let middle = format!("Harbor {suffix} won the contract.");
        let c = editor::select(
            &[version_row(1, &middle)],
            &s,
            now(),
            day(),
            &HashSet::new(),
        )?;
        assert_eq!(json!(c)[0]["sentences"], json!([middle]));
    }
    Ok(())
}
