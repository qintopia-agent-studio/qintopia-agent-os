#!/usr/bin/env node

import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import process from "node:process";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);

const repoRoot = process.cwd();
const bundleName = "qintopia-agent-os-deploy-bundle";
const outputRoot = path.join(repoRoot, "dist", "deploy-bundles");
const bundleDir = path.join(outputRoot, bundleName);
const payloadDir = path.join(bundleDir, "payload");
const archiveName = `${bundleName}.tar.gz`;
const archivePath = path.join(bundleDir, archiveName);
const manifestPath = path.join(bundleDir, "artifact-manifest.json");
const checksumPath = path.join(bundleDir, "SHA256SUMS");
const vendoredYamlVersion = "2.9.0";
const vendoredYamlRoot = fs.realpathSync(
  path.dirname(require.resolve("yaml/package.json"))
);
const vendoredYamlPackage = JSON.parse(
  fs.readFileSync(path.join(vendoredYamlRoot, "package.json"), "utf8")
);
if (
  vendoredYamlPackage.name !== "yaml" ||
  vendoredYamlPackage.version !== vendoredYamlVersion ||
  Object.keys(vendoredYamlPackage.dependencies ?? {}).length !== 0
) {
  throw new Error("deploy bundle requires dependency-free yaml@2.9.0");
}

const sourceFiles = [
  "runtime/hermes/restart_anan.py",
  "deploy/sidecar/scripts/hermes/qintopia-context-mcp",
  "deploy/sidecar/scripts/fetch-cos-artifact.sh",
  "deploy/sidecar/scripts/fetch-staging-sidecar-artifact.sh",
  "deploy/sidecar/scripts/render-staging-runtime-env.py",
  "deploy/sidecar/scripts/staging-runtime-prerequisite-observation-smoke.sh",
  "deploy/sidecar/scripts/staging-runtime-readiness-evidence-smoke.sh",
  "deploy/sidecar/scripts/staging-runtime-values-observation-smoke.sh",
  "deploy/sidecar/scripts/huabaosi-image-generation-staging-readiness-smoke.sh",
  "deploy/sidecar/scripts/huabaosi-image-generation-staging-smoke.sh",
  "deploy/sidecar/scripts/huabaosi-image-generation-production-observation-smoke.sh",
  "deploy/sidecar/scripts/huabaosi-image-generation-production-canary-smoke.sh",
  "deploy/sidecar/scripts/activate-huabaosi-image-generation-production.sh",
  "deploy/sidecar/scripts/rollback-huabaosi-image-generation-production.sh",
  "deploy/sidecar/scripts/huabaosi-feishu-artifact-mirror-production-observation-smoke.sh",
  "deploy/sidecar/scripts/activate-huabaosi-feishu-artifact-mirror-production.sh",
  "deploy/sidecar/scripts/rollback-huabaosi-feishu-artifact-mirror-production.sh",
  "deploy/sidecar/scripts/apply-xiaoman-feishu-poster-production-config.py",
  "deploy/sidecar/scripts/apply-xiaoman-conversation-policies-production.py",
  "deploy/sidecar/scripts/xiaoman-shared-db-password-rollover-production.py",
  "deploy/sidecar/scripts/activate-xiaoman-feishu-poster-production.sh",
  "deploy/sidecar/scripts/rollback-xiaoman-feishu-poster-production.sh",
  "deploy/sidecar/scripts/xiaoman-feishu-internal-group-production-observation-smoke.sh",
  "deploy/sidecar/scripts/activate-xiaoman-feishu-internal-group-production.sh",
  "deploy/sidecar/scripts/rollback-xiaoman-feishu-internal-group-production.sh",
  "deploy/sidecar/scripts/huabaosi-wecom-canary-observation-smoke.sh",
  "deploy/sidecar/scripts/huabaosi-wecom-gateway-observation-smoke.sh",
  "deploy/sidecar/scripts/install-coscli.sh",
  "deploy/sidecar/scripts/qiwe-image-send-staging-readiness-smoke.sh",
  "deploy/sidecar/scripts/qiwe-image-send-staging-smoke.sh",
  "deploy/sidecar/scripts/qiwe-image-send-production-observation-smoke.sh",
  "deploy/sidecar/scripts/apply-qiwe-image-send-production-config.py",
  "deploy/sidecar/scripts/qiwe-image-callback-bridge-production-observation-smoke.sh",
  "deploy/sidecar/scripts/activate-qiwe-image-callback-bridge-production.sh",
  "deploy/sidecar/scripts/rollback-qiwe-image-callback-bridge-production.sh",
  "deploy/sidecar/scripts/activate-qiwe-image-send-production.sh",
  "deploy/sidecar/scripts/rollback-qiwe-image-send-production.sh",
  "deploy/sidecar/scripts/activate-space-automation-runtime-production.sh",
  "deploy/sidecar/scripts/space-automation-nats-acl-preflight.py",
  "deploy/sidecar/scripts/rollback-space-automation-runtime-production.sh",
  "deploy/sidecar/scripts/space-automation-runtime-production-observation-smoke.sh",
  "deploy/sidecar/scripts/qiwe-webhook-ingress-production.sh",
  "deploy/sidecar/scripts/qiwe-webhook-provider-callback-reviewed-command.sh",
  "deploy/sidecar/scripts/erhua-legacy-cron-observation-smoke.sh",
  "deploy/sidecar/scripts/retire-erhua-legacy-cron-production.sh",
  "deploy/sidecar/scripts/operations-downstream-timers-observation-smoke.sh",
  "deploy/sidecar/scripts/operations-group-send-ready-timer-observation-smoke.sh",
  "deploy/sidecar/scripts/erhua-morning-brief-worker.sh",
  "deploy/sidecar/scripts/erhua-morning-brief-timer-observation-smoke.sh",
  "deploy/sidecar/scripts/apply-erhua-morning-brief-production-config.sh",
  "deploy/sidecar/scripts/apply-erhua-member-recognition-production-config.sh",
  "deploy/sidecar/scripts/erhua-member-recognition-production-config-observation-smoke.sh",
  "deploy/sidecar/scripts/erhua-morning-brief-one-shot-production.sh",
  "deploy/sidecar/scripts/activate-erhua-morning-brief-production.sh",
  "deploy/sidecar/scripts/rollback-erhua-morning-brief-production.sh",
  "deploy/sidecar/scripts/apply-erhua-morning-brief-hermes-cron.sh",
  "deploy/sidecar/scripts/erhua-activity-recruitment-worker.sh",
  "deploy/sidecar/scripts/apply-erhua-activity-recruitment-hermes-cron.sh",
  "deploy/sidecar/scripts/apply-xiaoman-activity-read-through-production-config.py",
  "deploy/sidecar/scripts/apply-xiaoman-daily-case-report-production-config.py",
  "deploy/sidecar/scripts/apply-xiaoman-creative-profile-candidates-production.sh",
  "deploy/sidecar/scripts/xiaoman-daily-case-report-auto-publish-worker.sh",
  "deploy/sidecar/scripts/xiaoman-daily-case-report-auto-publish-backfill.sh",
  "deploy/sidecar/scripts/repair-xiaoman-daily-case-report-production-approval.sh",
  "deploy/sidecar/scripts/repair-xiaoman-daily-case-report-read-through-production.sh",
  "deploy/sidecar/scripts/repair-xiaoman-daily-case-report-chat-id-production.sh",
  "deploy/sidecar/scripts/repair-xiaoman-daily-case-report-target-group-id-production.sh",
  "deploy/sidecar/scripts/repair-xiaoman-daily-case-report-storage-backend-production.sh",
  "deploy/sidecar/scripts/enable-qiwe-image-send-intro-text-production.sh",
  "deploy/sidecar/scripts/xiaoman-daily-case-report-auto-publish-production-observation-smoke.sh",
  "deploy/sidecar/scripts/activate-xiaoman-daily-case-report-auto-publish-production.sh",
  "deploy/sidecar/scripts/rollback-xiaoman-daily-case-report-auto-publish-production.sh",
  "deploy/sidecar/scripts/apply-xiaoman-daily-case-report-hermes-cron.sh",
  "deploy/sidecar/scripts/production-worker-run-evidence-smoke.sh",
  "deploy/sidecar/scripts/hermes-cron-snapshot-observation-smoke.sh",
  "deploy/sidecar/scripts/hermes-cron-live-parity-observation-smoke.sh",
  "deploy/sidecar/scripts/apply-xiaoman-weekly-recruitment-production-config.sh",
  "deploy/sidecar/scripts/xiaoman-weekly-recruitment-worker.sh",
  "deploy/sidecar/scripts/xiaoman-weekly-recruitment-production-observation-smoke.sh",
  "deploy/sidecar/scripts/activate-xiaoman-weekly-recruitment-production.sh",
  "deploy/sidecar/scripts/rollback-xiaoman-weekly-recruitment-production.sh",
  "deploy/sidecar/scripts/apply-xiaoman-weekly-recruitment-hermes-cron.sh",
  "deploy/sidecar/scripts/apply-xiaoman-weekly-plan-confirmation-production-config.sh",
  "deploy/sidecar/scripts/xiaoman-weekly-plan-confirmation-worker.sh",
  "deploy/sidecar/scripts/xiaoman-weekly-plan-confirmation-production-observation-smoke.sh",
  "deploy/sidecar/scripts/activate-xiaoman-weekly-plan-confirmation-production.sh",
  "deploy/sidecar/scripts/rollback-xiaoman-weekly-plan-confirmation-production.sh",
  "deploy/sidecar/scripts/apply-xiaoman-weekly-plan-confirmation-hermes-cron.sh",
  "deploy/sidecar/scripts/apply-xiaoman-weekly-preview-production-config.sh",
  "deploy/sidecar/scripts/xiaoman-weekly-preview-worker.sh",
  "deploy/sidecar/scripts/xiaoman-weekly-preview-production-observation-smoke.sh",
  "deploy/sidecar/scripts/activate-xiaoman-weekly-preview-production.sh",
  "deploy/sidecar/scripts/rollback-xiaoman-weekly-preview-production.sh",
  "deploy/sidecar/scripts/apply-xiaoman-weekly-preview-hermes-cron.sh",
  "deploy/sidecar/scripts/render-systemd-units.sh",
  "deploy/sidecar/scripts/xiaoman-activity-downstream-observation-smoke.sh",
  "deploy/sidecar/scripts/xiaoman-activity-image-generation-starter-observation-smoke.sh",
  "deploy/sidecar/scripts/xiaoman-activity-production-preflight-smoke.sh",
  "deploy/sidecar/scripts/xiaoman-legacy-cron-observation-smoke.sh",
  "deploy/sidecar/scripts/retire-xiaoman-legacy-cron-production.sh",
  "deploy/sidecar/scripts/sync-hermes-cron-snapshot.sh",
  "deploy/sidecar/scripts/install-hermes-cron-snapshot-timer.sh",
  "deploy/sidecar/scripts/xiaoman-activity-promotion-starter-timer-observation-smoke.sh",
  "deploy/sidecar/scripts/xiaoman-activity-send-request-starter-observation-smoke.sh",
  "deploy/sidecar/scripts/xiaoman-activity-signal-timer-observation-smoke.sh",
  "deploy/sidecar/scripts/xiaoman-profile-bundle-observation-smoke.sh",
  "mcp/qintopia-collab/bin/qintopia-collab-mcp",
  "deploy/sidecar/docs/m9f-legacy-reference-removal.md",
  "deploy/sidecar/docs/systemd-cutover-plan.md",
  "deploy/runner/README.md",
  "deploy/runner/check-hermes-core-readiness.sh",
  "deploy/runner/install-hermes-dashboard.py",
  "deploy/runner/check-hermes-wecom-readiness.sh",
  "deploy/runner/check-hermes-wecom-parity.sh",
  "deploy/runner/fetch-hermes-core-artifact.sh",
  "deploy/runner/bootstrap-hermes-core-root.sh",
  "deploy/runner/plan-hermes-core-release.sh",
  "deploy/runner/stage-hermes-core-release.sh",
  "deploy/runner/install-hermes-core-systemd-units.sh",
  "deploy/runner/qintopia-hermes-core-launcher",
  "deploy/runner/run-hermes-core-release.sh",
  "agents/erhua/config.template.yaml",
  "runtime/hermes/render_profile_overlay.py",
  "runtime/hermes/migrate_erhua_livecool_env.py",
  "runtime/hermes/profile_transaction.py",
  "runtime/hermes/verify_runtime_provider.py",
  "runtime/hermes/validate_hermes_python.py",
  "runtime/hermes/repair_snapshot_permissions.py",
  "runtime/hermes/recovery_backup.py",
  "runtime/hermes/dashboard_artifact.py",
  "runtime/hermes/dashboard_launcher.py",
  "runtime/hermes/profile-registry.yaml",
  "runtime/hermes/core-release-contracts/artifact-manifest.schema.json",
  "runtime/hermes/core-release-contracts/build-receipt.schema.json",
  "runtime/hermes/core-release-contracts/lineage.schema.json",
  "runtime/hermes/core-release-contracts/transaction-journal.schema.json",
  "runtime/hermes/core-release-contracts/update-receipt.schema.json",
  "runtime/hermes/core-release-contracts/validation-summary.schema.json",
  "runtime/hermes/cron/reviewed-cron-jobs.json",
  "runtime/nginx/templates/qiwe-webhook.location.conf.template",
  "runtime/nginx/templates/qiwe-webhook.disabled.conf",
  "runtime/nginx/templates/management-ui-http.conf.template",
  "runtime/nginx/templates/management-ui-https.conf.template",
  "runtime/hermes/cron/xiaoman/weekly-plan-confirmation.job.json",
  "runtime/hermes/cron/erhua/morning-brief.job.json",
  "runtime/hermes/scripts/qintopia-hermes-cron-wrapper.template.sh",
  "runtime/hermes/scripts/qintopia_xiaoman_weekly_plan_confirmation.sh",
  "runtime/hermes/scripts/qintopia_erhua_morning_brief.sh",
  "docs/operations/profile-bundles/erhua-livecool-profile-overlay-runbook.md",
  "deploy/runner/deploy-request.schema.json",
  "deploy/runner/deploy-result.schema.json",
  "deploy/runner/install-release-systemd-units.sh",
  "deploy/runner/management-ui-lifecycle.sh",
  "deploy/runner/foundation-broker-lifecycle.sh",
  "deploy/runner/welcome-card-lifecycle.py",
  "deploy/runner/quiesce-space-automation-runtime.sh",
  "deploy/runner/manifest.yaml",
  "deploy/runner/qintopia-agent-os-deploy-runner",
  "deploy/runner/activate-erhua-profile.sh",
  "deploy/runner/poll-deploy-requests.sh",
  "deploy/runner/recover-release-lineage.sh",
  "deploy/runner/run-fixed-takeover-request.sh",
  "deploy/runner/promote-release.sh",
  "deploy/runner/rollback-release.sh",
  "deploy/runner/rollback-erhua-profile.sh",
  "deploy/runner/smoke-release.sh",
  "deploy/runner/release_evidence.py",
  "deploy/runner/upload-deploy-request.sh",
  "deploy/runner/wait-deploy-result.sh",
  "deploy/restart-target-rules.yaml",
  "deploy/runner/qintopia-agent-os-deploy-runner.service",
  "deploy/runner/qintopia-agent-os-deploy-runner.service.d/10-recovery-hold.conf",
  "deploy/runner/qintopia-agent-os-deploy-runner.timer",
  "tools/deploy/collect-release-deploy-results.mjs",
  "tools/deploy/comfort_window.py",
  "tools/deploy/hermes-profile-registry.mjs",
  "tools/deploy/check-hermes-wecom-readiness.mjs",
  "tools/deploy/check-hermes-wecom-parity.mjs",
  "tools/deploy/verify-hermes-core-artifact.mjs",
  "tools/deploy/extract-hermes-core-artifact.py",
  "tools/deploy/bootstrap-hermes-core-root.mjs",
  "tools/deploy/plan-hermes-core-release.mjs",
  "tools/deploy/stage-hermes-core-release.mjs",
  "tools/deploy/commit-hermes-core-lineage.mjs",
  "tools/deploy/run-hermes-core-release-transaction.mjs",
  "tools/deploy/render-hermes-core-systemd-unit.mjs",
  "tools/deploy/run-hermes-core-release-production.mjs",
  "tools/deploy/build-erhua-member-recognition-canary-evidence.mjs",
  "tools/deploy/build-erhua-member-recognition-canary-mcp-input.mjs",
  "tools/deploy/build-erhua-member-recognition-roster-audit.mjs",
  "tools/deploy/build-erhua-member-safe-alias-payload-template.mjs",
  "tools/deploy/build-erhua-member-safe-identity-payload-template.mjs",
  "tools/deploy/check-erhua-member-recognition-canary.mjs",
  "tools/deploy/check-erhua-member-recognition-completion.mjs",
  "tools/deploy/check-erhua-member-recognition-completion-summary.mjs",
  "tools/deploy/check-erhua-member-recognition-coverage.mjs",
  "tools/deploy/check-erhua-member-recognition-coverage-summary.mjs",
  "tools/deploy/finalize-erhua-member-recognition-coverage.mjs",
  "tools/deploy/finalize-erhua-member-recognition-completion.mjs",
  "tools/deploy/check-erhua-member-safe-alias-payload.mjs",
  "tools/deploy/check-erhua-member-safe-identity-payload.mjs",
  "tools/deploy/check-erhua-room-member-sync.mjs",
  "tools/deploy/resolve-release-deploy-base.mjs",
  "tools/deploy/resolve-release-restart-targets.mjs",
  "tools/deploy/resolve-restart-targets.mjs",
  "docs/operations/m9-server-cutover-runbook.md",
  "docs/operations/erhua-member-recognition-production-runbook.md",
  "docs/operations/message-sidecar-staging-values.template.json",
  "docs/operations/release-acceptance-checklist.md",
  "docs/operations/release-current-model.md",
  "docs/operations/staging-runtime-provisioning-runbook.md",
  "docs/operations/xiaoman-feishu-poster-production-closeout-runbook.md",
  "skills/qintopia-tools/manifest.yaml",
  "skills/qintopia-tools/README.md",
  "skills/qintopia-tools/docs/source-snapshot.md",
  "skills/qintopia-weather/manifest.yaml",
  "skills/qintopia-weather/README.md",
  "skills/qintopia-weather/SKILL.md",
  "skills/qintopia-weather/__init__.py",
  "skills/qintopia-weather/query.py",
  "skills/qintopia-weather/scripts/health.py",
  "skills/qintopia-weather/plugin.yaml",
  "skills/qintopia-weather/scripts/qintopia-erhua-weather-broadcast.py",
  "skills/erhua-csv/manifest.yaml",
  "skills/erhua-csv/README.md",
  "skills/erhua-csv/__init__.py",
  "skills/knowledge-retrieval/manifest.yaml",
  "skills/knowledge-retrieval/README.md",
  "skills/knowledge-retrieval/__init__.py",
  "skills/knowledge-retrieval/plugin.yaml",
  // Explicit runtime inputs: never collect local alarm databases or host route proofs.
  "workflows/fireplace-alarm/workflow.yaml",
  "workflows/fireplace-alarm/README.md",
  "workflows/fireplace-alarm/listen.py",
  "workflows/fireplace-alarm/state.py",
  "workflows/fireplace-alarm/binding.py",
  "workflows/fireplace-alarm/control.py",
  "workflows/fireplace-alarm/dispatch.py",
  "workflows/fireplace-alarm/anan_once.py",
  "workflows/fireplace-alarm/fireplace_notice.py",
  "skills/qintopia-tuya-sensors/references/alarm-messages.json",
  "mcp/qintopia-sensors/subscription.py",
  "mcp/qintopia-sensors/sensors.py",
  "mcp/weather-provider/manifest.yaml",
  "mcp/weather-provider/provider.py",
  "mcp/weather-provider/requirements.lock",
  "mcp/weather-provider/README.md",
  "skills/qiwe/manifest.yaml",
  "skills/qiwe/README.md",
  "skills/qiwe/__init__.py",
  "skills/qiwe/adapter.py",
  "skills/qiwe/text_delivery.py",
  "fixtures/qiwe/text-send.json",
  "skills/qiwe/sensor_history_reply.py",
  "skills/qiwe/image_callback_bridge.py",
  "skills/qiwe/nats_capture.py",
  "skills/qiwe/official_qiwe_research_worker.py",
  "skills/qiwe/passive_pipeline.py",
  "skills/qiwe/plugin.yaml",
  "skills/qiwe/qiwe_events.py",
  "skills/qiwe/space_change_tools.py",
  "skills/qiwe/space_agent_completion.py",
  "skills/feishu-base/manifest.yaml",
  "skills/feishu-base/README.md",
  "skills/feishu-base/__init__.py",
  "skills/feishu-base/plugin.yaml",
];
const sourceDirs = [
  "agents/anan",
  "skills/pms-operations",
  "skills/person-foundation",
  "skills/resident-welcome-card",
  "skills/resident-arrival",
  "agents/xiaoman/profile-bundle",
  "fixtures/qiwe/event-mappings",
  "fixtures/qiwe/system",
  "workflows/xiaoman-daily-case-report",
  "workflows/xiaoman-weekly-loop",
  "workflows/xiaoman-weekly-preview",
  "runtime/postgres/migrations",
  "mcp/qintopia-sensors",
  "skills/qintopia-tuya-sensors",
  "skills/qintopia-tools/variants",
  "skills/qintopia-weather/tests",
  "skills/erhua-csv/tests",
  "skills/knowledge-retrieval/tests",
  "skills/qiwe/docs",
  "skills/qiwe/scripts",
  "skills/qiwe/solitaire",
  "skills/qiwe/tests",
  "skills/feishu-base/docs",
  "skills/feishu-base/tests",
  "workflows/erhua-morning-brief",
  "workflows/comfort-reminder",
  "workflows/silaoshi-daily-ops",
  "runtime/hermes/cron",
  "runtime/hermes/scripts",
];
const sourceDirExcludes = [
  /^agents\/xiaoman\/profile-bundle\/tests(\/|$)/,
  /(^|\/)__pycache__(\/|$)/,
  /\.pyc$/,
  /(^|\/)\.DS_Store$/,
  /\.bak/,
];

const run = (command, args, options = {}) =>
  (
    execFileSync(command, args, {
      cwd: repoRoot,
      encoding: "utf8",
      stdio: options.stdio ?? ["ignore", "pipe", "pipe"],
      env: options.env ?? process.env,
    }) ?? ""
  ).trim();

const sha256File = (filePath) => {
  const hash = crypto.createHash("sha256");
  hash.update(fs.readFileSync(filePath));
  return hash.digest("hex");
};

const gitOutput = (args, fallback = "") => {
  try {
    return run("git", args);
  } catch {
    return fallback;
  }
};

const toolOutput = (command, args, fallback = "") => {
  try {
    return run(command, args);
  } catch {
    return fallback;
  }
};

const copiedPayloadPaths = new Set();

const copyPayloadFile = (sourcePath, targetRelativePath, sourceLabel) => {
  if (!fs.existsSync(sourcePath)) {
    throw new Error(`deploy bundle source file not found: ${sourceLabel}`);
  }
  const metadata = fs.lstatSync(sourcePath);
  if (metadata.isSymbolicLink() || !metadata.isFile()) {
    throw new Error(`deploy bundle source must be a regular file: ${sourceLabel}`);
  }

  const targetPath = path.join(payloadDir, ...targetRelativePath.split("/"));
  if (copiedPayloadPaths.has(targetPath)) {
    throw new Error(`deploy bundle target path collision: ${targetRelativePath}`);
  }
  copiedPayloadPaths.add(targetPath);
  fs.mkdirSync(path.dirname(targetPath), { recursive: true });
  fs.copyFileSync(sourcePath, targetPath);

  const mode = metadata.mode & 0o777;
  fs.chmodSync(targetPath, mode);

  return {
    path: `payload/${targetRelativePath}`,
    source_path: sourceLabel,
    sha256: sha256File(targetPath),
    size_bytes: fs.statSync(targetPath).size,
    mode: mode.toString(8).padStart(4, "0"),
  };
};

const copyFile = (relativePath) =>
  copyPayloadFile(path.join(repoRoot, relativePath), relativePath, relativePath);

const collectVendoredYamlFiles = () => {
  const discovered = [];
  const walk = (directoryPath, relativeDirectory = "") => {
    for (const entry of fs.readdirSync(directoryPath, { withFileTypes: true })) {
      const absolutePath = path.join(directoryPath, entry.name);
      const relativePath = path.posix.join(relativeDirectory, entry.name);
      const metadata = fs.lstatSync(absolutePath);
      if (metadata.isSymbolicLink()) {
        throw new Error("vendored yaml package must not contain symlinks");
      }
      if (metadata.isDirectory()) {
        walk(absolutePath, relativePath);
      } else if (metadata.isFile()) {
        discovered.push(relativePath);
      } else {
        throw new Error("vendored yaml package must contain only regular files");
      }
    }
  };
  walk(vendoredYamlRoot);
  return discovered.sort();
};

const copyVendoredYamlFile = (relativePath) => {
  const sourcePath = path.resolve(vendoredYamlRoot, ...relativePath.split("/"));
  if (!sourcePath.startsWith(`${vendoredYamlRoot}${path.sep}`)) {
    throw new Error("vendored yaml path escaped package root");
  }
  return copyPayloadFile(
    sourcePath,
    `node_modules/yaml/${relativePath}`,
    `dependency:yaml@${vendoredYamlVersion}/${relativePath}`
  );
};

const collectDirectoryFiles = (relativeDir) => {
  const absoluteDir = path.join(repoRoot, relativeDir);
  if (!fs.existsSync(absoluteDir)) {
    throw new Error(`deploy bundle source directory not found: ${relativeDir}`);
  }

  const discovered = [];
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const absolutePath = path.join(dir, entry.name);
      const relativePath = path.relative(repoRoot, absolutePath);
      if (sourceDirExcludes.some((pattern) => pattern.test(relativePath))) {
        continue;
      }
      if (entry.isDirectory()) {
        walk(absolutePath);
      } else if (entry.isFile()) {
        discovered.push(relativePath);
      }
    }
  };
  walk(absoluteDir);
  return discovered.sort();
};

const copyDashboardArtifact = () => {
  const configured = process.env.QINTOPIA_HERMES_DASHBOARD_ARTIFACT_DIR;
  if (configured === undefined) return [];
  if (!configured) throw new Error("dashboard artifact directory is empty");
  const root = path.resolve(configured);
  run("python3", [
    "-c",
    "import sys; from pathlib import Path; sys.path.insert(0, 'runtime/hermes'); from dashboard_artifact import validate_payload, digest; p=Path(sys.argv[1]); validate_payload(p, digest(p/'dashboard-manifest.json'))",
    root,
  ]);
  const copied = [];
  const walk = (directory, prefix = "") => {
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const source = path.join(directory, entry.name);
      const relative = path.posix.join(prefix, entry.name);
      if (entry.isDirectory()) walk(source, relative);
      else
        copied.push(
          copyPayloadFile(
            source,
            `runtime/hermes/dashboard-artifact/${relative}`,
            `generated:hermes-dashboard/${relative}`
          )
        );
    }
  };
  walk(root);
  return copied;
};

// The gateway and the brief can use different Python minors. Keep the signer
// outside their import paths and include its files in the regular inventory.
const copyWeatherDependencies = () => {
  const root = "mcp/weather-provider";
  const lock = path.join(repoRoot, root, "requirements.lock");
  const staging = fs.mkdtempSync(path.join(os.tmpdir(), "weather-runtime-"));
  const copied = [];
  try {
    for (const abi of ["311", "312", "313"]) {
      const target = path.join(staging, abi);
      run("python3", [
        "-I",
        "-m",
        "pip",
        "install",
        "--disable-pip-version-check",
        "--no-input",
        "--no-compile",
        "--only-binary=:all:",
        "--require-hashes",
        "--implementation",
        "cp",
        "--python-version",
        abi,
        "--platform",
        "manylinux2014_x86_64",
        "--target",
        target,
        "-r",
        lock,
      ]);
      const walk = (directory, prefix = "") => {
        for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
          const file = path.join(directory, entry.name);
          const name = path.posix.join(prefix, entry.name);
          if (entry.isDirectory()) walk(file, name);
          else
            copied.push(
              copyPayloadFile(
                file,
                `${root}/vendor/cp${abi}/${name}`,
                `dependency:weather/cp${abi}/${name}`
              )
            );
        }
      };
      walk(target);
    }
    return copied;
  } finally {
    fs.rmSync(staging, { recursive: true, force: true });
  }
};

const buildStartedAt = new Date().toISOString();
const commitSha = process.env.GITHUB_SHA || gitOutput(["rev-parse", "HEAD"], "unknown");
const branch =
  process.env.GITHUB_REF_NAME || gitOutput(["branch", "--show-current"], "unknown");

fs.rmSync(bundleDir, { recursive: true, force: true });
fs.mkdirSync(payloadDir, { recursive: true });

const files = [
  // File and directory allowlists may select the same repository source.
  // Merge those selections before copying; other target collisions still fail.
  ...[...new Set([...sourceFiles, ...sourceDirs.flatMap(collectDirectoryFiles)])].map(
    copyFile
  ),
  ...collectVendoredYamlFiles().map(copyVendoredYamlFile),
  ...copyDashboardArtifact(),
  ...copyWeatherDependencies(),
];

run("tar", ["--no-xattrs", "-C", bundleDir, "-czf", archivePath, "payload"], {
  env: { ...process.env, COPYFILE_DISABLE: "1" },
});
const archiveSha256 = sha256File(archivePath);
files.push({
  path: archiveName,
  sha256: archiveSha256,
  size_bytes: fs.statSync(archivePath).size,
  content: ["payload/"],
  compression: "gzip",
  mode: "0644",
});

const manifest = {
  schema_version: 1,
  artifact_name: bundleName,
  package_name: "qintopia-agent-os-deploy",
  target: "server-operator-files",
  repository: process.env.GITHUB_REPOSITORY || "local",
  commit_sha: commitSha,
  branch,
  run_id: process.env.GITHUB_RUN_ID || null,
  run_attempt: process.env.GITHUB_RUN_ATTEMPT || null,
  build_started_at: buildStartedAt,
  build_finished_at: new Date().toISOString(),
  runner: {
    os: process.env.RUNNER_OS || os.platform(),
    arch: process.env.RUNNER_ARCH || os.arch(),
  },
  toolchain: {
    node: process.version,
    git: toolOutput("git", ["--version"]),
  },
  files,
  validation: {
    required_workflow_jobs: ["check", "deploy-bundle-artifact"],
    runtime_node_dependencies: [
      { name: "yaml", version: vendoredYamlVersion, dependencies: [] },
    ],
    paired_runtime_artifact:
      "M9-F must also name an approved sidecar runtime artifact SHA; deploy bundle does not contain the runtime binary.",
    server_verification: [
      "download only from Tencent COS or GitHub Actions artifact for the approved deploy bundle commit SHA",
      "sha256sum -c SHA256SUMS",
      "verify payload wrapper does not reference /home/ubuntu/qintopia-msg-sidecar",
      "render systemd units from payload/render-systemd-units.sh for the approved runtime artifact SHA",
      "use payload/runtime/postgres/migrations as QINTOPIA_SIDECAR_MIGRATIONS_DIR",
      "verify skills/qintopia-tools variants are present before any profile plugin repoint",
      "verify skills/qintopia-weather is present before any qintopia-tools repoint that delegates weather lookup",
      "verify skills/qintopia-weather/scripts/qintopia-erhua-weather-broadcast.py is present before any Erhua 07:00 cron cutover",
      "verify skills/erhua-csv is present before exposing qintopia_erhua_csv_* through the Erhua qintopia-tools plugin",
      "verify skills/knowledge-retrieval is present before any qintopia-tools repoint that delegates Dify or WenYuanGe lookup",
      "verify mcp/weather-provider is present before enabling provider-level weather adapters",
      "verify skills/qiwe is present before any Erhua qiwe-platform plugin repoint",
      "verify skills/feishu-base is present before any Huabaosi qintopia-base-read plugin repoint",
    ],
  },
};

fs.writeFileSync(manifestPath, `${JSON.stringify(manifest, null, 2)}\n`);
fs.writeFileSync(checksumPath, `${archiveSha256}  ${archiveName}\n`);

console.log(`Built ${bundleName}`);
console.log(`Manifest: ${path.relative(repoRoot, manifestPath)}`);
console.log(`Checksum: ${path.relative(repoRoot, checksumPath)}`);
