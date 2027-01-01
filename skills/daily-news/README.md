# 每日新闻 V1.0

## 能力卡

Agent
OS 群运营共享能力，由项目负责人管理。首位使用者为二花。获准管理员从普通微信私聊安排外部资讯，群成员按计划收到带出处的文字。居民没有新闻查询工具。社区早报、招募、接龙、天气和舒适区提醒保持独立。

- [管理入口](../person-foundation/README.md)复用人员、有效任职、群绑定、授权范围及一次性提案。首次身份核验保持原流程。新闻计划的日常确认不要求抄码。引用预览即可回复“可以”，也可按预览提示直接说出群和操作。
- [工作流](../../workflows/daily-news/README.md)定义时窗、停用、投递和追查。业务实现见
  [Sidecar](../../runtime/sidecar/src/daily_news/mod.rs)，[编辑要求](news-editor/SKILL.md)由
  [Sidecar 的编辑器](../../runtime/sidecar/src/daily_news/editor.rs)实现，运行时提示词随 Rust 源码编译。模型只选择受限的来源片段，不接触群、凭据或投递工具。
- 主管理员在有效范围内可直接管理并最终批准或撤销某个群的新闻发布，无需额外群角色。普通委派仍受动作、期限和群配置确认资格限制，不得审批发布。
- 发布许可按群独立办理。私聊预览仅供有权本人查看，可能产生供应商和模型用量，绝不创建正式期次。正式执行使用群运营自动化工单。供应商、模型和群发送各自有开关与证据。
- 一群可有多条计划。默认最近 24 小时，发送窗口 60 分钟，综合与 AI 均最多 15 条。不足可少发，无合格新闻时跳过。工作日为周一至周五，不计算调休。
- 管理员可对话调整周期、时间、时区、主题偏好、排除、模板和条数，复制或恢复有权查看的模板。按计划从清单选择供应商和栏目，首期提供[聚合数据 850](https://www.juhe.cn/docs/api/id/850)，无自动换源。
- 运行时数据、来源密钥、群号和私聊原文不入 Git。只保留结构化偏好，不要在偏好中填写私密信息。模型或供应商输入不得包含管理身份。真实供稿质量、使用条件、成本、生产身份和群可见性单独验收。

## 变更检查

在评审分支运行
`node tools/deploy/resolve-restart-targets.mjs --base-ref origin/master --head-ref HEAD --mode preview`。仅登记用的
`skills/daily-news/manifest.yaml` 和 `workflows/daily-news/workflow.yaml`
不引起重启。编辑提示词或执行逻辑变更须命中 Sidecar 部署目标。未归类的运行时文件应阻断检查，处理见[验收报告](../../docs/reports/2026-12-26-daily-news-local.md)。

## 可以怎样调整

日常配置由二花把意图交给已有的管理工具。下表用于核对读回的计划，管理员不用填写字段名、配置文件、密钥或后台地址。

| 配置       | 默认                             | 可调整范围                                                                         |
| ---------- | -------------------------------- | ---------------------------------------------------------------------------------- |
| 周期和时间 | 每日，北京时间，首次创建明确时间 | 工作日、每日或指定星期组合，当地时分和 IANA 时区，可跳过指定日期或取消这一次跳过   |
| 选题       | 综合                             | 综合或 AI、自然语言偏好、不希望出现的词，最多 20 个排除词                          |
| 供稿       | 聚合数据 850                     | 仅已登记来源。默认综合不限栏目，AI 从科技栏目筛选，可指定财经、科技等供稿栏目      |
| 数量       | 15 条                            | 最多 1 至 20 条，实际取决于有效供稿                                                |
| 时效       | 最近 24 小时                     | 1 至 168 小时，可单独调整周一的回看时间                                            |
| 有效窗口   | 60 分钟                          | 1 至 240 分钟                                                                      |
| 文字模板   | 每条最多一句摘要，逐条标源       | 标题、编辑风格、摘要 0 至 3 句、重点条数、条间空行与来源位置。0 句仅列标题与来源   |
| 版本       | 随计划保存                       | 查单条计划可见最近使用的 10 种不同模板。可从本人获准计划复制样式，或按历史版本恢复 |

支持的供应商和栏目由[供稿清单](../../runtime/sidecar/src/daily_news/provider.rs)返回。换用已经接入的来源属于计划设置。接入协议不同的供应商仍需实现并验证适配器。不会向其他来源自动转发请求。

## 内容依据

- 聚合数据 850 使用[公开的列表接口](https://www.juhe.cn/docs/download/pdf/850?aids=2041)。单页最多 20 条。预览与综合版最多一页，正式 AI 版最多两页。
- 供应商时间按北京时间解释。取完所需页面后按筛选时刻复核时效。取数期间发布的报道可以入选，仍在未来的稿件不入选。周一回看规则按计划应播日计算。
- 先校验发布时间、来源和链接，再按指定栏目、明确排除的字词、条目编号、规范化标题和链接过滤。正文、选题和模板中不接受可改变显示方向的控制字符。主题和组合偏好交给编辑模型理解。AI 版可选未直接写出人工智能术语的相关报道。缺乏相关依据时不选。
- 私聊预览逐项标出排除词。`科技、生活`
  作为一个词只排除这个连续短语，拆成两个词时命中任意一个即排除。规范化标题保留正负号和小数点等有数值意义的符号，避免把数字更正误判为原稿。
- 取数和编辑的时限分别从排队开始计算。超时或取消时撤回尚未开始的任务，每次请求前再核对截止时刻，包含第二页。计划执行须同时处于播报窗口、授权和租约有效期内。私聊出样须保留本人有效授权和消息时效。已交给网络的请求可能仍在进行，不据此重试或继续下一步。
- 对更换编号、标题和链接的转载稿，额外比对去除空白后至少含 32 个文字或数字的完整摘要，保留数字与标点差异。只过滤有明确重复证据的稿件。
- 摘要按中英文句末标点分句，保留句内小数和常见缩写。单句超过 160 字时整句略过，每篇最多提供 6 句。英文缩写和句末重合时保守保留上下文，不能覆盖所有自然语言歧义。
- 自有模型只返回候选编号和可选的原文句子下标。程序检查条数、顺序、重复及范围，附回标题和来源。编辑风格影响选材和顺序，不允许模型添写事实或数字。模型声明拒绝回答、异常结束或返回错误时跳过本次出稿。
- 正式播报正文最多 4000 字。私聊单独出样和带样稿的计划预览各最多 3500 字，先为完整决定和确认提示留足空间。所有选项均须合法。依编辑顺序排入能容纳的完整条目，保留摘要和对应来源，未入稿的条目不参与跨期去重。没有一条放得下时停止。
- 来源可能已是供应商的机器摘要。出处可追溯不保证原始报道准确。真实质量、授权条件、署名要求和费用须另验。

## 组件反查

```yaml
capability: skills/daily-news
profile: agents/erhua
workflow: workflows/daily-news
components:
  - { type: Plugin, ref: skills/qiwe, role: 可信私聊 }
  - {
      type: Plugin,
      ref: skills/qintopia-tools/variants/erhua,
      calls: skills/person-foundation,
    }
  - { type: Tool, ref: qintopia_person_management_request, role: 仅本人申请 }
  - { type: Tool, ref: qintopia_person_management_query, role: 计划和执行证据 }
  - { type: Tool, ref: qintopia_person_management_prepare, role: 变更预览和本人确认 }
  - { type: Skill, ref: skills/daily-news/news-editor, role: 选题与摘编约束 }
  - {
      type: Scheduler,
      ref: runtime/sidecar/src/automation_dispatcher.rs,
      creates: space_automation_run,
    }
  - {
      type: Worker,
      ref: runtime/sidecar/src/space_automation_execution.rs,
      calls: daily_news_v1,
    }
  - {
      type: Recipe,
      ref: daily_news_v1,
      key: erhua.daily_news,
      role: 受控选编与单次发送,
    }
  - { type: Database, ref: runtime/postgres, role: 版本化定义和投递证据 }
effects: [supplier_read, model_call, artifact, database_write, authorized_qiwe_text]
```

## 验证

从根目录运行 `pnpm registry:check` 及
`pnpm test:sidecar daily_news`。数据库集成、停用及回退见工作流。尚未授权生产运行。
