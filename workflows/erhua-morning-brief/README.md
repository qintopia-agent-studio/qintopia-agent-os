# Workflow: Erhua Morning Brief

`workflows/erhua-morning-brief` generates a daily morning text draft for 二花. The draft
combines today's Xiaoman activity preview with AI news from QunMind when available, or
from public RSS/Atom feeds when QunMind is not installed in production. In production it
can also publish the reviewed text to the allowlisted QiWe group when the explicit
auto-publish gates are enabled.

## Responsibility

- Read today's Xiaoman activity announcement through the existing
  `qintopia_xiaoman_activity_announcement_prepare(mode="same_day_preview")` path.
- If no activity is confirmed today, include a friendly prompt that encourages members
  to start an activity.
- On Sunday morning, if there are still no publishable activities after the Saturday
  collection reminder, generate a second gentle collection prompt.
- Run QunMind in `daily-report --public-only` mode when configured; otherwise fetch up
  to eight public RSS/Atom items from the built-in AI news feeds.
- Keep English AI news bilingual: an English item must include a Chinese title and
  summary translation before it can appear in the morning brief.
- Produce a single Erhua-style morning text draft and an operator-review envelope.
- After a reviewed `text_announcement` artifact exists, prepare an AgentOS
  `group_message_request` payload for Erhua/QiWe delivery.
- In the release-managed worker only, auto-approve and send the early brief when
  `QINTOPIA_ERHUA_MORNING_BRIEF_AUTO_PUBLISH_ENABLED=1`, the owner approval phrase is
  present, the target group id is allowlisted, and the QiWe text-send production
  boundary is valid.

## Why this exists

The request is "每天早上二花发一个内容": activities first, then fresh AI news. The
activity half already exists in Agent OS, and QunMind can own public-source AI news
collection where it is installed. Production can still run without host-local QunMind by
using a small public RSS fallback.

## How it works

`morning_brief.py` runs three read-only steps by default:

1. It gets same-day activity text from the Xiaoman wrapper, using read-through in real
   runtime or a sanitized fixture in tests.
2. It asks QunMind to generate a public-only daily report into a temporary markdown file
   if QunMind is configured or available on `PATH`.
3. If QunMind is unavailable, or if it returns fewer than the configured news limit, it
   fetches the configured public RSS/Atom feeds, keeps safe public source links, strips
   internal markers, rejects English-only items without Chinese translations, and
   composes the final morning brief.
4. It fetches today's weather through the canonical `qintopia_weather` capability
   (`skills/qintopia-weather`): QWeather is the primary source with an Open-Meteo
   fallback, pinned to the Qintopia location. Any failure degrades to a "天气稍后补充"
   note, so the brief never blocks on weather. Tests and demos can bypass the network
   with `--weather-fixture`.

When the run date is Sunday and the activity preview returns zero publishable
activities, the activity section switches from the generic "no confirmed activity today"
copy to a second collection prompt. This covers the weekend case where the Saturday
reminder ran but nobody has added or initiated an activity yet.

With `--prepare-send-request`, the script also builds the `operations-work-item-create`
payload for an approved `text_announcement` artifact. Without `--execute-send-request`,
this is only a command preview. With `--execute-send-request --apply-send-request`, the
sidecar creates an `awaiting_publish` `group_message_request`; that still does not send
to QiWe until a human final-confirmation step queues it.

The release-managed `erhua-morning-brief-worker.sh` owns the production auto-publish
mode. It generates the text once, creates the pending artifact, records an explicit
auto-review decision, creates the group-message request from the same text and content
hash, records final confirmation, records send-ready, and then calls
`run-qiwe-text-send-worker --once --apply` from the reviewed QiWe production sidecar
companion. If any gate is missing or QiWe returns an ambiguous outcome, the worker exits
non-zero instead of silently retrying or sending a fallback.

The default behavior fails closed if neither QunMind nor the public feed fallback can
produce usable AI news. English QunMind items must carry explicit Chinese title and
summary translations; otherwise the run fails instead of sending untranslated English.
RSS fallback English items are translated through the optional news LLM endpoint when
configured (`QINTOPIA_ERHUA_MORNING_BRIEF_NEWS_LLM_BASE_URL` / `_API_KEY` / `_MODEL`,
falling back to the shared `QINTOPIA_LLM_BASE_URL` / `_API_KEY` / `_MODEL` when the
brief-specific vars are unset); without any endpoint, English-only RSS items are skipped
so the community group never receives untranslated English. QunMind items are never
inflated by reusing body labels such as summaries or source links as fake extra news.
Safe public `https` source links without embedded credentials are preserved as
`来源：...` lines so residents can inspect the original article. Operators may use
`--allow-news-unavailable` for an explicit degraded preview, but production scheduling
should not silently send a "news missing" fallback.

RSS dedup history is written only after the brief artifact is successfully committed.
For pure RSS fallback, the selected RSS titles are recorded. For QunMind + RSS top-up,
only the RSS additions are recorded, so the history file suppresses repeated fallback
items without becoming an owner of QunMind's public report freshness.

天气 V2 保留
`success`、`current`、`daily_forecast.periods`。仅预警或 AQI 可用且无可展示天气时沿用已有缺测提示。预报只覆盖部分时段时不可将局部温度当成全天极值。

天气摘要沿用共享包给出的实况与小时预报来源归属，不带入未展示的预警或 AQI 声明。任务、目标和发送授权不变。

## Running it

### Fixture preview

```bash
python workflows/erhua-morning-brief/morning_brief.py \
  --date 2026-08-08 \
  --activity-fixture workflows/erhua-morning-brief/tests/fixtures/activity-one.json \
  --news-fixture workflows/erhua-morning-brief/tests/fixtures/qunmind-ai-report.md \
  --weather-fixture workflows/erhua-morning-brief/tests/fixtures/weather.json
```

### Runtime preview

```bash
export QINTOPIA_PROFILE_ID=xiaoman
export QINTOPIA_XIAOMAN_ACTIVITY_WRAPPERS_ENABLE=1
export QINTOPIA_XIAOMAN_ACTIVITY_READ_THROUGH_ENABLE=1

python workflows/erhua-morning-brief/morning_brief.py --json
```

Optional QunMind override:

```bash
export QINTOPIA_ERHUA_MORNING_BRIEF_QUNMIND_BIN=/Users/qiaopengjun/Code/Rust/qunmind/target/debug/qunmind
export QINTOPIA_ERHUA_MORNING_BRIEF_QUNMIND_CONFIG="<local-qunmind-config-path>"
```

Optional RSS override:

```bash
export QINTOPIA_ERHUA_MORNING_BRIEF_NEWS_FEED_URLS="https://openai.com/news/rss.xml,https://blog.google/technology/ai/rss/"
export QINTOPIA_ERHUA_MORNING_BRIEF_NEWS_LIMIT=8
```

The RSS fallback accepts only `https` URLs on the reviewed public hosts `openai.com`,
`blog.google`, `deepmind.google`, `huggingface.co`, `arxiv.org`, and `export.arxiv.org`.
It follows a bounded number of redirects only when every redirected host is still
allowlisted. The built-in defaults intentionally avoid generic tech/news feeds; a
shorter high-signal brief is better than filling the card with weakly related items.

### Prepare a reviewed send request

Create or preview the pending `text_announcement` artifact first:

```bash
python workflows/erhua-morning-brief/morning_brief.py \
  --date 2026-08-08 \
  --prepare-artifact \
  --json
```

This returns an `operations-text-announcement-artifact-create --dry-run` shell preview.
To execute the sidecar dry-run, add `--execute-artifact-create`. To create the pending
artifact in AgentOS, use both `--execute-artifact-create` and `--apply-artifact-create`.
The artifact must then be approved through `operations-artifact-review-decision`.

After approval, prepare the group-message request:

```bash
python workflows/erhua-morning-brief/morning_brief.py \
  --date 2026-08-08 \
  --prepare-send-request \
  --approved-artifact-id <approved-text-announcement-artifact-uuid> \
  --json
```

This returns the `operations-work-item-create --dry-run` shell preview. To execute the
sidecar dry-run, add `--execute-send-request`. To create the `awaiting_publish` work
item in AgentOS after artifact approval, use both `--execute-send-request` and
`--apply-send-request`.

The QunMind config path stays local runtime state when used. Do not commit it, print it
into operator-facing copy, or copy QunMind secrets into this repository.

### Tomorrow morning release path

Use `--publish-plan` to get the generated text plus the exact next command templates:

```bash
python workflows/erhua-morning-brief/morning_brief.py \
  --prepare-artifact \
  --execute-artifact-create \
  --apply-artifact-create \
  --publish-plan \
  --json
```

The JSON contains:

- `morning_brief_text`: the text 二花 should say.
- `artifact_create.stdout.artifact_id`: the pending `text_announcement` artifact id when
  artifact creation was applied.
- `publish_plan.steps`: templates for artifact approval, send-request creation, final
  confirmation, send-ready recording, and manual QiWe posting fallback.

After reviewing the text, approve the `text_announcement` artifact with an allowlisted
human `reviewer_id`, then create the group-message request:

```bash
python workflows/erhua-morning-brief/morning_brief.py \
  --prepare-send-request \
  --approved-artifact-id <approved-text-announcement-artifact-uuid> \
  --execute-send-request \
  --apply-send-request \
  --publish-plan \
  --json
```

Then final-confirm the created `group_message_request` work item and run
`run-group-message-send-worker --once --work-item-id <group-message-request-work-item-uuid> --apply`
to record send-ready state. This worker does not call QiWe. If no reviewed QiWe text
sender is active tomorrow morning, paste `morning_brief_text` into the approved group
channel manually after the AgentOS evidence steps.

For production auto-publish, set the reviewed runtime gates before activating the timer:

```bash
QINTOPIA_ERHUA_MORNING_BRIEF_AUTO_PUBLISH_ENABLED=1
QINTOPIA_ERHUA_MORNING_BRIEF_AUTO_PUBLISH_APPROVAL=approved-production-erhua-morning-brief-auto-publish
QINTOPIA_ERHUA_MORNING_BRIEF_TARGET_GROUP_ID=<allowlisted-qiwe-group-id>
QINTOPIA_ERHUA_MORNING_BRIEF_AUTO_REVIEWER_ID=<allowlisted-reviewer-id>
QINTOPIA_ERHUA_MORNING_BRIEF_AUTO_CONFIRMER_ID=<allowlisted-confirmer-id>
QINTOPIA_QIWE_TEXT_SEND_ENABLED=1
QINTOPIA_QIWE_TEXT_SEND_PRODUCTION_APPROVAL=approved-production-qiwe-text-send
QINTOPIA_QIWE_TEXT_SEND_PRODUCTION_DATABASE_URL_SHA256=<approved-production-database-url-sha256>
```

## Poster image (optional)

The brief can also render a card-style poster. By default no image is produced; pass
`--render-image <path>` to write a PNG or JPEG to disk. The render path builds a styled
HTML card and screenshots it with Playwright; when Playwright is unavailable (e.g. a
host without a browser runtime) it falls back to a self-contained Pillow drawing. The
poster uses an editorial brief layout: clean paper background, strong title, two-digit
numbered news rows, thin dividers, source lines, and a one-sentence summary. The Pillow
fallback sizes the canvas to the real content height, so long activity copy or several
wrapped bilingual news items are never silently truncated.

```bash
python workflows/erhua-morning-brief/morning_brief.py \
  --date 2026-08-08 \
  --activity-fixture workflows/erhua-morning-brief/tests/fixtures/activity-one.json \
  --news-fixture workflows/erhua-morning-brief/tests/fixtures/qunmind-ai-report.md \
  --weather-fixture workflows/erhua-morning-brief/tests/fixtures/weather.json \
  --render-image /tmp/erhua-card.png \
  --render-image-format png
```

The poster is a derived artifact only; the formal send content remains the
`text_announcement` `message_text`. Group image delivery still needs a reviewed sidecar
send worker before it can ship.

## Acceptance Scenarios

- With confirmed same-day activities, the brief includes the activity announcement and
  up to eight AI news items.
- English AI news appears with both the English original and a Chinese title/summary
  translation; English-only QunMind items fail closed.
- With no confirmed activity, the brief says there is no confirmed activity today and
  invites members to start one.
- On Sunday morning, with no publishable activity yet, the brief explicitly says the
  Saturday collection reminder still has no publishable activities and asks once more
  for activity ideas.
- Safe public QunMind/RSS `https` source links are copied into the chat-facing brief as
  `来源：...` lines; local paths, tokens, credential-bearing URLs, and internal markers
  remain blocked.
- Missing QunMind news fails closed unless `--allow-news-unavailable` is explicitly set.
- `--prepare-artifact` builds a pending `text_announcement` artifact-create request and
  does not approve or send it.
- `--prepare-send-request` requires a UUID approved artifact id and binds the message
  text to `approved_artifact_content_hash`.
- CLI preview and preparation commands keep `external_send_executed=false` and
  `requires_human_confirmation=true`.
- Production auto-publish records `external_send_executed=true` only after the reviewed
  QiWe text worker receives a successful business response from `/msg/sendHyperText`.

## Production Boundary

- Reads Xiaoman activity records through the existing read-through boundary.
- Reads QunMind public-source output only; it must not read local QunMind chat-history
  inputs for this workflow.
- CLI writes no database rows unless `--execute-artifact-create --apply-artifact-create`
  or `--execute-send-request --apply-send-request` is explicitly set.
- The CLI write path can only create a pending `text_announcement` artifact or an
  `awaiting_publish` AgentOS `group_message_request`; it does not approve, confirm,
  queue, run send-ready, call Erhua, call QiWe, or send.
- The release-managed worker may approve, confirm, queue, record send-ready, and call
  QiWe only when the explicit auto-publish gates are present. It must use a runtime
  target group id that is also present in `QINTOPIA_OPERATIONS_ALLOWED_GROUP_IDS`.
- Does not call WeChat or Feishu. Public news network access, if any, is owned by
  QunMind or the reviewed RSS fallback; QiWe text delivery is owned by the reviewed
  sidecar companion.
- Requires the same secrets as Xiaoman activity read-through plus the runtime-local
  QunMind config, but none of those values are committed to git.
- Some historical Erhua/Xiaoman scheduled work may still live in Hermes profile
  `cron/jobs.json`. This workflow must not be activated by directly editing that runtime
  file. If a Hermes job currently owns the Saturday collection reminder or a morning
  broadcast, first capture its non-secret shape through read-only inventory, then move
  or replace it through reviewed deploy/runner or profile-bundle code.

## Validation

- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s workflows/erhua-morning-brief/tests -v`
  validates fixture generation, no-activity fallback, AI section extraction, fail-closed
  news behavior, and send-request payload preparation.
- `node tools/workflows/check-workflows.mjs` validates the workflow manifest.

## Production Recurrence

The release deploy bundle includes this workflow, the release-managed worker, and the
Hermes cron wrapper. Hermes cron owns the live schedule, enablement, and delivery
target; the worker and QiWe text-send chain remain release-managed and approval-gated.

The reviewed production shape:

- installs the reviewed Hermes cron declaration
  `runtime/hermes/cron/erhua/morning-brief.job.json` for `08:10 Asia/Shanghai`
  (`10 8 * * *`);
- keeps the morning brief after the Xiaoman daily case-report `07:45` window so the two
  morning group outputs do not start at the same minute;
- includes the Sunday morning no-publishable-activity follow-up path after the Saturday
  collection reminder;
- inventories any existing Hermes `cron/jobs.json` job for the same Saturday/Sunday
  collection surface before changing schedule ownership;
- proves the reviewed absolute QunMind binary/config are available on the server;
- creates a pending `text_announcement` artifact for the morning text;
- when auto-publish is disabled, leaves artifact approval, group-message request
  creation, final confirmation, and send-ready recording as separate gates;
- when auto-publish is enabled, completes those gates inside the release worker and
  calls the reviewed QiWe text sender once.

Use `docs/operations/erhua-morning-brief-hermes-cron-runbook.md` for the forward
activation sequence. The old production activation runbook is retained only as a
rollback target after the Hermes job is disabled.

Do not activate this through a hand-copied cron, server-local script, or an unreviewed
direct QiWe sender.

## Operating rules

Paths below are repository-relative; Sidecar subsections use `runtime/sidecar/`.

### Commands

- Erhua morning brief fixture test:
  `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s workflows/erhua-morning-brief/tests -v`
- Erhua morning brief systemd timer observation (rollback-to-timer path only):
  `QINTOPIA_ERHUA_MORNING_BRIEF_TIMER_OBSERVATION_ENABLE=1 deploy/sidecar/scripts/erhua-morning-brief-timer-observation-smoke.sh`
- Erhua morning brief reviewed production schedule is `08:10 Asia/Shanghai`, pinned by
  the Hermes cron registry expr `10 8 * * *` in
  `runtime/hermes/cron/reviewed-cron-jobs.json`.
- Erhua morning brief AI news defaults to eight items. English items must carry explicit
  Chinese title and summary translations before they can appear in the brief; do not
  send English-only RSS fallback items as-is.
- Erhua morning brief should top up QunMind public AI news with reviewed RSS fallback
  items when QunMind returns fewer than eight usable items. The QunMind parser must not
  treat body labels such as summaries, source links, or translation notes as additional
  news items just to fill the limit.
- Erhua morning brief RSS dedup history is a publish-success record for selected RSS
  titles. When QunMind is topped up by RSS, record only the RSS additions; do not record
  QunMind's own public report titles in the RSS history file.
- Erhua morning brief Rust RSS parsing reads public XML; keep `quick-xml >= 0.41.0` and
  preserve explicit handling for text, CDATA, and `GeneralRef` entity events. Do not
  downgrade or simplify this path without rerunning RustSec advisories and RSS parser
  regressions.
- Erhua morning brief RSS fallback should prefer fewer high-signal items over filling
  the card with weakly related items. Keep the built-in fallback list to clearly AI
  focused public sources; do not add generic tech/news feeds as defaults unless there is
  a reviewed quality gate proving they cannot dominate the brief with low-signal items.
- Erhua morning brief news presentation should keep safe public article links as
  `来源：...` lines and end the section with a resident-facing discussion prompt. Keep
  only `https` links without embedded credentials; local paths, credentials, internal
  ids, and other internal markers stay blocked.
- Erhua morning brief poster rendering should stay in an editorial brief style: clean
  paper background, strong title, two-digit numbered news rows, thin dividers, source
  lines, and a one-sentence summary. Do not reintroduce cartoon-like heavy borders,
  decorative badges, placeholder logo marks, internal producer labels, or brand marks
  copied from reference images.
- Erhua morning brief chat-facing text must read like a resident-facing group message,
  not an operations ticket. Block internal planning wording such as `需要前置`,
  `可宣发`, `宣发判断`, `计划类活动`, `活动状态`, `宣发状态`, and Feishu status labels
  before artifact creation or QiWe send; the worker should fail closed rather than send
  that wording to the group. Keep activity status and readiness evidence in logs or
  sanitized evidence, not in the group-facing brief.
- Erhua morning brief QiWe text-send fixture:
  `cargo run --quiet --manifest-path runtime/sidecar/Cargo.toml -- run-qiwe-text-send-worker --once --fixture-mode`
- Erhua morning brief reviewed production config apply/disable:

  ```bash
  QINTOPIA_ERHUA_MORNING_BRIEF_PRODUCTION_CONFIG=approved-production-erhua-morning-brief-config \
    deploy/sidecar/scripts/apply-erhua-morning-brief-production-config.sh --enable
  QINTOPIA_ERHUA_MORNING_BRIEF_PRODUCTION_CONFIG=approved-production-erhua-morning-brief-config \
    deploy/sidecar/scripts/apply-erhua-morning-brief-production-config.sh --disable
  ```

- Erhua morning brief systemd timer activation (rollback-to-timer path only) after
  Release promotion and reviewed persistent env approval:
  `QINTOPIA_ERHUA_MORNING_BRIEF_ACTIVATION=approved-production-erhua-morning-brief deploy/sidecar/scripts/activate-erhua-morning-brief-production.sh`
- Erhua morning brief systemd timer rollback after persistent env disables the timer:
  `QINTOPIA_ERHUA_MORNING_BRIEF_ROLLBACK=approved-production-erhua-morning-brief-rollback deploy/sidecar/scripts/rollback-erhua-morning-brief-production.sh`
- Erhua morning brief text auto-publish must keep external sending in the separate
  `run-qiwe-text-send-worker` path. It may send only the reviewed
  `text_activity_announcement` / `text_announcement` work item after artifact approval,
  final confirmation, send-ready evidence, exact content hash binding, target group
  allowlist, `approved-production-erhua-morning-brief-auto-publish`, and
  `approved-production-qiwe-text-send`. Do not make `run-group-message-send-worker`
  perform a real QiWe send, and do not generalize the text worker into arbitrary group
  messaging.
- Erhua morning brief now uses a Hermes cron job (task 5), not the release-managed daily
  timer. The reviewed declaration is `runtime/hermes/cron/erhua/morning-brief.job.json`,
  the wrapper is `runtime/hermes/scripts/qintopia_erhua_morning_brief.sh`, and the
  registry entry pins expr `10 8 * * *`. Install and enable the Hermes job with
  `QINTOPIA_ERHUA_MORNING_BRIEF_HERMES_CRON=approved-production-erhua-morning-brief-hermes-cron`
  plus `apply-erhua-morning-brief-hermes-cron.sh --install` then `--enable`. Disable the
  old timer with `rollback-erhua-morning-brief-production.sh` before enabling the job;
  the wrapper must export `QINTOPIA_ERHUA_MORNING_BRIEF_ENABLED=1` and
  `QINTOPIA_ERHUA_MORNING_BRIEF_AUTO_PUBLISH_ENABLED=1` only for the Hermes worker
  process, so the retired systemd path can remain disabled in persistent env without
  blocking the Hermes run; the auto-publish approvals
  `approved-production-erhua-morning-brief-auto-publish` and
  `approved-production-qiwe-text-send` are unchanged. Before enabling the Hermes job,
  activate the reviewed `hermes-profile-erhua` overlay so the Erhua profile has
  `channel.wecom.enabled=true`; the overlay may manage only that boolean under
  `channel.wecom`, preserving runtime-local bot bindings and never reporting channel
  values. Ordinary release `smoke-release` must not verify live profile files against a
  new release overlay unless it is running the `hermes-profile-erhua` activation path
  with profile metadata; otherwise a release that merely carries the next overlay can
  fail before the reviewed profile activation request has a chance to apply it. Health
  is the allowlist observation smoke plus the snapshot git history. Follow
  `docs/operations/erhua-morning-brief-hermes-cron-runbook.md`.

### Sidecar Rules

- `run-qiwe-text-send-worker` is only for the Erhua morning-brief text send path. It may
  process only `text_activity_announcement` work items backed by approved
  `text_announcement` artifacts, final confirmation, send-ready evidence, exact
  artifact/content-hash binding, and an allowlisted QiWe target group. Apply must use
  the `qiwe-production` companion runtime, `QINTOPIA_QIWE_TEXT_SEND_ENABLED=1`, the
  exact `approved-production-qiwe-text-send` phrase, and the reviewed production
  database URL hash before Postgres or QiWe network access. Do not reuse it as a generic
  text sender, do not bypass `run-group-message-send-worker` send-ready evidence, and
  record ambiguous QiWe outcomes with `external_send_executed=null`. The
  [shared text contract](../../skills/qiwe/docs/text-delivery.md) applies to the first
  response. A message ID alone cannot confirm acceptance. Do not follow redirects or
  send again to resolve an uncertain attempt.
