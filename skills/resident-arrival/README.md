# 排房入住预告

Owner: PatrickLiveCool。状态：隔离验收，待发布；风险：high。

二花在排房成功后向对应楼栋群转发现成欢迎卡和带入住日期的介绍。无卡先发文字，原流程归档卡片后仅补卡。这是独立可挂卸能力，不制作卡片、不单发照片、不改变四老师和岸岸的制卡授权。

## 模组与边界

| 模组                                            | 本期变化                                           | 核验入口                                              |
| ----------------------------------------------- | -------------------------------------------------- | ----------------------------------------------------- |
| `qintopia_resident_arrival` / `plugin.yaml`     | 新增独立 Hermes 工具，模型只提供事项引用           | 同一 Profile 挂载、撤下、再挂载；不能指定目标群和文案 |
| `arrival_host.py` / `arrival_service.py`        | 新增可信宿主和有界后台轮次，独立核对 Profile 授权  | 原申请回读、逐部分发送、缺卡保留、后补一次            |
| `runtime/sidecar/src/resident_welcome/arrival/` | 新增受控账本和排房事件准入                         | 当前人员关联、发布授权、来源时效及稳定去重            |
| 原 `resident-welcome-card` 适配器               | 复用原行附件校验及已登记发送器，只新增公开资料读取 | 不调用渲染、上传、追加或原照片入口                    |
| `202612010001_resident_arrival.sql`             | 新增默认关闭的楼栋绑定、事项和分项回执             | 未配置楼栋不发送；文字／图片跨重启去重                |

入住日期来自 PMS 当前有效排房投影，正文始终写“预计于…入住”。公开文字只从固定允许字段整理，不使用内部通知中的电话、证件、付款或备注；缺项省略。介绍字段含联系方式或敏感标记时省略该字段，仍可发送必要的最小日期通知。所有字段作为资料而非模型指令处理。

每条已配置楼栋绑定指向既有 `welcome_targets`
与共同 tenant/scope；一栋、二栋和后续三栋使用同一逻辑。绑定仍默认关闭。群 ID 和凭据只保存在私有配置，不在仓库示例中填入真实值。同一事项第一次外发前固定楼栋、日期、人员、申请及绑定版本。发送结果不明保留 unknown，不自动重试。补卡不重发文字，也不因卡片改版再次发布。

## 隔离开发：过期后再查，按 Profile 跑一轮

候选 v0.3.14 不含本节改动。隔离路径只使用模拟来源、回环测试库和无外发的记录器。订单、物业与来源由受权事项决定，不从模型或调度调用方接收。首次预告、观测超过 60 秒或准备补发晚到原图时，每事项每轮至多读一次；来源拒绝、快照仍旧、版本／人员／楼栋改变、同意或授权失效，都不得使用旧目标。不能拿本机当前时间给旧事实续期。

复用同一个宿主、分项回执和
`--once`。受管调用只跑指定 Profile 的一轮，不新建循环、业务账本或等待时限；未开 worker 授权则不办理。Hermes 静默脚本只取得触发权，不取得 PMS、数据库或渠道凭据。

随包的 Hermes 声明默认关闭，每 15 分钟一轮。正式安装、启用及身份绑定另批。停用先停止触发并撤 worker 授权；恢复后保留已发和 unknown 记录。

同一轮内，某栋的宿主路由被撤下或目标不匹配时，该事项记为未授权并跳过，继续核对下一事项自己的授权。不得向撤权栋发送，也不以另一栋的授权替代。若 Profile、worker 或调度身份整体失效，停止该 Profile 本轮剩余事项。隔离验收要让撤权栋排在有效栋之前，并核对模拟接收器：撤权期间该栋零投递，有效栋先收文字，原卡就绪后只补一次图。

[二花调度声明](../../runtime/hermes/cron/erhua/resident-arrival.job.json)及[触发脚本](../../runtime/hermes/scripts/qintopia_erhua_arrival_tick.sh)进入发布包。隔离验收使用相同的声明和脚本，将客户端和配置定位到本轮专用目录。触发脚本执行
`arrival_host.py --request-tick --config`；客户端配置只含
`enabled`、宿主 socket、宿主 UID、独立触发凭据文件路径。不要使用宿主配置或插件调用凭据。退出 0 表示关闭、空轮或本轮无阻塞，1 表示未获受理，3 表示有事项待核查，均不能证明送达。不得因非零退出自动重放。上线前须另审频率、注册、凭据归属及安装方式。

正式宿主在首次外发及后补原图前执行 Green PMS 订单 GET。宿主私有 `ledger_environment`
必须配置核实的西安来源 `QINTOPIA_RESIDENT_ARRIVAL_SOURCE`、物业
`QINTOPIA_RESIDENT_ARRIVAL_PROPERTY` 和只读凭据
`QINTOPIA_RESIDENT_ARRIVAL_READ_TOKEN`。目标根固定为 Green
PMS 正式 HTTPS 服务。已准入事项决定订单号。模拟读取仅使用回环地址和模拟身份。

重读仅更新相同订单版本、原始投影摘要及相同有效排房的观测时间和业务日期。更高版本由既有 PMS 消费者推进，它同时负责人员、住宿及原卡绑定的失效处理。发送前沿用当前申请的有效同意和逐栋发布授权。远程单轮请求在每次授权检查时重新核验 scheduler
UID 和凭据摘要。宿主本地 `--once` 使用宿主身份和本地私有配置。

## 验证

```sh
python3 -B -m unittest discover -s skills/resident-arrival/tests -v
pnpm test:harness
RUSTUP_TOOLCHAIN=1.96.0 pnpm test:business -- --feature resident-arrival
```

统一验收入口创建并清理本次专用 PostgreSQL，精确选择四项数据库场景，另执行 16 项工具／服务测试。不把默认编译中被条件排除的数据库测试或零匹配当作通过。

数据库场景只连接显式配置的 loopback
`qintopia_test`。外部来源和发送器使用模拟边界；业务状态机、持久去重和权限检查使用真实实现。Profile 测试使用真实插件注册及 Unix
socket，不称为真实模型或真实群验收。

本次实际通过项、环境阻塞和发布归属待批范围见
[本地验收记录](../../docs/reports/2026-12-01-resident-arrival-local-acceptance.md)。

## 生产与回退

本期不安装服务、定时器或修改真实 Profile，不开启既有 live
PMS 事件门禁，也不扩大飞书或企微权限。生产需要另行核验事件接入、当前排房投影、申请身份关联、两栋真实群、独立发布权限和固定发送器。后台有界轮次由既有调度器调用，不约定新的业务等待时间。

撤下本能力时同时关闭相应宿主 Profile 授权和工具开关，停止本能力的后台轮次；不撤销原制卡插件。保留事项及已发／unknown 回执，不删除表，不重置准入边界。重新挂载仍使用原记录，未决外发先核对回执。CI／部署归属的新增规则需独立批准，本期不自行修改门禁。

## 排房事件接收与消费

Sidecar 的 `resident-arrival-ingress --port PORT` 只监听回环地址。Green
PMS 排房发布 Worker 向独立的 HTTPS 入口投递，反向代理原样保留请求体和签名头，将 Host 设为对应的回环地址及端口。保留支付事件原有入口。服务只记录验签且属于已启用西安来源、物业的事件，并用只读订单、入住人及库存投影推进账本。接收回执只证明事件已入库。

PMS 对安排、入住及其生效时间负责。排房预告采用当前有效安排。预约未来换栋按 PMS 当天有效区间取楼栋，不提前切群，也不以房号猜楼栋。换栋时旧目标与旧批准不能沿用。正式欢迎尚未发送时，同一次真实签到可在当前楼栋重新核验身份、群成员、公开同意及授权，不要求为换栋再次签到。

只有本次启用后、当前代次的二花任务收到真实签到，且同一住宿回读仍在住时，才有签到依据。仅在住快照、历史补录或撤销退房不能触发新欢迎。撤销入住、撤销退房使用
`historical_correction`，可使旧依据失效。出现缺版或事实冲突时暂停，待权威事实齐备再判断，沿用现有读取重试。单次查询失败不增加群发次数。

同入口同正文重投只返回原回执。跨入口同号返回 409，不接管原工作。切换来源时保留原回执和待核记录，不能靠重投补发。

每轮发送仍由二花的既有授权和分项回执决定；原申请和入住人的关联沿用现有确认流程，待确认事项保持待办前状态。

运行需在服务私有环境提供 `QINTOPIA_RESIDENT_ARRIVAL_INGRESS_ENABLE=1`、
`QINTOPIA_RESIDENT_ARRIVAL_MODE=live`
以及同前的 DATABASE_URL、SOURCE、PROPERTY、READ_TOKEN。签名凭据由同前缀的 `KEY_ID` 和
`SIGNING_KEY`
提供，与只读凭据独立。来源须已登记为 live，启用且完成基线，设置准入时间及正的执行代次。撤销或切换来源后停止消费。早于准入时间、不同住宿、其他模式或代次的排房不能触发预告。缺少代次的升级前事件仅可凭同事项、同代次、原目标的已确认文字回执补图。共享和专用入口均只续办首次接收模式及代次与当前一致的任务。记录代次不授予二花执行权。专用入口验签成功的历史签到保留回执，早于准入时间不得用作本次入住依据。

升级前先暂停上游投递，保留原消费者排空队列，核对已受理回执、在途任务及处理结果。旧版专用入口也可能留下没有模式或代次标签的工作。不能排空时暂停切换，保留原记录供人工核对。即使已经结单，无模式标签的旧回执也不能凭工作所属智能体判断入口。原入口无法核实时，两侧均不认领、不给成功回执、不推进游标。保留原始证据，核清前不切换，不清账、不自动重放。部署和正式启用须另行批准。

## 安装与核验

1. 已审不可变发布挂载到 `/opt/qintopia/resident-arrival/release`。
   [事件服务](systemd/qintopia-resident-arrival-ingress.service)使用独立 Unix 身份，端口由私有
   `receiver.env` 中的 `QINTOPIA_RESIDENT_ARRIVAL_PORT`
   指定。PMS 的排房订阅需显式启用，支付订阅沿用原配置。
2. [二花宿主服务](systemd/qintopia-resident-arrival.service)使用另一独立身份。宿主专有 0600 的
   `host.json`
   指定 enabled、sidecar_binary、ledger_environment、socket、grants_file、scratch_dir 和既有飞书、企微适配器。服务账号拥有 0700 工作目录和受控 socket 父目录。
   [制卡宿主的适配器约定](../resident-welcome-card/cutover.md)说明如何核对原行、附件和发送器。宿主传给账本的环境使用
   `QINTOPIA_RESIDENT_ARRIVAL_`
   前缀，设置 ENABLE=1、MODE=live、TENANT、DATABASE_URL、SOURCE、PROPERTY 和 READ_TOKEN。配置时按 PMS 返回的 building_code 登记路由键，并核对群目标引用。模板中的中文楼栋名称仅作示例。
3. 在二花的 Hermes 环境挂载本包插件、工具和 Skill，设置
   `QINTOPIA_RESIDENT_ARRIVAL_TOOL_ENABLE`、`QINTOPIA_RESIDENT_ARRIVAL_SOCKET`、
   `QINTOPIA_RESIDENT_ARRIVAL_SERVER_UID` 和
   `QINTOPIA_RESIDENT_ARRIVAL_CREDENTIAL_FILE`。授权文件从
   [Profile 模板](profile.template.json)
   起步，逐栋绑定接收器和发布授权。由运营人员从每个楼栋群分别提供可核实的群会话，交管理员对照发送器的会话引用、核准发布范围。
4. 调度客户端私有文件为
   `/etc/qintopia/resident-arrival-trigger/client.json`。安装到实际 Hermes 前须完成 cron 登记、凭据与权限核验，保留既有任务和运行记录。

   先停触发和逐栋发布，再停服务。切换发布保留原账本，对 unknown 逐笔查原始回执。

5. 原制卡宿主仍核对原申请、调用者和制卡授权。对已通过排房确认的事项，它可办理建档、登记和上传；原制卡外发继续使用原准入条件。二花只转发同申请同修订的已登记原卡。
