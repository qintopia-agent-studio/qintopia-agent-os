# MCP Adapter: Weather Provider

`mcp/weather-provider` defines the provider-level weather adapter contract. It owns how
weather data is fetched and normalized. Agent-facing policy remains in
`skills/qintopia-weather`.

## V2 适配与依赖归属

方案 C 在本目录内嵌 Python 适配器。只向共享天气包提供受控数据，沿用原工具名和审批范围。不启动网络服务，不在 Hermes 的公共解释器安装第三方天气工具。小满的旧依赖和配置不受影响。

- [实时](https://dev.qweather.com/docs/api/weather/weather-current/)使用 v1，按接口单位归一化温度和风速。
- [小时](https://dev.qweather.com/docs/api/weather/weather-hourly-forecast/)使用 v1，湿度、降水概率转百分比。
- [分钟](https://dev.qweather.com/docs/api/minutely/minutely-precipitation/)只用预报有效的五分钟点。
- [预警](https://dev.qweather.com/docs/api/warning/weather-alert/)按固定点和有效期核对。
- [AQI](https://dev.qweather.com/docs/api/air-quality/air-current/)用鄠邑区，区域定位计入请求预算。
- 仅接受已配置的和风 API
  Host。[JWT](https://dev.qweather.com/docs/configuration/authentication/)使用
  `HEFENG_DEVELOPER_ID`、`HEFENG_PROJECT_ID`、`HEFENG_KEY_ID` 与仅运行时可读的
  `HEFENG_PRIVATE_KEY_PATH`。禁止模型传入配置，禁止记录认证头或重定向到其他域名。
- 依赖仅在构建时按发行版和哈希准备。签名使用目标 Python 的隔离子进程，禁用用户及系统包目录；仅加载同版依赖，禁止运行时下载。
- 依赖升级先核对发行包来源、平台、Python 版本及锁摘要，再用干净候选环境复验签名和模拟请求。Hermes 重建后重复新进程检查。按制品整体退回，禁止生产手工修补。

### 构建与升级

受控目标为 Linux x86_64、CPython 3.11、3.12、3.13。构建器对每个目标按
[`requirements.lock`](requirements.lock)
的精确版本与 SHA-256 选择二进制 wheel，装入制品的
`mcp/weather-provider/vendor/cp<版本>`。缺件或哈希不符使构建失败。依赖及许可证文件均登记到现有制品清单，和代码一同校验与回退，不沿用上次发布的目录。

更新时在隔离目录用 `uv pip compile --universal --python-version 3.11 --generate-hashes`
重新解析经审查的 `PyJWT[crypto]` 版本，核对完整依赖差异和 Linux wheel 后再更新锁。用
`pnpm artifact:deploy-bundle` 验证全新构建。离线演练可设置 `PIP_NO_INDEX=1`
和仅指向受控 wheel 目录的 `PIP_FIND_LINKS`，不得跳过校验。禁止带入本地开发包。

Hermes 或后台解释器升级前，分别用目标版本测试新解包的候选制品。升级超出支持矩阵时，先补目标依赖并重新验收，再切换。

重建虚拟环境后重复静态检查和获准的分源探测。静态失败保留旧制品与解释器，勿切换。此处为升级验收要求，未增加 CI 步骤或自动重启。

### 无发送检查

在新解包的目录用目标解释器执行。下面两个命令均不联网。

```bash
python3 -I -S -B skills/qintopia-weather/scripts/health.py --dependencies-only
python3 -I -S -B skills/qintopia-weather/scripts/health.py
```

1. 第一条只使用临时生成的模拟密钥签名与验签，不读取实际凭据。适合在干净虚拟环境中复验。
2. 第二条再核对本地地点、配置与实际签名。两条的 `primary_status` 都是 `not_probed`。
3. 仅在另获授权后向第二条追加
   `--probe`，检查五项主源。逐项记录来源、时间、缺项与安全原因，不回传原文，不调用备用源或发消息。

退出 0 只表示所选检查通过，部分可用或失败退出非零。另用业务入口验证实际授权和降级结果。

核对 `primary_status` 与各分项的
`reason`。和风[实时空气质量](https://dev.qweather.com/docs/api/air-quality/air-current/)的公开示例没有发布时间。若取得区域指数但无法确认发布时间，报告
`publication_time_unknown` 与
`partial`。不得将本机取数时间冒充发布时间，也不能把这种情况误报为缺少签名依赖。

## Responsibility

- Adapt QWeather current, hourly, minutely, alert, and air-quality data.
- Leave the limited Open-Meteo fallback in the shared capability.
- Normalize provider errors, timeouts, and partial responses.
- Keep API credentials, private keys, auth files, request logs, and raw provider dumps
  out of git.

## Non-Responsibility

- It does not decide which Agent may use weather.
- It does not expose arbitrary city lookup to frontline Agents by default.
- It does not decide Qintopia fixed-location policy, answer wording, or member-facing
  guardrails.

Those rules live in `skills/qintopia-weather`.

## Production Boundary

- External network access is allowed only through reviewed provider calls.
- `secrets` are runtime-only and must not be committed.
- No database writes or external sends are owned by this adapter.
- New provider capabilities such as typhoon, ocean, marine, tide, solar radiation, POI,
  station detail, or historical weather require owner-approved architecture docs before
  being exposed to any Agent skill.

## Validation

```bash
pnpm mcp:adapters:check
pnpm skills:qintopia-weather:check
```
