# Qintopia Weather Skill

This package owns the Agent-facing `qintopia_weather_lookup` capability.
`skills/qintopia-tools` keeps only the Hermes registration shell and delegates weather
calls here.

## 天气 V2 能力卡

居民在原会话向二花询问秦托邦天气。资讯服务归 Agent OS，维护人见
[清单](manifest.yaml)。仅提供固定地点查询，单次操作会消耗供应商额度，不写库、不选群、不投递。播报计划、群发现、社区早报调度、小满独立旧实现和传感器均不随查询授权变更。

| 组件             | 真实入口与约束                                                                                                                                                                                                     |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Profile / Plugin | [二花](../../agents/erhua/agent.yaml) 通过 [qintopia-tools](../qintopia-tools/variants/erhua/__init__.py) 注册唯一工具 `qintopia_weather_lookup`，核对当前挂载、单工具许可和适用的 `erhua.knowledge.public` 上限。 |
| Skill / Tool     | 模型决定查询目标、数据组合、时间和是否需要补查。工具校验范围，禁止指定地点、地址、身份和凭据。程序不按生活场景路由。                                                                                               |
| 共享包 / MCP     | 本包校验数据时效、计算覆盖与风险窗口。[weather-provider](../../mcp/weather-provider/README.md) 按方案 C 提供嵌入式适配，无独立 MCP 进程。                                                                          |
| Workflow         | [咨询](../../workflows/erhua-consultation/workflow.yaml) 约束回复范围。[社区早报](../../workflows/erhua-morning-brief/weather.py) 与无发送脚本直接调用本包，单独验收。                                             |

```mermaid
flowchart TD
    A[原会话与模型选择] --> B{已挂载并获准}
    B -->|否| C[停止]
    B -->|是| D{固定地点与参数有效}
    E[既有后台读取或无发送渲染] --> D
    D -->|否| C
    D -->|是| F[仅请求所需的和风分项]
    F --> G{有可补的实时或小时缺口}
    G -->|是| H[限一次备用查询 保留主源证据]
    G -->|否| I[按来源与时效计算可用范围]
    H --> I
    I --> J{当前入口仍获准}
    J -->|否| C
    J -->|是| K[返回可核实内容 缺口或不可用原因]
```

### P0 数据可信度和控制

- 所有入口使用批准坐标。旧覆盖、地点名称或 AQI 区域不一致时停止查询并报告配置偏差。
- `check_fn`
  只服务工具发现。主源健康、授权和本次答复分别核验。静态检查不访问供应商，真实无发送探测须另获授权。
- 观测过期上限 60 分钟，AQI 发布超过 120 分钟剔除，未提供发布时间须标明。分钟预报按更新时间和实际覆盖取舍。小时行按上海时区校验、去重，缺测不当成零。
- 官方明确无结果才可报告无预警。过期、取消、异常或缺字段不得当成无预警。只把已验证的气象字段交给模型。
- `healthy` 表示所需主源有效，`partial` 表示仅有部分主源证据，`degraded`
  表示采用了备用数据，`unavailable`
  表示没有足够的相关数据。分项状态须与问题覆盖一起读。`success`
  和日摘要完整性均不代表主源整体健康。
- 用脱敏请求引用关联来源、分项、观测时间、预报有效区间、生成时间与原因类别。不保存原消息、凭据或原始异常。
- 仅二花聊天入口按 Profile 控制挂载和执行。撤权或暂停时不接新请求，在途结果返回前复核。改变挂载需刷新插件注册，旧处理函数失效。管理与机器变更另行授权。

### P1 查询窗口

模型从上下文决定要查哪些资料和指标。原 `query`、`intent`、`hours`
保持兼容。滚动窗口与自然日摘要分开。显式时段仅允许从今天到明天结束，进行中的时段从当前时间计算，过去部分不可补造。常规滚动查询 1 至 24 小时。逐项注明盲区，不能把早晨数据外推全天。播报文案保留为既有后台输出，不约束模型的自然对话。

### 验收与回退

在同一隔离 Profile 验证挂载、暂停、恢复、撤权、卸载、重挂和重新授权。检查 GIS、知识库、其他 Profile 和后台。检查完整、缺测、双源故障、跨日和同一目标不同说法；模拟计划和真实模型验收分开记录。按同一不可变制品身份恢复代码与依赖，保留已撤销的权限。旧版本缺包时仍需标为降级。详见[故障记录](../../docs/reports/2026-12-27-weather-v2.md)。

## Capability

- fixed Qintopia location weather lookup only
- QWeather current, hourly, minutely, alert, and air-quality data
- 07:00 Erhua morning weather broadcast contract with forecast-first wording
- Open-Meteo fallback as limited trend-only evidence
- member-safe output for Erhua and other approved profiles

## Layering

- `skills/qintopia-weather` owns Qintopia policy: fixed Qintopia location, member-safe
  payload, forbidden capabilities, and fallback wording.
- `mcp/weather-provider` owns the provider adapter contract: QWeather fetch, timeout,
  normalization, error, and secret boundaries.
- `skills/qintopia-tools/variants/erhua` owns only the current Hermes tool registration
  shell while production still loads that plugin.

## Guardrails

- Do not expose arbitrary city weather lookup.
- Do not expose typhoon, ocean, marine, tide, solar-radiation, POI, station-detail, or
  historical weather tools.
- Do not put QWeather credentials or private keys in git.
- Only the official alert response can confirm warning status. A fallback trend cannot
  supply or erase official evidence.

## Fixed Location Policy

批准点为秦托邦·栗峪口
`108.5676333,34.0255444`（经度、纬度）。和风查询按接口要求将经纬度取两位小数。预警按固定点查，空气质量按鄠邑区查，不能将格点预报称为现场实测。

## Morning Broadcast Contract

The 07:00 Erhua group weather broadcast must be a day forecast and outing hint, not a
current-conditions report.

Returned payloads include:

- `daily_forecast`: primary local-day forecast structure with an explicit availability
  status and fixed midday, afternoon, and evening periods.
- `morning_reference`: current temperature, feels-like temperature, wind, humidity, and
  precipitation as secondary morning context only.
- `warning_status`: one of `present`, `none`, or `unknown`.
- `air_quality`: the independent `鄠邑区` AQI result, or `null` when it is unknown.
- `morning_broadcast`: deterministic group-chat copy of at most eight non-empty lines.

`daily_forecast.forecast_date` is the `Asia/Shanghai` calendar date of the forecast, not
a rolling 24-hour label. `daily_forecast.status` is one of:

- `complete`: every fixed period has all of its expected hourly rows.
- `partial`: at least one local-day hourly row is usable, but one or more periods are
  incomplete or unknown.
- `unknown`: there are no usable local-day hourly rows.

`daily_forecast.periods` always contains these entries in this order:

| `id`        | `label` | Local interval  | Expected hours |
| ----------- | ------- | --------------- | -------------- |
| `midday`    | 中午    | `11:00`–`13:59` | 3              |
| `afternoon` | 下午    | `14:00`–`17:59` | 4              |
| `evening`   | 晚上    | `18:00`–`22:59` | 5              |

Every period includes `id`, `label`, `start_local`, `end_local`, `status`, `condition`,
`temp_min_c`, `temp_max_c`, `max_precip_probability_pct`, `max_precip_mm`,
`wind_summary`, and `coverage_hours`. A period is `complete` only when all expected
local hours are available, `partial` when some are available, and `unknown` when none
are available. Unknown measurements use `null`; they must not be invented from the
current observation.

Hourly forecast data is the whole-day baseline. Minutely precipitation may add a
separate near-term hint for roughly the next two hours, but it must never replace or
hide later hourly rain or thunderstorm windows. Only hourly rows whose local date equals
`forecast_date` participate in the day periods, day temperature range, or day risk
summary. In particular, next-day `00:00` and later rows must not be included in the
current day's evening period or temperature range.

The member-facing copy follows this information order, while omitting only genuinely
unavailable optional detail:

1. Local date and `秦托邦·栗峪口` title.
2. Available whole-day trend.
3. One `分时：` line containing 中午、下午、晚上 in the fixed order; an unavailable
   period says `暂未确认`.
4. Official warning state.
5. Morning observation under `今早参考`.
6. AQI under `空气（鄠邑区）`; missing AQI says `AQI 暂未确认`.
7. A risk-matched reminder ending with `二花…播报完毕～`.

The first line must not begin with `现在` or `此时`, and the complete broadcast must
contain no more than eight non-empty lines. When hourly data is partial or unknown, the
copy must say what is unconfirmed and must not use optimistic claims such as
`降水信号不明显`, `天气稳`, or `轻松安排`.

Warning copy rules:

- `present`: sort alerts by red, orange, yellow, blue, then unknown severity; render at
  most two high-priority alerts, translate provider colors such as `Red`, `Orange`,
  `Yellow`, and `Blue` to Chinese, and append `另有 N 条` when more remain.
- `none`: include `截至早上播报时，官方暂无秦托邦天气预警`.
- `unknown`: include `官方预警数据暂未确认`; do not write this as no warning.

The broadcast must not lead with copy like `现在：晴，约26°C...`. Current weather,
feels-like temperature, humidity, wind, and precipitation belong only under `今早参考`.
AQI is a separate line labeled `空气（鄠邑区）` because its city-based source is not the
fixed-point forecast grid.

Open-Meteo remains a limited fallback. It may populate only measurements actually
returned by its response. It must keep official warning status `unknown`, AQI unknown,
and minute-level precipitation unknown; it must never turn unavailable evidence into an
official `none` or an optimistic weather conclusion.

## Scheduled Broadcast Entrypoint

`scripts/qintopia-erhua-weather-broadcast.py` is the release-owned, no-send entrypoint
for Erhua's future 07:00 cron cutover. It calls
`handle_qintopia_weather_lookup({"intent": "general", "hours": 24})` and writes only the
returned top-level `morning_broadcast` to stdout.

The entrypoint fails closed with empty stdout when the weather payload is unsuccessful,
malformed, missing the fixed midday/afternoon/evening periods, over eight lines, or has
regressed to current-first copy. It never falls back to `current` and never imports or
calls the QiWe adapter. Hermes owns scheduling and `skills/qiwe` owns group delivery.

This script is packaged in the immutable deploy bundle, but this package does not render
or activate Erhua's live `cron/jobs.json`. Follow
`docs/plans/active/erhua-weather-broadcast-runtime-adoption.md` for the read-only
inventory and separate cutover gate.

## Validation

```bash
pnpm skills:qintopia-weather:check
pnpm skills:qintopia-tools:check
pnpm mcp:adapters:check
pnpm check:light
```
