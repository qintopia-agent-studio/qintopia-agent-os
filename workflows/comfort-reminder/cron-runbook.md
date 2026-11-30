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

```sh
cd /home/ubuntu/qintopia-agent-os-releases/current
export QINTOPIA_COMFORT_CRON_APPLY=approved-production-erhua-comfort-shadow
python3 workflows/comfort-reminder/apply_cron.py install
# 核对默认停用、其他任务和配置，决定开始静默验收后执行
python3 workflows/comfort-reminder/apply_cron.py enable
```

在下一次刻钟后观察任务状态及账本。用上面指定的 Python 执行下列命令，核对有无新读数、判断时间、现场反馈与草稿。持续跨过两个批次并记录结果，生产验收以真实新上报为准。

```sh
python3 workflows/comfort-reminder/shadow.py \
  --db /home/ubuntu/.local/state/qintopia-agentos/erhua-comfort/ledger.sqlite3 --run shadow report
```

暂停时运行
`python3 workflows/comfort-reminder/apply_cron.py disable`。如需撤销安装，再运行
`python3 workflows/comfort-reminder/apply_cron.py remove`，用当前版本的脚本执行后再切回前一发布。回退保留账本、其他任务和 Profile 凭据。若提示锁正忙，等当前 Hermes
tick 结束，回读任务状态后重试。快照同步失败时，先核对已写入的声明再重试该命令。
