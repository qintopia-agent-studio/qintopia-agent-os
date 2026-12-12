---
title: 正式发布与生产生效核验一期
type: feature
created: "2026-12-12"
status: review
baseline_commit: ea0111a461fcf26f7a0671a445a59294f998426f
route: dispatch
review_loop_iteration: 1
context: []
---

<frozen-after-approval reason="负责人已确认一期实施范围">

## Intent

负责人从 GitHub 运行标题和摘要区分版本已发布、预演、指针切换、进程加载与业务验收。不再用绿色部署记录代替服务器证据。未完成时说明原因和下一步。

## Boundaries & Constraints

只调整现有 Deploy
Production 的 request-deploy，最多新增两个核验或摘要步骤。复用原策略变量、生产保护、签名、不可变制品、服务归属与回滚。保留手动预演，默认和删除变量均不得启用生产。特殊迁移、独立运行时和业务授权不并入普通发布。禁止盲重试。本次不合并、不发布、不部署、不改线上配置、不外发。

## I/O & Edge-Case Matrix

| 场景     | 条件                     | 结果                       | 后续                   |
| -------- | ------------------------ | -------------------------- | ---------------------- |
| 预演     | 仅校验和组装             | 未切换，不创建生产部署记录 | 等待独立授权           |
| 正式     | 另行启用且证据齐全       | 目标与实际一致，进程已加载 | 业务待验               |
| 部分生效 | 指针正确但旧进程仍在     | 不通过                     | 核对回滚               |
| 未知     | 超时、错版、过期、缺证   | 不通过                     | 查原请求，不重放       |
| 独立审批 | 不能安全重启或需独立流程 | 切换前阻断                 | 进入专项流程           |
| 回滚     | 成功或失败               | 两者均非部署成功           | 分别核对恢复或人工处置 |

</frozen-after-approval>

## Code Map

- `.github/workflows/deploy-production.yml`：保留构建、触发和环境，核验等待结果。
- `deploy/restart-target-rules.yaml`：QiWe 同时涉及系统服务和二花，禁止用直接重启替代停写窗口。
- `deploy/runner/qintopia-agent-os-deploy-runner`：复用原锁、指针、冒烟、失败恢复和签名。
- `deploy/runner/wait-deploy-result.sh`：复用验签及请求身份匹配，保留其他调用方的离线语义。

## Tasks & Acceptance

- [x] `docs/operations/production-deploy-runner.md` 和 `deploy/runner/README.md`
      记录启用前提、回退和故障处置。
- [x] `tools/deploy/` 与 `deploy/runner/` 实现请求绑定、运行取证和失败关闭。
- [x] `.github/workflows/deploy-production.yml` 区分预演记录，增加结果反馈。
- [x] `tools/deploy/` 隔离模拟矩阵，记录验证结果。

给定任一运行，当负责人查看摘要时，能看到目标、实际、受影响服务、时间、回滚、未验项和下一步；无可信证据只能标为未知。

## Implementation Notes

正式请求使用 v2，以便旧 Runner 在切换前拒绝。仅允许九项系统服务覆盖范围；其他消费者转专项审批。

## Spec Change Log

无授权范围变化。

## Review Triage Log

自查修正环境变量读取时机、回滚目标一致性、模拟时钟及等待超时覆盖。

## Verification

[模拟结果](../../docs/reports/2026-12-12-release-verification.md)。另核对`pnpm deploy:runner:check`、`pnpm check:pr:auto`
和 PR 检查；真实部署和业务验收另行授权。
