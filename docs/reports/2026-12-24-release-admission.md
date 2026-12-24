# 2026-12-24 普通发布准入与二花切换演练

负责人批准按最小方案开发和提 PR，未批准合并、变更生产变量、发布或部署。先更新生产 Runner 手册，再调整发布链。

## 基线和影响

[正式运行](https://github.com/qintopia-agent-studio/qintopia-agent-os/actions/runs/49213302916)
回执指向 836099da。后续
[发布运行](https://github.com/qintopia-agent-studio/qintopia-agent-os/actions/runs/50469564533)
在 8508b5a1 使用预演，结果为 dry_run_succeeded，不能证明切换。即使改为正式，旧预检也会识别二花常驻消费者并拒绝仅重启系统服务。

现在构建之前和下发之前都检查正式运行、事件提交、标签与完整差异。最近 30 次内找不到可核验的正式记录、日志不可用或指针不明时停止，查原请求。Actions 历史是候选证据，执行时仍要求 Runner 在锁内核对实际基线。

## 可重复核验

下表的编号对应执行手册。命令在仓库根目录运行，证据为所列测试的输出。模拟使用临时密钥和本地进程，不保存消息及凭据。

| 场景   | 证据与结果                                                                                                                                                                                                |
| ------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A1、A2 | v0.3.26 至 v0.3.27，旧脚本两个事件均退出 2。新脚本将 VERIFIED_RELEASE_BASE 设为前者提交，四个 SHA 参数均取后者，目标仅系统服务，两种事件乘两种模式均退出 2，提示二花排空和加载                            |
| A3、A8 | `python3 -B tools/deploy/test-release-verification.py` 退出 0。test_preflight_with_override 覆盖模拟 Git 历史、按次导入、遗漏消费者和 master 漂移。目标解析另跑 `pnpm deploy:restart-targets:test` 退出 0 |
| A4、A6 | `pnpm deploy:release-model:check` 退出 0。test_gateway_window.py 验证本机进程、插件路径、排空超时、原任务开关、旧版核验及恢复失败保留停写                                                                 |
| A5     | 同上 test_new_ledger_survives_rollback 证明保留新增记录并暂停。真实双区账本跨版本恢复与防重仍待验                                                                                                         |
| A7     | 上述 release-verification 模拟签名、超时、旧进程与指针漂移。未知结果按原 ID 查询，不补发、不解锁                                                                                                          |
| A9     | `node tools/deploy/test-verified-base.mjs` 退出 0，排除预演与回退，检查默认模式、预发布及同一提交。真实环境保护和正式切换待验                                                                             |

## 未完成与回退

v2 签名请求的 restart_targets 仅接受 qintopia-system-services。现有 Runner 无法据此接管二花 Gateway。模拟进程不能证明生产插件已加载。普通早报渲染器可进入既有系统服务流程，涉及常驻插件的累计变化仍阻塞。

后续需单独评审固定二花目标、签名兼容性、所有写入方共享停写与锁、在途与实际插件证据，以及双区账本恢复演练。旧 Runner 保持拒绝。当前不得据此启用正式发布。

可独立撤销本 PR 恢复旧入口与规则。若已有未知生产请求，先按请求 ID 查证，再按生产 Runner 手册核验原版本、九项服务与恢复锁，禁止覆盖新账本。
