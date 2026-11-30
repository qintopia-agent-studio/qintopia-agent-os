# 舒适区域提醒 · 静默试判

从共享温湿度历史每十五分钟取一批新读数。工作流只为二花准备候选，保存她当时看到的证据、三选一判断、理由和居民群草稿。所有输出留在本地。本次交付不连接居民群，也不安装线上任务。

一楼壁炉区在持续升温初期就可招呼。三楼的居民文案用“三楼晴窗山房”，白天持续升温并从20℃ 或以下跨到高于 20℃ 时可招呼。同轮升温只邀请一次。

新鲜温度达到 22℃ 后可另说一句，同一区域两条草稿至少相隔一小时。选择略过不占用这一个小时的发言机会。深夜静默。正式静默钟点待确认，试跑需要显式选定时段。

二花用“像是”“貌似”表达推测，低于 22℃ 的群草稿省略温度数值。

11 月 28 日用壁炉刚升温的 11:30 批和三楼上午的越线批验收。11 月 29 日以 10:00、12:00、15:30、21:45 四条已审草稿为验收参照。

15:30 的探头受太阳直射，人坐着舒服，来自当天的现场反馈。往后可提示二花这个安装点会被太阳直射；某天有无阳光和具体体感要看当天证据。历史回放按设备时刻向前推进。现场补充与原始判断分别留痕。

历史查询、实时读数和壁炉烟雾报警继续走各自的入口。温湿度原始数据由一期的 PostgreSQL 采集器维护。工作流的本地账本保存每批进度、候选、草稿和反馈，恢复后沿用同一轮次。补录历史和回放不触发线上发言。

## 本地入口

使用装有[传感器包依赖](../../mcp/qintopia-sensors/requirements.txt)的 Python
3.10+ 以及一期的只读 PostgreSQL 身份。环境变量 `SENSOR_HISTORY_DSN`
指向历史库。二花的静默判断由专用宿主进程调用，只有该进程读取文本模型配置。工作流不向其他 Profile 注册 MCP 动作。

本例的 23:00 至 07:00 是回放用的北京时间静默区间，正式试跑时需显式填写。账本路径应位于宿主私有目录。同一运行标识会复用已经完成的判断，更换对照样例或模型时使用新标识。

```sh
cd workflows/comfort-reminder
python shadow.py --db ./trial.sqlite --run check-29 replay \
  --start 2026-11-29T00:00 --end 2026-11-29T22:30 --quiet 23:00-07:00 \
  --decisions tests/replay-decisions-29.json
python shadow.py --db ./trial.sqlite --run check-29 report
python shadow.py --db ./trial.sqlite --run check-29 feedback \
  --time 2026-11-29T15:30 --area 三楼晴窗山房 --kind candidate \
  --fact 确认 --timing 正好 --note '探头受直晒，当时坐在房里舒服。'
```

`--decisions`
用已审对照或明确标记的模拟选择逐时核验候选、上下文及节流。未列入对照的候选按“略过”处理。改用
`--model` 才调用配置的二花文本模型。两个模式都只保存草稿。重复检查使用同一个账本和标识；
`report` 还会列出缺数据、无候选和模型失败后的待判记录。漏报可用 `--kind missed`
单记。反馈的记录时刻和候选发生时刻分别保存，后来补充的事实不会改写原判。

二花判断时能看到同一个群中两处区域最近拟过的话，包括同一批中先完成的另一条。每个区域独立计算一小时的间隔。

## 当前批次

试跑 `shadow` 每次只检查刚结束的十五分钟。先确认一期采集有新鲜云端上报，并给运行身份配置
`TUYA_DEVICES_FILE`、只读历史库及文本模型。用 `QINTOPIA_PROFILE_ID=erhua` 与
`QINTOPIA_ERHUA_COMFORT_ENABLED=1` 显式允许本用途。模型沿用
`QINTOPIA_LLM_BASE_URL`、`QINTOPIA_LLM_API_KEY`、`QINTOPIA_LLM_MODEL`，可用同后缀的
`QINTOPIA_ERHUA_COMFORT_LLM_*`
单独指定。模型只返回文本。回看和模型命令分别对应本地操作员和二花专用运行身份，环境开关由宿主管理。

```sh
python shadow.py --db ./shadow.sqlite --run shadow shadow --quiet 23:00-07:00
python shadow.py --db ./shadow.sqlite --run shadow report
```

同区累计升温在 5 至 30 分钟内至少 0.5℃、且在两个不同分钟实测上升，作为试判线索。出现降温或相邻上报间隔超过 20 分钟会打断趋势；距峰值至少一小时且回落至少 2℃ 后才可开启新一轮。

三楼试判的白天区间为北京时间 08:00 至 17:00。每个时点只用此前的上报。判为“再观察”会等待同一区域的新温度，最多延续半小时。缺少可判断的证据时可从账本核对原因。

[手动发布后的静默任务安装、试跑与回退](cron-runbook.md)

## Validation

在仓库根运行工作流用例。其中模型通路以本机模拟 HTTP 服务验证。

```sh
python3 -B -m unittest discover -s workflows/comfort-reminder/tests -v
```
