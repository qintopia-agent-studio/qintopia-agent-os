# 2026-12-27 PR 评审覆盖与复审

[每日新闻评审][log]估算 133,012 tokens，超过 32,000 的上限。 `7be97a3d`
的 54 个文件中有 49 个被评审器列为未分析源码差异。后续指出的[确认断言][confirm]和[日期断言][dates]均可追溯到首版。
[另一次中断](2026-12-26-pr814-review-interruption.md)发生在同一 PR 的并发组内。

负责人同意按平衡方案先改善评审。沿用既有模型、六个工作流、检查名和权限。仅调大评审输入和发现上限、开启有界分批并隔离评论事件。
[本地清单与复审规则](../engineering/pr-agent-review.md#一轮处理完整问题)覆盖跨目录移动、删除和工具遗漏。评审结论由维护者核实。只有实际阅读和验证能补足遗漏。

本地用上述提交和当时的报告回放，清单保留全部 54 个文件，相对上一版优先列出 4 个变更文件，识别出 49 个遗漏。模拟删除、跨目录移动、旧报告及列表截短的
`pnpm tools:ci:check` 通过。这里只复原范围，未重新调用模型审查旧版。

本地 `pnpm check:pr:auto`
的轻量、Rust、两种适配器、人员协作 179 项和欢迎 30 项通过，最后写入冒烟因临时端口不符合既有 URL 白名单退出 1。

按[已有测试指引](../testing/agent-guide.md)确认回环 5432 空闲后使用专属一次性库复验，写入冒烟退出 0。保留原有白名单。首轮结果单独保留。

[#819 的首轮检查][lint]发现补入冒烟结果后有一行过长。本地用最终文件复现并重新运行全仓 Markdown 校验。评审收到完整的 8,948
tokens，指出列表留空行、旧提交不可用两种清单问题。两项均已复现并加入回归测试。首轮报告尚无可见的提交链接时，也可从该报告末尾的版本化运行记录核对提交。

[lint]:
  https://github.com/qintopia-agent-studio/qintopia-agent-os/actions/runs/51985834232/job/160732661052

复审发现不完整报告即使列出路径也需要全量核对，`7be97a3d`
保留 49 个遗漏提示并回到 54 个文件的清单。授权指令与自动报告的写入作业按同一 PR 串行。工作流仍按事件隔离取消。

本地独立工具 actionlint 1.7.12 不识别 `queue: max`。仓库未使用它作门禁。按
[GitHub 作业并发文档][queue]在发布作业使用等待队列，取消旧版仅在上层自动工作流。用实际 GitHub
Actions 已在 `fe24e4ba` 上成功执行。

复审补充了两类用例。仅有提交链接、缺失或损坏完整性记录时逐项复核全部文件。按
[命令表][commands]让普通提问等已有独立命令单独运行。`/review`、`/improve`、对应别名及未知指令保留串行保护。

实际 `00c007e0` 报告输入 12,477
tokens，评审日志确认完整差异。复现仅有页脚的三个遗漏被统计为零，补充正文、页脚、截断和旧版组合测试。核对当前版本的两份清单并去重，不能用历史记录替代本轮。

同一头提交换目标分支可能增加差异。优先阅读顺序仅在已核实的基线与历史匹配时生效。报告缺乏基线，只提取线索。测试包含文件名内的标记、改换目标分支、缺旧对象及未记录基线。

旧报告或版本无法核对时忽略正文与页脚，不将旧路径计入本轮。用 2,500 个长路径构造超过 1
MiB 的真实 Git 差异，逐一核对清单。读取超过 32
MiB 的差异名称列表时命令出错退出，不能使用部分结果。

评审清单以 UTF-8 无损路径为前提，非法字节直接报错。导入模块不要求命令行参数。当前提交链接能单独定位正文，运行记录损坏时仅保留正文线索。发现不同提交则丢弃整份报告的提示。

[commands]:
  https://github.com/the-pr-agent/pr-agent/blob/main/pr_agent/agent/command_registry.py
[queue]:
  https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idconcurrency

验收时比较同类规模的报告、日志、评审轮次和耗时。模型回退、用量和费用须有对应证据。如中转站不接受预算，降低仓库变量，复查当次真实输入和覆盖。整体可撤销本次 PR，不涉及生产部署、密钥或业务数据。

[log]:
  https://github.com/qintopia-agent-studio/qintopia-agent-os/actions/runs/51978724793/job/160710012114
[confirm]:
  https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/817#discussion_r5061766376
[dates]:
  https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/817#discussion_r5061766382
