# 每日新闻 P1 内容核心隔离验证

以 dd8ef5c8 为基线，承接 #817 的供稿、筛选、编辑和完整排版。仅测试构建编译本模块，使用模拟数据和回环传输。验收综合、AI 两稿、异常及无稿停止、超时和取消。撤回本阶段改动即可回退，没有持久化状态。

## 实现及未接入范围

| 模组                                                       | 本期实现                                       | 可核验结果                               |
| ---------------------------------------------------------- | ---------------------------------------------- | ---------------------------------------- |
| [供稿](../../runtime/sidecar/src/daily_news/provider.rs)   | 沿用聚合数据 850 列表格式和受限 HTTP 客户端    | 只连接本机回环，逐页复查，异常不启动编辑 |
| [新闻筛选](../../runtime/sidecar/src/daily_news/editor.rs) | 原字段排除、时效、来源、标题和摘要去重         | 数字更正保留，来源定位不丢失             |
| [编辑和成稿](../../skills/daily-news/README.md)            | 模拟编辑选择原文，程序复核全部下标、条数和预算 | 两种模板均可出稿，非法选择停止           |
| [隔离测试](../../runtime/sidecar/src/daily_news/tests.rs)  | 原 12 个场景和 38 个新增场景                   | 每个精确选择器实际运行一次               |

`main.rs` 只在 `cfg(test)`
编译内容模块。没有生产供稿地址、凭据读取、模型接入、群路由、数据库连接或发送调用。模拟请求仅有供稿和编辑两种路径。校验请求数量及编辑输入字段，来源链接、群目标和管理身份不进入编辑请求。供稿文字和配置偏好属于内容输入，仍需避免填入私密信息。

沿用已批准的单条清单归属
`skills/daily-news/manifest.yaml`，仅登记草稿，不注册执行能力或工作流。社区早报的来源、默认数量与历史均未改变。

## 历史缺陷和独立复核

| 编号 | 本期入口                                                   | 结论和后续                                                                          |
| ---- | ---------------------------------------------------------- | ----------------------------------------------------------------------------------- |
| N11  | queue-timeout、cancel-pages、http                          | 线程排队超时后没有迟到连接，取消和模拟期限失效不请求下一页。实际租约、发布权限留 P4 |
| N14  | screen、settings                                           | 原标题和摘要分别匹配，不折叠词内空白。计划差异展示留 P3                             |
| N15  | screen                                                     | 继承本地候选，拒绝 U+2028、U+2029 等异常字符，换行和制表符正常                      |
| N16  | screen、http                                               | 取数结束后复核，01 秒新稿保留，03 秒未来稿排除。应播日期与筛选日期分离。游标留 P3   |
| N17  | editor、templates、reprint、deduplication、english-summary | 预算外非法选项仍拒绝，完整条目和署名同时保留。模拟选择不证明真实模型选题能力        |
| N18  | source-contract、source-options、samples 及目录            | 检查实际命中数量及正反对照。跨进程和调度隔离留后续                                  |

三路独立静态评审后先加反例，四个新增测试在修复前失败，修复后通过。

- numbers 覆盖小数点前的正负号、区间和数字间隔。number-groups 防止长摘要合并原来分隔的数字。
- routes 保留原始出处及片段路由，普通锚点仍不影响去重。
- structure 拒绝用位置数组替代对象。用允许两句的模板对照正常、逆序、重复和越界，另验零句模式。

samples 补充正常稿件、异常 HTTP、业务拒绝、重复键、格式变化和空列表的回环对照。模拟编辑要求明确正常结束，缺失结束标记拒绝。

## 验证记录

执行 `pnpm test:list`、`pnpm test:harness` 和
`pnpm test:business -- --feature daily-news`。框架 15 项通过。专项
`20261228060415-c1b768911f`
共 17 个场景，17 次执行，零失败、零跳过。默认及全功能严格 Clippy 通过。

首次原生测试受本机回环权限阻断 3 项，允许回环后原 12 项通过。首次统一运行
`20261228060349-1c55a05b45` 缺少新工作树测试环境，没有计为通过。按测试指南执行
`pnpm test:setup` 后复验。没有改测试执行器、CI 或门禁。

## 首轮远端评审回归

首版 080e49b2 的本地自动检查通过轻量、重型 Rust 和一次性 PostgreSQL 三层。首轮评审的三个新反例均在修改前失败，同组原 11 项通过。集中修复后统一专项
`20261228062638-563c9611e1` 共 20 次通过，零失败、零跳过。两份稿件内容不变。

- [quotations](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5070951311)
  引语及括号内部标点不独立断句。保留后续否定，检查候选及成稿。无法确定句界时保留上下文，超长仍整句略过。
- [corrections](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5070951320)
  摘要数值参与编号、标题及链接去重。同批同编号只保留最新有效稿，时间相同且同标题取最后一条。不同编号允许编辑择一。覆盖原稿、转载、更正和跨期重读。
- [url-bytes](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5070951326)
  只解码参数名识别跟踪参数。其余查询参数按原始编码区分，来源展示保持完整。

## 第二轮远端评审回归

41352408 上新增三项反例均失败，同组原 14 项通过。初次修正使 url-bytes 中同一发布时间、相同链接及摘要的换编号转载再次入选。统一同批及跨期判定，保留原断言。专项
`20261228064933-d03974d6da` 共 23 次通过，零失败、零跳过。

- [possessives](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071086249)
  修复新增引号判断对词尾撇号的误判，覆盖直弯撇号、成对单引号及长度单位。
- [revisions](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071086235)
  数值依据同时取自标题和摘要。覆盖常见中文数字、正负和小数。保留长摘要转载判断。数字及断句规则不证明所有自然语言表达等价或事实属实。
- [latest](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071086242)
  供稿编号或规范链接存在明确的新旧版本时，先排除过时版本，防止编辑选择旧稿。覆盖两种输入次序、历史重读、旧稿单独再次出现。

P1 的 HistoryKey 仅表示内存中的来源、发布时间、数值及转载依据。P4 需要验证持久化往返和发布前复核采用相同判定，不能照搬旧版扁平字符串求交。未改数据库和执行入口。

## 第三轮远端评审回归

f5a00343 的四个新增反例在修复前均失败。补测发现引语后的普通所有格会使两句误合，随同修复。专项
`20261228071114-861170fe53`
共 27 项通过，零失败、零跳过。这里的 27 项仅指 P1 内容场景，包含原有 12 项和新增 15 项。

- [restore](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071234264)
  以同源最新版本为准，验证 120、102、120、102 四次更正，以及重复稿与更早版本不再入选。
- [same-second](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071234278)
  先排除历史中已知的同秒版本，再处理同编号、同标题或同链接的冲突。两种顺序均能保留唯一未见版本，均未见时不猜测。
- [quoted-possessives](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071234288)
  验证英文引语内部的所有格、外部否定及后续独立句子。不能保证准确解释全部非规范引号及自然语言歧义。
- [ranges](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071234301)
  保留数值上下文，区分枚举、范围、单位和限定条件。文字变化可能使带数字的稿件再次进入候选，仍需编辑判断事件是否重复。

## 第四轮远端评审回归

217d4e88 的四项新增反例修改前均失败。补充同一数字改写标题和改写时省略数字的转载对照后，发现初版误将改写当成更正。修复后专项
`20261228073320-32b952ea8c` 的 31 个内容场景均执行一次，零失败、零跳过。

- [renumber](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071379506)
  同链接换编号和换链接换编号时，标题有明确数值冲突的稿件可供编辑选择。条目序号不单独作为数量更正依据。
- [lineage](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071379513)
  模拟同一稿件先换编号再换链接。只有实际被选入成稿的报道才保留已替代的来源依据，不写入落选报道。覆盖乱序、跨批重读和后续更新。
- [quoted-units](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071379516)
  检查英尺、英寸、组合度量及所有格，不能将引语内的单位符号当作闭引号截断否定语。
- [punctuation](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071379524)
  连续标点和句子一起保留。仅有标点的内容没有可摘编句子。

再次独立复审发现，改写转载与原稿时间不同时仍可能被放行，且同秒又改链接和标题会按页序选择，后句的所有格可能影响前句闭引号。三个扩展用例修复前失败。补充单位和比较限定对照，保留原断言。
`20261228073711-a2c49d427b`
共 31 项通过，零失败、零跳过。来源判重依赖供稿编号和规范链接确实能标识报道，不能替代真实供稿质量验收。

## 第五轮远端评审回归

f19e991c 上新增三项反例修复前均失败。修复后专项 `20261228075502-79216c1c7b`
的 34 项均执行一次，零失败、零跳过。成稿与基准样稿一致。

- [meaning](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071555797)
  同源更新比对规范化后的完整标题、摘要。覆盖正文和标题的否定更正、原稿重读、恢复、更改等价符号。
- [prices](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071555804)
  数量序列相同但票价对象变化的更新可供选择，跨编号改写的转载继续去重。
- [aliases](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071555811)
  同编号、同秒且内容完全一致的来源链接随实际成稿保留，复验正反序、换号重读及内容冲突。

## 第六轮远端评审回归

23eb5bc5 上四个新增反例均先失败，原筛选和编辑 28 项通过。修复后专项
`20261228081851-8b4c8298f8` 的 38 项各执行一次，零失败、零跳过。两份样稿不变。

- [specific](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071708596)
  对同长摘要的泛化标题和两个数量版本检查全部六种排列，含泛化稿已入历史及具体稿重读。
- [absent](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071708602)
  同链换号时，摘要缺失、空串和只有空白均不作为转载证据。确认否定更正可成稿，相同标题重读去重。
- [link-ids](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071708606)
  同秒同版同链的不同编号均保留，正反序验证换链改题和摘要变化。
- [words](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071708609)
  标题与长摘要区分 now here 和 nowhere，中文换行重排仍去重。

## 第七轮远端评审回归

c9a35a66 上三个新反例在修改前失败，原筛选和编辑 32 项通过。专项
`20261228084001-ff893ca868`
的 41 项各执行一次，零失败、零跳过。综合、AI 两稿与基准相同。

- [tied-time](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071885694)
  前一轮把同秒冲突过滤提前到了来源遍历，导致旧稿淘汰不一致。现先查全组最新时间，单独核对同秒同版证据。覆盖六种排列、历史重读及没有新版时的两份候选。
- [units](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071885697)
  比对首个具体数量及其后文，覆盖时间、距离、容量和不等号更正，同链、换链和仅加标题前缀的对照。
- [quote-end](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5071885701)
  四种英文引号分别验证独立新句、合计超过 160 字和后接否定限定。此为保守分句规则，语义选句仍须编辑复核。

## 第八轮远端评审回归

3ce36475 上新增的四项反例在修改前均失败，原筛选和编辑 35 项通过。首次调整误拦了附带数量限定的名额转载判重，原 renumber 对照失败，已在推送前修正。专项
`20261228090127-43494ffdc3` 的 45 项各执行一次，零失败、零跳过。两稿与基准一致。

- [subjects](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5072056386)
  保留数值前的对象和方向，对照同价不同人群、相反变化、仅增加栏目引导语，同链和换链都验证。
- [short-body](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5072056395)
  先核对具体标题，再核对泛化标题，最终保留供稿顺序。同链的短摘要正反序都选具体稿，无关链接不合并。
- [attribution](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5072056404)
  前一轮仅凭大写起句会漏掉后置归因。收紧为引语前已有明确引述动词才尝试断句，保留伪造通知的完整限定。
- [accents](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5072056410)
  带重音字母及组合重音的姓名不再误开引号，两句合计超长仍可单选第二句。

内容层只做有限的结构判断。不同来源的改写、含糊的栏目引导语、引语及事件是否等价仍须编辑判断。无充分依据时允许保留多个候选供编辑选择，不能作为真实语义去重率或编辑质量的验收结论。

## 第九轮远端评审回归

3861c3c3 上新增五项反例在修改前均失败，原筛选和编辑 39 项通过。专项
`20261228092328-62173fe869` 的 50 项各执行一次，零失败、零跳过。两稿与基准一致。

- [statements](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5072244971)
  换号稿同时检查非数量标题的陈述，验证准许、否定、撤回及原文仅增加栏目名的对照。
- [scope](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5072244982)
  收紧上轮冒号前缀处理，保留成人、儿童、周末等范围变化。
- [questions](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5072244990)
  全半角问号等价，疑问和断言不合并，覆盖短摘要与长摘要。
- [ordinals](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5072244996)
  正反两序下，正文里的服务编号有冲突时不任选其一。保留明确的列表标签对照。
- [suffixes](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5072245009)
  公司缩写在句中的用法不拆分；句末另起英文新句时可摘录后句。

## 模拟成稿

以下为固定模拟供稿和编辑选择经真实内容代码生成的文本。来源及链接为模拟，不能据此引用真实事件。用以下命令在支持本机回环的环境重现。

```shell
pnpm test:sidecar daily_news::provider::tests::offline_editions_and_rejected_responses -- --exact --nocapture
```

```text
综合新闻（模拟） · 12月28日
01｜夜间公交延长运营
周五起，河岸线末班车延至 23 时。
来源：模拟城市交通报 https://news.example.invalid/20261228/0
02｜图书馆开放声音档案
首批上线 36 段街巷录音，可按年代检索。
来源：模拟公共文化周刊 https://news.example.invalid/20261228/1
```

```text
AI 新闻（模拟） · 12月28日
重点新闻
01｜方言识别增加离线模式
新版语音模型可在手机上完成转写，暂不支持多人对话。
其他新闻
02｜开源模型发布能耗评测
评测同时报告每次推理的耗电量和响应时间。

来源
01 模拟语言技术报 https://news.example.invalid/20261228/2
02 模拟计算观察 https://news.example.invalid/20261228/3
```

## 后续承接

保留原 #817 的 27 个场景、31 次执行所对应的全部行为。P1 继承其中 12 个内容场景，其余入口按以下分工重新验证。

- P2 接续 private-tools、profile-broker、delayed-reply、scope-term、delegate-term、revocation，保留同句提案与前驱证据反例。
- P3 接续 schedule、plans、sample-confirm、publication，覆盖应播日期、改时歧义、真实等锁和预览受理。
- P4 接续 dispatch、two-groups、withdraw、lost-ack、restart，验证正式期次归属、交接撤权及未知结果禁止重放。

真实供稿质量、许可、费用、真实模型与渠道均待单独验收。
