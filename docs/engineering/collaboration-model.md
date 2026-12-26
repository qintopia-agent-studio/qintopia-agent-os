# Collaboration Model

This repository is designed for human engineers and programming agents such as Codex and
Claude Code. The collaboration model is intentionally git-first and CI-backed.

## Default Flow

1. Branch from `master`.
2. Read the root entrypoint, agent instructions, and relevant package documentation.
3. Read [programming-agent-guardrails.md](programming-agent-guardrails.md) and the
   current roadmap before broad work.
4. Document first for new features, behavior changes, migrations, or runtime changes.
5. Localize the change to one domain or package when possible.
6. Update package docs or manifests when the package contract changes.
7. Run focused validation, then repository checks.
8. Commit with a Conventional Commits message such as `feat: add weather skill` or
   `fix: resolve qintopia-tools skill path`.
9. Update the current roadmap or package docs when future direction changes.
10. Use the [review checklist](pr-agent-review.md#一轮处理完整问题) before pushing. Open
    a PR with validation results and production-boundary notes.
11. Before merge, read the complete Reviewer Guide, reviews, conversation comments, and
    inline threads for the latest head SHA; resolve or explicitly disposition every
    security and recommended review item.
12. Repeat review inspection after every push, then wait for replacement CI and review
    results before merge.
13. Deploy only reviewed commit SHAs through a documented runbook.

Do not develop directly on `master`. CI runs on `master` after merge; feature work
belongs on a branch.

### Local iteration and push cadence

The owner's confirmed preference is to minimize development overhead: iterate locally
with focused package checks and existing fixtures, then run the applicable repository
checks at a reviewable milestone. Push when collaboration, remote CI, or PR review
requires it; individual local edits do not require a push. Reuse suitable checkouts
under the worktree lifecycle rules. This cadence does not waive required checks or
authorize merge, Release publication, deployment, or external messages. Test scope
follows behavior risk and affected contracts, not a fixed time budget.

Complete the PR template before opening the PR. Put evolving run details in the
versioned test report so they travel with the fix. Update the PR description when scope,
risks, validation or rollback instructions change. A push already requests a new review
and CI run. Avoid editing the description just to repeat a commit SHA or a passing
result.

## Programming Agent Read Order

For Codex, Claude Code, or another programming agent:

1. `README.md` or `README.zh-CN.md`
2. `AGENTS.md` or `AGENTS.zh-CN.md`
3. `CLAUDE.md` or `CLAUDE.zh-CN.md` when using Claude Code
4. [Documentation hub](../README.md)
5. [architecture/agent-os-overview.md](../architecture/agent-os-overview.md)
6. [../plans/active/current-roadmap.md](../plans/active/current-roadmap.md)
7. [programming-agent-guardrails.md](programming-agent-guardrails.md)
8. [change-routing-index.md](change-routing-index.md)
9. The target package README or manifest
10. The completed migration archive when historical migration evidence is needed

Agents should report what they read, what they plan to touch, validation commands, and
production boundaries before broad changes.

## PR Requirements

Every PR should state whether it touches:

- external message sends
- database writes or migrations
- Hermes profile runtime
- systemd, nginx, or deploy scripts
- Feishu, QiWe, or other external integrations
- secrets or runtime configuration

Docs-only PRs should still run `pnpm check`.

## Commit Message Requirements

Use Conventional Commits. Allowed commit types are:

```text
build chore ci docs feat fix perf refactor revert style test
```

Choose the type by the primary intent of the commit. Do not create project-specific or
free-form types. The local `commit-msg` hook and CI both run commitlint.

## Changelog And Release Preparation

Routine feature and fix PRs should not edit root `CHANGELOG.md`. Release Please uses
merged Conventional Commits to maintain a release PR with the generated changelog and
release manifest changes.

This repository treats release infrastructure as operator-visible product behavior.
Release Please is configured to include `ci:`, `build:`, `docs:`, and `chore:` entries
when they affect release, deploy, collaboration, or operating procedures. Pure `test:`
and `style:` commits stay hidden from release notes.

When a version is ready, the owner normally reviews and merges the Release Please PR.
That merge prepares the version and creates a draft GitHub Release. Publishing the draft
triggers the existing `release.published` deploy workflow; manual owner merge and
publication remains the default.

Append-only QiWe event-mapping bundles produced by the isolated programming-extension
runner are still ordinary pull requests. Low-risk classification constrains the
generated diff but does not authorize merge, Release Please advancement, or draft
publication. Every release remains an explicit owner decision.

If the Release Please PR stays open while more feature PRs merge, Release Please updates
the same release PR. Avoid editing root `CHANGELOG.md` or
`.release-please-manifest.json` from ordinary PRs to keep that release PR conflict-free.

The owner published `v0.3.0` at commit `893a4a696acbdb4f9bcdd1f033e6bd37e440afc2` on
2026-09-16. The release manifest now uses `0.3.0` as its baseline; the next patch
release is `v0.3.1`. Keep the historical `v0.2.177` tag/draft, but do not continue the
`v0.2.x` release sequence. This owner-requested baseline reconciliation is an exception
to the ordinary-PR manifest rule above. Future versions remain managed by Release
Please; do not pin `release-as` permanently.

## Language And Toolchain Boundary

The repository currently allows TypeScript or JavaScript, Python, Rust, shell, SQL,
YAML, JSON, and Markdown. Do not add Java, Gradle, Maven, Kotlin, Go, Swift, C#, PHP,
Ruby, Elixir, or another implementation/toolchain stack without an explicit
owner-approved architecture decision.

Do not create top-level language buckets. Organize by Agent OS capability and keep the
implementation language inside the owning package.

## CI/CD Gate

The current CI gate runs the repository check path:

- formatting and Markdown linting
- manifest and registry validation
- package-level checks and fixture-backed smoke checks
- anti-drift policy checks
- secret and runtime-state scanning
- deployment preflight checks

Release jobs should deploy a reviewed commit SHA. They should not copy local uncommitted
files or hot-edit server checkouts.

See [ci-cd-gates.md](ci-cd-gates.md) for the executable gate list.
