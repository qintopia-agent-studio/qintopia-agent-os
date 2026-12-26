# 人员与智能体协作

Owner：Agent OS /
sidecar。风险级别：high（身份和授权）。本目录是现有 sidecar 包的子模块，沿用
`runtime/sidecar/manifest.yaml`；不是新的业务 workflow 或 Agent。模块提供隔离模拟环境的密码工作台、受控工具 broker 和欢迎消费者；生产管理入口与外部执行默认关闭，真实登录和渠道尚未验收。

## 二花普通微信私聊管理

[能力卡和工具清单](../../../../skills/person-foundation/README.md#二花私聊管理)定义入口、开关和验收。`store/agent_management.rs`
复用本模块的租户锁、人员、有效任职、群绑定和命令回执。主管理员的来源核验仅由受控操作员办理。账号和任职变化、授权过期、群重新绑定后，旧确认不能继续使用。群内 Space 配置、舍长单范围私聊和欢迎代审保留各自的约束。

## 岸岸工作账号管理（2026-09-26）

共同工作台的“岸岸授权”从可信企微来源候选登记
`work_accounts`，配置物业、operator/admin 业务角色及具体操作，支持停用和撤权。共用账号无 Person；现有 Person 路径仍可使用。授权引用有效组织管理 grant、物业绑定及账号/来源/网关版本，每次业务执行重验。真实名单只在仓库外受限文件；显示名不用于绑定。迁移与回退见[数据设计](../../../postgres/docs/data-design/2026-09-26-anan-work-account-access.md)。

生产管理 UI 使用已有密码会话和受管 live tenant，仅监听
`127.0.0.1`。首次登录只能由进程所有者为已核验且本来具有组织身份管理权的 Person 从标准输入创建，不产生业务授权；无公开注册或 LOCAL 模式旁路。生产安装、管理员身份核实及真实企微验收仍需单独执行。

共同工作台通过 `/api/business/candidates`
分别分页查询工作人员群、已核实联系人渠道、已观测待登记共用账号和已登记账号。搜索与翻页每次重新检查当前
`anan/hospitality/read_business` 或 `execute_business`
管理 grant；同名候选展示主体性质、来源和范围。`/api/business`
的大列表只返回有界摘要，不能用首屏过滤代替完整查找。登记账号仍需原有预览和保存，选择观测来源不自动授权。

工作人员协作配置保存一个当前范围内有效的群绑定及最多 20 个 Person 或共用工作账号的已核实渠道来源。同一主体可选多个不同来源，联系人渠道不限于群的平台。保存到
`collaboration_scopes.communication_config`
并递增范围版本；保存快照中的名称只供回显，群、主体、来源、版本和当前权限由服务端在保存及宿主使用前重新核验。空配置不可发送，欢迎审核群保持独立。此处不接入真实群发，也不代替岸岸逐物业逐操作的 PMS 授权；正式 HTTPS 与真实企微验收仍按生产接入计划执行。

### 正式 HTTPS 工作台应用契约（待部署接线）

`run-collaboration-production-ui --port <loopback-port>` 启动前须由受限配置提供
`QINTOPIA_COLLABORATION_PUBLIC_ORIGIN`（唯一 HTTPS
origin，不含路径、用户信息、查询或片段）。当前接线方案要求独立管理 HTTPS
origin 独占根路径；例如仅供本地模拟验证的 `https://admin.example.test`
与空闲 loopback 端口，不在源码中预置生产域名或端口。配置无效时在监听前拒绝启动。服务仍只绑定
`127.0.0.1`，按固定配置核对浏览器 `Host` 与写请求的精确 `Origin`、JSON 类型；不从
`Forwarded` 或 `X-Forwarded-*`
推导可信站点。现有根路径页面、资源、导航与 API 保留；登录及清除会话 cookie 统一使用
`Secure; HttpOnly; SameSite=Strict; Path=/`。模拟工作台继续使用 HTTP
loopback 根路径与原有会话行为。

部署负责人须另行核实可独占根路径的管理 HTTPS
host 和端口，安装仅匹配该 host 的受管代理与 unit，完成启停、前一不可变 release 指针和回退 smoke；本应用契约不表示网页路由已安装或生产可访问。公共站点同 origin 的子路径不在本次应用实现范围内。

受管 UI 收到 SIGTERM 即停止接收新连接并关闭 listener；若已有请求，则最多等待 30 秒取得明确处理结果后退出。正常请求仍有 5 秒处理上限。

尚未进入配置写入的慢连接、非法请求或只读请求错误只关闭该连接，不停止 UI；已进入配置写入但超时或失败的结果不明，进程非零退出，须按原操作标识回读，不能自动重放。

停止等待超时且已有配置写入也按结果不明处理；不能把进程强杀或失联解释为已安全排空。部署 unit 须由 owner 另行设置不强杀，并在停用时核查 cgroup、PID 与 listener；失败或超时不得切换 release 指针。

部署 owner 已确认受管 UI 的 `Restart=on-failure`
会与结果不明后的人工回读冲突；候选 unit 使用
`Restart=no`，部署代码仍待单独批准。停止前保存精确 invocation 的
`InvocationID`、`Result`、`ExecMainCode`、`ExecMainStatus`、`MainPID`、`NRestarts`
和受限固定错误码；排空后复查同一 invocation。失败或不明时保持 hold。

带 `operation_id`
的配置保存按原键与审计版本回读；账号、改密和退出原协议没有命令键，须按日志中的
`account_ref`、`person_ref` 或 `actor_ref`
核对账号、会话和审计状态，无法唯一判定时继续 hold。UNKNOWN 日志只含固定错误码和这些 UUID，不含凭据或私人表单。

停用或回退先关闭管理站点路由和 UI
listener，保留已有会话、账号、授权、审计与数据库记录，不通过删表或回退二进制宣称数据已回退。首次账号仍只能由已有已核验且持根范围
`default/organization/identity` 管理 grant 的 Person bootstrap；账号本身不授予业务权限。

## 舍长工作空间补齐（2026-09-23）

普通舍长的主要内容改为“与二花对话、本栋知识、合作约定、事项与进展”四个顶部标签。切换标签保留编辑草稿，无草稿时回读当前知识；历史提供内容／修改人搜索、状态与生效日期筛选、每页十条及前后版本查看。管理员原组织管理入口保留，业务欢迎不成为单独导航。

本栋知识支持 UTF-8 Markdown（12
KB）读入草稿、编辑、有效期、停止和明确重新启用；导入后需保存才进入二花上下文。文本约定只保留当前事实，不等同于已经执行提醒或群聊策略。

合作约定中，舍长按既有自主权限维护欢迎先审／直发、本次／持续及起止时间；可从当前在住名单选择临时内容审批代理，设置截止、替换、撤销。列表查询、批准与发送均重验在住和原授权，旧代理的批准不能在撤销或更换后继续发送。上层发布确认不被本栋直发设置取消。代理账号仅看相应审核事项，不获得组织管理、业务配置或推进发送入口。

同源 HTTP 与可信工具共用服务和回执。新工具必须同时在二花插件声明和注册中出现。静态资产须同时登记实际密码服务器
`auth_server.rs` 与 fixture handler；仅修改后者不能服务浏览器。新迁移 `.009`
只增加代理安排及来源授权引用，原迁移不修改。

使用方法和剩余真实接线见[本轮计划](../../../../docs/plans/active/steward-workspace-completion.md)。

现存本地样例不会自动扩权；增加知识维护与指定审核人权需通过管理员的正常预览／保存命令。真实 PMS、模型、Base 和群渠道仍待独立试点。

## 原组织页面的本体配置完善（2026-09-23）

登录后的普通工作人员先看“我的工作”：只返回自己的有效或未来任职、对应岗位、职责和范围。未来安排可提前了解，但不产生执行权或管理权；运营事项仍在已授权范围内与二花对话处理。组织管理入口按实际管理权显示，全局台账和历史还要求管理权覆盖全部有效范围。单一根范围的管理权不能查看其他根范围或未授权下级。

普通账号的“我的工作”提供本栋文本约定的新增和修改，支持现在或未来生效。它复用现有 foundation
context /
rule 服务与 change_rules 授权，组织管理权不参与业务保存。保存后回读；冲突保留草稿，重新核对后才能提交；撤权后无法继续保存。结构化事项仍由既有对话与专用消费者处理，不以文本编辑覆盖欢迎等配置。

合成 `house-one`、`house-two`
只分别承担本栋工作。初始化欢迎验收前通过正常配置命令结束旧组织示例连接，包括早期的社区管理连接；不继承示例管理权。已有实例需要对明确旧连接进行预览和结束，启动不会自动改动现存授权。
`local_dialogue_available`
只表示本地对话验收入口已启用，不授予业务权限，也不表示真实模型或渠道已接通。

沿用组织关系、配置任职与范围、基础台账。共同约束在当前岗位的详情中只读展示范围、确认人、来源与有效版本；人员详情提供已登记账号的核验与撤销；智能体详情区分登记、配置、本地执行器和真实渠道。复杂操作旁的说明图标支持悬浮、键盘和点按。

任职可指定未来开始，生效前没有执行权；预览和历史说明操作者、前后变化及影响。动态联系范围按可靠实际入住记录解析当前、过往与待确认人员；资料过期不归入过往，不把预览当发送许可。详情见[数据设计](../../../postgres/docs/data-design/2026-09-23-ontology-audience.md)。

本地验收与真实渠道分开。欢迎和个人记忆继续由日常对话处理，不进入组织管理导航。身份核验只选择可信来源已有候选，不能自由填写外部账号或按姓名合并。撤销会话和最后一项核验依据后，旧任职与委派不因重核验而恢复。

## 第一批共同基础与对话入口（2026-09-22）

保留现有组织与授权页面，在 `/foundation`
只提供明确标注的本地对话验收工具，不进入业务导航。组织管理者使用原组织架构页面配置任职与授权；舍长在日常对话中与二花协作，不新增记忆、规则或流程维护控制台。

欢迎只是其中的单项事项，通过对话确定约定及批准具体版本。

沿用现有密码会话；浏览器不能提交操作者 Person、切换 tenant 或用模型参数声明管理范围。未登录及过期会话仍按现有认证拒绝。

- 身份复用 Person 和来源链接，可信 Gateway 绑定来源类型、命名空间及范围。同一已确认人在两个入口解析到同一 Person；同名不合并，共享工作账号不冒充自然人，撤销后的旧入口拒绝。
- 规则正文与版本复用 Space
  `business_definition_versions`。新增映射只保存作用范围、生效区间、作者及授权依据；社区共享可读与本栋维护分别判断。未来版本生效前读旧版；不新增调度器。二花工具和工作台消费同一服务。
- 本人回复偏好支持一般与费用条件、明确更正、停止使用及旧消息重放防恢复。后续上下文读取和已有回答工具实际消费当前事实；可选记忆缺失保持未知，不生成工作人员核对任务。PMS 来源维护长期成员和历次实际住宿的观察记录，当前状态与历史分开；非住宿来访及更广人物记忆仍未接入。
- 受控管理入口将明确事项持久交给二花，受理、等待确认、完成、失败各自留证。执行前在共同 tenant 锁内重验身份、现行任职、范围、动作和授权；撤权后旧任务无法写入。管理员管理权不自动变成本人的业务执行权。
- 岸岸 `anan`、阿靓 `huabaosi`、二花 `erhua`
  通过已有 WorkItem、Artifact 与事件完成合成欢迎链路。直接发送和先审、单次和持续均消费共同规则与授权。需要审核时批准具体内容版本；直接发送不伪造批准。部分失败只恢复未完成部分，unknown 回读原记录，不能盲目重发。

Pillow 渲染会实际产生虚构资料 PNG；上传与群发送使用固定测试适配器。旧
`generate_card_v10.py`
的本地版本化源码仍缺失，当前独立合成排版不代表旧 renderer 已迁移。真实 LLM 理解、账号与渠道、附件权限和实际群送达分别待实测。全域知识迁移、兴趣技能和人物展示许可等不在本批完成声明中。

启动前显式配置本任务隔离的 `QINTOPIA_COLLABORATION_LOCAL_DATABASE_URL`、唯一
`QINTOPIA_COLLABORATION_LOCAL_TENANT`、空闲
`QINTOPIA_FOUNDATION_LOCAL_PORT`，以及有 Pillow 的 `QINTOPIA_WELCOME_RENDER_PYTHON`
绝对路径。首次空 tenant 另提供仅供合成账号使用的
`QINTOPIA_FOUNDATION_FIXTURE_PASSWORD`，通过以下脚本初始化：

```bash
bash runtime/sidecar/src/person_collaboration/run-foundation-local.sh --init-fixture
```

本地端口预检允许复用已关闭连接的等待状态，但通过实际监听检查拒绝占用中的服务；重启仍保留原数据库和会话。

之后去掉
`--init-fixture`。脚本先构建当前源码、检查端口并输出源码与二进制摘要，不使用旧二进制冒充当前版本。它保留数据库的 loopback、`qintopia_test`
与 synthetic 门禁；不加载生产 `.env` 或 Profile。合成账号 `admin`、
`house-one`、`house-two`
分别体验管理、一栋和二栋，账号本身不授予权限。上述 fixture 的岗位和授权通过正常共同服务显式创建，不是生产初始化方式。

工具契约见
[Person Foundation](../../../../skills/person-foundation/README.md)，欢迎边界见
[Resident Welcome](../../../../workflows/resident-welcome/README.md)。三份数据设计见
[共同消费者](../../../postgres/docs/data-design/2026-09-22-person-foundation-consumers.md)、
[身份与记忆](../../../postgres/docs/data-design/2026-09-22-person-memory.md)、
[欢迎](../../../postgres/docs/data-design/2026-09-22-foundation-welcome.md)。

## 用户名密码本地入口（2026-09-18）

本轮已实现个人账号登录、退出、修改密码，以及有权管理员为已有 Person 开通、重置和停用账号。入口只使用合成人员与隔离 PostgreSQL；不是生产启用声明。

可信会话在服务端绑定稳定 person_id 和已核验来源身份。密码为 Argon2id
PHC，数据库仅存会话摘要；8 小时绝对到期，所有 POST 严格校验 Origin 和 JSON。每个请求及业务事务重验账号、会话、身份和现行授权。

密码重置、修改、账号停用撤销全部旧会话；撤销任职或授权后，无需退出即可收回后续访问和操作权。登录按用户名及整个本地入口限流，15 分钟分别最多 5
/
60 次尝试；改密最多 5 次。日志与审计不存密码、会话值或哈希。密码会话不会重放历史配置返回载荷，重复保存须重新读取当前状态核对，原提交不会重复执行。

账号列表分别展示账号的启用/停用状态与当前登录条件。来源身份失效、人员停用或台账待处理时明确说明不能登录的原因；这些说明只读派生，不改变账号状态或授权。重置密码不会解除身份限制；重新核验后也不恢复旧会话或已撤销的任职和授权。

账号管理单独要求根范围 `default / organization / identity`
的有效管理授权，组织台账权与登录本身都不够。开通账号不增加业务权限，不新建 Person。无公开注册、居民入口、微信、企业微信、短信找回或对外发送。

独立页面：`http://127.0.0.1:18876/`。沿用组织关系 / 配置任职与范围 / 基础台账；右上角“个人账号”提供改密与有权管理员的账号管理。

普通任职只返回自己或授权范围内的连接，配置操作仍逐项检查管理权。空任职账号可登录、改密、退出，无默认业务权。

首次创建本任务专用空合成库并初始化（不要替换为业务库）：

```bash
docker run -d --name agentos-workbench-login-20260918 \
  -e POSTGRES_DB=qintopia_test -e POSTGRES_HOST_AUTH_METHOD=trust \
  -p 127.0.0.1:55448:5432 pgvector/pgvector:pg18
cargo build --locked --manifest-path runtime/sidecar/Cargo.toml
bash runtime/sidecar/src/person_collaboration/run-login-local.sh --init-fixture
```

容器或 tenant 已存在时不可重复初始化；后续启动去掉
`--init-fixture`。该端口仅 loopback，本地数据库不使用真实凭据。历史 `55439` 库保持原样。

首次管理员通过进程所有者 CLI 开通，无 HTTP 初始化接口。先从合成 fixture 的明确
`source_ref=fixture-person-0`
和本任务 tenant 查询已有 person_id，不按姓名匹配。CLI 仅允许空账号 tenant 中已具有组织身份管理授权的 Person，不创建任何授权。以下
`PERSON_UUID` 替换为核对后的 UUID；口令由标准输入传递，不放在命令参数或 Git：

```bash
export QINTOPIA_COLLABORATION_LOCAL_ENABLE=1
export QINTOPIA_COLLABORATION_LOCAL_DATABASE_URL=postgres://postgres@127.0.0.1:55448/qintopia_test
export QINTOPIA_COLLABORATION_LOCAL_TENANT=synthetic-collaboration-login-20260918
python3 -c 'import getpass,subprocess,sys; subprocess.run(sys.argv[1:],input=getpass.getpass("初始密码（12–128 字符）: ")+"\n",text=True,check=True)' \
  runtime/sidecar/target/debug/qintopia-message-sidecar \
  bootstrap-collaboration-account --person PERSON_UUID --username demo-owner
```

下述旧固定操作者说明保留为历史合成验收记录。当前 `run-collaboration-local`
一律走密码认证，`LOCAL_OPERATOR_LINK`
不再进入 HTTP 身份链；原合成 HTTP 适配只编译进测试。旧数据库使用前须正常追加迁移，不能改 SQLx
checksum。

设计与回滚：[账号数据设计](../../../postgres/docs/data-design/2026-09-18-workbench-accounts.md)。

验证：[本轮登录验收记录](../../../../docs/reports/2026-09-18-workbench-password-login.md)。

## 已实现

### 已有集成基线（2026-09-18 核对）

本模块及本地欢迎流程已于 2026-09-15 通过
[PR #704](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/704) 合并到
`master`（合并提交
`171e227`）。后续从主线创建任务分支，不再依赖旧工作台分支或临时目录。历史验收报告中的分支、未提交和暂停合并描述仅代表报告当时状态。

人员、组织和权限不是一张表：`qintopia_identity.persons`
保存人员，`source_identity_links` 关联来源身份；`collaboration_positions`
保存组织岗位及上下级，`collaboration_roles` 和 `collaboration_duties`
定义岗位与职责，`collaboration_scopes` 定义范围， `collaboration_appointments`
关联人员、岗位、范围和任期，`agent_collaborations`
关联任职与智能体职责，`collaboration_grants`
保存具体动作、授权来源及确认条件。这些结构已有 SQL 迁移和真实数据库读写代码，历史合成数据库验收不等于生产数据库已迁移。

本批本地消费者已通过统一 `collaboration_grants` 重验授权。已绑定共同基础的欢迎目标拒绝旧
`welcome_grants` 执行路径；未绑定的历史 fixture 保留用于接收与恢复回归。`Store::local`
与事务入口仍要求 synthetic 环境；生产数据库、真实来源及旧生产工具的切换尚未执行。

- 复用 Person 与来源身份；会话只从当前合成 tenant 的已有清单选择。姓名搜索与具体人员选择分开，不用显示名作唯一键。
- 岗位、职责、范围分别维护。小管家、技术负责人等预置岗位可编辑、关联职责、停用；现有定义保留历史，只有明确未使用的台账或组织岗位草稿可删除。群绑定由组织管理授权控制。
- 管理权按可授予的 Agent、领域、动作和范围判断，与本人执行权分开。技术岗位不自动拥有业务权限。
- 每条连接明确人员、岗位、职责、智能体和工作范围。可调整、换人或结束单条连接；替换以同一事务结束旧连接、创建新连接并保留历史，不影响其他工作。最后一条连接结束时关闭其空任职。
- 职责是可复用的业务定义；权限逐项设为可自主决定、需指定人员确认、未授予。确认人须为其他自然人，在同职责、智能体和范围拥有该项有效自主权限；到期、撤权或身份失效后不放行。
- 配置版本冲突拒绝覆盖；同一命令重复保存返回原结果。成功变更与审计原子提交；预览事务回滚，不产生持久任务。
- 有效权限和负责人查询检查任期、身份、范围和全部管理授权来源。负责人不唯一时返回 conflict，不按姓名猜选。
- 本地 UI 提供搜索选择、关系总览、变更预览及真实持久保存；明确标记真实入口尚未接入。
- 主入口为“组织关系 / 配置任职与范围 / 基础台账”。组织岗位连接上级、岗位定义与范围；岗位可空缺。台账分类维护人员、智能体、群、岗位、职责和范围；任职配置与定义维护分开。
- 人员台账引用现有 Person，可搜索同名候选或登记待核验人员；待核验记录不创建已确认渠道身份，不可任命。智能体登记与 runtime 创建、运行接入状态分开；群从当前可访问清单选择，不创建或解散外部群。
- 停用人员、智能体、组织岗位先做事务影响预览，再原子结束相关连接；结束任职即时收权。恢复台账不恢复旧任职、授权、联系设置、群绑定或任务。组织岗位有下级时，须先调整其归属。
- 每条连接分别设置具体群、具体人、本范围在住/过往/全部动态选择器，回复、主动联系、确认人与信息可见性。公开咨询可以接待未登记的人，仅限公开信息；动态人员实际解析留给 PMS 消费链路。
- 联系配置保存其来源管理授权，执行查询重验当前授权链、确认人、目标绑定与台账状态。主动联系还需要 publish 授权，选择“全部”不意味着全通讯录或任意群发。
- 新台账、组织岗位及联系配置在命令历史保留前后快照；兼容旧记录，不编造旧字段快照。
- 权限提供解释、例子与边界；岗位关联职责限制可选权限。修改岗位或职责方案不自动增加存量授权；移除正在使用的职责或权限类别会拒绝并提示先处理连接。
- `/api/decision`
  解释某条连接的当前权限；它不生成批准或发送凭据。选择确认人仅配置确认条件，不代表该人已批准任何内容。
- `/api/contact-decision`
  仅解释当前配置。公开咨询、私聊对象和主动联系分别判断，不提供可重放的发送票据。

普通信息提供是开放接待的一部分，不需要授予岗位权限，页面没有“谁才可以提供信息”的名单。F1 尚未实现聊天接待或信息采集入口，也不把一项查询结果当可重放的发送许可。

## 本地启动

### 已确认的首期登录方案（实施前记录）

本节保留原始已确认范围与当时状态；本轮实现及验证见上方新入口和验收记录。

用户已选择用户名密码登录。首期仅面向舍长和内部管理人员，不涉及普通居民、公开注册或微信/企业微信扫码接入。

- 管理员为已有 Person 开通个人账号，账号绑定稳定的
  `person_id`；不另建人员库，不按昵称自动关联。开账号不自动授予业务权限。
- 登录后由后端根据当前有效身份、任职、职责、范围与授权决定可见内容和可执行动作；前端隐藏入口不能替代后端检查。
- 使用成熟密码哈希实现，禁止明文存储；具备登录限流、安全会话、退出和管理员重置密码能力。重置密码或停用账号使旧会话失效；业务撤权须在后续访问及执行时生效。
- 不建设短信找回、多平台账号中心或居民自助注册。以后若增加微信，仅增加账号认证入口，复用同一 Person 与业务授权。
- 实现需将可信账号会话接入现有授权服务，不能把当前固定合成操作者直接作为真实用户，也不能简单移除 synthetic 门禁。

上述是已确认的实施范围，不是功能完成声明。当前仍使用下述本地合成入口；后续必须验证错误密码、未登录、跨范围访问、账号停用、密码重置及任职撤销后的拒绝行为，并证明拒绝操作没有写入副作用。

确认稿工作台独立体验入口：`http://127.0.0.1:18875/`。固定深色主题，横向导航为“组织关系 / 配置任职与范围 / 基础台账”。实现已集成到主线；下方原 A 入口说明保留用于历史合成场景复验，不要求恢复旧分支。

本轮首次初始化已完成，后续从本工作区启动：

```bash
cargo build --manifest-path runtime/sidecar/Cargo.toml
bash runtime/sidecar/src/person_collaboration/run-local.sh
```

辅助脚本固定端口 `18875`、既有 loopback 合成库与独立
`synthetic-collaboration-confirmed-20260911`
tenant，且清除其他身份覆盖。仅首次初始化空 tenant 时才显式传
`--init-fixture`；已有数据不能重复初始化。

任职配置通过 `configure_work` 将一项协作的任职、三态权限和触达保存为一个事务。已有
`assign`、`set_audience`
等兼容接口保留。触达校验失败会回滚换任与撤权；预览回滚、版本锁、幂等保存和前后审计仍由同一 Store 执行，无新增迁移。同一岗位多项协作分别选择，整项离任通过“结束整项任职”即时收回全部关联权限。

台账主入口为智能体、群、人员、岗位四类。岗位定义、职责和范围在岗位详情中维护，群绑定在群详情中维护。新人员保持待核验，恢复台账不恢复旧授权。

本轮证据见[确认稿工作台验收记录](../../../../docs/reports/2026-09-11-organization-agent-workbench-confirmed.md)。

前提：Rust 1.96、已安装依赖、明确隔离的 `qintopia_test`。本任务验证使用现有
`agentos-welcome-v1-test` 合成容器，端口仅
`127.0.0.1:55439`。不要换成其他业务库、生产镜像数据或生产连接。

```bash
QINTOPIA_COLLABORATION_LOCAL_ENABLE=1 \
QINTOPIA_COLLABORATION_LOCAL_DATABASE_URL=postgres://postgres@127.0.0.1:55439/qintopia_test \
cargo run --manifest-path runtime/sidecar/Cargo.toml -- run-collaboration-local --init-fixture
```

`--init-fixture`
明确执行本地版本化迁移并初始化虚构资料，只能成功一次；重复初始化拒绝且不覆盖数据。之后启动去掉此参数。打开
`http://127.0.0.1:18871/`。本地进程固定合成操作者，会话绑定身份版本，浏览器 JSON 不能提供或切换操作者。

A 独立体验实例使用端口 `18873`，tenant 为 `synthetic-collaboration-a-20260911`。通过
`QINTOPIA_COLLABORATION_LOCAL_TENANT` 显式选择合成命名空间，仍必须是
`synthetic-collaboration-` 前缀。首次 `--init-fixture`
生成秦托邦岗位结构、社区服务管理委托和两栋独立二花连接，全部为虚构验收案例，不是真实任命。已有 tenant 不重复初始化。服务进程可通过
`QINTOPIA_COLLABORATION_LOCAL_OPERATOR_LINK`
固定另一已核验合成身份进行越权验收；它不绕过身份、管理授权或命名空间检查，也没有 HTTP 切换操作者入口。不能作为生产登录方案。

进程只绑定 loopback；请求验证 Host、会话 cookie、Origin、JSON 类型和长度，拒绝重复 HTTP 头与编码请求体。没有外部客户端、真实制卡/上传/发送或 PMS 写入口。

端口和合成数据库地址必须显式配置；没有生产环境变量回退。

## 验证

推荐通过仓库业务测试框架启动独立、随机端口的 Docker PostgreSQL：

```bash
pnpm test:setup
RUSTUP_TOOLCHAIN=1.96.0 pnpm test:business -- --feature person-collaboration
```

清单逐项执行数据库事务与 HTTP 场景，保留报告并清理本次数据库；不复用业务库。CI
PostgreSQL job 和 `pnpm check:pr:postgres`
也显式运行本模块的 ignored 数据库测试。测试专用适配器接受运行器注入的连接及唯一
`sslmode=disable`
参数，生产和本地工作台的数据库门禁不变。以下原生入口仍可用于手动建立的隔离
`qintopia_test`；端口可调整，不再绑定原作者机器。

```bash
RUST_MIN_STACK=33554432 cargo test --manifest-path runtime/sidecar/Cargo.toml person_collaboration

QINTOPIA_COLLABORATION_TEST_ENABLE=1 \
QINTOPIA_COLLABORATION_TEST_DATABASE_URL=postgres://postgres@127.0.0.1:55439/qintopia_test \
RUST_MIN_STACK=33554432 cargo test --manifest-path runtime/sidecar/Cargo.toml \
  --features postgres-integration-tests person_collaboration -- --include-ignored
```

`tests.rs` 与 `duty_store_tests.rs`
包含合成 fixtures、权限纯逻辑测试和显式隔离库测试，不需要真实资料。除预览、幂等、并发、审计、重连、身份和授权链外，覆盖三态权限、确认人撤权到期、岗位职责引用、模板不自动赋权和单连接替换。更广回归按根和 sidecar
`AGENTS.md` 执行。

A 设计与验收入口：
[数据设计](../../../postgres/docs/data-design/2026-09-11-organization-person-workbench.md)、
[本地验收记录](../../../../docs/reports/2026-09-11-organization-person-workbench-a-local-acceptance.md)。

## 后续接入与回滚

本批已接通本地密码 UI、受控对话工具、持久 WorkItem、规则和欢迎消费者。初始化真实管理员仍需受控 runbook 与独立真实账号证据，不能沿用合成操作者或合成密码。

岸岸已有最小登记和独立本地工具契约；registry 不证明生产 Hermes Profile 已启用。

共同消费者在实际写入和发送准备前重验现行权限与版本。完整开放任务转交、知识衍生处理和全部旧生产入口迁移仍需后续验收；本地撤权通过不能声称旧生产工具已同步切换授权权威。

本地停止进程即可关闭入口，保留测试库及审计可复验。新增迁移仅加表及岗位职责列，无生产默认授权，不回滚删除历史。未来生产切换仍须单一授权权威、不可回退到宽松旧名单、未知发送先核对。

`.003`
不自动猜测旧关系的职责；旧无职责的关系显示待关联，业务权限判断拒绝。用户在本地明确选择职责后形成新连接，旧记录保留。首次测试管理员是受保护的初始化连接，不能从普通连接入口修改或撤销。

设计：[通用数据与入口衔接](../../../postgres/docs/data-design/2026-09-10-person-agent-collaboration-v1.md)。

PMS 只沿用[唯一共同契约](../../../../docs/plans/active/unified-person-welcome-v1-contract.md)，F1 未改接口。

## 未发布迁移的校正

PR #704 集成时将 `202609110001_organization_person_workbench.sql` 中的设计文档路径修正为
`docs/data-design/2026-09-11-organization-person-workbench.md`，以符合迁移登记规则。这会改变该未发布迁移的 SQLx
checksum。先前运行原始 PR 的合成测试数据库应新建隔离实例，不要修改 `_sqlx_migrations`
来绕过校验；本次没有在生产应用迁移。

## 本栋约定完整操作

“我的工作”的本栋约定支持新增、修改、开始/结束日期、修改或取消未来安排、停止整项与明确重新启用。停止保留历史，取消全部未来安排；本入口维护的文本版本截止后不恢复旧版。所有操作复用
`change_rules`，不要求舍长具备组织管理权，也不会扩大到其他栋。

指定人确认模式会保留具体请求和提交时的原内容。请求人可查看和撤销；指定人可批准并执行或拒绝。兼具组织管理身份的业务确认人在所选岗位详情“办理本范围约定与审批”进入，同样重验业务授权。刷新后可看到结果；批准时日期、身份、授权、版本不再成立会显示未执行。

本地 API：`/api/foundation/rules` 读取，`/api/foundation/rule/change`
提交生命周期命令，`/api/foundation/rule/decision`
处理请求。受现有密码、会话、Origin、范围和本地 enable 门禁约束。旧的单版本撤回不能用于新生命周期项目；历史结构化业务保持其专用语义。

本地固定对话支持“本栋有什么规则”“新增约定：名称｜具体内容”“修改约定：名称｜具体内容”“停止约定：名称”。名称无法唯一定位时不写入。

只修改正文保留名称和原截止时间，操作编号复用持久回执；日期和未来安排在 UI 设置。这不是任意自然语言理解的证明，真实 Hermes/渠道仍未启用。

设计与恢复边界见[本栋文本约定生命周期](../../../postgres/docs/data-design/2026-09-23-person-rule-lifecycle.md)。`rule_lifecycle_tests.rs`
覆盖结束不回退、未来版本、停止与重启、完整审核、跨栋撤权、对话正文与日期；场景逐项登记在统一测试目录。

## 客房事项中的运营确认（2026-09-24，本地切片）

已有“我的工作”中，岸岸/客房职责提供“事项与进展、协作安排”标签；不新增欢迎导航或授权大类。具备相应管理授权者选择当前范围已登记的运营群、自然人或可信工作账号、具体确认效果与截止时间。工作账号来自已观察且有来源证据的企业/渠道命名空间；昵称用于显示，不用于登录或授权。

`/api/foundation/operations/`
提供 options、settings、account、open、list、decide。沿用密码会话和 Origin 守卫。模型无法提交实际操作者；旧个人 Actor/PMS 身份和权限逻辑保持。群入口的
`welcome_operations_list` / `welcome_operations_decide`
只允许岸岸、当前配置群、可信平台/网关和认证原始消息。确认所携带的结构化效果必须与可信消息完全一致。真实企微交互宿主尚未映射该字段；不能让客服填写 JSON，也不能让模型生成可信证据。

一条 WorkItem 分别记录申请与实际入住、账号与人员、具体内容的确认。同一明确提交先建立必要关联，再校验内容；内容校验失败则全部回滚。缺少账号时允许保存已明确的部分关联。工作账号如实记账，不伪造自然人。配置、权限、身份和内容变化使旧确认失效；撤销保留记录并阻止继续发布。本栋欢迎词与发布规则仍独立执行。

当前候选从已有可信来源人员和申请已有关联提取，未接真实飞书/PMS 手机号、姓名与昵称匹配投影；不能声称模糊匹配或全渠道身份识别已完成。这里不运行真实群发、生产写库或 PMS 办理。设计：[主体与确认](../../../postgres/docs/data-design/2026-09-24-welcome-subject-confirmation.md)。

本地并行验收若遇磁盘不足，保留失败日志，并在本任务构建目录中仅清理已核实闲置的增量编译缓存；数据库、真实资料、运行中的二进制和其他任务目录不得随之清理。可在本地使用
`CARGO_INCREMENTAL=0`
接续失败的检查层，避免为每种feature重复保留大体积缓存；这不改变CI或生产配置，已通过且未受改动影响的层无需重复执行。工程阻断与后续结果见[本轮验证报告](../../../../docs/reports/2026-09-24-welcome-operations-local-implementation.md)。

欢迎事项重开时，申请revision/hash或住宿来源revision变化会使本事项身份确认失效，历史收据和独立账号身份事实保留。这是尚无独立身份依据指纹时的保守限制；后续须消费可信来源保存的身份hash，实现普通文案变化只重验内容、同一有效身份不重复询问。撤销仍从本事项历史收据核对它最初建立的申请关联，不依赖当前活动收据是否存在。

### 欢迎身份依据与关系生命周期

004可信来源回读与公共确认快照现已接线。普通介绍改版仅在可信身份依据相同、申请与入住人员及账号关联仍完整有效时保留身份确认，内容批准仍须重新取得。来源A→B→A不能恢复途中解除的关系；即使摘要不变，其他入口解绑、换人，或PMS/渠道链接撤销后重确认，也使旧事项确认失效。发布前再次复核当前关系和版本。

没有可信来源依据的旧入口仍按申请版本/摘要变化保守重新确认。现有独立人员事实、确认历史、舍长暂停均保留；缺失关系不会自动修复。003/004已应用SQL保持原样，验证使用隔离模拟资料，不代表真实群聊、私聊、照片或发送链路已接通。详见[验收报告](../../../../docs/reports/2026-09-24-welcome-operations-local-implementation.md)。

## 本地 broker 连接提前结束

Unix客户端可能在connect成功后、服务读取OS凭据前断开。无法读取peer凭据时只关闭该连接，后续连接继续处理；UID检查、独立HOST_TOKEN和业务授权保持原样。启动、私有目录及监听器错误仍返回失败。探针使用完整请求并读取完整响应可验证就绪，但不能替代提前断连回归。

默认测试 `foundation_broker_early_disconnect_preserves_listener_and_authentication`
使用隔离子进程、真实Unix socket与惰性连接池，不访问数据库。复现、错误码与验证边界见
[本轮报告](../../../../docs/reports/2026-09-25-foundation-broker-disconnect.md)。

## 舍长与二花共享候选和正式约定接口

2026-09-30 最小接入沿用现有登录、Origin、当前权限、租户锁及版本收据。

正式规则、知识和临时确认入口与固定网页例句分别管理。生产仍拒绝 `/foundation`
演示资源、talk、welcome 和卡片路线。

`/api/state` 分别返回 `foundation_available` 与 `dialogue_available`。
`runtime_connected=false` 表示尚无实际 Hermes 接通证据。

新增只读 `/api/workspace/candidates`，人员、工作账号、渠道和群分别查询。用途为
`assign`、`delegate_review`、`contact`、`set_groups`，每页最多 50 条。

管理员首次配置或编辑联系人时，`purpose=contact` 的 people/accounts/channels 查询携带
`position=<已登记岗位 UUID>` 及岗位当前 `scope`，无需 appointment 或 collaboration
ID，也无需预保存空壳受众。沿用 SetAudience 的当前组织管理配置权，不要求管理员自己担任舍长。people 复用既有可信管理目录，不新增 Person 必属一栋的约束；账号和渠道继续核验来源归属与网关范围。

可选 `collaboration=<目标连接 UUID>` 与 position 不互斥；

若提供，要求同租户、同范围的有效目标，但 position 模式不受其已保存受众限制。

普通舍长不带 position 的路径保持已生效工作与受众边界；

单独带 collaboration 的旧路径仍只读已保存受众。

其他用途不得携带 position 或 collaboration。

配置游标绑定岗位、目标、查询上下文与配置版本，每页重验权限；

上下文或版本变更须重新第一页。

完整 ConfigureWork 一次 preview/save，最终保存重验所有权限与引用。

当前在住仅约束 `delegate_review`，沿用现有 PMS 受众投影。来源未连接、失效或待刷新时返回
`candidate_source_unavailable`。本批未完成真实入住同步。

共享工作账号不伪装成 Person。引用只供内部办理，界面展示姓名、昵称和渠道说明。

没有新增数据表、任职体系、权限授予或同步服务。保存和执行再次校验当前任职及权限；群配置继续要求原有社区根管理授权。

完整字段、来源与验证见[共享接口 v1](../../../../docs/plans/active/steward-workspace-completion.md)。

二花可信范围与进程门禁见[Person Foundation](../../../../skills/person-foundation/README.md)。本批未连接生产库、修改部署、启用工具或发出实际消息。

实现、检查结果与后续验收边界见[交付记录](../../../../docs/reports/2026-09-30-steward-production-minimal.md)。
