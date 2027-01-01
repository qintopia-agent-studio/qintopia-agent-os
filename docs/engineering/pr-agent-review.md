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

## 评审处置与收口

先核对当前契约和证据，合并同一根因的修改，逐条回应实际讨论。用现有回复或评审记录说明取舍，无需新表单。优先考虑删除已失效的职责或复用已有保护。

| 意见       | 默认处置                                                                                       |
| ---------- | ---------------------------------------------------------------------------------------------- |
| 重大风险   | 身份、权限、隐私、资金、数据完整性或不可逆外发存在可信风险时，即使低频也要解决，无需等真实事故 |
| 业务缺陷   | 能证明违反现行要求时修复并验证。涉及更改业务决定时由负责人裁定                                 |
| 模型质量   | 用有代表性的材料对照实际输出，区分程序错误与语义偏差。涉及硬约束时按相应风险处理               |
| 低风险边界 | 结合频率、影响、恢复方式与维护成本，可说明证据和剩余影响后接受限制或暂缓                       |
| 可选优化   | 缺少实际收益时不改。允许直接建议删除或合并冗余逻辑                                             |

连续两轮主要出现同类低风险变体时，先复核该职责是否仍有必要，再决定是否需要改动。轮数只触发复核。已确认接受的限制有新证据、影响扩大或违反当前硬约束时重新评估。

最新提交已完整复核、必要检查通过、交付目标满足、重大风险及阻塞缺陷已解决、其余意见均有依据和明确处置后，可以结束本轮修复。无需为了让评审器不再提建议而反复推送。处置说明不自动解决 GitHub 讨论，也不替代下列合并条件。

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
