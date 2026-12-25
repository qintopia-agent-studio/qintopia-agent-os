# 手工安装二花舒适区域静默任务

发布负责人先按项目发布流程核对不可变版本与回退版本。以下命令只用于负责人手动发布后，在宿主以二花 Profile 的所有者
`ubuntu` 执行。确认 `release/current`
已包含本工作流、传感器 MCP 源码、cron 模板、wrapper 和既有快照脚本，并已能从一期历史库持续读到新上报。

Hermes 在每小时第 3、18、33、48 分钟唤起纯脚本，给先前刻钟的采集预留三分钟。
`deliver=local`、`origin=null`、`no_agent=true`。脚本在独立环境运行，输出留在本机账本，只有通过候选筛选才调用配置的二花文本模型。成功、空批和失败都没有居民群接收方。
[Hermes 定时执行和本地投递](https://hermes-agent.nousresearch.com/docs/user-guide/features/cron#delivery-options)

在宿主私有文件 `/home/ubuntu/.config/qintopia-agentos/erhua-comfort.env`
中按 shell 赋值语法配置以下键，由 `ubuntu` 持有、权限
`0600`。敏感值使用适当的 shell 引号，凭据只留在宿主。

- `SENSOR_HISTORY_DSN` 使用历史数据只读角色，`TUYA_DEVICES_FILE`
  指向两区正式设备登记表。
- `QINTOPIA_ERHUA_COMFORT_PYTHON`
  是已安装传感器库依赖（含 psycopg）的 Python 绝对路径，默认
  `/usr/bin/python3`。模型使用二花获授权的 `QINTOPIA_ERHUA_COMFORT_LLM_MODEL`、
  `QINTOPIA_ERHUA_COMFORT_LLM_BASE_URL`、`QINTOPIA_ERHUA_COMFORT_LLM_API_KEY`。
- `QINTOPIA_PROFILE_ID=erhua`、`QINTOPIA_ERHUA_COMFORT_ENABLED=1`。
  `QINTOPIA_ERHUA_COMFORT_QUIET` 填负责人确定的北京时间
  `HH:MM-HH:MM`。这项授权按 Profile 单独撤下。

本任务在审阅清单中标为可选本机任务。发版后尚未手动安装、或完成撤除时，发布观察允许它缺席。安装后要求任务唯一、来源为空且严格投递到本机，改向聊天或重复登记都会使观察失败。既有外部投递任务继续逐项核对。

先登记默认停用的声明。核对 Hermes 中的任务名称、`local`
目标、禁用状态和私有 wrapper 后，再启用。每次变更会先在私有 cron 目录备份当时的 jobs.json，保留其他任务字段并同步本机快照。

Hermes 原生任务文件含 `jobs` 和 `updated_at`。安装器同时兼容显式标记 `schema_version=1`
的任务文件。未知版本需要核对；不要给线上文件补写版本号。

```sh
cd /home/ubuntu/qintopia-agent-os-releases/current
export QINTOPIA_COMFORT_CRON_APPLY=approved-production-erhua-comfort-shadow
python3 workflows/comfort-reminder/apply_cron.py install
# 核对默认停用、其他任务和配置，决定开始静默验收后执行
python3 workflows/comfort-reminder/apply_cron.py enable
```

## v0.3.13 已发布版本的原生 Hermes 操作

该版本的安装器遇到原生格式会报
`unsupported Hermes job store`。先在二花 Profile 内按任务全名和脚本名检查是否已经登记。只缺登记时，备份私有任务文件，执行已发布的
`deploy/sidecar/scripts/sync-hermes-cron-snapshot.sh`。将同一发布包内
`runtime/hermes/scripts/qintopia_erhua_comfort_reminder.sh` 原样安装到二花的
`scripts/`，核对内容相同、所有者为二花 Profile 所有者、权限为
`0700`。已有同名脚本或任务时先核对归属和内容。

```sh
export HERMES_HOME=/home/ubuntu/.hermes/profiles/erhua
hermes cron create --paused --name '二花·舒适区域静默试判' \
  --deliver local --no-agent --script qintopia_erhua_comfort_reminder.sh \
  '3,18,33,48 * * * *'
```

登记后从本机取回唯一任务 ID。逐项比对发布模板，确认 `enabled=false`、
`deliver=local`、`origin=null`，失败投递为空或 `local`。核对其他任务并同步快照后，用
`hermes cron resume "$job_id"` 启用，再检查下次执行时间并同步快照。该版本暂停使用
`hermes cron pause "$job_id"`。回退时先暂停，再用 `hermes cron remove "$job_id"`
移除已核对的任务，并归档与发布版内容相同的专用脚本。

## 观察运行

在下一次刻钟后观察任务状态及账本。用上面指定的 Python 执行下列命令，核对有无新读数、判断时间、现场反馈与草稿。持续跨过两个批次并记录结果，生产验收以真实新上报为准。

```sh
python3 workflows/comfort-reminder/shadow.py \
  --db /home/ubuntu/.local/state/qintopia-agentos/erhua-comfort/ledger.sqlite3 --run shadow report
```

暂停时运行
`python3 workflows/comfort-reminder/apply_cron.py disable`。如需撤销安装，再运行
`python3 workflows/comfort-reminder/apply_cron.py remove`，用当前版本的脚本执行后再切回前一发布。回退保留账本、其他任务和 Profile 凭据。若提示锁正忙，等当前 Hermes
tick 结束，回读任务状态后重试。快照同步失败时，先核对已写入的声明再重试该命令。

## 秦托邦居民群投递

投递使用二花自己的企微身份。运行用户在已发布的版本中操作，先验收模拟群，再只读核对二花默认群的实际 ID、企微显示名和负责人确认的目标。实际 ID 和消息回执只保存在宿主私有账本。以下命令在生产用户会话执行：

```sh
cd /home/ubuntu/qintopia-agent-os-releases/current/workflows/comfort-reminder
/home/ubuntu/.hermes/hermes-agent/venv/bin/python resident_delivery.py enable
systemctl --user link "$PWD/qintopia-erhua-comfort-delivery.service" "$PWD/qintopia-erhua-comfort-delivery.timer"
systemctl --user daemon-reload
systemctl --user enable --now qintopia-erhua-comfort-delivery.timer
/home/ubuntu/.hermes/hermes-agent/venv/bin/python resident_delivery.py status
```

每分钟读取当前刻钟已经判完的结果。检查定时器下次运行和服务退出状态，使用 status 查看实际尝试及回执。

发布指针切换后，恢复已启用的定时器时如遇启动结果不明确或
`NeedDaemonReload=yes`，先只读核对单元链接、文件及 drop-in 是否漂移，并检查定时器是否已启用、处于等待状态且有下次触发，核对下一周期及服务退出状态。不要因即时断言失败就重复启动，或把定时器活跃当作已投递。若单元实际变更或后续未正常触发，按该工作流的维护流程处理；不要借恢复定时器改变投递授权。

启用本身不发消息。现场验收等待自然出现符合条件的新温度，再以同一批次的企微回执核对。撤回授权时先停止定时器和正在运行的服务，再执行 disable。已开始的尝试即使没有回执也保留：

```sh
systemctl --user disable --now qintopia-erhua-comfort-delivery.timer
systemctl --user stop qintopia-erhua-comfort-delivery.service
/home/ubuntu/.hermes/hermes-agent/venv/bin/python resident_delivery.py disable
```

回退发布前先撤回授权并解除两个专用单元的链接。原来的静默试判和本地记录可继续使用。

## 双区合发切换与回退

仅在另行批准发布后操作。切换前暂停自动投递并等待在途服务结束，备份私有账本（含未确认尝试），核对不可变发布版本和回退版本。不要清空授权或重建绑定来刷新默认值。

1. 管理员私聊“居民群提醒开了吗”，核对一楼下限不含、上限含，三楼两端含，当前分别为 (20,
   30]℃、[24, 30]℃。有后续调整以管理员最新确认为准。
2. 新绑定默认各 90 分钟。旧绑定只对仍需调整的区域分别说“把一楼改成每90分钟提醒一次”或“把三楼改成每90分钟提醒一次”，核对预览并确认。再次查询，将脱敏的范围、间隔及回读时间留在私有验收记录。不要覆盖后续改动。
3. 核对新批次名单和每区类型，模拟群验证双区只一条、共用回执、各自到期。再按原授权恢复投递，等待自然新上报，分别核对回执和实际群可见性，不重发旧批。若任务退出，核对运行阶段和错误类别，区分生成失败与发送结果未确认，不据此推断现场原因。
4. 回退先暂停投递和试判，按上节撤回授权，保护账本、关联区域与未确认记录。切回已核实的旧发布，旧程序不能识别双区计时，人工核对各区防重时段和配置后才可另行批准恢复。不得恢复旧备份覆盖新尝试或补发。

## 管理者私聊配置

在已审核发布中，为二花 Profile 设置 `QINTOPIA_ERHUA_COMFORT_PRIVATE_ADMIN=1`
并按 Profile 的既有流程重载。入口要求已认证的企微回调、同一二花账号和私聊文本。所有回复回到发起人的私聊。

首次绑定由操作员从已核实的身份记录取得企微账号，将它通过标准输入交给
`python3 comfort_settings.py bind-owner`。如果身份记录不足，让负责人私聊“申请绑定舒适区负责人”，在原配置会话核对其返回的编号，再通过标准输入执行
`python3 comfort_settings.py bind-request`。绑定只接受当前已核实的居民群，重复绑定同一身份可重试。编号不进入 Git 或群聊。

同事私聊“申请管理舒适区提醒”。负责人说“查看提醒申请”，核对申请人后回复“批准申请 编号”。查看“谁能改提醒”后可回复“撤销权限 编号”。名单只列一个人时，也可以接着说“同意刚才这条申请”或“取消他的权限”。

管理员私聊“把一楼的舒适范围改为22到28度，每小时提醒一次”或“把三楼改成每两小时提醒一次”，核对预览后按回复中的编号确认。并发修改使旧预览过期。

规则、授权、确认和发送记录保存在私有账本。普通居民可私聊“居民群提醒开了吗”查看状态。撤下私聊入口时关闭 Profile 开关，保留已确认的提醒规则。

## 二花管理员手动发送

管理员使用已核实的普通微信私聊二花说“现在往居民群发一条舒适区提醒”。管理员身份按二花的账号和私聊发送人核对；绑定提醒负责人本身不会给以后新增的负责人或同事开通二花管理员权限。操作员在获得明确授权后，将当前负责人和二花账号从私有账本导出到宿主私有配置
`~/.config/qintopia-agentos/erhua-admin.json`，格式为仅含 `actor`、`guid`
的 JSON 对象，文件权限 0600。移除该文件即可撤销此身份。私聊“我是二花的管理员吗”可查看自己的身份。

手动指令只投递到已授权的「秦托邦的小伙伴（新）」。从正式试判最近批次选用 30 分钟内、在本区舒适范围内的实测读数，遵守静默时段。手动邀请可在自动间隔内发送，计入该区域后续自动提醒的间隔。收到这次的企微消息回执才回报成功；回执缺失时标记结果未确认，同一条指令不重发。模拟验收使用临时账本、模拟身份和模拟群传输。

## 按次加载与首次账本切换

负责人已批准最小发布改造。二花的试判、自动投递、私聊配置和管理员邀约经 current 启动独立 Python 进程。七个已核实脚本可按次加载。插件或启动器变化须重新核验。

不兼容的账本变更必须同时更新重启规则中的 comfort_ledger_version 并重新评审恢复步骤。旧版没有此标识，首次双区切换须单独批准。保持发布预演，先看相同提交的成功预演回执。

### 首次取得维护工具

预演退出时 Runner 清理临时目录。不要依赖该目录，不替换 current 下的文件。在可信本地仓库中核对发布标签、审批提交 TARGET_SHA 和成功的 Deploy
Production 发布预演 RUN_ID。确认成功回执对应同一版本，制品仍在 14 天保留期内。仅在另行授权后执行。

```bash
umask 077
work=$(mktemp -d)
gh run download "$RUN_ID" -R qintopia-agent-studio/qintopia-agent-os \
  -n qintopia-agent-os-release-build -D "$work/build"
python3 -I -B tools/deploy/prepare_comfort_window.py \
  "$work/build/deploy-bundles/qintopia-agent-os-deploy-bundle" \
  "$TARGET_SHA" "$RUN_ID" "$work/window.pyz"
```

脚本核验仓库、提交、运行编号、清单和归档摘要，只打包与获批 Git 对象一致的入口。仅将生成的只读工具包通过获批通道传入账本所有者新建的 0700 私有目录，禁止覆盖已有文件。在该目录执行
`sha256sum window.pyz`，与本地打印的摘要逐字核对。制品过期、身份或摘要不符立即停止。先执行
`python3 -I -B window.pyz preflight BASE_SHA TARGET_SHA`，仅检查当前基线、账本及描述符访问。

普通账号无法读取时仅通过非交互 sudo 调用固定的 ls 和 stat 读取进程文件编号及设备信息。若授权不足，停止并联系管理员。不要用 root 执行整个工具或放宽系统权限。

### 执行切换

1. 记录 current、previous、Gateway
   PID、Cron 与用户 timer 原状态，通知管理员暂停私聊写入和邀约。仅暂停原启用的试判任务和投递 timer，等待服务与子进程自然结束，不杀进程。
2. 账本所有者在已核验的私有目录运行
   `python3 -I -B window.pyz hold BASE_SHA TARGET_SHA`。

   保持此终端在线。工具先核对描述符和日志，在 SQLite 排他事务内生成私有备份，复查访问权限后再收紧账本为只读。若有未确认尝试，保持停写并人工对账。仅支持本地 SQLite
   DELETE 日志模式。窗口内私聊设置和手动邀约可能失败。

3. 在另一终端核对锁进程仍在等待。由负责人在 master 手动 Deploy 填同一提交、完整三项范围、系统服务、自动回退和正式模式。

   把 held 确认串原样填入 notes，30 分钟内有效。Actions 只能核对声明，无法远程证明主机状态。不要在等待回执期间关闭终端。

4. 核对签名成功回执、九项服务和实际指针，Gateway
   PID 应稳定。比对 current 下三个入口和四个依赖与候选哈希，核实定时器、Cron、私聊均指向 current，确认没有旧任务在途。在原终端输入
   `resume TARGET_SHA`（替换为完整提交）。仅按记录恢复原启用任务，核验自然投递。

### 回退与中断

- 未恢复写入就自动回退时，保留原窗口。核实旧版服务与各区回执，另行批准后在原终端输入
  `rollback BASE_SHA`。工具要求账本仍与本窗口的备份一致。
- 已恢复写入后需要回退时，重新执行第 1 步，在仍指向新版时运行
  `python3 -I -B window.pyz hold-rollback BASE_SHA TARGET_SHA`，两个参数仍按旧版、新版顺序。保持窗口，单独保存并核对最新备份摘要。

  使用既有回退流程切回旧版，逐区人工核对防重时段、绑定、共享回执和在途状态，经批准后输入
  `rollback BASE_SHA`。只解锁与这份新备份完全相同的现场账本，不导入历史备份，不自动补发。

- 结果未知时保持停写。若终端断开、校验失败或锁丢失，不继续发布或恢复任务。只读权限不能替代排他锁。核对原请求、当前指针、任务和私有备份，另行审批恢复。

  不支持非 SQLite 写入、恶意替换文件或更改所有权。禁止同账号并行操作账本。
