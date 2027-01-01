# 每日新闻 P1 内容核心隔离验证

以 dd8ef5c8 为基线，承接 #817 的供稿、筛选、编辑和完整排版。仅测试构建编译本模块，使用模拟数据和回环传输。验收综合、AI 两稿、异常及无稿停止、超时和取消。撤回本阶段改动即可回退，没有持久化状态。

## 2027-01-01 · 第十六轮评审的本地验证

基于 #829 的 77bae4f4。以下四项在本地修正，一项保留为真实编辑验收。仅使用模拟供稿、模拟编辑和本机回环。

- [整批超限](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5117001367)在原实现复现整批拒绝。

  新场景 daily-news/editor-budget 模拟八页共 160 条长稿。综合版和 AI 版分别只发起一次编辑，保留 160 个标题和引用。请求超过 512
  KiB 时从最早的报道开始整段省去摘要。仅凭标题入稿仍保留原始出处，拒绝引用只出现在省略摘要里的数字。共用供稿不变，较早报道可用于概括的细节会减少。

- [网址尾段](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5117001358)原先会露出右括号后的路径和数字。回归覆盖单独的右括号、外层括号和地址内配对括号，路径数字不能作为摘要证据。
- [来源域名根点](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5117001363)仅在已知主机比较时规范化。覆盖带点和不带点的来源地址、子域名、原始链接不变和点分名称照录。
- [分组排除词](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5117001373)复现组首跳过后生成被排除的「其他新闻」。改用无文字分隔线，条目和出处不变。
- [汉字数量](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5117001370)按负责人确认的边界保留数字校验，未新增汉字语义解析。真实模型需对照「一百个名额」和「两百个名额」，并保留「一旦开放」的正常语义。程序仍可能放过汉字数量改写，此项未验收。

统一专项 20270101143935-668c1aa2e4 共 29 项通过，无跳过。测试框架 15 项通过。未调用真实供应商或模型，未发送消息。

本次 `pnpm check:pr:auto`
通过轻量、重型 Rust 和 PostgreSQL 三层。默认构建 894 项通过、3 项忽略，全功能构建 909 项通过、235 项忽略。两种构建均通过全部 29 项新闻测试，两组严格 Clippy 通过。

临时数据库 31 组共 238 项通过，无失败或忽略。操作流程冒烟通过，专用实例已停止并清理。日志为 .local-testing/daily-news-auto-20270101-224045.log。完整检查后仅补录结果、接入需求并复查文档与差异。

### 后续接入需求（待公共方案确认）

内容风格与样稿管理 V1.0 尚在设计。新闻需要按授权范围读取已确认的自然语言风格和参考样稿，传回同批试稿供续改、差异预览或取消。公共方案拟复用 Person
Foundation 的身份、权限与确认，承接风格生效、版本恢复和范围隔离。确认风格不批准具体稿件或发布。

新闻保留条数、选题、供稿、时效、上期对照、成稿及后续投递职责。P1 继续使用内存中的同批试稿，不另建通用管理、存储和确认流程。

## 2027-01-01 · 供稿测试拆分与分组修正

- [供稿实现](../../runtime/sidecar/src/daily_news/provider.rs)保留原私有 tests 模块声明。
- [九项测试及辅助代码](../../runtime/sidecar/src/daily_news/provider_tests.rs)迁至同目录。
- 调整统一目录的九处路径，迁移前后 Cargo 发现的 28 个测试全名完全一致。
- 五处回环响应复用 Sidecar 的 local_http::respond。通用请求读取限制为 64
  KiB，新闻需要核对原始请求头和最高 512
  KiB 的编辑请求，因此保留新闻的读取辅助函数。没有修改共享服务。
- [分组回归](../../runtime/sidecar/src/daily_news/tests.rs)先复现「社区生活」首条跳过后，下一条落在「AI 工具」下。修正后保留同组分类，新分类覆盖，空组不显示。原分类的数字或点分名称无法在后续条目核对时不沿用，已有前组时用「其他新闻」分隔。分组名称的语义仍由编辑负责。
- 负责人决定不增加跨日人工改稿逻辑。沿用应播日和取稿时效，跨午夜继续使用同一批次仍可能显示原日期。
- 统一专项 20270101135635-24ae77af6b 的 28 项各执行一次，无失败、无跳过。框架 15 项通过。仅使用模拟供稿和模拟编辑。
- 本次 `pnpm check:pr:auto`
  一次通过轻量、重型 Rust 和 PostgreSQL 三层。两组严格 Clippy 通过。默认 893 项通过、3 项忽略，全功能 908 项通过、235 项忽略。两种构建的每日新闻均 28 项通过。
- 临时数据库 31 组共 238 项通过，操作流程冒烟通过。专用实例已停止并清理。日志为 .local-testing/daily-news-auto-20270101-215656.log。完整检查后仅补录本节并复查格式和差异。

## 2027-01-01 · 主编试稿后的调整

以[能力卡](../../skills/daily-news/README.md)和[编辑契约](../../skills/daily-news/news-editor/SKILL.md)为准。下方 v0.2 及更早样稿保留历史证据。旧的一至两页取数、默认逐条展示原标题和来源链接、按链接长度计算正文预算的要求已取消。

### 旁聊实测与人工选稿

以下取自旁聊交接，未经本轮重新请求或复核原始响应。北京时间 2027-01-01，聚合数据 850 共成功 8 次，每次 20 条。

| 实测顺序 | 24 小时内 | 按链接或完全相同标题首次新增 |
| -------- | --------- | ---------------------------- |
| 科技 1   | 5         | 5                            |
| 综合 1   | 20        | 20                           |
| 综合 2   | 20        | 3                            |
| 综合 3   | 20        | 20                           |
| 热点 1   | 20        | 7                            |
| 财经 1   | 4         | 4                            |
| 科技 2   | 0         | 0                            |
| 热点 2   | 20        | 4                            |

综合前两页间隔约 13 分钟，重复 17 条。最后一页于 19:35:34 补取。按该时刻重算，24 小时内 109 条、去重后 63 条，48 小时内 136 条、去重后 90 条。均为全栏目候选。节假日单日样本不代表长期供给。

综合单页 20 条人工选出 9 条。前七次共 140 条，24 小时内 89 条、去重后 59 条，选出 15 条。补看热点 2 后没有重编全部 160 条。

科技首页 24 小时内仅 5 条，无合适 AI 专题，放宽到 48 小时时试出 8 条。旁聊使用真实供稿和人工模拟编辑，个别外部核对不进入产品流程。没有正式模型运行或群发。

### 本地隔离复现

- shared-supply 使用模拟材料构造相同的总量和时间分布，不复制真实文章。真实 Rust 逻辑按八页约定发起回环请求，再分别取 63 和 90 条候选。沿用直接来源、时间戳和同文证据，不把旁聊统计中的同标题当作删除更正稿的依据。
- 两个群的计划在同一模拟租户、采集授权和日期下共用一批。两次成稿和一次圆点改稿合计 8 次取数、3 次编辑。不同授权、不同日期、跨租户及编辑前撤权被拒。显式时长和周一覆盖继续有效。
- 旧断言迁移到内部逐条核对原标题、来源名、原始路由和参数。正文验证日期、星期、默认编号、单句、不露链接、文末去重和落款。用长标题与长摘要验证整条预算，继续验证超限尾项和拒绝伪造引用。
- 以下摘自模拟程序输出。模拟编辑预先给定选稿和摘要。真实模型的选题、改写、语义去重及进展识别仍待验。P1 未实现正式账户每日扣次、跨进程共享、私聊保存、期次或外发。

```text
综合新闻 · 01月01日 星期五
1. 城市图书馆周五闭馆时间延至 21 时。

2. 河岸步道北段本周开放。

3. 周末增开夜班车。

来源：模拟资讯 / 模拟交通报
🌸 秦托邦 · 二花编辑
```

```text
AI 新闻 · 01月01日 星期五
1. 手机断网也可用语音模型转写方言。

来源：模拟资讯
🌸 秦托邦 · 二花编辑
```

### 本次验证结果

- 沙箱拒绝回环监听，按 Sidecar 运行要求在本机回环重跑。旧版正文链接和来源计数断言按新契约迁移。Rust 专项 28 项通过，框架 15 项通过。
- 修正测试辅助函数冗余闭包并补充来源与简报名网址反例后，统一专项 20270101114633-f01756f925 共 28 项通过，无失败或跳过。
- 本机 `pnpm check:pr:auto`
  的轻量、重型 Rust 及两组严格 Clippy 通过。默认 893 项通过、3 项忽略，全功能 908 项通过、235 项忽略。新闻 28 项在两种构建均执行通过。
- 首次总命令在 PostgreSQL 层退出。额外传入协作测试专用数据库地址使该模块要求独立启用，156 项失败。该一次性库已停止并清理。
- 另建隔离实例，仅向标准入口传入一次性 Sidecar 库地址，用 `pnpm check:pr:postgres`
  重跑完整数据库层。31 组 238 项通过，无失败或忽略，操作流程冒烟通过。实例已停止并清理。未改门禁，各层分次完成。
- 本机日志保存在工作树的 .local-testing 目录，文件名为 daily-news-auto-20270101-194619.log 和 daily-news-pg-20270101-195956.log。检查结束后仅补录报告并复查文档与差异。

## 2027-01-01 · P1 精简方案 v0.2

本地基线 3564cf27。按主编确认的 v0.2 和后续直接证据决定更新[能力卡](../../skills/daily-news/README.md)与[编辑契约](../../skills/daily-news/news-editor/SKILL.md)。以下结论仅限测试构建。后面的既往记录用于追溯，冲突处以本节为准。

| 模组           | 本次变化                                                                            | 实际核验                                                                                                                  |
| -------------- | ----------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| 供稿与上期对照 | 移除跨多期恢复推断和旧副本编号继承，只保留实际入稿来源作为跨期证据                  | last-issue 检查周一对照周五，同租户、群和计划最近确认的一期。首期无历史。其他范围、未来或无确认时间的记录均不参与         |
| 编辑输入       | 日期、标题与可选已刊摘要只作对照，无上期编号、链接、凭据、群标识或工具              | 回环检查一页供稿和一次编辑。上期完全同文不入选，改写稿和扩大范围稿可见。模拟编辑选进展，程序拒绝引用上期或借用其数字      |
| 对话试稿       | 复用偏好、风格说明、样稿和全稿上限。12 条、只改风格仍为 12 条、改为 8 条、再试 5 条 | trial 检查四次同批改稿，每轮一次编辑，过期材料停止。模拟确认第三版，取消第四版后下一期仍按 8 条请求；仅一条合格时只出一条 |
| 选稿与排版     | 允许两字标题和有供稿依据的数字分类。按优先级保留连续完整条目                        | priority 核对逐条及文末标源，首条超限明确停止，中间长稿超限不拿短稿补位，预算外非法引用和危险输出仍拒绝                   |
| 单条降级       | 超长但安全的摘要整体省略。须附摘要却无法使用时跳过该条                              | 跳过条目的分类、内容、出处和对照均不保留。伪造来源、错数、危险字符、冲突选择仍然整稿拒绝                                  |

### 复验与历史差异

- 初次运行旧 24 项有 3 项仍要求累计历史、继承旧副本编号或超长摘要整稿失败。latest、deduplication 和 editor 保留旧材料，按 v0.2 核对直接证据与降级结果。已刊范围只看上期，更早的新闻可能再次入选。
- 独立只读复核发现跳过条目时分类可能转移给下一条。priority 在修复前复现“42 场活动”残留，修正后通过并复核。新回环首次因模拟 HTTP 换行写法错误失败，修正响应后通过。
- 统一运行 20270101103452-bc7b664247 的 27 个精确选择器各执行一次，零失败、零跳过。直接 Rust 专项 27 项通过，框架 15 项通过，默认及全功能严格 Clippy 通过。旧五份模拟样稿与本次输出逐字一致。
- 没有获准使用的真实供稿、成稿对照及真实编辑模型，本轮没有删除或扩展数字及网址识别逻辑。沿用网址、已知来源及子域名遮蔽和同条可见点分名称照录，不推断其他用途。
- 后续须在同一批获准真实材料上对照数量、单位、误拒、错数和链接遗漏。编辑语义去重、更正、排序、语气和摘要忠实性均未作真实验收。没有新增付费请求。

在 2027-01-01 本地执行
`pnpm check:pr:auto`，轻量、重型 Rust 与 PostgreSQL 三层均通过，用时 14 分 37 秒。默认 Rust
892 项通过、3 项忽略，全功能 907 项通过、235 项忽略。每日新闻在这两种配置中均执行 27 项。独立 PostgreSQL
31 组共 238 项通过，无失败或跳过。专属临时库已停止并清理。仅在完整检查后补录本段，另验文档格式和差异。

### 第三轮模拟样稿

以下为回环响应经实际成稿逻辑生成的模拟内容，地址不可用于真实阅读。

```text
早上好，今天看看 AI · 12月28日
工具
• 手机方言转写新增离线模式
断网也能转写，暂不支持多人对话。
来源：模拟资讯 https://news.example.invalid/s/1

• 代码助手开放本地索引
索引留在本机，可按项目关闭。
来源：模拟资讯 https://news.example.invalid/s/2

• 文档问答增加原页定位
点引文可查看原页，暂不支持扫描件。
来源：模拟资讯 https://news.example.invalid/s/3

• 视频编辑器支持按说话人检索片段
来源：模拟资讯 https://news.example.invalid/s/4

应用
• 市图书馆试用语音检索地方志
来源：模拟资讯 https://news.example.invalid/s/5

• 博物馆为听障观众试行实时字幕
来源：模拟资讯 https://news.example.invalid/s/6

• 开源小模型公布端侧能耗评测
来源：模拟资讯 https://news.example.invalid/s/7

• 高校开放古籍手写字识别样本
来源：模拟资讯 https://news.example.invalid/s/8
```

试稿和上期记录均为内存模拟。P2 对接私聊身份、授权和预览归属，P3 核验最新预览、确认保存、取消、过期刷新和回读，P4 提供可信已刊记录、正式投递授权、防重和结果不明不重放。

未新增正式入口或数据库。退回本次精简前的行为须连同契约和测试目录一起恢复到 3564cf27，不涉及持久化迁移。

## 2026-12-28 版本与历史验收依据

九轮评审后，负责人明确批准由二花在一次调用中选择、概括、分组和排版。取消每篇 6 句、句子下标、原文摘编、标题语义特判、固定样式与多跳版本推断。以下是当前验收依据。历史章节和提交保留当时的要求、失败证据和验证结果。

| 模组                                                      | 本期变化                                                           | 可核验结果                                                                                |
| --------------------------------------------------------- | ------------------------------------------------------------------ | ----------------------------------------------------------------------------------------- |
| [供稿](../../runtime/sidecar/src/daily_news/provider.rs)  | 聚合数据 850 协议，受限客户端、每次请求复核                        | 只用回环模拟，超时或撤权阻断后续请求                                                      |
| [筛选](../../runtime/sidecar/src/daily_news/editor.rs)    | 直接来源和时间、完整文字重复、明确排除                             | 更正不因共用一段说明丢失，排除更正不让旧版重新入选                                        |
| [编辑](../../skills/daily-news/news-editor/SKILL.md)      | 模型可写一句摘要或只选原标题，理解自然语言要求。参考样稿仅投影版式 | 程序核验引用、结构、显示、数字字面值与预算，附原标题和来源                                |
| [隔离测试](../../runtime/sidecar/src/daily_news/tests.rs) | 旧场景按产品结果合并，扩充回环样稿和边界对照                       | 本次专项 `20261228125605-d4c52a0b17`，24 个场景各执行一次，零失败、零跳过。框架 15 项通过 |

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

### 本轮独立复核

两路只读复核覆盖编辑契约、来源历史和测试有效性。第一轮测试误按输入顺序选取了已按时间排序的稿件，改为核对选中标题。四个独立反例在修复前失败，复验全部通过。

- excluded-update 验证同一来源的更正被明确排除时，旧版本不再回流。
- historical-copy 与 latest 对照跨来源已刊同文和同来源 A → B → A 的明确恢复。
- homepage 说明同一网站首页不能证明两篇稿件同源；url-bytes 用空摘要和同时成稿独立验证查询字节。
- numbers 验证原稿时间 23:00 可以照录，23:01 和其他候选的数字不能借用。同步了实际提示来源及版式限制。

程序只核对数字字面值出现在同条材料；数量关系、单位、否定、因果与一句话是否忠实仍是模型质量要求。模板字段和模型输出均受限，展示示例不进入当日事实材料。输入请求最多 512
KiB，编辑响应最多 64 KiB，选择 JSON 最多 16 KiB。预算外的非法尾项也拒绝。

### 旧 50 个场景的承接

旧版
[3d6ed041 测试](https://github.com/qintopia-agent-studio/qintopia-agent-os/blob/3d6ed041242ddd8bb6c94576deee96af6def8ea5/runtime/sidecar/src/daily_news/tests.rs)
和下方九轮共 33 条讨论保留。旧版 50 项通过记录属于旧协议。新版验证不声称执行了已取消的断句或语义特判。

| 旧目录编号                                                                                                               | 本次去向                                                                                                                           |
| ------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------- |
| source-contract、source-options、settings、screen、queue-timeout、cancel-pages、http、routes、url-bytes                  | 保留供稿格式、配置、回环、栏目、排除、来源、时效与隔离                                                                             |
| editor、structure、templates、samples                                                                                    | 改验自由摘要、无额外字段、条数、完整入稿、预算与样稿                                                                               |
| latest、restore、same-second、tied-time、lineage、aliases、link-ids、deduplication                                       | latest、same-second、deduplication、historical-copy、homepage、excluded-update。只使用直接证据，取消多跳传递和依赖特定键数量的断言 |
| reprint、renumber、specific、short-body、absent                                                                          | reprint、alternatives、corrections。保留不同标题的可见性和重复引用拒绝，语义转载由编辑判定                                         |
| numbers、number-groups、words、revisions、corrections、ranges、meaning、prices、subjects、units                          | numbers、corrections。正文、数字、单位差异交给编辑，不按局部数值或文字符号合并                                                     |
| english-summary、quotations、possessives、quoted-possessives、quoted-units、punctuation、quote-end、attribution、accents | english-summary、editor。以完整供稿和受限输出替代精确句界，下标协议已取消                                                          |
| statements、scope、questions、ordinals、suffixes                                                                         | 见下表，本次不再维护标题解析或缩写名单                                                                                             |

### 第九轮五项与真实模型待验

| 历史问题   | 本次程序验证                                                                          | 真实模型验收                                     |
| ---------- | ------------------------------------------------------------------------------------- | ------------------------------------------------ |
| 否定更正   | corrections、alternatives 保留获批与未获批；latest 淘汰明确旧稿，reprint 过滤完全重复 | 识别撤销，不把辟谣写成肯定；同一事件通常只报一次 |
| 冒号限定   | 保留“公告”和“仅限成人”前缀，不做截断                                                  | 成人票价不能扩展到所有人                         |
| 疑问与断言 | 两者均可见，保留原标点；仅改变问号字形也不宣称全文相同                                | 疑问不能概括为已确认，单纯标点差异不重复报道     |
| 列表序号   | 同秒同编号不同内容分开引用，反序不丢失，冲突版本不可同选                              | 分清服务编号和列表标签，材料矛盾时放弃           |
| 公司缩写   | english-summary 覆盖句中及句末 Inc.，长段全文交给编辑                                 | 概括时保留其后监管审批条件                       |

另验主题相关性、重点排序、不同模板、旧样稿事实隔离和单位归属。模拟模型提供对照输出，只能验证协议与成稿逻辑。P1 没有把历史文字提供给模型，不能证明跨期语义去重。

### 第十轮集中复核

在 92c8ee30 上加入对照后，19 项通过、5 项失败。集中调整后，专项 20261228131758-293993715b 通过 24 项，零跳过。五份模拟成稿逐字匹配下文，未接入真实服务。

- [数字](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074271193)
  核对完整字面值。07:30 与 23:00 不能拼成 23:30，1,200 与 3,450 不能拼成 3,200。仍不判断数字描述的对象。
- [同文来源](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074271204)
  同一链接换编号，只有直接相符且标题、非空正文相同时保留旧编号依据。正反顺序、异文和后续旧稿均有对照，不沿继承的编号继续推断。
- [候选互斥](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074271210)
  回环核对实际请求中的批内互斥对。生成和复核共用判断条件，违规同选仍拒绝，不泄露供应商编号。
- [参考版式](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074271216)
  回环核对数字编号、短横线、圆点、缩进和分行的差异。旧文字与数字被遮蔽。真实模型能否按风格仿排另验。

### 第十一轮集中复核

在 b7bca32a 上加入对照后，21 项通过、3 项失败。回环先在正文链接泄露处失败，旧请求也没有预算字段。独立复核补充的中文路径与其他域名案例在首次修复后仍失败。

最终专项 20261228134323-4175e67193 共 24 项通过，零跳过，五份模拟样稿逐字一致。

- [直接同文副本](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074513900)
  原始时间与直接相同来源、同标题和非空摘要的最新时间分开保留。07:05、07:15 旧稿拒绝，07:25 的进展可入选。独立来源 07:15 到 07:18 的进展不受另一来源 07:20 的影响。
- [预览预算](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074513909)
  核对同一条新闻在正式、3500、84 和超上限预览下的实际请求、原标题与来源开销。84 字模拟只给标题与出处，带摘要则超限。只验输入和成稿，不证明真实模型会主动压缩。
- [数字枚举](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074513918)
  12,15 可分别引用；1,200 与 1,234,567 保持完整。逗号后三位按分组处理，无法据此证明语义和单位正确。
- [来源回显](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074513925)
  仅编辑视图遮蔽供稿回显的来源域名和带路径的域名链接，包括中文路径。路径内的 42、93 不能作为摘要数字依据。保留 Node.js 名称，成稿保留原标题和完整出处。未建设通用脱敏服务。

### 第十二轮集中复核

在 c79e452c 上新增对照，19 项通过、5 项失败。修复后独立复核发现紧邻域名的正文被误遮蔽，单项复现。修正后专项 20261228140722-7c543a5d5e 实际执行 24 项，零失败、零跳过。样稿逐字一致。

- [更正](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074742221)
  更正稿带网页链接时仍按直接来源比较时间。两个输入顺序都保留取消开放的消息。编辑输入中仅链接被遮蔽，内容依据仍来自供稿。
- [国际化域名](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074742235)
  用现有 URL 库核对来源域名。回环验证中文、ASCII 写法，成稿仍绑定完整出处。无空格输入保留取消的场次。限定为普通网页链接和供稿来源，不覆盖任意混淆文本。
- [科学计数法](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074742244)
  原样引用 1e3、2e4、-1.2E-06 通过。重组或单独提取指数拒绝，未增加单位换算或语义推断。
- [点分名称](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074742252)
  同条文字中的 Node.js 可原样引用。新造域名、追加路径或查询拒绝。不维护产品名列表，也不根据名称判定网站信誉。
- [换行](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074742258)
  LF、CRLF 和 CR 的参考样稿得到相同版式，空行和末尾换行均保留。

### 第十三轮集中复核

在 bbb374da 上新增对照，20 项通过、4 项失败。修复后专项 20261228142850-831f8a8389 实际执行 24 项，零失败、零跳过。五份模拟样稿逐字一致。

- [新版依据](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074976864)
  供稿摘要中的网页链接先遮蔽再查剩余文字。明确同源新版的标题若不宜展示，新旧两版都不选。两种顺序均核对，其他新闻不受影响。
- [转载域名](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074976869)
  回环核对来源的镜像子域名遮蔽与 Node.js 保留，拒绝摘要引用已遮蔽的地址。未标注用途的陌生点分名称只能原样照录，不猜它是不是产品或站点。
- [异域文字](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074976873)
  不能确定陌生国际化域名从哪个汉字开始时，仅遮蔽可确定的地址后缀和路径。对照验证紧邻域名的取消事实和 12 场仍可见，完整地址不再出现。
- [连续区间](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5074976877)
  连续数字使用破折号或波浪号连接时核对整体。5–10 与 20–30 不能拼成 5–30。用文字或分隔空白描述的数量关系仍由编辑判断。

### 第十四轮集中复核

在 7786e232 上加入反例后，21 项通过、3 项失败。修复后专项 20261228145018-9da7664d9a 执行 24 项，零失败、零跳过。五份模拟样稿逐字一致。

- [展示字段](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5075191022)
  独立读取并校验供稿编号、来源链接和发布时间。新版缺署名、类型无效或摘要为 null 时，两个顺序下均不选择两版，其他新闻可选。来源证据无效时不得据此淘汰旧稿。
- [地址后文](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5075191036)
  标题和摘要对照圆括号、方括号、引号和尖括号等分隔。编辑视图保留取消事实，能引用 12 场。标题含显式协议地址的新版仍按不宜展示处理。
- [带符号区间](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5075191045)
  区间两端复用相同数字格式。带符号整数、小数和科学计数法的连续区间可照录，不可拼接。程序不判定数字的适用对象。

### 第十五轮集中复核

在 a8d3bbaf 上新增对照后，22 项通过、2 项失败。修正后专项 20261228151128-d50cc151d7 实际执行 24 项，零失败、零跳过。五份模拟样稿逐字一致。

- [地址内部括号](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5075409128)
  方括号内的主机和地址内部配对的括号随链接遮蔽。模拟 IPv6、混合与嵌套括号对照中，路径数字 42 不可引用，保留外层括号后的 12 场。
- [栏目变化](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/829#discussion_r5075409141)
  栏目约束仅影响选稿。指定科技栏目时，同源改标的新版不选，旧稿也不回流，其他合格稿保留。反向顺序结果一致，不限栏目时可选更正。

负责人确认仅按直接证据遮蔽网址、已知来源及子域名。同条可见名称可原样引用，不推断陌生点分词的含义。编辑效果仍需另行验收。

## 早期模拟样稿

固定模拟响应经真实回环处理和排版生成。下列链接均为模拟。综合与同批换模板使用同样两条新闻。反馈要求文化在前、圆点、标题清楚时省略摘要、逐条标源。

### 综合

```text
综合新闻 · 12月28日
1. 夜间公交延长运营
河岸线从周五起延长运营，末班车改为 23 时。
来源：模拟城市交通报 https://news.example.invalid/20261228/0

2. 图书馆开放声音档案
可按年代查找首批 36 段街巷录音。
来源：模拟公共文化周刊 https://news.example.invalid/20261228/1
```

### AI

```text
AI 简报 · 12月28日
端侧应用
◆ 方言识别增加离线模式
手机可离线转写方言，暂不支持多人对话。 [1]

推理成本
◆ 开源模型发布能耗评测
评测同时列出单次推理耗电量与响应时间。 [2]

来源
[1] 模拟语言技术报 https://news.example.invalid/20261228/2
[2] 模拟计算观察 https://news.example.invalid/20261228/3
```

### 同批换模板

```text
城市速读 · 12月28日
出行
夜间公交延长运营 — 河岸线从周五起延长运营，末班车改为 23 时。 [1]
──
文化
图书馆开放声音档案 — 可按年代查找首批 36 段街巷录音。 [2]

来源
[1] 模拟城市交通报 https://news.example.invalid/20261228/0
[2] 模拟公共文化周刊 https://news.example.invalid/20261228/1
```

### 反馈后

```text
城市速读 · 12月28日
• 图书馆开放声音档案
来源：模拟公共文化周刊 https://news.example.invalid/20261228/1

• 夜间公交延长运营
河岸线从周五起延长运营，末班车改为 23 时。
来源：模拟城市交通报 https://news.example.invalid/20261228/0
```

### 供稿不足及重复

```text
每日新闻 · 12月28日
夜间公交延长运营
来源：模拟城市交通报 https://news.example.invalid/20261228/0
```

### 无合格内容

两条重复稿仅出现一次。无有效供稿返回 news_no_valid_candidates，不调用编辑。编辑主动不选返回 news_editor_empty。均没有简报、正式期次或外发。

复现使用
`pnpm test:sidecar daily_news::provider::tests::offline_editions_and_rejected_responses -- --exact --nocapture`。

## 以下为 3d6ed041 及此前的历史验证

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

## 旧版摘编样稿（仅历史）

以下为固定模拟供稿和编辑选择经真实内容代码生成的文本。来源及链接为模拟，不能据此引用真实事件。请在对应历史提交查看当时样稿。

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
