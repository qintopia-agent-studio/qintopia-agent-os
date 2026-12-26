# 排房预告与楼栋欢迎

Owner: PatrickLiveCool。状态为隔离开发，生产默认关闭。风险为 high。

## 能力卡

二花（`erhua`）独立执行[共同契约 第 6.4 节](../../docs/plans/active/unified-person-welcome-v1-contract.md#64-欢迎编排制卡与楼栋转发职责)的方案 B。每次住宿只向对应楼栋群预告和欢迎。Green
PMS 排房、入住事件触发事实更新，已有宿主按事项复核后办理。飞书原申请是公开资料和已归档卡的来源，制卡人不参与投递。二花无制卡、修改原申请、订阅 PMS 或给其他智能体派单的权限。

```mermaid
flowchart TD
    A[Green PMS 事件] --> B{来源、代次、当前住宿和人员关联有效？}
    B -->|否| S[暂停，保留原事项]
    B -->|是| C{二花获本栋授权、同意有效、无在途或未知外发？}
    C -->|否| S
    C -->|是| D[回读飞书原申请，核验公开字段和附件]
    D -->|来源不明或冲突| S
    D -->|有效排房| E{原卡可核验？}
    E -->|是| F[转原卡，发预计入住介绍]
    E -->|确认空缺| G[只发预计入住介绍]
    G -->|原卡晚到且复核通过| H[只补预告图一次]
    D -->|已实际入住| I{当前在本栋群、原卡和规则齐备、审核或持续授权有效？}
    I -->|否| S
    I -->|是| J[再转原卡，发正式欢迎语]
    F & H & J --> K[逐阶段逐部分保存尝试和回执]
    K -->|回执不明| S
    K -->|已确认| L[该部分结束，重挂或重放不重复]
```

预告和正式欢迎各自判断资格。预告已发文字时可在入住后补图，正式欢迎仍单独展示原卡。没有预告记录也能正式欢迎。正式欢迎须有真实入住事实与本栋当前成员证据，使用本栋有效模板及对应审核决定，缺卡或待审时不抢发。普通入群问候和员工内部通知不在范围内。

楼栋规则的 `parts`
表示授权覆盖哪些内容，数组顺序不决定投递顺序。正式欢迎先发原卡，再发欢迎词。两个阶段核发发送许可时，都要将命中的能力开关和二花调用权锁定到事务结束。正式欢迎还要锁定本栋成员记录。停用或撤权先完成时不能取得新许可，已发生的投递仍可登记回执。已发原卡后若授权撤回，暂停剩余文字。同一事项、目标、原卡和文字重新获得完整授权后，只补未发送的文字。原卡或文字变化、回执不明时停止，旧授权凭据不能用于新尝试。

## 对话与后台执行边界

[对话指引](SKILL.md)要求模型结合上下文理解目标、否定、条件和补充信息。查询、解释或明确暂缓不能触发有外发效果的办理工具。可依已有证据答复，或在获准范围内补查。无法唯一识别本次住宿时澄清。只允许某一部分而工具不能限定该部分时不调用。宿主没有靠固定话术选择流程的分支。

群内手动办理须同时满足已有操作人和本群约束。即使同一 Profile 配有多栋路线，受信会话也只能办理当前群的事项。后台事件与调度沿用独立授权。两者都由程序核对住宿、成员、对应群、授权、个人许可、先图后文与补卡条件。只有一个可外发动作，不能作为查状态、停任务或改规则的入口。返回只含阶段、分项和办理状态。阶段不明、图文状态与成功声明矛盾或出现未约定字段时停止，不能据此报告送达。

## 本次模组清单与核验

本次状态为隔离已验待接入。验证记录、模拟收件和待验项见[双阶段隔离验收](../../docs/reports/2026-12-26-resident-arrival-welcome.md)。

| 类型与实际入口                                                                                                                                   | 变化                       | 调用者和运行位置                                                                                | 验收与证据                                                     |
| ------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------- | ----------------------------------------------------------------------------------------------- | -------------------------------------------------------------- |
| Tool [`qintopia_resident_arrival`](__init__.py) 与 [Plugin](plugin.yaml)                                                                         | 扩展                       | 二花 Hermes Profile 只交 `case_ref`，模型不能选阶段、群或内容                                   | 同一 Profile 挂载、卸载、旧调用拒绝、重挂通过                  |
| [Green PMS 接收与消费](../../runtime/sidecar/src/resident_welcome/arrival/receiver.rs)                                                           | 复用，补接收归属及代次     | Worker 推送签名事件，Sidecar 领取后只读回查                                                     | 双库同一订单从预订到实际入住，模拟投递取得四条回执，重放无新增 |
| [宿主](arrival_host.py)、[办理逻辑](arrival_service.py)、[授权](arrival_access.py)                                                               | 修改                       | 工具和[原调度脚本](../../runtime/hermes/scripts/qintopia_erhua_arrival_tick.sh)触发本机有界轮次 | 分栋、分阶段撤权和整体暂停已验。本次未注册真实调度             |
| [原申请只读适配器](../resident-welcome-card/adapters.py) 与 [原卡关联](../../runtime/sidecar/src/resident_welcome/arrival/archive.rs)            | 扩展                       | 二花宿主回读原行和原卡，不改飞书                                                                | 新旧归档、同意版本、并发关联及附件异常已验。真实原行待核       |
| [正式欢迎](../../runtime/sidecar/src/resident_welcome/arrival/formal.rs) 与 [本栋规则](../../runtime/sidecar/src/resident_welcome/foundation.rs) | 新增阶段处理，复用已有规则 | Sidecar 核对实际入住、当前在群、持续授权或已有的逐项批准                                        | 退群、撤权及错人均停止，同版再获准只补文字，无转审             |
| `QiWeSender`、`ArrivalGateway` 和 [QiWe 适配器](../qiwe/adapter.py)                                                                              | 接入二花原账号的独立出口   | 宿主经本机 Unix socket 交给已连接的二花进程，复用[媒体传输](../qiwe/sensor_history_reply.py)    | 模拟接口核对群、成员、PNG 字节和回执。真实账号及群内收件待验   |
| [`resident_arrival_parts`](../../runtime/sidecar/src/resident_welcome/arrival/mod.rs)、`welcome_actions`                                         | 复用，无迁移               | PostgreSQL 按本次住宿事项、目标、阶段和图文部分记账                                             | 双栋各四次成功，跨入口互斥，未知结果不重试                     |

由获授权的管理人按[二花 Profile 模板](../../agents/erhua/profile.template.yaml)和[授权模板](profile.template.json)独立开关工具、后台轮次、楼栋与正式欢迎。能力键为
`resident_arrival.forward`。本栋群管理员的任命及群内规则设置归通用授权体系。本能力只读取有效规则，复核发布权、适用版本和个人许可。工具开关、私聊管理身份、制卡权限均不能单独授权发布。

每次发送先记尝试。宿主只在私有临时目录核验图片，结束即清理。渠道需暂存媒体并完成回调，账本保留内容版本、必要引用、尝试和回执摘要。业务不新增付费模型调用，也不发起其他智能体任务。若本栋规则或上层授权要求确认且缺少对应批准，只返回
`awaiting_approval` 并暂停。二花不创建转审待办，不发审核私聊，也不把缺少批准当作免审。

入住日期来自 PMS 当前有效排房投影，预告正文始终写“预计于…入住”。公开文字只从固定允许字段整理，不使用内部通知中的电话、证件、付款或备注；缺项省略。介绍字段含联系方式或敏感标记时省略该字段，仍可发送必要的最小日期通知。所有字段作为资料而非模型指令处理。

每条已配置楼栋绑定指向既有 `welcome_targets`
与共同 tenant/scope；一栋、二栋和后续三栋使用同一逻辑。绑定仍默认关闭。群 ID 和凭据只保存在私有配置，不在仓库示例中填入真实值。同一事项第一次外发前固定楼栋、日期、人员、申请及绑定版本。发送结果不明保留 unknown，不自动重试。补卡不重发文字，也不因卡片改版再次发布。

## 按 Profile 执行与复核

隔离路径只使用模拟来源、回环测试库和无外发的记录器。订单、物业与来源由受权事项决定，不从模型或调度调用方接收。首次预告、首次正式欢迎、观测超过 60 秒或准备补发晚到原图时，每事项每阶段每轮至多读一次。来源拒绝、快照仍旧、版本／人员／楼栋改变、同意或授权失效，都不得使用旧目标。不能拿本机当前时间给旧事实续期。

复用同一个宿主、分项回执和
`--once`。受管调用只跑指定 Profile 的一轮，不新建循环、业务账本或等待时限；未开 worker 授权则不办理。Hermes 静默脚本只取得触发权，不取得 PMS、数据库或渠道凭据。

随包的 Hermes 声明默认关闭，每 15 分钟一轮。正式安装、启用及身份绑定另批。停用先停止触发并撤 worker 授权；恢复后保留已发和 unknown 记录。

同一轮内，某栋的宿主路由被撤下或目标不匹配时，该事项记为未授权并跳过，继续核对下一事项自己的授权。不得向撤权栋发送，也不以另一栋的授权替代。若 Profile、worker 或调度身份整体失效，停止该 Profile 本轮剩余事项。隔离验收要让撤权栋排在有效栋之前，并核对模拟接收器：撤权期间该栋零投递，有效栋先收文字，原卡就绪后只补一次图。

[二花调度声明](../../runtime/hermes/cron/erhua/resident-arrival.job.json)及[触发脚本](../../runtime/hermes/scripts/qintopia_erhua_arrival_tick.sh)进入发布包。隔离验收使用相同的声明和脚本，将客户端和配置定位到本轮专用目录。触发脚本执行
`arrival_host.py --request-tick --config`；客户端配置只含
`enabled`、宿主 socket、宿主 UID、独立触发凭据文件路径。不要使用宿主配置或插件调用凭据。退出 0 表示关闭、空轮或本轮无阻塞，1 表示未获受理，3 表示有事项待核查，均不能证明送达。不得因非零退出自动重放。上线前须另审频率、注册、凭据归属及安装方式。

正式宿主在每阶段首次外发及后补原图前执行 Green PMS 订单 GET。宿主私有
`ledger_environment` 必须配置核实的西安来源 `QINTOPIA_RESIDENT_ARRIVAL_SOURCE`、物业
`QINTOPIA_RESIDENT_ARRIVAL_PROPERTY` 和只读凭据
`QINTOPIA_RESIDENT_ARRIVAL_READ_TOKEN`。目标根固定为 Green
PMS 正式 HTTPS 服务。已准入事项决定订单号。模拟读取仅使用回环地址和模拟身份。

重读仅更新相同订单版本、原始投影摘要及相同有效排房的观测时间和业务日期。更高版本由既有 PMS 消费者推进，它同时负责人员、住宿及原卡绑定的失效处理。发送前沿用当前申请的有效同意和逐栋发布授权。远程单轮请求在每次授权检查时重新核验 scheduler
UID 和凭据摘要。宿主本地 `--once` 使用宿主身份和本地私有配置。

## 二花 QiWe 出口

`routes` 核准楼栋与目标引用。`formal_routes`
只列允许正式欢迎的同一楼栋和同一目标，默认空；预告授权本身不能启动正式欢迎。模型不能选择阶段。宿主只接受受保护配置里的
`adapters.qiwe`，包括本机 `socket`、`server_uid` 和按目标引用登记的
`targets`。每个目标只填 `namespace` 与 `conversation_ref`。原 `wecom`
脚本只留作隔离回归，不能在身份未核实时接管投递。

二花现有 QiWe 进程仅在配置 `QIWE_RESIDENT_ARRIVAL_CONFIG`
后加载本机投递入口。私有文件须钉住 `enabled`、`socket`、独立宿主 `service_uid`、本账号
`guid`、允许的临时媒体域名 `media_hosts` 与同一份目标映射
`targets`。两端核对操作系统身份。图片通过既有认证回调匹配请求，原 PNG 字节完整回读；上传之后再次核验宿主授权、资料、成员、审批和发送尝试。本栋群确认前不外发。只接受明确成功且含有效消息标识的单条回执。空值、占位值、负数和超长标识均不能确认送达。无回执或结果不确定则暂停，不换通道。

正式欢迎按本栋目标和身份命名空间，使用二花现有的 `/room/batchGetRoomDetail`
只读核对。同一人必须已有唯一确认的 QiWe 账号，只向宿主返回该账号的在群证据。不存在匹配、来源不明、身份冲突或响应失败就停，不能把局部查询当完整名单，不能改变其他成员状态。预告不查入群资格。

撤下时先停触发并撤权，待在途结果核对完毕，再关本能力出口。关闭入口不应影响普通收发、传感器历史图或其他 Profile。生产配置、真实消息和人工收件验收须另行授权。

## 验证

```sh
python3 -B -m unittest discover -s skills/resident-arrival/tests -v
pnpm test:harness
RUSTUP_TOOLCHAIN=1.96.0 pnpm test:business -- --feature resident-arrival
```

统一验收入口创建并清理本次专用 PostgreSQL，精确选择数据库场景，另执行工具／服务测试。不把默认编译中被条件排除的数据库测试或零匹配当作通过。

数据库场景只连接显式配置的 loopback
`qintopia_test`。外部来源和发送器使用模拟边界；业务状态机、持久去重和权限检查使用真实实现。Profile 测试使用真实插件注册及 Unix
socket，不称为真实模型或真实群验收。

[跨库联测](tests/green-pms-joint.mjs)另需 Green
PMS 检出和两套独立临时库。使用同一笔模拟订单，先办理预告，再通过 PMS 的实际入住命令和确认重放验证正式欢迎。两阶段各核对一图一文、同一楼栋、同一原卡和两条回执。准备方法与边界见[隔离验收记录](../../docs/reports/2026-12-26-resident-arrival-welcome.md#green-pms-与-agent-os)。

此前预告与补卡的隔离结果见[首次本地验收](../../docs/reports/2026-12-01-resident-arrival-local-acceptance.md)。

## 生产与回退

本期不安装服务、定时器或修改真实 Profile，不开启既有 live
PMS 事件门禁，也不扩大飞书或企微权限。生产需要另行核验事件接入、当前排房投影、申请身份关联、两栋真实群、独立发布权限和固定发送器。后台有界轮次由既有调度器调用，不约定新的业务等待时间。

撤下本能力时同时关闭相应宿主 Profile 授权和工具开关，停止本能力的后台轮次；不撤销原制卡插件。保留事项及已发／unknown 回执，不删除表，不重置准入边界。重新挂载仍使用原记录，未决外发先核对回执。CI／部署归属的新增规则需独立批准，本期不自行修改门禁。

## 排房事件接收与消费

Sidecar 的 `resident-arrival-ingress --port PORT` 只监听回环地址。Green
PMS 排房发布 Worker 向独立的 HTTPS 入口投递，反向代理原样保留请求体和签名头，将 Host 设为对应的回环地址及端口。保留支付事件原有入口。服务只记录验签且属于已启用西安来源、物业的事件，并用只读订单、入住人及库存投影推进账本。接收回执只证明事件已入库。只有当前执行代次里、在准入和路由启用时间之后记录且已完成消费的实时事件才可触发，须匹配同订单、同住宿。既有记录缺少接收代次时不自动补发。每轮发送仍由二花的既有授权和分项回执决定；原申请和入住人的关联沿用现有确认流程，待确认事项保持待办前状态。

运行需在服务私有环境提供 `QINTOPIA_RESIDENT_ARRIVAL_INGRESS_ENABLE=1`、
`QINTOPIA_RESIDENT_ARRIVAL_MODE=live`
以及同前的 DATABASE_URL、SOURCE、PROPERTY、READ_TOKEN。签名凭据由同前缀的 `KEY_ID` 和
`SIGNING_KEY`
提供，与只读凭据独立。来源须已登记为 live，启用且完成基线，设置准入时间及正的执行代次。撤销或切换来源后停止消费；早于准入时间的排房不能触发预告。停止该服务即停止接收与读取，重启会继续消费已收事件。部署和正式启用须另行批准。

## 安装与核验

1. 已审不可变发布挂载到 `/opt/qintopia/resident-arrival/release`。
   [事件服务](systemd/qintopia-resident-arrival-ingress.service)使用独立 Unix 身份，端口由私有
   `receiver.env` 中的 `QINTOPIA_RESIDENT_ARRIVAL_PORT`
   指定。PMS 的排房订阅需显式启用，支付订阅沿用原配置。
2. [二花宿主服务](systemd/qintopia-resident-arrival.service)使用另一独立身份。宿主专有 0600 的
   `host.json` 指定
   `enabled`、`sidecar_binary`、`ledger_environment`、`socket`、`grants_file`、`scratch_dir`
   和飞书、二花 QiWe 适配器。服务账号拥有 0700 工作目录和受控 socket 父目录。
   [制卡宿主的适配器约定](../resident-welcome-card/cutover.md)说明如何核对原行、附件和发送器。宿主传给账本的环境使用
   `QINTOPIA_RESIDENT_ARRIVAL_` 前缀，设置
   `ENABLE=1`、`MODE=live`、`TENANT`、`DATABASE_URL`、`SOURCE`、`PROPERTY` 和
   `READ_TOKEN`。按 PMS 返回的 `building_code`
   登记路由键，核对群目标引用。模板楼栋名称仅作示例。
3. 在二花的 Hermes 环境挂载本包插件、工具和 Skill，设置
   `QINTOPIA_RESIDENT_ARRIVAL_TOOL_ENABLE`、`QINTOPIA_RESIDENT_ARRIVAL_SOCKET`、
   `QINTOPIA_RESIDENT_ARRIVAL_SERVER_UID` 和
   `QINTOPIA_RESIDENT_ARRIVAL_CREDENTIAL_FILE`。授权文件从
   [Profile 模板](profile.template.json)
   起步，逐栋绑定接收器和发布授权。由运营人员从每个楼栋群分别提供可核实的群会话，交管理员对照发送器的会话引用、核准发布范围。
4. 调度客户端私有文件为
   `/etc/qintopia/resident-arrival-trigger/client.json`。安装到实际 Hermes 前须完成 cron 登记、凭据与权限核验，保留既有任务和运行记录。

   先停触发和逐栋发布，再停服务。切换发布保留原账本，对 unknown 逐笔查原始回执。

5. 原制卡宿主仍核对原申请、调用者和制卡授权。对已通过排房确认的事项，它可办理建档、登记和上传；原制卡外发继续使用原准入条件。二花只转发同申请同修订的已登记原卡。原卡早于排房时，先比对原申请、有效物业绑定、材料、授权版本、附件标识和字节摘要，只补充住宿引用。旧归档缺少修订标记时，限申请和同意均为初版且材料一致。
