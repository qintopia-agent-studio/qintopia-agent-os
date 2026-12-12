# 2026-12-12 正式发布与生产生效核验一期

## 问题与授权

v0.3.24 的[发布预演](https://github.com/qintopia-agent-studio/qintopia-agent-os/actions/runs/48965893585)
和[独立正式部署](https://github.com/qintopia-agent-studio/qintopia-agent-os/actions/runs/48970631008)
都曾显示 production 成功。前者只组装制品；后者仍不能替代二花的插件核验。这里只引用历史记录，未重跑。

负责人已批准一个现有工作流、一个请求作业、至多两个新增结果步骤、既有发布策略变量和重启归属。本次增加一个摘要步骤，不改其他作业或线上变量，不增加业务门禁。预演不创建 Deployment；正式要求请求、回执、完整制品身份、指针、九项系统服务及时间相符。业务另验。[操作及回退](../operations/production-deploy-runner.md#正式发布与生产生效核验一期)。

## 本地验证

`python3 -B tools/deploy/test-release-verification.py`
在临时目录使用模拟签名密钥、制品、服务管理器、进程文件和切换脚本；实际执行请求生成、Runner 决策、验签与摘要。

预演未切换；正常切换通过；遗漏一个进程触发回滚；恢复时仍遗漏一个进程则报告失败并保留恢复锁。等待超时（退出码 124）、错误制品、错误指针、缺项、时间异常和篡改回执均不通过。独立迁移和 QiWe 不能靠覆盖列表放行。

初次制品检查因尚未加入取证脚本失败；补齐后 `pnpm deploy:runner:check`
通过。首次模拟遗漏请求 schema、跨进程时钟原点不同，补齐隔离目录并改用系统单调时钟后通过。`actionlint`、重启解析和发布模型检查通过。未访问生产或执行实际切换；真实 GitHub 环境保护、部署记录、Linux 服务和业务入口须另行授权验证。

## 评审跟进

[首轮评审](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/797#issuecomment-7652072423)
首次运行被取消，确认没有执行步骤后只重跑评审。

取证前后比较指针身份及目标，复核每个服务的 PID 与启动时间。摘要绑定解析输出，拒绝未知模式或请求模式不符。

已切换的回滚必须重启并核验全部九项，不能沿用未重启的旧进程；仅修复 previous 而未切换 current 时才允许原进程。
