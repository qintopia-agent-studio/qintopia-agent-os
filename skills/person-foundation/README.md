# Person Foundation 可信工具

本包是人员共同底座的 Hermes 工具适配层，由服务端持久身份、授权、记忆、知识规则和 WorkItem 服务执行业务。二花通过既有 qintopia-tools 插件注册；岸岸使用自己的最小插件，仅允许任务上下文与结果查询。默认关闭，无生产接线。

## 请求边界

模型只提交业务参数。注册方固定 Agent，host 提供可信网关会话；`gateway_id`
来自运行环境，`sender_id`、`chat_id`、`message_id` 来自 QiWe 的
`trusted_qiwe_turn_session()`。模型无法提交 actor、Person、tenant、scope、认证信息或执行地址。Rust 以网关来源绑定解析 Person 与范围，检查当前身份版本、任职和授权，不能回退 trainer
allowlist 或旧 welcome_grants。

本地 Unix socket 仅在 `QINTOPIA_FOUNDATION_LOCAL_ENABLE=1`
时可调用，路径与 token 由受控进程环境的 `QINTOPIA_FOUNDATION_SOCKET` 和
`QINTOPIA_FOUNDATION_TOKEN` 提供，模型不可覆盖。`QINTOPIA_FOUNDATION_GATEWAY_ID`
为服务端登记的模拟网关。token 不进入工具 schema、回复或审计。单个请求为 UTF-8
JSON 一行，限 256 KiB，操作固定为 `person_foundation_tool`，协议版本为 1；响应是
`{ok,result}` 或 `{ok:false,error:{code}}`。服务端还核验同 UID 与本地 token。

业务工具包括
`context`、`save_rule`、`remember`、`history`、`dispatch`、`task_status`，以及舍长工作台工具
`workspace`、`change_knowledge`、`delegate_review`、`welcome_setting`、`welcome_approve`。拒绝或传输故障均明确返回状态；写入结果未知不自动重试。

`dispatch` 成功仅说明持久受理，`task_status`
的实际事件才说明后续执行状态。跨 Agent 只传 WorkItem 与受控 Artifact 引用。

对话理解使用 Hermes 自有 `ctx.llm.acomplete`。本地测试的脚本 completion
adapter 明确记录为
`scripted_model`，不代表真实 LLM 理解通过。模型仅产生结构化意图；有歧义、建议、引用或未能确定的内容应返回澄清，不生成写入操作。持久结果返回后才可描述保存成功。

## 舍长工作与页面同步

先用私聊 `workspace`
读取本范围真实知识版本、欢迎事项和当前在住代理候选，不能凭姓名猜 Person 或版本。`change_knowledge`
使用与 UI 相同的生命周期命令，支持保存、停止、取消未来版本；`rule` 使用
`change_rules`，设施事实、文化和经验使用
`confirm_knowledge`。Markdown 正文只作为内容，不能授予权限或改变范围。

`delegate_review` 必须指定当前在住候选与截止时间；更换或撤销携带 `expected_id`。省略
`delegate`
表示撤销。临时代理仅审核欢迎内容，原授权变化、代理过期、身份失效或退住时不再通过。代理不获得设置、发送或组织管理权限。

`welcome_setting`
明确区分仅本次（`case_ref`）与持续安排，支持期限和恢复先审。舍长的自主指令本身就是业务决定；上层发布确认、入住、入群和内容使用许可仍独立核验。此工具只保存，不发送。`welcome_approve`
绑定展示过的产物、哈希、目标与版本。

这些工具可供 Hermes 原生对话调用；当前可信 socket 仍为本地模拟门禁，不代表生产微信已接线。Web 对话仍明确标注固定例句，MD 导入与临时代理有直接表单入口。验证工具注册和业务服务不等于验证真实模型理解。

## 验证与恢复

```sh
python3 -m unittest discover -s skills/person-foundation/tests -v
python3 -m unittest discover -s fixtures/agents/anan/tests -v
pnpm skills:qintopia-tools:check
pnpm registry:check
```

本批隔离实例及其受控 socket 已启动、进程环境已设置模拟网关与本地认证绑定后，可执行真实 Python
SDK → Rust broker → PostgreSQL 校验：

```sh
QINTOPIA_FOUNDATION_SMOKE_ENABLE=1 python3 skills/person-foundation/tests/local_broker_smoke.py
```

该 opt-in 校验只接受 `synthetic-`
网关，写入并停止虚构人员的回复偏好，验证读回、条件更正、旧消息不恢复、跨范围与身份伪造拒绝；仅输出计数及边界，不输出 token、身份引用或业务内容。

关闭本地 flag 或停止 socket 服务即可停用。已写本地审计和版本不删除；恢复时先查持久状态，未知结果不重放。当前不提供生产 Profile、真实登录提供方、真实上传/外发或真实 PMS/飞书写入。

## 发布归属

二花现有 qintopia-tools 注册入口按需加载本包，因此本包源文件变更归属既有 `hermes-erhua`
重启目标。该登记经负责人确认，只复用原有部署流程，不新增服务或启用工具；本地开关、可信网关与生产接入门禁保持独立。岸岸测试替身位于 fixtures，真实岸岸接入须先核对 Runtime。

## 本地客房核对宿主

`welcome_host.py` 的 `WelcomeHost(broker, SimulatedTransport(), local_enabled=True)`
接受岸岸宿主注入的 broker 调用函数；没有生产发送器、凭据加载或模型工具注册。`deliver(work_item)`
先准备并持久领取呈现，再使用内存模拟传输，最后登记回执。未知结果通过
`recover(presentation, claim)` 回读原传输，不重发；`callback(refresh_contacts=...)`
先由服务端识别已认证持久群消息的确认依据；依赖电话时调用岸岸注入的固定只读函数，再沿原消息确认。

沿用 Unix 协议 `schema_version:1`、`agent:anan`、`trusted_context`，操作为
`person_foundation_ingress`，须独立 HOST_TOKEN。工具 `welcome_group_host`
的 action 为 pending、prepare、claim、receipt、status、confirmation_context、callback；来源投影使用
`welcome_source_projection`。DTO 与字段规范见[本地补齐契约](../../docs/plans/active/welcome-local-completion.md)及
[005数据设计](../../runtime/postgres/docs/data-design/2026-09-24-welcome-source-and-group-projection.md)。

群内使用明确事项引用及编号，例如“确认 W-… 人员1 账号1 关联住宿 关联账号 内容”，也可仅确认已核对的段。普通“同意”不产生批准。首次建档使用“建档 W-…”，姓名来自已验证申请投影。UI 与群共用确认收据、当前版本与授权，列表和办理记录分页；不新增独立欢迎导航分类。

工作账号确认的个人链接须有匹配的持久收据和具体账号/人员效果，二花普通群聊与私聊才可复用。改昵称不改变链接；撤销后旧身份失效。工作账号本身不成为自然人，PMS 的 gateway_actor 保持原门禁。早期收据缺少具体关联效果时不能自动升级成个人会话证明，须重新核对。

## 逐人电话证据与原确认复用

私有 `welcome_stay_contacts`
的 open/save/failed/status 以现有申请 WorkItem 为锚，完整读取当前范围内最多200个有效逐人入住候选后排序，不能先截姓名前20。电话只在服务内比较，不进入模型、群消息或事项元数据；页面只显示尾号、匹配状态及原因，仍需明确确认。相同号码、缺失、无效格式、读取失败与来源待同步分别表示。同行人的号码不可用主住客号码代替。

`WelcomeHost.callback(*, refresh_contacts=None)`
调用 confirmation_context 后，仅在 requires_contacts 为true时调用
`refresh_contacts(work_item,presentation)`。该固定宿主函数由岸岸包提供，返回完整状态后才调用原消息 callback。刷新generation只约束token，不进入人类决定依据；同依据可一次确认，真实依据变化拒绝旧确认。已成功消息重放回原收据；仅账号/内容效果、既有独立关系及明确“人工核对”不依赖电话读取。无完整电话依据的既有人工路径保留。详见[冻结接口](../../docs/plans/active/welcome-phone-evidence.md)。

原自动工程检查的部署apply
smoke要求受支持数据库白名单；动态本地PG端口被拒绝时记录失败，不改白名单、不把它算作通过，部署验证仍须使用原受支持环境。

## 舍长与二花最小生产接线（默认未启用）

生产源代码沿用既有二花注册入口接入共同服务。

最小工具为 `context`、`workspace`、`change_knowledge`、`remember`、`history`、
`task_status`、`delegate_review`、`candidates`。

固定网页例句、欢迎、PMS 和内部宿主能力保持原门禁。[私聊管理](#二花私聊管理)是另行授权的扩展，默认不挂载。

UI 与工具共用人员、任职、权限、知识版本及 WorkItem。保存、更正、停止和撤权按当前持久状态生效，不需要重新部署。

`context`／`workspace` 提供可信消息的 `operation_id`，生产变更必须引用它。知识条目的
`expected_version` 与 tenant 配置版本不同，应从对应返回值读取。

群聊按当前唯一群绑定解析楼栋，私聊按当前唯一有效二花任职确定范围。多范围私聊返回
`private_scope_ambiguous`，需在正确的本栋群内办理。每次操作重验身份、授权和范围；群内不披露个人历史。

生产 broker 要求不同进程用户、固定 runner
UID/GID 和批准的数据库 URL 摘要。仅保存 token 摘要，socket 目录权限为 0750，socket 权限为 0660。

固定参数：

| 环境字段                                                           | 含义或固定值                  |
| ------------------------------------------------------------------ | ----------------------------- |
| `QINTOPIA_FOUNDATION_PROFILE`                                      | `erhua`                       |
| `QINTOPIA_FOUNDATION_PRODUCTION_ENABLE`                            | `1`                           |
| `QINTOPIA_FOUNDATION_ERHUA_APPROVAL`                               | `steward-foundation-reviewed` |
| `QINTOPIA_FOUNDATION_DATABASE_URL_SHA256`                          | 经批准的数据库 URL 摘要       |
| `QINTOPIA_FOUNDATION_TOKEN_SHA256`                                 | 客户端 token 摘要             |
| `QINTOPIA_FOUNDATION_RUNNER_UID`／`QINTOPIA_FOUNDATION_RUNNER_GID` | 独立客户端用户／组            |
| `QINTOPIA_FOUNDATION_BROKER_UID`                                   | 客户端核验的 broker 用户      |

客户端沿用 `QINTOPIA_FOUNDATION_TOKEN`，不能混用
`QINTOPIA_FOUNDATION_LOCAL_ENABLE=1`。真实配置需后续部署审阅；本地同 UID 测试不证明实际多用户进程隔离已通过。

候选可用 GET `/api/workspace/candidates` 或 `candidates`
工具查询。每页最多 50 条；无权、来源不可用和无匹配分别返回，来源未核验时不可选临时审批人。

生产 `workspace` 的
`delegation.candidates=null`，`candidate_query_required=true`。这表示需要分页查询，不能理解为无人。

运行新增持久服务测试（持有独立 PostgreSQL 后）：

```sh
cargo test --manifest-path runtime/sidecar/Cargo.toml --features postgres-integration-tests \
  steward_production_minimal_tests -- --ignored --test-threads=1
```

测试使用模拟身份、群和已认证事件，验证实际服务及 HTTP。它们不证明真实 Hermes 模型理解、微信送达或生产 runner 配置。完整欢迎和入住匹配另按原业务规格联调。

## 舍长选择并保存联系渠道

舍长联系对象沿用组织授权和工作连接，独立于岸岸的客房通信配置。复用
`POST /api/preview`、`POST /api/save` 的 `set_audience`，或原 `configure_work` 的
`audience`；不要求客房工作群、PMS 权限或新迁移。原字段继续完整提交；新增 `contacts`
可省略，默认空数组，每项只有以下三个字段：

```json
{
  "subject_kind": "work_account",
  "subject_id": "<候选工作账号引用>",
  "channel_source_link_id": "<已验证渠道候选引用>"
}
```

`subject_kind` 也可为 `person`。候选来源为
`/api/workspace/candidates`，每次只提取上述三个字段，不提交整个显示对象。`operation_id`
使用当前配置操作的独立编号， `expected_version`
为 tenant 配置版本；不是知识版本，也不是渠道来源版本。首次保存前可预览；修改替换完整列表，`contacts=[]`
清空所选渠道。密码登录入口重复提交返回
`command_already_processed_refresh_state`，应刷新当前状态；已提交记录保留，不恢复已清空列表。候选可见不产生管理权或发送权。

`POST /api/audience-preview` 输入原 `collaboration`，回读新增 `contacts` 和
`contacts_current`。联系人包含姓名、渠道昵称、平台和当前核验版本；UI 用可读标签，不要要求用户填写内部编号。保存核验本栋组织管理授权、已授权个人受众、人员／工作账号来源及范围；联系人最多 20 个，同一人可以选择多个不同渠道。

`POST /api/contact-decision` 的原决策接口增加 `kind=channel`，`target`
为所选来源引用。停用、撤权或来源版本变化后拒绝沿用旧选择；这个决策不是可复用发送票据。工具
`candidates`
只负责发现候选。当前二花生产工具清单没有开放通用组织配置命令，不能据此声称自然语言已能替用户保存全部组织设置。

## Broker 停止与排空

二花生产 broker 的 socket 父目录必须由 broker 的实际内核 UID 拥有，且 group 为已配置 runner
GID、权限为
`0750`。通过启动时的本进程 socket-pair 取得 UID；不从目录 owner 推导运行身份，不增加可伪造的 owner 配置。其他用户拥有的目录在创建锁和监听之前拒绝。

Foundation
broker 收到 SIGTERM／SIGINT 后关闭监听，等待已经接收的单项请求完成。客户端 10 秒超时仍返回
`outcome_unknown`；不取消数据库工作，恢复必须沿用原 `operation_id`
读取或回放原收据。正常停止使用 SIGTERM，禁止以客户端超时或 Gateway 的 `active_agents=0`
判断数据库已排空。

等待超过 30 秒输出
`foundation_broker_drain_deferred`，保持进程存活并继续等待；部署方应暂缓替换，不强杀、不换键重放。排空完成输出
`foundation_broker_drained`
并清理 socket。到期后的人工排查和宿主停止策略仍由部署任务负责，本 PR 不修改 systemd、runner、CI、调度器或提供管理控制 API。

显式 Linux 验证入口是
`person_foundation_linux_validation::actual_production_broker_and_hermes`，要求
`QINTOPIA_FOUNDATION_LINUX_PROBE=1`、Linux
root、独立客户端用户和固定官方 Hermes 源码；缺少前提直接失败。官方源码应保存在仓库外的任务依赖缓存，避免第三方语言文件被项目源码检查误识别。它不进入自动 PostgreSQL 业务过滤，不把官方源码依赖加入 CI。实际配置和本轮证据见
[上线前差分报告](../../docs/reports/2026-10-01-steward-prelaunch-completion.md)。

## 二花私聊管理

### 能力卡与工具清单

负责人通过普通微信私聊二花，查询自己的身份和可管理群，核对已验证的申请、委派及撤销。普通居民只查本人、申请本人的入口。群管理员和专项管理员只能在指定群内执行获准动作，不能转授。个人企微关联、WeCom
Gateway、机器管理及群发布权均不在范围内。现有活动接龙、社区早报、招募及舒适区专用权限保持独立。

```yaml
capability: skills/person-foundation
profile: agents/erhua
entry: skills/qiwe
components:
  - {
      type: Plugin,
      ref: skills/qintopia-tools/variants/erhua,
      relation: 已有,
      role: 注册人员工具,
    }
  - {
      type: Tool,
      ref: qintopia_person_management_query,
      relation: 内嵌,
      role: 本人及获准范围查询,
    }
  - {
      type: Tool,
      ref: qintopia_person_management_request,
      relation: 内嵌,
      role: 申请本人核验,
    }
  - {
      type: Tool,
      ref: qintopia_person_management_prepare,
      relation: 内嵌,
      role: 预览并核对本人新回复,
    }
  - {
      type: Tool,
      ref: qiwe_comfort_private,
      relation: 内嵌,
      role: 当前私聊的舒适区专用工具,
    }
  - {
      type: runtime,
      ref: runtime/sidecar/src/person_collaboration/store/agent_management.rs,
      relation: 内嵌,
      role: 业务授权和执行,
    }
  - { type: runtime, ref: runtime/postgres, relation: 已有, role: 人员任职和审计 }
  - {
      type: contract,
      ref: broadcast_plan,
      relation: 仅契约,
      role: 隔离租户模拟播报计划,
    }
effects: [写入申请和受限委派, 回读操作记录, 无新增群发和调度]
```

| 入口                   | 模型可提供的业务参数                                                                                                   | 后台约束                                                                             |
| ---------------------- | ---------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| `management_query`     | `view` 取 `self`、`groups`、`applications`、`grants`、`history`、`plan` 或 `receipt`。最后三种分别提供群、群或回执引用 | 只读。申请及授权名单限主管理员。核对结果须有本人当前查看权                           |
| `management_request`   | `action` 取 `request_owner`、`request_access` 或 `check_reply`                                                         | 本人申请，不能选人或填账号。申请编号仅用于核对                                       |
| `management_prepare`   | `grant` 选已核实的申请引用、群、能力、动作和可选天数，`revoke` 选授权引用。`plan` 仅验模拟接口                         | 委派限主管理员。`check_reply` 只提交当前回合供后台核对，不接收确认码、批准标志或目标 |
| `qiwe_comfort_private` | 无业务参数                                                                                                             | 仅原有业务与当前可信原文，模型不能构造群发指令                                       |

```mermaid
flowchart TD
  A[QiWe 私聊] --> B[Hermes 理解语义并选择工具]
  B -->|聊天或指代不明| P[正常回应或澄清]
  B -->|舒适区| Q[专用工具核对原文和原有授权]
  B -->|业务管理| C{后台可核验可信消息吗}
  C -->|证据不足或服务故障| D[暂时无法核验]
  C -->|本人未绑定| E[本人状态或核验申请]
  C -->|已绑定| F{当下权限和目标}
  F -->|范围外| G[拒绝且不列出其他群]
  F -->|重名| H[仅从有权候选澄清]
  F -->|查询| I[返回实际可见结果]
  E -->|申请| J[差异预览]
  F -->|变更| J
  J --> K{新的本人消息和有效凭据}
  K -->|撤权或版本冲突| L[停止并重新查询]
  K -->|通过复核| M[同一事务保存并回读]
  M -->|结果未确认| N[仅核对原操作]
  M -->|有回读| O[报告实际结果]
```

### 每日新闻扩展

在 Profile 和 Broker 另行启用 `QINTOPIA_ERHUA_DAILY_NEWS_MANAGEMENT=1`
才能使用[每日新闻](../daily-news/README.md)。保留三个工具的独立挂载、可信入口及管理暂停约束。卸载时重载 Profile 并重启 Broker，旧预览失效。关闭管理入口不等于关闭独立的新闻发布。

| 入口               | 限定动作                        | 后台复核                                                                         |
| ------------------ | ------------------------------- | -------------------------------------------------------------------------------- |
| management_query   | news、news_result、news_preview | 当前管理范围，分别要求 view、result、preview，私聊预览与正式期次隔离             |
| management_prepare | news、check_reply               | 复核计划动作和字段。approve_publish、revoke_publish 仅限范围内的主管理员单独确认 |
| management_request | 原样                            | 本人申请及独立核验，不授予群发布权                                               |

首次核验后，主管理员在有效范围内是已接入业务的最终业务审批人。自动拥有新闻管理权，无需另授新闻权限、群管理员角色或上级审批。普通委派仍只在指定群、业务、动作和期限内有效，写入计划还须满足原群配置确认资格。

主管理员在本人私聊中明确要求开通或撤销某个已绑定群的每日新闻发布时，使用 `action=news`
配合 `approve_publish` 或
`revoke_publish`。只传选定群，展示当前许可、影响的计划及新状态。本人下一条自然确认后回读。普通计划变更、绑定和日常管理都不能顺带开通发布。此项审批不授予机器权限、不启用执行器，也不立即发群。

凡需自然确认的新闻变更，二花只回复服务给出的完整
`reply`。二花的 QiWe 适配器核对私聊目标和明确的发送回执后，经同一人员服务套接字记录预览摘要。该回执入口不注册为模型工具。没有可核验的回执时请重新展示影响，不能仅凭“好的”执行变更。委派或撤销委派须展示已核验人员、目标群、动作和期限。变更计划须说明选中的时段及拟议设置，带样稿时一并展示，原样稿不存入提案。重复提交同一条消息时，`receipt_only`
只说明已有提案。只回复回执说明，不重新发送预览或提示确认。超长时按完整条目缩短样稿，不删减决定和来源。连一条也放不下时不保存提案。

只想看看效果时用 `news_preview`，不创建提案。已明确要新建或修改、希望看样后再定时，用
`management_prepare` 的 `action=news`、`operation=create/update` 和
`with_sample=true`。这需要同时挂载查询和变更工具，并具备预览和本次变更权限。二花私聊展示目标、差异和同一份拟议设置生成的样稿，说明尚未保存。出样失败或复核不通过时不生成可确认的提案。确认只保存设置，不重取新闻，不保存样稿正文到提案，不发送到群。

修改现有计划的发送窗口 `window_minutes` 同时需要调整时间 `change_time` 和编辑设置
`edit_content`。单独调整时间、周期或跳过某日只用时间权限。单独修改内容、排版或选题只用内容权限。以上都以已有查看权限和本群配置确认资格为前提。

暂时停一期用 `skip_date` 指定计划当地日期，可用 `clear_skip_date=true`
取消这一安排。二者互斥。只变更一次例外，不更改周期或长期暂停状态，不补发错过的时段。

二花按上下文选用已授权工具。已知选中的计划且信息充分时，可以直接答复或提出变更。遇到同名、缺失、矛盾或过期证据时，按需补查或澄清。软性要求、例外和条件写入选题偏好，只有明确要求按字词剔除时才加入排除词。一次试稿不能自动转为永久变更。

新闻提案绑定本人的当前原始消息、目标和有效授权。十分钟内下一条本人消息明确同意时由后台核验，无需复制口令。引用本次预览可直接说“可以”。未引用时必须使用预览中明确列出群和操作的确认语句，可信原文中的发送时刻须晚于预览受理时刻且不晚于入站。同秒无法证明顺序时重新展示并引用确认。对其他问题的简短回答不产生授权。插话、歧义、过期或授权变化后重新展示差异。初次身份核验、原模拟计划和其他已有操作仍遵循原规则。

### 身份与操作

- `senderId` 是 QiWe 来源标识，`guid`
  区分设备。后台核对登录接收账号、设备摘要、当前个人网关、租户和已认证的原始私聊。昵称只用于展示，不根据号码格式推断客户端。换设备先人工核实来源，失去唯一入口走人工恢复。共享账号不绑定。
- 申请人先通过自己的私聊申请并核对预览。受信操作员从独立渠道核实本人、申请、二花接收账号和现有 Person，在既有
  `configure-foundation-production` 的 `area=agent_management`
  预览，另获批准才可应用。每个租户只允许一位有效主管理员，须有覆盖范围的有效任职，不能自行核准本人的身份申请。待核验申请一天内有效，申请本身不生效。专用入口不授予
  `manage`、`publish` 或其他组织权限。
- 同事已有核实过的本人来源时，申请沿用该核验，等待主管理员委派。未核实的来源先由受信操作员办理人员核验。主管理员在私聊核实同事，选择群和动作。重名时按获准群的所属范围区分，仍不能确定就继续澄清。
  `group_operations` 的 `view` 允许查本群，`history`
  仅允许查脱敏管理结果。未接入能力答复暂不支持。`broadcast_plan` 仅在模拟租户提供
  `view`、`change_time`、`pause`、`resume`，委派需包含
  `view`。不建计划库，不接调度。撤人不暂停群计划，执行前重新检查原委派。
- 只使用服务返回的选项。重名时通过候选引用区分，不接受模型提交群号、账号、链接或凭据。用户表示“先别停”“如果暂停呢”时不发起变更。预览有效十分钟，程序按操作类型核对新的可信消息，并复查主体、目标、动作、版本和授权。重复确认读原回执，回执丢失不换操作号重试。
- 使用原有 broker 和二花 Profile。`QINTOPIA_ERHUA_PRIVATE_MANAGEMENT=1`
  才使用统一模型入口，各端通过 `QINTOPIA_ERHUA_MANAGEMENT_TOOLS`
  明列允许的短名（逗号分隔），默认空。设置 `QINTOPIA_ERHUA_MANAGEMENT_PAUSED=1`
  后停止新申请、预览及确认，保留查询。受信操作员仍可撤权。挂载变更须重载 Profile 并重启 broker 进程，使旧预览失效。退出新模式并撤下对应工具即可回退，保留其他业务、原配置、授权和审计。
- 部署维护者控制 Profile 和 broker 的开关。日常管理和委派不能开通发布。主管理员可另行批准或撤销指定群的新闻发布，操作不改变调度器和机器权限。二花或岗位停用、身份失效、群解绑和台账停用均须阻止相关操作。人员包由二花和岸岸共用，更新时须分别验收原有工具。
- 在同一模拟 Profile 验证挂载、获准操作、暂停、撤权、卸载、重挂和旁路隔离。两个模拟群、同名和冒用、跨入口、并发与重放分别验。只用模拟请求的结果不代表真实模型、生产绑定或本人微信验收。验证入口见[数据设计](../../runtime/postgres/docs/data-design/2026-12-26-agent-management.md)。

### 负责人验收

| 在本人微信私聊二花                               | 应看到的结果                                                                                       |
| ------------------------------------------------ | -------------------------------------------------------------------------------------------------- |
| “我是二花的管理员吗？”“二花，我是你的管理员么？” | 由模型选择本人查询，答案以本次回读为准。服务未连通时答暂时无法核验。                               |
| “我申请成为二花的主管理员”                       | 展示申请差异和有效期。按提示从本人入口确认后仍待独立核验。核准后重新查询才显示主管理员。           |
| “我能管哪些群？”                                 | 列出本人获准群和动作。模拟时负责人可见两群，仅获一群权限的同事只见一群。                           |
| “让刚才申请的同事在这个群查管理结果，期限一天”   | 人或群不唯一时先澄清，明确后显示对象、群、前后权限和期限。再次确认后回读。同事不能转授。           |
| “先别停”“如果暂停会怎样？”“取消他的权限”         | 否定、条件不变更，跨业务指代不清先澄清。舒适区专用入口不接管通用申请。                             |
| “请开通在地群的每日新闻发布。”                   | 主管理员看到许可变化和受影响的计划数。本人引用预览回复“可以”后，只改变本群的新闻许可，不立即发送。 |
| “撤销在地群的每日新闻发布许可。”                 | 本人确认后停止该群全部新闻计划的发布。保留计划设置、历史以及其他群和业务的权限。                   |
| “上次为什么没有发？”                             | 每日新闻查具体计划的执行证据。模拟计划没有真实投递记录，缺乏证据时答无法确认。                     |

`grant` 对同一人、群、能力替换动作列表，`duration_days`
可选 1 至 3650 天，省略表示无固定截止日。 `revoke`
选择具体授权，不能通过昵称批量撤销。预览与成功回读使用同一 `receipt`。结果不明时用
`management_query` 的 `view=receipt` 只读核对。`not_confirmed`
表示没有确认回执，不能据此重试。`historical_receipt` 仅代表原操作，当前权限和设置另查。
