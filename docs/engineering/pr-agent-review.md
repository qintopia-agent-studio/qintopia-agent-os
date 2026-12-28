# PR-Agent Review Assistant

This repository uses PR-Agent as an advisory pull request reviewer.

PR-Agent may summarize a PR, run an AI review, and answer slash commands in PR comments.
It does not own merge decisions.

## Scope

PR-Agent is allowed to:

- comment on pull requests;
- summarize the changed files and intent;
- flag possible missing tests, docs, production-boundary notes, and architecture drift;
- respond to slash commands such as `/review`, `/describe`, and `/improve`.
- provide advisory changelog suggestions when a maintainer asks for `/update_changelog`.

PR-Agent is not allowed to:

- merge pull requests;
- replace CODEOWNERS review;
- replace required CI checks;
- approve production deploys;
- own root changelog generation or version cutting;
- decide that an unapproved language, framework, or server-side change is acceptable.

## Required GitHub Configuration

Configure repository-level Actions secrets here:

`Settings -> Secrets and variables -> Actions -> Secrets -> New repository secret`

Required secrets:

- `PR_AGENT_OPENAI_KEY`: API key used by PR-Agent for model calls.
- `PR_AGENT_OPENAI_API_BASE`: OpenAI-compatible API base URL, for example
  `https://api.openai.com/v1` or a compatible gateway URL ending in `/v1`.

Configure repository-level Actions variables here:

`Settings -> Secrets and variables -> Actions -> Variables -> New repository variable`

Required variables:

- Set `PR_AGENT_MODEL` to `openai/gpt-6.2-sol` for the current gateway. The prefix
  selects the OpenAI-compatible provider in LiteLLM. Keep the existing API base and key.

In the `[config]` section of `.pr_agent.toml`, use `temperature = 1.0` for this model
with reasoning enabled. The setting applies to PR-Agent calls that accept a temperature,
including fallback calls.

When changing models, verify the job input, inference errors, and the full review for
the current commit. Confirm the requested and served model in the gateway's usage
metadata. A successful job can include a fallback. Do not print credentials, prompts, or
private connection details. See the [model compatibility report][sol-report].

[sol-report]: ../reports/2026-12-26-pr-agent-sol.md

Optional variables:

- `PR_AGENT_CUSTOM_MODEL_MAX_TOKENS`: maximum model context size for custom or
  gateway-routed models. Both the custom budget and the overall ceiling default to
  160,000 tokens. Use a smaller repository override if the gateway rejects large input.
  This is a budget, not proof that a provider accepted the request.

The workflow uses the built-in `GITHUB_TOKEN` for repository comments and pull request
review output. Do not add personal access tokens unless a future documented decision
requires it.

The workflow sets `PR_AGENT_CONFIG_BRANCH` to the PR source branch so that a PR changing
`.pr_agent.toml` can use its own repository settings before those settings have been
merged to `master`.

## Language

PR-Agent is configured to respond in Simplified Chinese through
`response_language = "zh-CN"` and repository-specific Chinese review instructions.
Static headings from the tool may still appear in English.

## Trigger Model

The workflow runs on:

- pull request open and synchronize events;
- PR comments that start with `/`, only when the commenter is an `OWNER`, `MEMBER`, or
  `COLLABORATOR`;
- manual workflow dispatch.

Automatic `/improve` is disabled to reduce noise. Maintainers can still request targeted
suggestions from a PR comment when needed.

Automatic `/describe` is disabled. The completed repository PR template remains in the
GitHub PR description and is author-owned because CI validates its required sections.
Maintainers may explicitly request `/describe`; its output is published as a comment and
must not replace the PR body.

`/update_changelog` is advisory. Routine root `CHANGELOG.md` updates are owned by
Release Please, which derives release entries from merged Conventional Commits and keeps
the release PR current.

Cancel obsolete automatic runs on the same PR. Slash commands and ignored comments have
separate concurrency identities so that an issue comment cannot cancel the required pull
request run. Known non-review commands such as `/ask` run independently. Publishers
(including `/review` and `/improve`) and unknown commands share a per-PR FIFO queue. The
automatic workflow can still cancel its own superseded revision. Manual commands cannot
overwrite a newer automatic result from a simultaneous run. Release Please dispatch
remains independent.

The third-party PR-Agent Action is pinned to a full commit SHA. Upgrade it through a
normal PR after reviewing the upstream release.

## 一轮处理完整问题

1. 推送前在本地运行
   `node tools/ci/review-scope.mjs origin/master HEAD`，按清单检查整份差异、删除的入口和跨包契约。同时运行命令输出的重启影响预览。授权和撤销、消息回执、重复执行、并发、时钟和测试隔离各查一次，用例必须证明预期的拒绝原因。相同规则查全部调用方，集中修正、验证后再推送。
2. 自动评审保留完整差异。单次输入放不下时启用评审器原生分批，最多三批，合并发现，每轮最多列出 15 条，保留安全、测试、需求检查和历史上下文。分批后仍需核对跨模块行为。
3. 复审时追加上次核实后保留的
   `revision`（基线 SHA、`..`、头提交 SHA，均用全长）。优先核对改动、调用方和旧讨论，再查完整清单。基线或历史不明、存在遗漏、公共契约变化时复核全部影响。CI 仍覆盖整个 PR。
4. 将最新提交的 Reviewer Guide 保存到标准输入，给清单命令加
   `--guide`。它只统计评审器明确报告的遗漏和裁剪，合并本轮正文及运行记录中已知路径。`headMatches`
   只表示头提交相同。报告缺少基线，不能据此缩小审查清单。逐项补审，运行记录不完整、截短列表、缺报告、批次失败或版本不明时回到完整清单。以 GitHub 实际讨论状态为准。误报说明规格和证据，禁止批量自动关闭。合并前核对完整报告、所有讨论、最新提交和适用检查。无遗漏提示不能证明模型理解了每行代码。

## 可选的并行深度评审

负责人于北京时间 2026-12-28 03:40（UTC 2026-12-27
19:40）在本次工程效率讨论中批准方案，之后开始实施。范围为现有工作流内一个非必需作业、三步、一个 Node 脚本和两个仓库变量。

补审用于尽早发现跨模块问题。保留原评审、分批、命令、所有测试和合并条件。补审不批准、关闭讨论、修改 PR 正文、发布或部署。

### 启用条件与数据范围

默认关闭。先合并工具 PR，确认目标分支已包含
`tools/ci/deep-review.mjs`，再开补审。旧基线没有脚本时，调用和评论步骤都跳过。

确认同仓分支写入者与工作流变更受信；`pull_request`
使用合并版本的工作流，检出基线不能隔离有权改工作流的写入者。不满足时保持关闭。确认原网关支持 Chat
Completions、JSON 输出、并发、令牌预算和费用，以及允许发送下述材料后，由维护人设置
`PR_DEEP_REVIEW_MODEL=openai/gpt-6.3-astra`，最后设
`PR_DEEP_REVIEW_ENABLED=true`。不增加密钥，不切换网关或静默回退。只在下一次正常打开或更新 PR 时生效。

**范围**：仅同仓、可信作者、目标为 master 的普通 PR。排除发布机器人、评论、手工调度和 fork。检出固定基线，只按 Git 对象读取材料，不运行 PR 代码。

共享运行时、迁移、权限、外部调用和跨包契约进入补审。按入口确认、配置授权、外部数据、执行持久化并发，最多四次，每路一次。

单包通用文件也检查变更行中的外部请求和权限操作。对修改前后完整文件中的网络模块导入保守分流，覆盖只改别名调用的情况。合并路径和内容命中的所有专项，按文件和专项分别核对回执，未确认的列为缺口。

补审按 PR 排队。无需补审时不查询版本、不请求模型、不写评论。外发前和写评论前分别核对开放状态、可信来源、基线和头提交。核对失败不执行对应操作；已发请求无法撤回。

取材、查版本和请求模型在同一步中顺序执行。该步的受信 shell 持有两种凭据，取材进程均不继承，查版本进程只继承 GitHub 令牌，模型请求进程只继承网关配置。取材和版本文件仅存于本次运行的临时目录，不上传。

**证据**：只取已批准的源代码、测试和规格，不传 PR 描述、聊天、历史报告或本地证据。保留删除和重命名两端，按关联选择实现、测试和契约。

主审文件转给有余量的方向时仍携带原专项要求。材料和可发布内容分别检查；疑似凭据不发送、不展示，无法确定资料是否允许外发时保持关闭。

从共同祖先和提交头的固定 Git 对象核对变更清单；不以重命名相似度推断内容去了哪里。差异和关联全文共用路径、文件类型、大小、编码与内容筛查，含带引号的下标赋值。被拒材料只按固定类别计数，不在计划、结果、评论或运行摘要中列出其路径。

已有路径任一端或差异未通过核验，或删除与被拒的新增文件同时出现时，整轮转人工，模型请求为零。仅切换可执行位且内容相同、两端均通过时，按元数据缺口记录。单独新增被拒的文件、关联材料不可读或超预算，只统计缺口，其余安全材料可继续补审，结果标为未完整。筛查不能识别任意敏感信息，启用前仍须确认外发范围。

标准网络入口包括 WebSocket、EventSource、XMLHttpRequest 和 WebTransport。对文件两端的这类入口保守分流，不要求新增导入。

模型自由文本只用于内存中的核验和归并。临时结果、评论与运行摘要只保留固定类别、已核对的材料位置及运行数据。按类别与定位人工复核，不把模型原文当作已确认的证据。

每路最多 160K，服从原网关更低的已配置上限，按 UTF-8 字节保守计入输入并预留输出。关联选择不证明调用链完整。缺口、超时、无效响应或版本偏差不得视为通过。

**发布**：模型不持有评论令牌。发布步骤更新一条独立摘要，标明基线、头提交、范围、缺口、用量和运行链接。同位置行内评论只供核对。单路失败保留其他结果，作业显示失败。

旧摘要只对标注的版本有效。发布前重新核对开放状态及两个 SHA。GitHub 不提供按提交号条件写评论，写入期间换头仍须核对版本。

先保留独立运行摘要，再读取评论补充同位置链接。分页失败时查看运行摘要；不能确认目标就不写评论。

### 验收与回退

运行 `pnpm tools:ci:check` 核验模拟网关与发布契约，再运行
`pnpm check:pr:auto`。启用后对真实新 PR 核对原 Guide、独立摘要、网关实际模型及用量。

分开记录误报、补审独有发现、旧漏检、修复引入和未覆盖项。首轮检出率按首次修复前已报告的最终证实根因除以首版全部已证根因计算。

目标为至少 80%、2～3 轮、开发完成到可合并 30～45 分钟，补审目标 5 分钟、作业上限 8 分钟。这些不是合并门禁。

1. 效果不达标、费用或模型异常时，将 `PR_DEEP_REVIEW_ENABLED` 设为
   `false`。核对下一次新运行跳过补审且原评审照常完成。
2. 仓库变量在排队时读取，发布步骤复查的是本次快照。检查在途任务；紧急取消整个运行会连带原评审，须恢复最新头的必需检查。已发送请求和费用无法撤回。
3. 保留既有摘要与讨论。彻底移除时通过独立 revert
   PR 回退该改造，复验原工作流、评审和检查，再清理两个专用变量。无需业务发版、数据库回滚或服务重启。

## Merge Boundary

The merge authority remains:

1. branch protection;
2. required CI checks;
3. CODEOWNERS or owner review;
4. resolved conversations;
5. explicit maintainer merge.

PR-Agent output is evidence for reviewers, not a gate by itself.

Before every merge, inspect the complete review state for the current PR head SHA:

1. Read the full PR Reviewer Guide, not only its check conclusion.
2. Read submitted reviews, conversation comments, and every inline review thread.
3. Fix each security concern and recommended review item, or record a concrete
   disposition explaining why no code change is appropriate.
4. After any new push, repeat the inspection because findings for an older head SHA do
   not approve the replacement code.
5. Wait for replacement CI and review results before merging.

A green CI run, a green PR-Agent check, or an earlier review cannot substitute for this
latest-head review.

## Operating Notes

- If a run is cancelled before producing a review, verify that the PR remains open and
  the run matches its current head before using GitHub's rerun action. Verify both the
  new check result and the posted review; a cancellation is not a pass. See the
  [PR #792 interruption report](../reports/2026-12-10-pr792-review-check-interruption.md).
- If the job has no step logs, inspect its check annotations with
  `gh api repos/{owner}/{repo}/check-runs/{job_id}/annotations`. Compare the run time
  and concurrency group with other PR and comment events. Record the original attempt,
  its replacement and the review link. See the
  [PR #814 interruption report](../reports/2026-12-26-pr814-review-interruption.md).
- Treat PR-Agent findings as review candidates, not facts.
- If PR-Agent suggests a direction that conflicts with `AGENTS.md`,
  `docs/engineering/programming-agent-guardrails.md`, or current roadmap docs, follow
  the repository docs.
- If a PR changes production-adjacent paths, include human-readable validation and
  rollback evidence even when PR-Agent does not ask for it.
