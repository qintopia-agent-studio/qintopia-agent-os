# v0.3.25 发布预演与首次 Runner 升级预检

2026-12-13（北京时间）结论：发布预演通过，生产仍为 v0.3.24。首次升级在下发正式请求前阻断，不是一次部署失败或回滚。

## 发布与服务器证据

- [发布记录](https://github.com/qintopia-agent-studio/qintopia-agent-os/releases/tag/v0.3.25)与核查时的 master 均指向
  `1cb7278c6cc100a39ceb47bbd359b7dfeec1a1a2`。
  [运行 48984620109](https://github.com/qintopia-agent-studio/qintopia-agent-os/actions/runs/48984620109)
  标题为「预演 · 不切换生产 v0.3.25」。登录后摘要明确未切换、未重启、未回滚，业务未验收。未查到该提交的 production
  Deployment。
- 请求 `deploy-20261212T143229Z-1cb7278c6cc1ebe47eff01cca0d677e9526d` 的回执时间为
  `2026-12-12T14:33:07Z`。在服务器内离线验证归档请求和回执签名，结果为
  `dry_run_succeeded`，实际指针与摘要相同。
- GitHub 构建制品 `16621705881` 的 ZIP SHA-256 为
  `180e06fe31aab846645924e1fbfffd0cdf33c3ec89d91dff35674e018b93de1c`。本地校验三份清单、两份 Sidecar 二进制及部署包内 895 个文件。部署包 tar
  SHA-256 为
  `7efba250bd665cd18179187803454eaae1802125ac22346a9a3fb73831286716`。这不是服务器已安装新 Runner 的证据。
- `current` 为 `ea0111a461fcf26f7a0671a445a59294f998426f`，`previous` 为
  `1265f0d0abb2bd9d4bc4e782f708df7026bf7c83`。两代归档请求和结果验签通过，主运行时、QiWe 配套运行时和部署包校验和均通过。07:29 使用目标版本的
  `release_evidence.py collect`
  只读取证，九项服务均匹配 current；基线采集不能证明发生了新重启。
- 轮询定时器启用且活动，时钟已同步，检查时无恢复锁、待处理或已领取请求。仓库
  `RELEASE_DEPLOY_DRY_RUN=true`，生产环境
  `WAIT_FOR_SERVER_DEPLOY_RESULT=true`。以上为当时快照，操作前须重查。

## 为什么没有下发正式请求

现网轮询器默认执行 current 中的 Runner。v0.3.24 只接受 v1；预演可通过，但无法用 v2 正式请求提升包含新版 Runner 的制品。
`run-fixed-takeover-request.sh`
限定历史版本组合，不能用于这次升级。任意临时目录也不满足管理后台和 Broker 对不可变发布目录或固定接管授权的检查。

本次保留原指针、定时器及策略，未重放请求。新版 Runner 执行、正式切换、重启后取证和业务验收仍待验证。自动部署另决。

按[首次升级预检](../operations/production-deploy-runner.md#首次升级到正式请求-v2)另审接管入口和恢复办法。通过隔离验证后，由负责人确认具体维护窗口。
