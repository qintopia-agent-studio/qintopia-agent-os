# PR-Agent 评审模型适配

## 现象与证据

[四老师制卡 PR 的评审][first]调用 `gpt-5.5` 时两次收到 404。备用模型 `gpt-6-luna`
完成了评审。GitHub 的成功状态说明评审任务完成，不能据此确认首选模型生效。

负责人指定本仓库以后使用 `gpt-6.2-sol`。在同一提交上复跑评审，排除代码变动的影响。

- [只设型号][bare]时，LiteLLM 无法识别服务商，请求未到中转站。
- [补上接口前缀][provider]后，LiteLLM 因推理模式不支持 `temperature=0.2`
  拒绝请求。两次复跑均由备用模型完成。

## 经确认的调整

保留仓库变量
`PR_AGENT_MODEL=openai/gpt-6.2-sol`。按[兼容接口说明][litellm]指定服务商。负责人确认仅在
`.pr_agent.toml` 的 `[config]` 增加 `temperature = 1.0`，保留推理和现有回退机制。

该值适用于接受采样参数的 PR-Agent 请求，也可能影响后续备用模型的输出。工作流、触发条件、合并门禁、依赖、服务地址和密钥不变。没有新增检查或部署步骤。

## 验收和回退

新 PR 由源分支加载配置。检查评审运行日志、最新提交的完整评审和同期中转站的实际模型。三处一致且没有回退才算生效。评审内容和每条讨论仍须单独核对。

仓库固定了 [Action 的提交][action]，其 [Dockerfile][image] 按 `github_action`
标签拉取镜像。复查时以当次任务的镜像摘要和运行日志为准。

[首次验证][verified]在 `5db61b05`
上生成了[完整评审][guide]。北京时间 2026 年 12 月 26 日 18:24:35，中转站记录的请求模型与上游模型均为
`gpt-6.2-sol`，没有回退。

回退时撤销本次采样配置，并由负责人确认可用的模型变量。原型号已返回 404，恢复原值会重新依赖备用模型。无需应用发版或重启业务服务。

[first]:
  https://github.com/qintopia-agent-studio/qintopia-agent-os/actions/runs/51932179350/job/160563468800
[bare]:
  https://github.com/qintopia-agent-studio/qintopia-agent-os/actions/runs/51932179350/job/160565796554
[provider]:
  https://github.com/qintopia-agent-studio/qintopia-agent-os/actions/runs/51932179350/job/160566915443
[litellm]: https://docs.litellm.ai/docs/providers/openai_compatible
[action]:
  https://github.com/the-pr-agent/pr-agent/blob/8e4d32e5497defd43c023a404f73560c62728961/action.yaml
[image]:
  https://github.com/the-pr-agent/pr-agent/blob/8e4d32e5497defd43c023a404f73560c62728961/Dockerfile.github_action_dockerhub
[verified]:
  https://github.com/qintopia-agent-studio/qintopia-agent-os/actions/runs/51934244106/job/160570035476
[guide]:
  https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/815#issuecomment-8090723669
