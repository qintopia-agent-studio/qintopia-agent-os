# 欢迎卡片制作后台的发布版本核验

2026-11-30 在临时宿主验证两个签名动作时，模拟请求与当前发布的部署包提交不同。清单校验程序已返回失败，但原 Runner 的 Shell 函数仍继续执行，并以随后的一条成功命令作为返回值。这使调用方可能继续执行一次性动作。

Runner 现在把清单校验的失败直接返回给调用方。隔离用例核对了版本不一致时后台安装程序的调用次数为零；合法安装与撤下请求各执行一次。修复适用于现有一次性动作使用的同一项发布版本检查。[请求回归](../../tools/deploy/test-production-runtime-one-shot-runner.mjs)

本次发现来自模拟发布，未检查线上历史请求。正式开通前，由发布负责人核对在服版本、后台专用身份、两位网关管理员的预置结果及生产窗口。[首批交付](../../skills/resident-welcome-card/first-cohort.md)

## v0.3.13 生产切换

2026-11-30 北京时间 10:38:28，Runner 为请求 `deploy-20261130T023737Z-b9b60c7ddae4` 返回
`succeeded`。在服目录、源提交、Sidecar 和部署包均为
`b9b60c7ddae4983c48083b85d5d5453fb6917486`。前一版为 `v0.3.12`，提交
`9c77a51da30211c7183243e37a7225b86bddd122`。
[正式版本](https://github.com/qintopia-agent-studio/qintopia-agent-os/releases/tag/v0.3.13)
·
[部署演练](https://github.com/qintopia-agent-studio/qintopia-agent-os/actions/runs/46335609533)
·
[正式部署](https://github.com/qintopia-agent-studio/qintopia-agent-os/actions/runs/46341750320)

- 系统服务组的 9 个进程均已更换并持续运行，复核时自动重启计数均为 0。新增环境历史迁移
  `202611290001` 已执行，生产库 49 项迁移与发布包逐项比对，校验和全部一致。
- 二花正常排空停服，在途任务租约、企微投递、定时投递均为零。核对服务器私有备份、插件摘要、新进程和本机 QiWe 健康端点后解除本次排空。原有 280 条活动及 167 条提醒均保留，167 条已进入终态的提醒内容与备份一致。
- 四老师和岸岸均以新进程报告
  `running`。岸岸专用排空重启单元返回成功，退出码为 0。小满和花豹四的网关 PID 与切换前一致。
- 欢迎卡片制作已随包交付。两个 Profile 已用线上同一官方核心提交做过隔离模拟验收。生产后台尚待首装，两个 Profile 的预置、独立授权、首单及自动申请桥切换仍待完成。原申请桥继续运行。

本次请求启用了冒烟失败自动回退，回执记录为
`not_needed`。本窗口预设的 Runner 指针恢复命令如下。后续若需回退，须先按当时的在服清单核对指针、数据库迁移兼容性、网关排空和台账，再通过受审恢复流程执行。
[Runner 恢复契约](../../deploy/runner/README.md)

```sh
deploy/runner/rollback-release.sh \
  --release-root /home/ubuntu/qintopia-agent-os-releases \
  --expected-current-sha b9b60c7ddae4983c48083b85d5d5453fb6917486 \
  --expected-previous-sha 9c77a51da30211c7183243e37a7225b86bddd122 \
  --restore-previous-sha c71f68da1ff3e4472623be7c6f30a3aeb4598e95
```
