#!/usr/bin/env node

import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import process from "node:process";
import { execFileSync, spawnSync } from "node:child_process";
import Ajv2020 from "ajv/dist/2020.js";
import YAML from "yaml";

const repoRoot = process.cwd();
const errors = [];

const exists = (relativePath) => fs.existsSync(path.join(repoRoot, relativePath));
const readText = (relativePath) =>
  fs.readFileSync(path.join(repoRoot, relativePath), "utf8");
const readYaml = (relativePath) => YAML.parse(readText(relativePath));
const addError = (message) => errors.push(message);
const countExactOccurrences = (text, fragment) => text.split(fragment).length - 1;
const stripCommentOnlyLines = (text) =>
  text
    .split("\n")
    .filter((line) => !line.trim().startsWith("#"))
    .join("\n");
const hasDangerousInputInterpolationInRun = (workflowText) => {
  const lines = workflowText.split("\n");
  let inRun = false;
  let runIndent = -1;
  for (const line of lines) {
    const indent = line.match(/^ */)?.[0].length ?? 0;
    if (/^\s*run:\s*/.test(line)) {
      inRun = true;
      runIndent = indent;
      const inlineValue = line.replace(/^\s*run:\s*/, "");
      if (inlineValue.includes("${{ inputs.")) {
        return true;
      }
      continue;
    }
    if (inRun && line.trim() && indent <= runIndent) {
      inRun = false;
    }
    if (inRun && line.includes("${{ inputs.")) {
      return true;
    }
  }
  return false;
};

const requiredFiles = [
  ".github/workflows/deploy-production.yml",
  ".github/workflows/rollback-production.yml",
  ".github/workflows/activate-production-timers.yml",
  ".github/workflows/observe-production-runtime.yml",
  ".github/workflows/apply-production-hermes-crons.yml",
  ".github/workflows/retire-production-legacy-crons.yml",
  ".github/workflows/run-production-runtime-one-shot.yml",
  "deploy/runner/README.md",
  "deploy/runner/check-hermes-core-readiness.sh",
  "deploy/runner/check-hermes-wecom-readiness.sh",
  "deploy/runner/check-hermes-wecom-parity.sh",
  "deploy/runner/fetch-hermes-core-artifact.sh",
  "deploy/runner/bootstrap-hermes-core-root.sh",
  "deploy/runner/plan-hermes-core-release.sh",
  "deploy/runner/stage-hermes-core-release.sh",
  "deploy/runner/install-hermes-core-systemd-units.sh",
  "deploy/runner/qintopia-hermes-core-launcher",
  "deploy/runner/run-hermes-core-release.sh",
  "deploy/runner/manifest.yaml",
  "deploy/runner/deploy-request.schema.json",
  "deploy/runner/deploy-result.schema.json",
  "deploy/runner/install-release-systemd-units.sh",
  "deploy/runner/quiesce-space-automation-runtime.sh",
  "deploy/runner/qintopia-agent-os-deploy-runner",
  "deploy/runner/activate-erhua-profile.sh",
  "runtime/hermes/validate_hermes_python.py",
  "runtime/hermes/core-release-contracts/artifact-manifest.schema.json",
  "runtime/hermes/core-release-contracts/build-receipt.schema.json",
  "runtime/hermes/core-release-contracts/lineage.schema.json",
  "runtime/hermes/core-release-contracts/transaction-journal.schema.json",
  "runtime/hermes/core-release-contracts/update-receipt.schema.json",
  "runtime/hermes/core-release-contracts/validation-summary.schema.json",
  "deploy/runner/poll-deploy-requests.sh",
  "deploy/runner/promote-release.sh",
  "deploy/runner/rollback-release.sh",
  "deploy/runner/rollback-erhua-profile.sh",
  "deploy/runner/smoke-release.sh",
  "deploy/runner/upload-deploy-request.sh",
  "deploy/runner/wait-deploy-result.sh",
  "deploy/restart-target-rules.yaml",
  "deploy/runner/qintopia-agent-os-deploy-runner.service",
  "deploy/runner/qintopia-agent-os-deploy-runner.timer",
  "deploy/sidecar/scripts/render-systemd-units.sh",
  "tools/deploy/create-deploy-request.mjs",
  "tools/deploy/collect-release-deploy-results.mjs",
  "tools/deploy/hermes-profile-registry.mjs",
  "tools/deploy/test-hermes-profile-registry.mjs",
  "tools/deploy/check-hermes-wecom-readiness.mjs",
  "tools/deploy/test-hermes-wecom-readiness.mjs",
  "tools/deploy/check-hermes-wecom-parity.mjs",
  "tools/deploy/test-hermes-wecom-parity.mjs",
  "tools/deploy/verify-hermes-core-artifact.mjs",
  "tools/deploy/test-hermes-core-artifact-verifier.mjs",
  "tools/deploy/extract-hermes-core-artifact.py",
  "tools/deploy/test-extract-hermes-core-artifact.mjs",
  "tools/deploy/test-fetch-hermes-core-artifact.mjs",
  "tools/deploy/bootstrap-hermes-core-root.mjs",
  "tools/deploy/test-bootstrap-hermes-core-root.mjs",
  "tools/deploy/plan-hermes-core-release.mjs",
  "tools/deploy/stage-hermes-core-release.mjs",
  "tools/deploy/commit-hermes-core-lineage.mjs",
  "tools/deploy/run-hermes-core-release-transaction.mjs",
  "tools/deploy/render-hermes-core-systemd-unit.mjs",
  "tools/deploy/run-hermes-core-release-production.mjs",
  "tools/deploy/test-hermes-core-release-transaction.mjs",
  "tools/deploy/test-hermes-core-release-production.mjs",
  "tools/deploy/test-plan-hermes-core-release.mjs",
  "tools/deploy/test-hermes-core-systemd-unit.mjs",
  "tools/deploy/test-deploy-bundle-runtime-dependencies.mjs",
  "tools/deploy/resolve-release-deploy-base.mjs",
  "tools/deploy/validate-legacy-runner-bootstrap.mjs",
  "tools/deploy/resolve-release-restart-targets.mjs",
  "tools/deploy/resolve-restart-targets.mjs",
  "tools/deploy/test-collect-release-deploy-results.mjs",
  "tools/deploy/test-resolve-release-deploy-base.mjs",
  "tools/deploy/test-validate-legacy-runner-bootstrap.mjs",
  "tools/deploy/test-resolve-release-restart-targets.mjs",
  "tools/deploy/test-resolve-restart-targets.mjs",
  "tools/deploy/test-deploy-runner-poller.mjs",
  "tools/deploy/test-deploy-runner-promotion.mjs",
  "tools/deploy/test-pre-promotion-space-runtime-quiesce.mjs",
  "tools/deploy/test-production-timer-activation-runner.mjs",
  "tools/deploy/test-production-observation-runner.mjs",
  "tools/deploy/test-production-worker-run-evidence-smoke.mjs",
  "tools/deploy/test-smoke-release-erhua-profile-gate.mjs",
  "tools/deploy/test-production-hermes-cron-apply-runner.mjs",
  "tools/deploy/test-production-legacy-cron-retirement-runner.mjs",
  "tools/deploy/test-production-runtime-one-shot-runner.mjs",
  "tools/deploy/test_welcome_card_lifecycle.py",
  "tools/deploy/test-space-automation-runtime-production.mjs",
  "runtime/nginx/tests/test-qiwe-webhook-ingress-activation.mjs",
  "tools/deploy/test-xiaoman-creative-profile-candidates-production-apply.mjs",
  "tools/deploy/test-hermes-cron-snapshot-install.mjs",
  "tools/deploy/test-hermes-cron-snapshot-observation.mjs",
  "tools/deploy/test-wait-deploy-result.mjs",
  "tools/deploy/test-promote-existing-release-metadata.mjs",
  "tools/deploy/test-promote-release-tree.mjs",
  "tools/deploy/test-fetch-cos-artifact-permissions.mjs",
  "tools/deploy/test-release-systemd-install.mjs",
  "tools/deploy/test-release-systemd-rollback.mjs",
  "tools/deploy/test-erhua-legacy-cron-observation.mjs",
  "tools/deploy/test-erhua-legacy-cron-retirement.mjs",
  "tools/deploy/test-xiaoman-legacy-cron-retirement.mjs",
  "tools/deploy/test-erhua-morning-brief-production-activation.mjs",
  "tools/deploy/test-xiaoman-profile-bundle-observation.mjs",
  "deploy/sidecar/scripts/xiaoman-profile-bundle-observation-smoke.sh",
  "docs/operations/production-timer-activation-runbook.md",
  "docs/operations/production-runtime-observation-runbook.md",
  "docs/operations/production-hermes-cron-apply-runbook.md",
  "docs/operations/production-legacy-cron-retirement-runbook.md",
  "docs/operations/production-runtime-one-shot-runbook.md",
  "docs/operations/qiwe-webhook-ingress-production-runbook.md",
  "docs/operations/space-automation-runtime-production-runbook.md",
];

for (const file of requiredFiles) {
  if (!exists(file)) {
    addError(`${file}: required deploy runner file is missing`);
  }
}

if (exists(".github/workflows/release-please.yml")) {
  const releasePleaseWorkflow = YAML.parse(
    readText(".github/workflows/release-please.yml")
  );
  const releasePleaseText = readText(".github/workflows/release-please.yml");
  const releasePleaseJob = releasePleaseWorkflow?.jobs?.["release-please"];
  if (!releasePleaseWorkflow?.on?.push?.branches?.includes("master")) {
    addError(".github/workflows/release-please.yml: must run from master pushes");
  }
  if (releasePleaseWorkflow?.on?.release) {
    addError(".github/workflows/release-please.yml: must not run from release events");
  }
  if (releasePleaseWorkflow?.permissions?.contents !== "write") {
    addError(
      ".github/workflows/release-please.yml: must be able to update changelog and draft releases"
    );
  }
  if (releasePleaseWorkflow?.permissions?.["pull-requests"] !== "write") {
    addError(
      ".github/workflows/release-please.yml: must be able to update release PRs"
    );
  }
  const releasePleaseStep = releasePleaseJob?.steps?.find((step) =>
    String(step?.uses ?? "").startsWith("googleapis/release-please-action@")
  );
  if (!releasePleaseStep) {
    addError(".github/workflows/release-please.yml: must use release-please-action");
  }
  const releasePleaseUses = String(releasePleaseStep?.uses ?? "");
  if (!/^googleapis\/release-please-action@[0-9a-f]{40}$/.test(releasePleaseUses)) {
    addError(
      ".github/workflows/release-please.yml: release-please-action must be pinned to a full commit SHA"
    );
  }
  if (releasePleaseStep?.with?.["config-file"] !== ".release-please-config.json") {
    addError(
      ".github/workflows/release-please.yml: must use .release-please-config.json"
    );
  }
  if (releasePleaseStep?.with?.["manifest-file"] !== ".release-please-manifest.json") {
    addError(
      ".github/workflows/release-please.yml: must use .release-please-manifest.json"
    );
  }
  if (!releasePleaseText.includes("secrets.RELEASE_PLEASE_TOKEN || github.token")) {
    addError(
      ".github/workflows/release-please.yml: should support RELEASE_PLEASE_TOKEN with github.token fallback"
    );
  }
} else {
  addError(
    ".github/workflows/release-please.yml: missing release preparation workflow"
  );
}

if (exists(".release-please-config.json")) {
  const releasePleaseConfig = JSON.parse(readText(".release-please-config.json"));
  const rootPackage = releasePleaseConfig?.packages?.["."];
  if (rootPackage?.["release-type"] !== "simple") {
    addError(".release-please-config.json: root release type must be simple");
  }
  if (rootPackage?.["bump-patch-for-minor-pre-major"] !== true) {
    addError(
      ".release-please-config.json: 0.x feature releases must stay on the patch line until owner-approved promotion"
    );
  }
  if (rootPackage?.["package-name"] !== "qintopia-agent-os") {
    addError(".release-please-config.json: package-name must be qintopia-agent-os");
  }
  if (rootPackage?.["changelog-path"] !== "CHANGELOG.md") {
    addError(".release-please-config.json: changelog-path must be CHANGELOG.md");
  }
  if (rootPackage?.["draft"] !== true) {
    addError(
      ".release-please-config.json: GitHub Releases must stay draft until owner publishes them"
    );
  }
  if (rootPackage?.["force-tag-creation"] !== true) {
    addError(
      ".release-please-config.json: draft releases must force tag creation so future changelog calculations remain anchored"
    );
  }
  const changelogSections = Array.isArray(rootPackage?.["changelog-sections"])
    ? rootPackage["changelog-sections"]
    : [];
  const sectionByType = new Map(
    changelogSections.map((section) => [section?.type, section])
  );
  for (const [type, section] of [
    ["feat", "Features"],
    ["fix", "Bug Fixes"],
    ["build", "Build System"],
    ["ci", "CI / Deployment"],
    ["docs", "Documentation"],
    ["chore", "Maintenance"],
  ]) {
    const configuredSection = sectionByType.get(type);
    if (configuredSection?.section !== section || configuredSection?.hidden === true) {
      addError(
        `.release-please-config.json: ${type} commits must be visible in the ${section} changelog section`
      );
    }
  }
  for (const type of ["test", "style"]) {
    if (sectionByType.get(type)?.hidden !== true) {
      addError(
        `.release-please-config.json: ${type} commits must stay hidden from release notes`
      );
    }
  }
  if (rootPackage?.["skip-github-release"] === true) {
    addError(
      ".release-please-config.json: must create draft releases so manual Publish remains the production trigger"
    );
  }
} else {
  addError(".release-please-config.json: missing Release Please config");
}

if (exists(".release-please-manifest.json")) {
  const releasePleaseManifest = JSON.parse(readText(".release-please-manifest.json"));
  if (typeof releasePleaseManifest?.["."] !== "string") {
    addError(".release-please-manifest.json: root version must be recorded");
  }
} else {
  addError(".release-please-manifest.json: missing Release Please manifest");
}

if (exists("docs/operations/production-runtime-one-shot-runbook.md")) {
  const oneShotRunbook = readText(
    "docs/operations/production-runtime-one-shot-runbook.md"
  );
  for (const fragment of [
    "Production Runtime One-Shot Runbook",
    "`xiaoman-daily-case-report-auto-publish-backfill`",
    "`xiaoman-creative-profile-candidates-apply`",
    "`erhua-morning-brief`",
    "`hermes-cron-snapshot-install`",
    "payload_sha256=<64-hex-sha256-of-fixed-reviewed-payload>",
    "approved-production-xiaoman-creative-profile-candidates",
    "/home/ubuntu/.local/state/qintopia-agentos/xiaoman-creative-profile-candidates/reviewed-payload.json",
    "must not accept payload JSON",
    "person ids",
    "reviewed profile payload content",
  ]) {
    if (!oneShotRunbook.includes(fragment)) {
      addError(
        `docs/operations/production-runtime-one-shot-runbook.md: missing ${fragment}`
      );
    }
  }
}

const ajv = new Ajv2020({ allErrors: true });
ajv.addFormat("date-time", true);
let deployRequestSchema = null;
if (exists("deploy/runner/deploy-request.schema.json")) {
  deployRequestSchema = JSON.parse(
    readText("deploy/runner/deploy-request.schema.json")
  );
  const validateRequest = ajv.compile(deployRequestSchema);
  const sampleCreatedAt = new Date().toISOString();
  const sampleExpiresAt = new Date(
    Date.parse(sampleCreatedAt) + 60 * 60 * 1000
  ).toISOString();
  const sampleRequest = {
    schema_version: 1,
    request_id: "deploy-20260706T000000Z-0123456789ab",
    environment: "production",
    repository: "qintopia-agent-studio/qintopia-agent-os",
    requested_by: "codex",
    created_at: sampleCreatedAt,
    expires_at: sampleExpiresAt,
    commit_sha: "0123456789abcdef0123456789abcdef01234567",
    runtime_sha: "0123456789abcdef0123456789abcdef01234567",
    runtime_artifact_profile: "huabaosi-production",
    deploy_bundle_sha: "abcdef0123456789abcdef0123456789abcdef01",
    release_sha: "abcdef0123456789abcdef0123456789abcdef01",
    release_scope: ["deploy-bundle", "hermes-plugins"],
    restart_targets: ["qintopia-system-services"],
    rollback_on_smoke_failure: true,
    dry_run: true,
    cos: {
      bucket: "qintopia-agent-os-artifacts-1305166808",
      region: "ap-shanghai",
      prefix: "qintopia-agent-os",
      request_key:
        "qintopia-agent-os/deploy-requests/production/requests/deploy-20260706T000000Z-0123456789ab.json",
      result_key:
        "qintopia-agent-os/deploy-results/production/deploy-20260706T000000Z-0123456789ab.json",
    },
    signature: {
      algorithm: "hmac-sha256",
      issuer: "github-actions",
      key_id: "production",
      signed_at: sampleCreatedAt,
      value: "a".repeat(64),
    },
  };
  if (!validateRequest(sampleRequest)) {
    addError(
      `deploy/runner/deploy-request.schema.json: sample request failed validation ${JSON.stringify(
        validateRequest.errors
      )}`
    );
  }
  const releaseRollbackRequest = {
    ...sampleRequest,
    release_rollback: {
      expected_current_sha: "fedcba9876543210fedcba9876543210fedcba98",
      expected_previous_sha: sampleRequest.release_sha,
    },
  };
  if (!validateRequest(releaseRollbackRequest)) {
    addError("deploy request schema must accept signed release rollback lineage");
  }
  if (validateRequest({ ...sampleRequest, rollback_on_smoke_failure: false })) {
    addError(
      "deploy request schema must not allow ordinary promotion to disable automatic rollback"
    );
  }
  if (
    validateRequest({
      ...releaseRollbackRequest,
      release_rollback: {
        ...releaseRollbackRequest.release_rollback,
        arbitrary_target: sampleRequest.release_sha,
      },
    })
  ) {
    addError("deploy request schema must reject unbounded release rollback fields");
  }
  const hermesCoreRequest = { ...sampleRequest };
  for (const key of [
    "commit_sha",
    "runtime_sha",
    "runtime_artifact_profile",
    "deploy_bundle_sha",
    "release_sha",
  ]) {
    delete hermesCoreRequest[key];
  }
  hermesCoreRequest.release_scope = ["hermes-core-release"];
  hermesCoreRequest.restart_targets = ["hermes-core"];
  hermesCoreRequest.hermes_core_release = {
    repository: "https://github.com/NousResearch/hermes-agent.git",
    tag: "v3.0.0",
    commit_sha: "1111111111111111111111111111111111111111",
    source_archive_sha256: "a".repeat(64),
    artifact_identity_sha256: "b".repeat(64),
    artifact_manifest_sha256: "c".repeat(64),
    previous_version: "2.9.0",
    previous_commit_sha: "2222222222222222222222222222222222222222",
    archive_sha256: "d".repeat(64),
  };
  if (!validateRequest(hermesCoreRequest)) {
    addError("deploy request schema must accept fixed Hermes core release requests");
  }
  if (
    validateRequest({
      ...hermesCoreRequest,
      commit_sha: sampleRequest.commit_sha,
    })
  ) {
    addError(
      "deploy request schema must reject mixed Hermes core and ordinary release fields"
    );
  }
  // Execute the server's real validation body without starting the deployment runner.
  const validator = readText("deploy/runner/qintopia-agent-os-deploy-runner").match(
    /validate_request\(\) \{\n  python3 - "\$request_file" <<'PY'\n([\s\S]*?)\nPY\n\}/
  )?.[1];
  if (!validator) throw new Error("Cannot locate runner request validator");
  const canonical = (value) => {
    if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
    if (value && typeof value === "object")
      return `{${Object.keys(value)
        .sort()
        .map((key) => `${JSON.stringify(key)}:${canonical(value[key])}`)
        .join(",")}}`;
    return JSON.stringify(value);
  };
  const ordinaryTargetCsv = execFileSync(
    process.execPath,
    ["tools/deploy/resolve-restart-targets.mjs", "--list-ordinary-targets"],
    { encoding: "utf8" }
  ).trim();
  if (ordinaryTargetCsv.split(",").includes("hermes-core")) {
    addError("ordinary workflow allowlist must exclude hermes-core");
  }
  if (
    !readText(".github/workflows/deploy-production.yml").includes(
      '"$(node tools/deploy/resolve-restart-targets.mjs --list-ordinary-targets)")"'
    )
  ) {
    addError("ordinary workflow must use the rules-derived target allowlist");
  }
  const scopeCases = [
    ...ordinaryTargetCsv.split(",").map((target) => ({
      request: { ...sampleRequest, restart_targets: [target] },
      valid: true,
    })),
    { request: hermesCoreRequest, valid: true },
    ...[["hermes-core"], ["hermes-erhua", "hermes-core"]].map((restart_targets) => ({
      request: { ...sampleRequest, restart_targets },
      valid: false,
    })),
    {
      request: {
        ...hermesCoreRequest,
        restart_targets: ["hermes-core", "hermes-erhua"],
      },
      valid: false,
    },
  ];
  for (const { request, valid } of scopeCases) {
    if (validateRequest(request) !== valid)
      addError("request schema scope boundary mismatch");
    const { signature, ...unsigned } = request;
    const { value: ignoredSignature, ...metadata } = signature;
    const signed = {
      ...unsigned,
      signature: {
        ...metadata,
        value: crypto
          .createHmac("sha256", "isolated-scope-test")
          .update(canonical({ request: unsigned, signature: metadata }))
          .digest("hex"),
      },
    };
    const fixtureDir = fs.mkdtempSync(path.join(os.tmpdir(), "deploy-scope-"));
    try {
      const requestPath = path.join(fixtureDir, "request.json");
      fs.writeFileSync(requestPath, JSON.stringify(signed));
      const result = spawnSync("python3", ["-c", validator, requestPath], {
        encoding: "utf8",
        env: {
          PATH: process.env.PATH,
          DEPLOY_REQUEST_SIGNING_KEY: "isolated-scope-test",
          DEPLOY_REQUEST_SIGNING_KEY_ID: "production",
        },
      });
      if (
        (result.status === 0) !== valid ||
        (!valid && !result.stderr.includes("hermes-core"))
      ) {
        addError(`runner scope boundary mismatch: ${result.stderr}`);
      }
    } finally {
      fs.rmSync(fixtureDir, { recursive: true, force: true });
    }
  }
  const profileRequest = {
    ...sampleRequest,
    release_scope: ["hermes-profile-erhua"],
    restart_targets: ["hermes-erhua"],
  };
  if (!validateRequest(profileRequest)) {
    addError("deploy request schema must accept fixed Erhua profile coupling");
  }
  if (
    validateRequest({
      ...profileRequest,
      release_rollback: releaseRollbackRequest.release_rollback,
    })
  ) {
    addError(
      "deploy request schema must reject release rollback on non-release scopes"
    );
  }
  for (const restart_targets of [
    ["hermes-xiaoman"],
    ["hermes-erhua", "hermes-xiaoman"],
  ]) {
    if (validateRequest({ ...profileRequest, restart_targets })) {
      addError("deploy request schema must reject non-exclusive Erhua restart targets");
    }
  }
  if (validateRequest({ ...profileRequest, rollback_on_smoke_failure: false })) {
    addError(
      "deploy request schema must require Erhua profile rollback on smoke failure"
    );
  }
  const profileActivationRequest = {
    ...profileRequest,
    dry_run: false,
    profile_dry_run_request_id: "deploy-20260706T000000Z-0123456789ab",
  };
  if (!validateRequest(profileActivationRequest)) {
    addError("deploy request schema must accept an activation bound to a dry run");
  }
  if (
    validateRequest({
      ...profileActivationRequest,
      profile_dry_run_request_id: undefined,
    })
  ) {
    addError("deploy request schema must bind profile activation to a dry-run request");
  }
  const productionActivationRequest = {
    ...sampleRequest,
    release_scope: ["production-activation"],
    restart_targets: ["qintopia-system-services"],
    dry_run: false,
    rollback_on_smoke_failure: false,
    activation: {
      targets: ["space-automation-runtime"],
      approval: "approved-production-space-automation-runtime",
    },
  };
  if (!validateRequest(productionActivationRequest)) {
    addError(
      `deploy request schema must accept fixed production activation requests ${JSON.stringify(
        validateRequest.errors
      )}`
    );
  }
  for (const badRequest of [
    { ...sampleRequest, activation: { targets: ["erhua-morning-brief"] } },
    {
      ...productionActivationRequest,
      release_scope: ["production-activation", "deploy-bundle"],
    },
    {
      ...productionActivationRequest,
      restart_targets: ["hermes-xiaoman"],
    },
    { ...productionActivationRequest, dry_run: true },
    { ...productionActivationRequest, rollback_on_smoke_failure: true },
    {
      ...productionActivationRequest,
      activation: {
        targets: ["space-automation-runtime"],
        approval: "wrong-owner-approval",
      },
    },
    {
      ...productionActivationRequest,
      activation: { targets: ["space-automation-runtime", "space-automation-runtime"] },
    },
    {
      ...productionActivationRequest,
      activation: {
        targets: ["space-automation-runtime", "xiaoman-weekly-preview"],
      },
    },
  ]) {
    if (validateRequest(badRequest)) {
      addError(
        "deploy request schema must reject unsafe production activation variants"
      );
      break;
    }
  }
  const productionObservationRequest = {
    ...sampleRequest,
    release_scope: ["production-observation"],
    restart_targets: ["qintopia-system-services"],
    dry_run: false,
    rollback_on_smoke_failure: false,
    observation: {
      targets: [
        "qiwe-image-send",
        "space-automation-runtime",
        "xiaoman-daily-case-report-auto-publish",
      ],
    },
  };
  if (!validateRequest(productionObservationRequest)) {
    addError(
      `deploy request schema must accept fixed production observation requests ${JSON.stringify(
        validateRequest.errors
      )}`
    );
  }
  const productionWorkerRunObservationRequest = {
    ...productionObservationRequest,
    observation: {
      targets: [
        "erhua-morning-brief-worker-run",
        "xiaoman-daily-case-report-worker-run",
        "xiaoman-weekly-recruitment-worker-run",
        "xiaoman-weekly-plan-confirmation-worker-run",
        "xiaoman-weekly-preview-worker-run",
      ],
    },
  };
  if (!validateRequest(productionWorkerRunObservationRequest)) {
    addError(
      `deploy request schema must accept fixed worker-run observation requests ${JSON.stringify(
        validateRequest.errors
      )}`
    );
  }
  for (const badRequest of [
    { ...sampleRequest, observation: { targets: ["qiwe-image-send"] } },
    {
      ...productionObservationRequest,
      release_scope: ["production-observation", "deploy-bundle"],
    },
    {
      ...productionObservationRequest,
      restart_targets: ["hermes-xiaoman"],
    },
    { ...productionObservationRequest, dry_run: true },
    { ...productionObservationRequest, rollback_on_smoke_failure: true },
    {
      ...productionObservationRequest,
      observation: { targets: ["qiwe-image-send", "qiwe-image-send"] },
    },
    {
      ...productionObservationRequest,
      observation: { targets: ["unknown-target"] },
    },
  ]) {
    if (validateRequest(badRequest)) {
      addError(
        "deploy request schema must reject unsafe production observation variants"
      );
      break;
    }
  }
  const productionRetirementRequest = {
    ...sampleRequest,
    release_scope: ["production-legacy-cron-retirement"],
    restart_targets: ["qintopia-system-services"],
    dry_run: false,
    rollback_on_smoke_failure: false,
    legacy_cron_retirement: {
      targets: ["erhua-legacy-cron", "xiaoman-legacy-cron"],
    },
  };
  if (!validateRequest(productionRetirementRequest)) {
    addError(
      `deploy request schema must accept fixed production legacy cron retirement requests ${JSON.stringify(
        validateRequest.errors
      )}`
    );
  }
  for (const badRequest of [
    { ...sampleRequest, legacy_cron_retirement: { targets: ["erhua-legacy-cron"] } },
    {
      ...productionRetirementRequest,
      release_scope: ["production-legacy-cron-retirement", "deploy-bundle"],
    },
    {
      ...productionRetirementRequest,
      restart_targets: ["hermes-xiaoman"],
    },
    { ...productionRetirementRequest, dry_run: true },
    { ...productionRetirementRequest, rollback_on_smoke_failure: true },
    {
      ...productionRetirementRequest,
      legacy_cron_retirement: {
        targets: ["erhua-legacy-cron", "erhua-legacy-cron"],
      },
    },
    {
      ...productionRetirementRequest,
      legacy_cron_retirement: { targets: ["unknown-target"] },
    },
  ]) {
    if (validateRequest(badRequest)) {
      addError(
        "deploy request schema must reject unsafe production legacy cron retirement variants"
      );
      break;
    }
  }
  const productionHermesCronApplyRequest = {
    ...sampleRequest,
    release_scope: ["production-hermes-cron-apply"],
    restart_targets: ["qintopia-system-services"],
    dry_run: false,
    rollback_on_smoke_failure: false,
    hermes_cron_apply: {
      targets: [
        "erhua-morning-brief",
        "xiaoman-daily-case-report",
        "xiaoman-weekly-recruitment",
        "xiaoman-weekly-plan-confirmation",
        "xiaoman-weekly-preview",
      ],
      mode: "install",
    },
  };
  if (!validateRequest(productionHermesCronApplyRequest)) {
    addError(
      `deploy request schema must accept fixed production Hermes cron apply requests ${JSON.stringify(
        validateRequest.errors
      )}`
    );
  }
  const productionHermesCronEnableRequest = {
    ...productionHermesCronApplyRequest,
    hermes_cron_apply: {
      targets: ["xiaoman-weekly-preview"],
      mode: "enable",
    },
  };
  if (!validateRequest(productionHermesCronEnableRequest)) {
    addError(
      `deploy request schema must accept fixed production Hermes cron enable requests ${JSON.stringify(
        validateRequest.errors
      )}`
    );
  }
  for (const badRequest of [
    {
      ...sampleRequest,
      hermes_cron_apply: {
        targets: ["xiaoman-weekly-preview"],
        mode: "install",
      },
    },
    {
      ...productionHermesCronApplyRequest,
      release_scope: ["production-hermes-cron-apply", "deploy-bundle"],
    },
    {
      ...productionHermesCronApplyRequest,
      restart_targets: ["hermes-xiaoman"],
    },
    { ...productionHermesCronApplyRequest, dry_run: true },
    { ...productionHermesCronApplyRequest, rollback_on_smoke_failure: true },
    {
      ...productionHermesCronApplyRequest,
      hermes_cron_apply: {
        targets: ["xiaoman-weekly-preview", "xiaoman-weekly-preview"],
        mode: "install",
      },
    },
    {
      ...productionHermesCronApplyRequest,
      hermes_cron_apply: {
        targets: ["unknown-target"],
        mode: "install",
      },
    },
    {
      ...productionHermesCronApplyRequest,
      hermes_cron_apply: {
        targets: ["xiaoman-weekly-preview"],
        mode: "run",
      },
    },
  ]) {
    if (validateRequest(badRequest)) {
      addError(
        "deploy request schema must reject unsafe production Hermes cron apply variants"
      );
      break;
    }
  }
  const productionRuntimeOneShotRequest = {
    ...sampleRequest,
    release_scope: ["production-runtime-one-shot"],
    restart_targets: ["qintopia-system-services"],
    dry_run: false,
    rollback_on_smoke_failure: false,
    runtime_one_shot: {
      targets: ["xiaoman-daily-case-report-auto-publish-backfill"],
      backfill_date: "2026-08-10",
      approval: "approved-production-xiaoman-daily-case-report-auto-publish-backfill",
    },
  };
  if (!validateRequest(productionRuntimeOneShotRequest)) {
    addError(
      `deploy request schema must accept fixed production runtime one-shot requests ${JSON.stringify(
        validateRequest.errors
      )}`
    );
  }
  const productionErhuaOneShotRequest = {
    ...productionRuntimeOneShotRequest,
    runtime_one_shot: {
      targets: ["erhua-morning-brief"],
      approval: "approved-production-erhua-morning-brief-one-shot",
    },
  };
  if (!validateRequest(productionErhuaOneShotRequest)) {
    addError(
      `deploy request schema must accept fixed Erhua production runtime one-shot requests ${JSON.stringify(
        validateRequest.errors
      )}`
    );
  }
  const productionCreativeProfileOneShotRequest = {
    ...productionRuntimeOneShotRequest,
    runtime_one_shot: {
      targets: ["xiaoman-creative-profile-candidates-apply"],
      payload_sha256:
        "9c2b0ff0d2a29d00f817cad596804e460ffb48eaf4a440604e5f81ef92b59b7a",
      approval: "approved-production-xiaoman-creative-profile-candidates",
    },
  };
  if (!validateRequest(productionCreativeProfileOneShotRequest)) {
    addError(
      `deploy request schema must accept fixed Xiaoman creative-profile one-shot requests ${JSON.stringify(
        validateRequest.errors
      )}`
    );
  }
  for (const [target, approval] of [
    ["qiwe-webhook-ingress-apply", "approved-production-qiwe-webhook-ingress-apply"],
    [
      "qiwe-webhook-ingress-rollback",
      "approved-production-qiwe-webhook-ingress-rollback",
    ],
    [
      "space-automation-runtime-rollback",
      "approved-production-space-automation-runtime-rollback",
    ],
    ["welcome-card-install", "approved-production-welcome-card-install"],
    ["welcome-card-rollback", "approved-production-welcome-card-rollback"],
  ]) {
    if (
      !validateRequest({
        ...productionRuntimeOneShotRequest,
        runtime_one_shot: { targets: [target], approval },
      })
    ) {
      addError(
        `deploy request schema must accept fixed one-shot target ${target} ${JSON.stringify(
          validateRequest.errors
        )}`
      );
    }
  }
  for (const badRequest of [
    {
      ...sampleRequest,
      runtime_one_shot: {
        targets: ["erhua-morning-brief"],
        approval: "approved-production-erhua-morning-brief-one-shot",
      },
    },
    {
      ...productionRuntimeOneShotRequest,
      release_scope: ["production-runtime-one-shot", "deploy-bundle"],
    },
    {
      ...productionRuntimeOneShotRequest,
      restart_targets: ["hermes-xiaoman"],
    },
    { ...productionRuntimeOneShotRequest, dry_run: true },
    { ...productionRuntimeOneShotRequest, rollback_on_smoke_failure: true },
    {
      ...productionRuntimeOneShotRequest,
      runtime_one_shot: {
        targets: [
          "erhua-morning-brief",
          "xiaoman-daily-case-report-auto-publish-backfill",
        ],
        backfill_date: "2026-08-10",
        approval: "approved-production-xiaoman-daily-case-report-auto-publish-backfill",
      },
    },
    {
      ...productionRuntimeOneShotRequest,
      runtime_one_shot: {
        targets: ["xiaoman-daily-case-report-auto-publish-backfill"],
        approval: "approved-production-xiaoman-daily-case-report-auto-publish-backfill",
      },
    },
    {
      ...productionRuntimeOneShotRequest,
      runtime_one_shot: {
        targets: ["erhua-morning-brief"],
        backfill_date: "2026-08-10",
        approval: "approved-production-erhua-morning-brief-one-shot",
      },
    },
    {
      ...productionRuntimeOneShotRequest,
      runtime_one_shot: {
        targets: ["xiaoman-daily-case-report-auto-publish-backfill"],
        backfill_date: "2026-08-10",
        payload_sha256:
          "9c2b0ff0d2a29d00f817cad596804e460ffb48eaf4a440604e5f81ef92b59b7a",
        approval: "approved-production-xiaoman-daily-case-report-auto-publish-backfill",
      },
    },
    {
      ...productionRuntimeOneShotRequest,
      runtime_one_shot: {
        targets: ["xiaoman-creative-profile-candidates-apply"],
        approval: "approved-production-xiaoman-creative-profile-candidates",
      },
    },
    {
      ...productionRuntimeOneShotRequest,
      runtime_one_shot: {
        targets: ["xiaoman-creative-profile-candidates-apply"],
        backfill_date: "2026-08-10",
        payload_sha256:
          "9c2b0ff0d2a29d00f817cad596804e460ffb48eaf4a440604e5f81ef92b59b7a",
        approval: "approved-production-xiaoman-creative-profile-candidates",
      },
    },
    {
      ...productionRuntimeOneShotRequest,
      runtime_one_shot: {
        targets: ["xiaoman-creative-profile-candidates-apply"],
        payload_sha256:
          "9c2b0ff0d2a29d00f817cad596804e460ffb48eaf4a440604e5f81ef92b59b7a",
        approval: "approved-production-xiaoman-daily-case-report-auto-publish-backfill",
      },
    },
    {
      ...productionRuntimeOneShotRequest,
      runtime_one_shot: {
        targets: ["qiwe-webhook-ingress-apply"],
        approval: "approved-production-qiwe-webhook-ingress-rollback",
      },
    },
    {
      ...productionRuntimeOneShotRequest,
      runtime_one_shot: {
        targets: ["space-automation-runtime-rollback"],
        approval: "approved-production-qiwe-webhook-ingress-rollback",
      },
    },
    ...[
      {
        targets: ["welcome-card-install"],
        approval: "approved-production-welcome-card-rollback",
      },
      {
        targets: ["welcome-card-rollback"],
        approval: "approved-production-welcome-card-install",
      },
      {
        targets: ["welcome-card-install"],
        approval: "approved-production-welcome-card-install",
        backfill_date: "2026-08-10",
      },
      {
        targets: ["welcome-card-rollback"],
        approval: "approved-production-welcome-card-rollback",
        payload_sha256: "1".repeat(64),
      },
    ].map((runtime_one_shot) => ({
      ...productionRuntimeOneShotRequest,
      runtime_one_shot,
    })),
    {
      ...productionRuntimeOneShotRequest,
      runtime_one_shot: {
        targets: ["unknown-target"],
        approval: "approved-production-erhua-morning-brief-one-shot",
      },
    },
  ]) {
    if (validateRequest(badRequest)) {
      addError(
        "deploy request schema must reject unsafe production runtime one-shot variants"
      );
      break;
    }
  }
}

if (exists("deploy/runner/deploy-result.schema.json")) {
  const resultSchema = JSON.parse(readText("deploy/runner/deploy-result.schema.json"));
  const validateResult = ajv.compile(resultSchema);
  const sampleResult = {
    schema_version: 1,
    request_id: "deploy-20260706T000000Z-0123456789ab",
    environment: "production",
    status: "dry_run_succeeded",
    started_at: "2026-07-06T00:00:00Z",
    finished_at: "2026-07-06T00:01:00Z",
    release_sha: "abcdef0123456789abcdef0123456789abcdef01",
    commit_sha: "0123456789abcdef0123456789abcdef01234567",
    runtime_sha: "0123456789abcdef0123456789abcdef01234567",
    runtime_artifact_profile: "huabaosi-production",
    deploy_bundle_sha: "abcdef0123456789abcdef0123456789abcdef01",
    release_scope: ["deploy-bundle"],
    previous_sha: "0123456789abcdef0123456789abcdef01234567",
    current_target: "/home/ubuntu/qintopia-agent-os-releases/current",
    restart_targets: ["qintopia-system-services"],
    checks: [{ name: "deploy-runner", status: "passed" }],
    rollback: { attempted: false, status: "not_needed" },
    signature: {
      algorithm: "hmac-sha256",
      issuer: "qintopia-deploy-runner",
      key_id: "production",
      signed_at: "2026-07-06T00:01:00Z",
      value: "a".repeat(64),
    },
  };
  if (!validateResult(sampleResult)) {
    addError(
      `deploy/runner/deploy-result.schema.json: sample result failed validation ${JSON.stringify(
        validateResult.errors
      )}`
    );
  }
  const hermesCoreResult = { ...sampleResult };
  for (const key of [
    "release_sha",
    "commit_sha",
    "runtime_sha",
    "runtime_artifact_profile",
    "deploy_bundle_sha",
  ]) {
    delete hermesCoreResult[key];
  }
  hermesCoreResult.status = "rolled_back";
  hermesCoreResult.release_scope = ["hermes-core-release"];
  hermesCoreResult.previous_sha = "";
  hermesCoreResult.current_target = "";
  hermesCoreResult.restart_targets = ["hermes-core"];
  hermesCoreResult.rollback = { attempted: true, status: "succeeded" };
  hermesCoreResult.hermes_core = {
    tag: "v3.0.0",
    commit_sha: "1111111111111111111111111111111111111111",
    source_archive_sha256: "a".repeat(64),
    artifact_identity_sha256: "b".repeat(64),
    artifact_manifest_sha256: "c".repeat(64),
    previous_commit_sha: "2222222222222222222222222222222222222222",
    new_version: null,
    transaction_status: "rolled_back",
  };
  if (!validateResult(hermesCoreResult)) {
    addError(
      `deploy/runner/deploy-result.schema.json: Hermes core result failed validation ${JSON.stringify(
        validateResult.errors
      )}`
    );
  }
  const productionHermesCronApplyResult = {
    ...sampleResult,
    status: "succeeded",
    release_scope: ["production-hermes-cron-apply"],
    checks: [
      { name: "deploy-runner", status: "passed" },
      {
        name: "production-hermes-cron-apply",
        status: "passed",
        detail:
          '{"schema_version":1,"mode":"install","targets":[{"target":"xiaoman-weekly-preview","mode":"install","status":"passed","detail":"mode=install"}]}',
      },
    ],
  };
  if (!validateResult(productionHermesCronApplyResult)) {
    addError(
      `deploy/runner/deploy-result.schema.json: production Hermes cron apply result failed validation ${JSON.stringify(
        validateResult.errors
      )}`
    );
  }
}

if (exists(".github/workflows/deploy-production.yml")) {
  const workflow = YAML.parse(readText(".github/workflows/deploy-production.yml"));
  if (!workflow?.on?.workflow_dispatch) {
    addError(".github/workflows/deploy-production.yml: must use workflow_dispatch");
  }
  if (!workflow?.on?.release?.types?.includes("published")) {
    addError(
      ".github/workflows/deploy-production.yml: must deploy from published GitHub releases"
    );
  }
  const productionJobNames = Object.keys(workflow?.jobs || {}).sort();
  if (
    JSON.stringify(productionJobNames) !==
    JSON.stringify(["build-release-artifacts", "request-deploy"])
  ) {
    addError(
      ".github/workflows/deploy-production.yml: dual-runtime publication must stay within the existing two jobs"
    );
  }
  const runtimeProfileInput =
    workflow?.on?.workflow_dispatch?.inputs?.runtime_artifact_profile;
  const legacyBootstrapInput =
    workflow?.on?.workflow_dispatch?.inputs?.legacy_runner_bootstrap;
  if (
    runtimeProfileInput?.type !== "choice" ||
    runtimeProfileInput?.default !== "huabaosi-production" ||
    JSON.stringify(runtimeProfileInput?.options) !==
      JSON.stringify(["huabaosi-production"])
  ) {
    addError(
      ".github/workflows/deploy-production.yml: primary runtime profile must be fixed to huabaosi-production; QiWe is a companion"
    );
  }
  if (
    legacyBootstrapInput?.type !== "boolean" ||
    legacyBootstrapInput?.default !== false ||
    legacyBootstrapInput?.required !== true
  ) {
    addError(
      ".github/workflows/deploy-production.yml: legacy_runner_bootstrap must be an explicit default-false boolean"
    );
  }
  const job = workflow?.jobs?.["request-deploy"];
  if (
    job?.environment?.name !== "production" ||
    job.environment.deployment !==
      "${{ (github.event_name == 'release' && vars.RELEASE_DEPLOY_DRY_RUN == 'false') || (github.event_name == 'workflow_dispatch' && github.event.inputs.dry_run == 'false') }}" ||
    job.env?.FORMAL_DEPLOYMENT !== job.environment.deployment ||
    job.steps?.find((step) => step.id === "resolve")?.env
      ?.WAIT_FOR_SERVER_DEPLOY_RESULT !==
      "${{ vars.WAIT_FOR_SERVER_DEPLOY_RESULT || 'false' }}"
  ) {
    addError(
      ".github/workflows/deploy-production.yml: request-deploy must use production environment"
    );
  }
  if (job?.permissions?.contents !== "read") {
    addError(
      ".github/workflows/deploy-production.yml: request-deploy must keep contents permission read-only"
    );
  }
  if (job?.permissions?.actions !== "read") {
    addError(
      ".github/workflows/deploy-production.yml: request-deploy must be able to read deploy workflow run logs"
    );
  }
  const buildAssetsJob = workflow?.jobs?.["build-release-artifacts"];
  if (!buildAssetsJob) {
    addError(
      ".github/workflows/deploy-production.yml: must build Release artifacts before production deployment"
    );
  }
  if (buildAssetsJob?.permissions?.contents !== "read") {
    addError(
      ".github/workflows/deploy-production.yml: build-release-artifacts must keep contents permission read-only"
    );
  }
  const requestDeployNeeds = Array.isArray(job?.needs) ? job.needs : [];
  for (const neededJob of ["build-release-artifacts"]) {
    if (!requestDeployNeeds.includes(neededJob)) {
      addError(
        `.github/workflows/deploy-production.yml: request-deploy must depend on ${neededJob}`
      );
    }
  }
  const uploadJobNames = Object.entries(workflow?.jobs || {})
    .filter(([, candidateJob]) => candidateJob?.permissions?.contents === "write")
    .map(([jobName]) => jobName);
  if (uploadJobNames.length !== 0) {
    addError(
      ".github/workflows/deploy-production.yml: production deploy must not require contents: write"
    );
  }
  const workflowText = readText(".github/workflows/deploy-production.yml");
  if (
    job?.if !==
    "${{ always() && (github.ref == 'refs/heads/master' || (github.event_name == 'release' && !github.event.release.prerelease && needs.build-release-artifacts.result == 'success')) }}"
  ) {
    addError(
      ".github/workflows/deploy-production.yml: request-deploy must require built Release artifacts before Release deploy requests"
    );
  }
  if (workflowText.includes("TENCENT_COS_PREFIX")) {
    addError(
      ".github/workflows/deploy-production.yml: deploy request prefix must be fixed to qintopia-agent-os"
    );
  }
  if (workflowText.includes("secrets.") && workflowText.includes("== ''")) {
    addError(
      ".github/workflows/deploy-production.yml: secrets must be validated in shell env, not in if expressions"
    );
  }
  if (hasDangerousInputInterpolationInRun(workflowText)) {
    addError(
      ".github/workflows/deploy-production.yml: workflow_dispatch inputs must not be interpolated directly inside run scripts"
    );
  }
  if (workflowText.includes("notes<<NOTES")) {
    addError(
      ".github/workflows/deploy-production.yml: notes output must not use a fixed delimiter"
    );
  }
  const requestDeployBlock =
    workflowText.split(/\n  request-deploy:/)[1]?.split(/\n  [a-zA-Z0-9_-]+:/)[0] || "";
  if (requestDeployBlock.includes("gh release upload")) {
    addError(
      ".github/workflows/deploy-production.yml: request-deploy must not upload GitHub Release assets with production secrets in scope"
    );
  }
  if (workflowText.includes("gh release upload")) {
    addError(
      ".github/workflows/deploy-production.yml: production deploy must not upload GitHub Release assets"
    );
  }
  if (workflowText.includes("upload-github-release-assets")) {
    addError(
      ".github/workflows/deploy-production.yml: GitHub Release assets must not be part of the production deploy workflow"
    );
  }
  if (workflowText.includes("dist/release-assets")) {
    addError(
      ".github/workflows/deploy-production.yml: production deploy artifacts must use COS, not dist/release-assets"
    );
  }
  if (!requestDeployBlock.includes("path: dist")) {
    addError(
      ".github/workflows/deploy-production.yml: request-deploy must download release build artifacts to dist"
    );
  }
  for (const fragment of [
    "Resolve release or manual deploy inputs",
    "ref: ${{ github.sha }}",
    "release:\n    types:\n      - published",
    "require_single_line()",
    "normalize_boolean()",
    "normalize_csv_allowlist()",
    'if [[ "$GITHUB_EVENT_NAME" == "release" ]]',
    "Deploy Production must be run from refs/heads/master",
    "Pre-releases must not trigger production deployment.",
    "Release tag must point to current origin/master HEAD.",
    "Release-published production deploys must use runtime_artifact_profile=huabaosi-production.",
    'release_scope="$(normalize_csv_allowlist',
    'restart_targets="$(normalize_csv_allowlist',
    'dry_run="$(normalize_boolean "dry_run" "$dry_run")',
    'rollback_on_smoke_failure="$(normalize_boolean',
    "rollback_on_smoke_failure=true",
    "build-release-artifacts:",
    "Download release build artifact",
    "Build release sidecar artifact",
    "Build release QiWe companion artifact",
    "Build release deploy bundle",
    "Upload release sidecar artifact to Tencent COS",
    "Upload release QiWe companion artifact to Tencent COS",
    "Upload release deploy bundle to Tencent COS",
    "Validate deploy artifacts in Tencent COS",
    "QINTOPIA_SIDECAR_ARTIFACT_PROFILE",
    "RUNTIME_SHA",
    "DEPLOY_BUNDLE_SHA",
    "fetch-cos-artifact.sh",
    "node tools/deploy/build-qiwe-production-sidecar-artifact.mjs",
    "qintopia-message-sidecar-qiwe-production-linux-x86_64-gnu",
    "QINTOPIA_SIDECAR_ARTIFACT_PROFILE: huabaosi-production",
    "QINTOPIA_SIDECAR_ARTIFACT_PROFILE: qiwe-production",
    "sidecar-profiles/qiwe-production",
    "runtime_artifact_profile must be huabaosi-production; QiWe is installed as a companion runtime.",
    "Wait for server deploy result",
    "previous_release_tag",
    "verified-release-base.mjs",
    "releases?per_page=",
    "releases_fetched",
    "releases API returned empty/invalid body",
    "git fetch --tags --force origin",
    'git tag -l "v[0-9]*" --sort=-version:refname',
    "repos/${GITHUB_REPOSITORY}/actions/workflows/deploy-production.yml/runs?per_page=30&event=release&status=completed",
    "collect-release-deploy-results.mjs",
    "--max-release-runs 12",
    "validate-legacy-runner-bootstrap.mjs",
    "legacy_runner_bootstrap",
    'huabaosi_feature_contract="current"',
    'huabaosi_feature_contract="legacy-runner-bootstrap"',
    "QINTOPIA_HUABAOSI_PRODUCTION_FEATURE_CONTRACT",
    "QINTOPIA_LEGACY_RUNNER_BOOTSTRAP_RUNTIME_SHA",
    "deploy-results.json",
    "resolve-release-restart-targets.mjs",
    "--deploy-results-file",
    "RELEASE_DEPLOY_RESTART_TARGETS_OVERRIDE",
    'notes_delimiter="deploy_notes_$(uuidgen',
    'echo "notes<<${notes_delimiter}"',
    "create-deploy-request.mjs",
    "upload-deploy-request.sh",
    "wait-deploy-result.sh",
    "git merge-base --is-ancestor",
    "pnpm deploy:runner:check",
    "DEPLOY_COMMIT_SHA",
    "DEPLOY_REQUEST_SIGNING_KEY",
    "DEPLOY_REQUEST_SIGNING_KEY_ID: production",
    "RELEASE_DEPLOY_DRY_RUN: ${{ vars.RELEASE_DEPLOY_DRY_RUN || 'true' }}",
    "TENCENT_COS_SECRET_ID: ${{ secrets.TENCENT_COS_SECRET_ID }}",
    "TENCENT_COS_SECRET_KEY: ${{ secrets.TENCENT_COS_SECRET_KEY }}",
  ]) {
    if (!workflowText.includes(fragment)) {
      addError(`.github/workflows/deploy-production.yml: missing ${fragment}`);
    }
  }
  if (workflowText.includes("git checkout --detach")) {
    addError(
      ".github/workflows/deploy-production.yml: workflow must not execute scripts from an older target SHA"
    );
  }
  for (const forbidden of [
    "gh api --paginate --slurp",
    "actions/workflows/deploy-production.yml/runs?per_page=100",
  ]) {
    if (workflowText.includes(forbidden)) {
      addError(
        `.github/workflows/deploy-production.yml: must not use unbounded deploy run history lookup (${forbidden})`
      );
    }
  }
  if (
    workflowText.includes("TENCENT_COS_SECRET_ID: ${{ env.TENCENT_COS_SECRET_ID }}")
  ) {
    addError(
      ".github/workflows/deploy-production.yml: upload step must receive COS secrets directly from production secrets"
    );
  }
}

if (exists(".github/workflows/rollback-production.yml")) {
  const workflow = YAML.parse(readText(".github/workflows/rollback-production.yml"));
  const workflowText = readText(".github/workflows/rollback-production.yml");
  const job = workflow?.jobs?.["request-rollback"];
  const resolveStep = job?.steps?.find(
    (step) => step?.name === "Resolve rollback target"
  );
  const resolveRun = resolveStep?.run;
  const executableResolveRun =
    typeof resolveRun === "string" ? stripCommentOnlyLines(resolveRun) : "";
  const releaseTagInput = workflow?.on?.workflow_dispatch?.inputs?.release_tag;
  const expectedCurrentReleaseTagInput =
    workflow?.on?.workflow_dispatch?.inputs?.expected_current_release_tag;
  const runtimeArtifactProfileInput =
    workflow?.on?.workflow_dispatch?.inputs?.runtime_artifact_profile;
  const restartTargetsInput = workflow?.on?.workflow_dispatch?.inputs?.restart_targets;
  if (releaseTagInput?.type !== "string" || releaseTagInput?.required !== false) {
    addError(
      ".github/workflows/rollback-production.yml: release_tag must be conditionally required"
    );
  }
  for (const inputName of [
    "previous_commit_sha",
    "previous_runtime_sha",
    "previous_deploy_bundle_sha",
    "previous_release_sha",
    "action_restart_targets_csv",
  ]) {
    const input = workflow?.on?.workflow_dispatch?.inputs?.[inputName];
    if (input?.type !== "string" || input?.required !== false) {
      addError(
        `.github/workflows/rollback-production.yml: ${inputName} must be optional string`
      );
    }
  }
  if (
    expectedCurrentReleaseTagInput?.type !== "string" ||
    expectedCurrentReleaseTagInput?.required !== true
  ) {
    addError(
      ".github/workflows/rollback-production.yml: expected_current_release_tag must be a required string input"
    );
  }
  if (
    releaseTagInput?.default !== undefined ||
    releaseTagInput?.options !== undefined
  ) {
    addError(
      ".github/workflows/rollback-production.yml: release_tag must not hardcode a default or static options"
    );
  }
  if (typeof resolveRun !== "string") {
    addError(
      ".github/workflows/rollback-production.yml: Resolve rollback target step must have a run script"
    );
  }
  if (
    countExactOccurrences(
      executableResolveRun,
      '[[ ! "$INPUT_RELEASE_TAG" =~ ^v[0-9]+\\.[0-9]+\\.[0-9]+$ ]]'
    ) !== 1
  ) {
    addError(
      ".github/workflows/rollback-production.yml: Resolve rollback target must contain exactly one semver release-tag guard"
    );
  }
  if (/v0\.2\.0|b24c3f714b19962c5a7b57a486f7aa18c4ae3e86/.test(workflowText)) {
    addError(
      ".github/workflows/rollback-production.yml: release tags and target SHAs must not be hardcoded"
    );
  }
  if (restartTargetsInput?.type !== "choice") {
    addError(
      ".github/workflows/rollback-production.yml: restart_targets must use a choice input"
    );
  }
  if (runtimeArtifactProfileInput !== undefined) {
    addError(
      ".github/workflows/rollback-production.yml: runtime_artifact_profile must not be a global rollback input"
    );
  }
  if (!restartTargetsInput?.options?.includes("all-hermes-and-system")) {
    addError(
      ".github/workflows/rollback-production.yml: restart_targets must include all-hermes-and-system"
    );
  }
  if (!restartTargetsInput?.options?.includes("hermes-anan")) {
    addError(
      ".github/workflows/rollback-production.yml: hermes-anan target is missing"
    );
  }
  if (job?.environment !== "production") {
    addError(
      ".github/workflows/rollback-production.yml: request-rollback must use production environment"
    );
  }
  if (job?.permissions?.contents !== "read") {
    addError(
      ".github/workflows/rollback-production.yml: request-rollback must keep contents permission read-only"
    );
  }
  if (hasDangerousInputInterpolationInRun(workflowText)) {
    addError(
      ".github/workflows/rollback-production.yml: workflow_dispatch inputs must not be interpolated directly inside run scripts"
    );
  }
  for (const forbidden of ["ssh ", "git checkout --detach", "gh release upload"]) {
    if (workflowText.includes(forbidden)) {
      addError(`.github/workflows/rollback-production.yml: forbidden ${forbidden}`);
    }
  }
  for (const forbidden of [
    "inputs.runtime_artifact_profile",
    "INPUT_RUNTIME_ARTIFACT_PROFILE",
    "normalize_runtime_artifact_profile",
    "huabaosi-production|qiwe-production",
  ]) {
    if (workflowText.includes(forbidden)) {
      addError(
        `.github/workflows/rollback-production.yml: global runtime profile switch is forbidden (${forbidden})`
      );
    }
  }
  for (const fragment of [
    "workflow_dispatch:",
    "type: string",
    "type: choice",
    "Resolve rollback target",
    'gh api "repos/${GITHUB_REPOSITORY}/releases/tags/${INPUT_RELEASE_TAG}"',
    "Rollback target must be a published non-prerelease GitHub Release.",
    'release_tag_name" != "$INPUT_RELEASE_TAG"',
    "git merge-base --is-ancestor",
    "Rollback target must be reachable from origin/master.",
    'runtime_artifact_profile="huabaosi-production"',
    "runtime-artifact-profile=${runtime_artifact_profile}",
    "Validate rollback artifacts in Tencent COS",
    "fetch-cos-artifact.sh",
    "QINTOPIA_SIDECAR_ARTIFACT_PROFILE=huabaosi-production",
    "QINTOPIA_SIDECAR_ARTIFACT_PROFILE=qiwe-production",
    "${temp_dir}/sidecar-profiles/qiwe-production",
    "ROLLBACK_TARGET_SHA",
    "expected-current-sha=${expected_current_sha}",
    "QINTOPIA_SIDECAR_ARTIFACT_PROFILE",
    "DEPLOY_RUNTIME_ARTIFACT_PROFILE",
    "DEPLOY_RELEASE_SCOPE: ${{ steps.resolve.outputs.release-scope }}",
    "release_tag and mixed exact-previous inputs are mutually exclusive.",
    "mixed mode requires all four SHAs and the action target CSV.",
    "normalize_action_targets",
    "ROLLBACK_RUNTIME_SHA",
    "ROLLBACK_BUNDLE_SHA",
    "DEPLOY_ROLLBACK_ON_SMOKE_FAILURE: true",
    "DEPLOY_ROLLBACK_EXPECTED_CURRENT_SHA",
    "DEPLOY_ROLLBACK_EXPECTED_PREVIOUS_SHA",
    "create-deploy-request.mjs",
    "upload-deploy-request.sh",
    "wait-deploy-result.sh",
    "DEPLOY_REQUEST_SIGNING_KEY",
    "DEPLOY_REQUEST_SIGNING_KEY_ID: production",
    "environment: production",
    "qintopia-agent-os-rollback-request",
  ]) {
    if (!workflowText.includes(fragment)) {
      addError(`.github/workflows/rollback-production.yml: missing ${fragment}`);
    }
  }
  const waitStep = job?.steps?.find(
    (step) => step?.name === "Wait for server rollback result"
  );
  if (!waitStep || waitStep.if !== undefined) {
    addError(
      ".github/workflows/rollback-production.yml: signed server rollback result wait must be mandatory"
    );
  }
  if (
    waitStep?.env?.DEPLOY_REQUEST_SIGNING_KEY !==
      "${{ secrets.DEPLOY_REQUEST_SIGNING_KEY }}" ||
    waitStep?.env?.DEPLOY_REQUEST_SIGNING_KEY_ID !== "production"
  ) {
    addError(
      ".github/workflows/rollback-production.yml: server rollback result wait must verify the fixed result signature"
    );
  }
  if (workflowText.includes("WAIT_FOR_SERVER_DEPLOY_RESULT")) {
    addError(
      ".github/workflows/rollback-production.yml: must not permit server result wait opt-out"
    );
  }

  const rollbackStepNames = (job?.steps ?? []).map((step) => step?.name);
  const resolveIndex = rollbackStepNames.indexOf("Resolve rollback target");
  const secretCheckIndex = rollbackStepNames.indexOf(
    "Validate Tencent COS upload configuration"
  );
  const artifactCheckIndex = rollbackStepNames.indexOf(
    "Validate rollback artifacts in Tencent COS"
  );
  const requestIndex = rollbackStepNames.indexOf("Create rollback deploy request");
  if (
    resolveIndex < 0 ||
    secretCheckIndex <= resolveIndex ||
    artifactCheckIndex <= secretCheckIndex ||
    requestIndex <= artifactCheckIndex
  ) {
    addError(
      ".github/workflows/rollback-production.yml: release and all COS artifact validation must precede request creation"
    );
  }
  for (const [fragment, expectedCount] of [
    ["fetch-cos-artifact.sh", 3],
    ["--artifact-type sidecar", 2],
    ["--artifact-type deploy-bundle", 1],
    ["QINTOPIA_SIDECAR_ARTIFACT_PROFILE=huabaosi-production", 1],
    ["QINTOPIA_SIDECAR_ARTIFACT_PROFILE=qiwe-production", 1],
  ]) {
    if (countExactOccurrences(workflowText, fragment) !== expectedCount) {
      addError(
        `.github/workflows/rollback-production.yml: expected ${expectedCount} occurrence(s) of ${fragment}`
      );
    }
  }
}

if (exists(".github/workflows/activate-production-timers.yml")) {
  const workflow = YAML.parse(
    readText(".github/workflows/activate-production-timers.yml")
  );
  const workflowText = readText(".github/workflows/activate-production-timers.yml");
  const job = workflow?.jobs?.["request-activation"];
  const activationTargetsInput =
    workflow?.on?.workflow_dispatch?.inputs?.activation_targets;
  const releaseShaInput = workflow?.on?.workflow_dispatch?.inputs?.release_sha;

  if (!workflow?.on?.workflow_dispatch) {
    addError(
      ".github/workflows/activate-production-timers.yml: must use workflow_dispatch"
    );
  }
  if (workflow?.concurrency?.group !== "production-deploy") {
    addError(
      ".github/workflows/activate-production-timers.yml: must share production-deploy concurrency"
    );
  }
  if (job?.environment !== "production") {
    addError(
      ".github/workflows/activate-production-timers.yml: request-activation must use production environment"
    );
  }
  if (job?.permissions?.contents !== "read") {
    addError(
      ".github/workflows/activate-production-timers.yml: request-activation must keep contents permission read-only"
    );
  }
  if (releaseShaInput?.required !== true || releaseShaInput?.type !== "string") {
    addError(
      ".github/workflows/activate-production-timers.yml: release_sha must be a required string input"
    );
  }
  if (
    activationTargetsInput?.default !==
    "erhua-morning-brief,xiaoman-weekly-recruitment,xiaoman-weekly-plan-confirmation,xiaoman-weekly-preview"
  ) {
    addError(
      ".github/workflows/activate-production-timers.yml: default activation targets must stay limited to Erhua and Xiaoman weekly loop timers"
    );
  }
  const waitStep = job?.steps?.find(
    (step) => step?.name === "Wait for server activation result"
  );
  if (!waitStep || waitStep.if !== undefined) {
    addError(
      ".github/workflows/activate-production-timers.yml: signed server activation result wait must be mandatory"
    );
  }
  if (
    waitStep?.env?.DEPLOY_REQUEST_SIGNING_KEY !==
      "${{ secrets.DEPLOY_REQUEST_SIGNING_KEY }}" ||
    waitStep?.env?.DEPLOY_REQUEST_SIGNING_KEY_ID !== "production"
  ) {
    addError(
      ".github/workflows/activate-production-timers.yml: server activation result wait must verify the fixed result signature"
    );
  }
  if (workflowText.includes("WAIT_FOR_SERVER_DEPLOY_RESULT")) {
    addError(
      ".github/workflows/activate-production-timers.yml: must not permit server result wait opt-out"
    );
  }
  const uploadJobNames = Object.entries(workflow?.jobs || {})
    .filter(([, candidateJob]) => candidateJob?.permissions?.contents === "write")
    .map(([jobName]) => jobName);
  if (uploadJobNames.length !== 0) {
    addError(
      ".github/workflows/activate-production-timers.yml: timer activation must not require contents: write"
    );
  }
  if (hasDangerousInputInterpolationInRun(workflowText)) {
    addError(
      ".github/workflows/activate-production-timers.yml: workflow_dispatch inputs must not be interpolated directly inside run scripts"
    );
  }
  for (const forbidden of ["ssh ", "bash -c", "eval ", "gh release upload"]) {
    if (workflowText.includes(forbidden)) {
      addError(
        `.github/workflows/activate-production-timers.yml: forbidden ${forbidden}`
      );
    }
  }
  for (const fragment of [
    "Activate Production Timers",
    "ref: master",
    "require_single_line()",
    "normalize_csv_allowlist()",
    "release_sha must be a lowercase 40-character git SHA.",
    "git merge-base --is-ancestor",
    "erhua-morning-brief,xiaoman-weekly-recruitment,xiaoman-weekly-plan-confirmation,xiaoman-weekly-preview,xiaoman-daily-case-report-auto-publish,space-automation-runtime",
    "space-automation-runtime",
    "space-automation-runtime must be the sole activation target when selected.",
    "pnpm deploy:runner:check",
    "DEPLOY_RELEASE_SCOPE: production-activation",
    "DEPLOY_RESTART_TARGETS: qintopia-system-services",
    'DEPLOY_DRY_RUN: "false"',
    'DEPLOY_ROLLBACK_ON_SMOKE_FAILURE: "false"',
    "DEPLOY_ACTIVATION_TARGETS",
    "DEPLOY_REQUEST_SIGNING_KEY",
    "DEPLOY_REQUEST_SIGNING_KEY_ID: production",
    "create-deploy-request.mjs",
    "upload-deploy-request.sh",
    "wait-deploy-result.sh",
  ]) {
    if (!workflowText.includes(fragment)) {
      addError(`.github/workflows/activate-production-timers.yml: missing ${fragment}`);
    }
  }
}

if (exists(".github/workflows/observe-production-runtime.yml")) {
  const workflow = YAML.parse(
    readText(".github/workflows/observe-production-runtime.yml")
  );
  const workflowText = readText(".github/workflows/observe-production-runtime.yml");
  const job = workflow?.jobs?.["request-observation"];
  const observationTargetsInput =
    workflow?.on?.workflow_dispatch?.inputs?.observation_targets;
  const releaseShaInput = workflow?.on?.workflow_dispatch?.inputs?.release_sha;

  if (!workflow?.on?.workflow_dispatch) {
    addError(
      ".github/workflows/observe-production-runtime.yml: must use workflow_dispatch"
    );
  }
  if (workflow?.concurrency?.group !== "production-deploy") {
    addError(
      ".github/workflows/observe-production-runtime.yml: must share production-deploy concurrency"
    );
  }
  if (job?.environment !== "production") {
    addError(
      ".github/workflows/observe-production-runtime.yml: request-observation must use production environment"
    );
  }
  if (job?.permissions?.contents !== "read") {
    addError(
      ".github/workflows/observe-production-runtime.yml: request-observation must keep contents permission read-only"
    );
  }
  if (releaseShaInput?.required !== true || releaseShaInput?.type !== "string") {
    addError(
      ".github/workflows/observe-production-runtime.yml: release_sha must be a required string input"
    );
  }
  if (
    observationTargetsInput?.default !==
    "qiwe-image-send,xiaoman-daily-case-report-auto-publish"
  ) {
    addError(
      ".github/workflows/observe-production-runtime.yml: default observation targets must stay limited to QiWe image-send and Xiaoman daily report"
    );
  }
  const waitStep = job?.steps?.find(
    (step) => step?.name === "Wait for server observation result"
  );
  if (!waitStep || waitStep.if !== undefined) {
    addError(
      ".github/workflows/observe-production-runtime.yml: signed server observation result wait must be mandatory"
    );
  }
  if (
    waitStep?.env?.DEPLOY_REQUEST_SIGNING_KEY !==
      "${{ secrets.DEPLOY_REQUEST_SIGNING_KEY }}" ||
    waitStep?.env?.DEPLOY_REQUEST_SIGNING_KEY_ID !== "production"
  ) {
    addError(
      ".github/workflows/observe-production-runtime.yml: server observation result wait must verify the fixed result signature"
    );
  }
  if (workflowText.includes("WAIT_FOR_SERVER_DEPLOY_RESULT")) {
    addError(
      ".github/workflows/observe-production-runtime.yml: must not permit server result wait opt-out"
    );
  }
  const uploadJobNames = Object.entries(workflow?.jobs || {})
    .filter(([, candidateJob]) => candidateJob?.permissions?.contents === "write")
    .map(([jobName]) => jobName);
  if (uploadJobNames.length !== 0) {
    addError(
      ".github/workflows/observe-production-runtime.yml: observation must not require contents: write"
    );
  }
  if (hasDangerousInputInterpolationInRun(workflowText)) {
    addError(
      ".github/workflows/observe-production-runtime.yml: workflow_dispatch inputs must not be interpolated directly inside run scripts"
    );
  }
  for (const forbidden of ["ssh ", "bash -c", "eval ", "gh release upload"]) {
    if (workflowText.includes(forbidden)) {
      addError(
        `.github/workflows/observe-production-runtime.yml: forbidden ${forbidden}`
      );
    }
  }
  for (const fragment of [
    "Observe Production Runtime",
    "ref: master",
    "require_single_line()",
    "normalize_csv_allowlist()",
    "release_sha must be a lowercase 40-character git SHA.",
    "git merge-base --is-ancestor",
    "qiwe-image-send,xiaoman-daily-case-report-auto-publish",
    "space-automation-runtime",
    "hermes-cron-snapshot",
    "hermes-cron-live-parity",
    "erhua-morning-brief-worker-run",
    "pnpm deploy:runner:check",
    "DEPLOY_RELEASE_SCOPE: production-observation",
    "DEPLOY_RESTART_TARGETS: qintopia-system-services",
    'DEPLOY_DRY_RUN: "false"',
    'DEPLOY_ROLLBACK_ON_SMOKE_FAILURE: "false"',
    "DEPLOY_OBSERVATION_TARGETS",
    "DEPLOY_REQUEST_SIGNING_KEY",
    "DEPLOY_REQUEST_SIGNING_KEY_ID: production",
    "create-deploy-request.mjs",
    "upload-deploy-request.sh",
    "wait-deploy-result.sh",
  ]) {
    if (!workflowText.includes(fragment)) {
      addError(`.github/workflows/observe-production-runtime.yml: missing ${fragment}`);
    }
  }
}

if (exists(".github/workflows/apply-production-hermes-crons.yml")) {
  const workflow = YAML.parse(
    readText(".github/workflows/apply-production-hermes-crons.yml")
  );
  const workflowText = readText(".github/workflows/apply-production-hermes-crons.yml");
  const job = workflow?.jobs?.["request-hermes-cron-apply"];
  const targetsInput =
    workflow?.on?.workflow_dispatch?.inputs?.hermes_cron_apply_targets;
  const modeInput = workflow?.on?.workflow_dispatch?.inputs?.apply_mode;
  const releaseShaInput = workflow?.on?.workflow_dispatch?.inputs?.release_sha;

  if (!workflow?.on?.workflow_dispatch) {
    addError(
      ".github/workflows/apply-production-hermes-crons.yml: must use workflow_dispatch"
    );
  }
  if (workflow?.concurrency?.group !== "production-deploy") {
    addError(
      ".github/workflows/apply-production-hermes-crons.yml: must share production-deploy concurrency"
    );
  }
  if (job?.environment !== "production") {
    addError(
      ".github/workflows/apply-production-hermes-crons.yml: request-hermes-cron-apply must use production environment"
    );
  }
  if (job?.permissions?.contents !== "read") {
    addError(
      ".github/workflows/apply-production-hermes-crons.yml: request-hermes-cron-apply must keep contents permission read-only"
    );
  }
  if (releaseShaInput?.required !== true || releaseShaInput?.type !== "string") {
    addError(
      ".github/workflows/apply-production-hermes-crons.yml: release_sha must be a required string input"
    );
  }
  if (
    modeInput?.required !== true ||
    modeInput?.type !== "choice" ||
    modeInput?.default !== "install"
  ) {
    addError(
      ".github/workflows/apply-production-hermes-crons.yml: apply_mode must be a required install-default choice"
    );
  }
  const modeOptions = modeInput?.options || [];
  for (const expectedMode of ["install", "enable"]) {
    if (!modeOptions.includes(expectedMode)) {
      addError(
        `.github/workflows/apply-production-hermes-crons.yml: missing mode option ${expectedMode}`
      );
    }
  }
  if (
    targetsInput?.default !==
    "erhua-morning-brief,erhua-activity-recruitment,xiaoman-daily-case-report,xiaoman-weekly-recruitment,xiaoman-weekly-plan-confirmation,xiaoman-weekly-preview"
  ) {
    addError(
      ".github/workflows/apply-production-hermes-crons.yml: default targets must stay limited to the reviewed Hermes cron jobs"
    );
  }
  const uploadJobNames = Object.entries(workflow?.jobs || {})
    .filter(([, candidateJob]) => candidateJob?.permissions?.contents === "write")
    .map(([jobName]) => jobName);
  if (uploadJobNames.length !== 0) {
    addError(
      ".github/workflows/apply-production-hermes-crons.yml: Hermes cron apply must not require contents: write"
    );
  }
  if (hasDangerousInputInterpolationInRun(workflowText)) {
    addError(
      ".github/workflows/apply-production-hermes-crons.yml: workflow_dispatch inputs must not be interpolated directly inside run scripts"
    );
  }
  for (const forbidden of ["ssh ", "bash -c", "eval ", "gh release upload"]) {
    if (workflowText.includes(forbidden)) {
      addError(
        `.github/workflows/apply-production-hermes-crons.yml: forbidden ${forbidden}`
      );
    }
  }
  for (const fragment of [
    "Apply Production Hermes Crons",
    "ref: master",
    "require_single_line()",
    "normalize_csv_allowlist()",
    "release_sha must be a lowercase 40-character git SHA.",
    "git merge-base --is-ancestor",
    "apply_mode must be install or enable.",
    "erhua-morning-brief,erhua-activity-recruitment,xiaoman-daily-case-report,xiaoman-weekly-recruitment,xiaoman-weekly-plan-confirmation,xiaoman-weekly-preview",
    "pnpm deploy:runner:check",
    "DEPLOY_RELEASE_SCOPE: production-hermes-cron-apply",
    "DEPLOY_RESTART_TARGETS: qintopia-system-services",
    'DEPLOY_DRY_RUN: "false"',
    'DEPLOY_ROLLBACK_ON_SMOKE_FAILURE: "false"',
    "DEPLOY_HERMES_CRON_APPLY_TARGETS",
    "DEPLOY_HERMES_CRON_APPLY_MODE",
    "DEPLOY_REQUEST_SIGNING_KEY",
    "DEPLOY_REQUEST_SIGNING_KEY_ID: production",
    "create-deploy-request.mjs",
    "upload-deploy-request.sh",
    "wait-deploy-result.sh",
    "WAIT_FOR_SERVER_DEPLOY_RESULT",
  ]) {
    if (!workflowText.includes(fragment)) {
      addError(
        `.github/workflows/apply-production-hermes-crons.yml: missing ${fragment}`
      );
    }
  }
}

if (exists(".github/workflows/retire-production-legacy-crons.yml")) {
  const workflow = YAML.parse(
    readText(".github/workflows/retire-production-legacy-crons.yml")
  );
  const workflowText = readText(".github/workflows/retire-production-legacy-crons.yml");
  const job = workflow?.jobs?.["request-retirement"];
  const targetsInput =
    workflow?.on?.workflow_dispatch?.inputs?.legacy_cron_retirement_targets;
  const releaseShaInput = workflow?.on?.workflow_dispatch?.inputs?.release_sha;

  if (!workflow?.on?.workflow_dispatch) {
    addError(
      ".github/workflows/retire-production-legacy-crons.yml: must use workflow_dispatch"
    );
  }
  if (workflow?.concurrency?.group !== "production-deploy") {
    addError(
      ".github/workflows/retire-production-legacy-crons.yml: must share production-deploy concurrency"
    );
  }
  if (job?.environment !== "production") {
    addError(
      ".github/workflows/retire-production-legacy-crons.yml: request-retirement must use production environment"
    );
  }
  if (job?.permissions?.contents !== "read") {
    addError(
      ".github/workflows/retire-production-legacy-crons.yml: request-retirement must keep contents permission read-only"
    );
  }
  if (releaseShaInput?.required !== true || releaseShaInput?.type !== "string") {
    addError(
      ".github/workflows/retire-production-legacy-crons.yml: release_sha must be a required string input"
    );
  }
  if (targetsInput?.default !== "erhua-legacy-cron,xiaoman-legacy-cron") {
    addError(
      ".github/workflows/retire-production-legacy-crons.yml: default targets must stay limited to Erhua and Xiaoman legacy crons"
    );
  }
  const uploadJobNames = Object.entries(workflow?.jobs || {})
    .filter(([, candidateJob]) => candidateJob?.permissions?.contents === "write")
    .map(([jobName]) => jobName);
  if (uploadJobNames.length !== 0) {
    addError(
      ".github/workflows/retire-production-legacy-crons.yml: legacy cron retirement must not require contents: write"
    );
  }
  if (hasDangerousInputInterpolationInRun(workflowText)) {
    addError(
      ".github/workflows/retire-production-legacy-crons.yml: workflow_dispatch inputs must not be interpolated directly inside run scripts"
    );
  }
  for (const forbidden of ["ssh ", "bash -c", "eval ", "gh release upload"]) {
    if (workflowText.includes(forbidden)) {
      addError(
        `.github/workflows/retire-production-legacy-crons.yml: forbidden ${forbidden}`
      );
    }
  }
  for (const fragment of [
    "Retire Production Legacy Crons",
    "ref: master",
    "require_single_line()",
    "normalize_csv_allowlist()",
    "release_sha must be a lowercase 40-character git SHA.",
    "git merge-base --is-ancestor",
    "erhua-legacy-cron,xiaoman-legacy-cron",
    "pnpm deploy:runner:check",
    "DEPLOY_RELEASE_SCOPE: production-legacy-cron-retirement",
    "DEPLOY_RESTART_TARGETS: qintopia-system-services",
    'DEPLOY_DRY_RUN: "false"',
    'DEPLOY_ROLLBACK_ON_SMOKE_FAILURE: "false"',
    "DEPLOY_LEGACY_CRON_RETIREMENT_TARGETS",
    "DEPLOY_REQUEST_SIGNING_KEY",
    "DEPLOY_REQUEST_SIGNING_KEY_ID: production",
    "create-deploy-request.mjs",
    "upload-deploy-request.sh",
    "wait-deploy-result.sh",
    "WAIT_FOR_SERVER_DEPLOY_RESULT",
  ]) {
    if (!workflowText.includes(fragment)) {
      addError(
        `.github/workflows/retire-production-legacy-crons.yml: missing ${fragment}`
      );
    }
  }
}

if (exists(".github/workflows/run-production-runtime-one-shot.yml")) {
  const workflow = YAML.parse(
    readText(".github/workflows/run-production-runtime-one-shot.yml")
  );
  const workflowText = readText(
    ".github/workflows/run-production-runtime-one-shot.yml"
  );
  const job = workflow?.jobs?.["request-runtime-one-shot"];
  const targetInput = workflow?.on?.workflow_dispatch?.inputs?.runtime_one_shot_target;
  const releaseShaInput = workflow?.on?.workflow_dispatch?.inputs?.release_sha;
  const payloadSha256Input = workflow?.on?.workflow_dispatch?.inputs?.payload_sha256;
  const approvalInput = workflow?.on?.workflow_dispatch?.inputs?.approval;

  if (!workflow?.on?.workflow_dispatch) {
    addError(
      ".github/workflows/run-production-runtime-one-shot.yml: must use workflow_dispatch"
    );
  }
  if (workflow?.concurrency?.group !== "production-deploy") {
    addError(
      ".github/workflows/run-production-runtime-one-shot.yml: must share production-deploy concurrency"
    );
  }
  if (job?.environment !== "production") {
    addError(
      ".github/workflows/run-production-runtime-one-shot.yml: request-runtime-one-shot must use production environment"
    );
  }
  if (job?.permissions?.contents !== "read") {
    addError(
      ".github/workflows/run-production-runtime-one-shot.yml: request-runtime-one-shot must keep contents permission read-only"
    );
  }
  if (releaseShaInput?.required !== true || releaseShaInput?.type !== "string") {
    addError(
      ".github/workflows/run-production-runtime-one-shot.yml: release_sha must be a required string input"
    );
  }
  if (approvalInput?.required !== true || approvalInput?.type !== "string") {
    addError(
      ".github/workflows/run-production-runtime-one-shot.yml: approval must be a required string input"
    );
  }
  if (payloadSha256Input?.required !== false || payloadSha256Input?.type !== "string") {
    addError(
      ".github/workflows/run-production-runtime-one-shot.yml: payload_sha256 must be an optional string input"
    );
  }
  if (targetInput?.default !== "xiaoman-daily-case-report-auto-publish-backfill") {
    addError(
      ".github/workflows/run-production-runtime-one-shot.yml: default target must stay limited to Xiaoman daily report backfill"
    );
  }
  const targetOptions = targetInput?.options || [];
  for (const expectedTarget of [
    "xiaoman-daily-case-report-auto-publish-backfill",
    "xiaoman-daily-case-report-approval-repair",
    "xiaoman-daily-case-report-read-through-repair",
    "xiaoman-daily-case-report-chat-id-repair",
    "xiaoman-daily-case-report-target-group-id-repair",
    "xiaoman-daily-case-report-storage-backend-repair",
    "xiaoman-creative-profile-candidates-apply",
    "erhua-morning-brief",
    "hermes-cron-snapshot-install",
    "qiwe-image-send-intro-text-enable",
    "qiwe-webhook-ingress-apply",
    "qiwe-webhook-ingress-rollback",
    "space-automation-runtime-rollback",
    "welcome-card-install",
    "welcome-card-rollback",
  ]) {
    if (!targetOptions.includes(expectedTarget)) {
      addError(
        `.github/workflows/run-production-runtime-one-shot.yml: missing target option ${expectedTarget}`
      );
    }
  }
  const waitStep = job?.steps?.find(
    (step) => step?.name === "Wait for server runtime one-shot result"
  );
  if (!waitStep || waitStep.if !== undefined) {
    addError(
      ".github/workflows/run-production-runtime-one-shot.yml: signed server runtime one-shot result wait must be mandatory"
    );
  }
  if (
    waitStep?.env?.DEPLOY_REQUEST_SIGNING_KEY !==
      "${{ secrets.DEPLOY_REQUEST_SIGNING_KEY }}" ||
    waitStep?.env?.DEPLOY_REQUEST_SIGNING_KEY_ID !== "production"
  ) {
    addError(
      ".github/workflows/run-production-runtime-one-shot.yml: server runtime one-shot result wait must verify the fixed result signature"
    );
  }
  if (workflowText.includes("WAIT_FOR_SERVER_DEPLOY_RESULT")) {
    addError(
      ".github/workflows/run-production-runtime-one-shot.yml: must not permit server result wait opt-out"
    );
  }
  const uploadJobNames = Object.entries(workflow?.jobs || {})
    .filter(([, candidateJob]) => candidateJob?.permissions?.contents === "write")
    .map(([jobName]) => jobName);
  if (uploadJobNames.length !== 0) {
    addError(
      ".github/workflows/run-production-runtime-one-shot.yml: runtime one-shot must not require contents: write"
    );
  }
  if (hasDangerousInputInterpolationInRun(workflowText)) {
    addError(
      ".github/workflows/run-production-runtime-one-shot.yml: workflow_dispatch inputs must not be interpolated directly inside run scripts"
    );
  }
  for (const forbidden of ["ssh ", "bash -c", "eval ", "gh release upload"]) {
    if (workflowText.includes(forbidden)) {
      addError(
        `.github/workflows/run-production-runtime-one-shot.yml: forbidden ${forbidden}`
      );
    }
  }
  for (const fragment of [
    "Run Production Runtime One-Shot",
    "ref: master",
    "require_single_line()",
    "require_allowed_value()",
    "release_sha must be a lowercase 40-character git SHA.",
    "git merge-base --is-ancestor",
    "xiaoman-daily-case-report-auto-publish-backfill,xiaoman-daily-case-report-approval-repair,xiaoman-daily-case-report-read-through-repair,xiaoman-daily-case-report-chat-id-repair,xiaoman-daily-case-report-target-group-id-repair,xiaoman-daily-case-report-storage-backend-repair,xiaoman-creative-profile-candidates-apply,erhua-morning-brief,hermes-cron-snapshot-install,qiwe-image-send-intro-text-enable,qiwe-webhook-ingress-apply,qiwe-webhook-ingress-rollback,space-automation-runtime-rollback,welcome-card-install,welcome-card-rollback",
    "approved-production-xiaoman-daily-case-report-auto-publish-backfill",
    "approved-production-xiaoman-daily-case-report-config-v1",
    "approved-production-xiaoman-creative-profile-candidates",
    "approved-production-erhua-morning-brief-one-shot",
    "approved-production-hermes-cron-snapshot",
    "approved-production-qiwe-webhook-ingress-apply",
    "approved-production-qiwe-webhook-ingress-rollback",
    "approved-production-space-automation-runtime-rollback",
    "payload_sha256 must be a lowercase 64-character SHA-256 for Xiaoman creative-profile candidates apply.",
    "pnpm deploy:runner:check",
    "DEPLOY_RELEASE_SCOPE: production-runtime-one-shot",
    "DEPLOY_RESTART_TARGETS: qintopia-system-services",
    'DEPLOY_DRY_RUN: "false"',
    'DEPLOY_ROLLBACK_ON_SMOKE_FAILURE: "false"',
    "DEPLOY_RUNTIME_ONE_SHOT_TARGETS",
    "DEPLOY_RUNTIME_ONE_SHOT_BACKFILL_DATE",
    "DEPLOY_RUNTIME_ONE_SHOT_PAYLOAD_SHA256",
    "DEPLOY_RUNTIME_ONE_SHOT_APPROVAL",
    "DEPLOY_REQUEST_SIGNING_KEY",
    "DEPLOY_REQUEST_SIGNING_KEY_ID: production",
    "create-deploy-request.mjs",
    "upload-deploy-request.sh",
    "wait-deploy-result.sh",
  ]) {
    if (!workflowText.includes(fragment)) {
      addError(
        `.github/workflows/run-production-runtime-one-shot.yml: missing ${fragment}`
      );
    }
  }
}

const runnerText = exists("deploy/runner/qintopia-agent-os-deploy-runner")
  ? readText("deploy/runner/qintopia-agent-os-deploy-runner")
  : "";
for (const forbidden of ["eval ", 'bash -c "$', "ssh ", "git fetch", "git checkout"]) {
  if (runnerText.includes(forbidden)) {
    addError(
      `deploy/runner/qintopia-agent-os-deploy-runner: forbidden fragment ${forbidden}`
    );
  }
}
if (runnerText.includes("${dry_run:+--dry-run}")) {
  addError(
    "deploy/runner/qintopia-agent-os-deploy-runner: dry-run flag must be conditional on dry_run == true"
  );
}
if (!runnerText.includes('if [[ "$dry_run" == "true" ]]')) {
  addError(
    "deploy/runner/qintopia-agent-os-deploy-runner: must explicitly guard dry-run promotion"
  );
}
for (const fragment of [
  "validate_request",
  "hmac.new",
  "signing_envelope",
  "signature verification failed",
  "DEPLOY_REQUEST_SIGNING_KEY is required",
  "DEPLOY_REQUEST_SIGNING_KEY_ID",
  "signature key_id mismatch",
  "request is expired",
  "request is stale",
  "request TTL exceeds 60 minutes",
  "created_at is too far in the future",
  "signature.signed_at must be within 5 minutes of created_at",
  "signature.signed_at is too far in the future",
  "signature is stale",
  "ordinary release promotion requires rollback_on_smoke_failure=true",
  "release rollback target is not the server's exact previous release",
  "current release manifest does not persist the requested previous lineage",
  "repository mismatch",
  "cos.prefix must be qintopia-agent-os",
  "deploy-requests/production/requests",
  "cos.bucket does not match runner environment",
  'if [[ -e "${RELEASE_ROOT}/previous" || -L "${RELEASE_ROOT}/previous" ]]',
  'if [[ -e "${RELEASE_ROOT}/current" || -L "${RELEASE_ROOT}/current" ]]',
  'previous_sha="${previous_target##*/}"',
  "promoted_current=true",
  "release_lineage_changed=true",
  "restore_original_previous_pointer",
  'RUNNER_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"',
  '"${RUNNER_DIR}/promote-release.sh"',
  'release_installer="${RELEASE_ROOT}/${release_sha}/deploy/runner/install-release-systemd-units.sh"',
  '"$release_installer"',
  'release_smoke="${RELEASE_ROOT}/${release_sha}/deploy/runner/smoke-release.sh"',
  'run_with_safe_failure_capture "$release_smoke"',
  "marker_rejected",
  '"${RUNNER_DIR}/quiesce-space-automation-runtime.sh"',
  '"${RUNNER_DIR}/rollback-release.sh"',
  'deploy_stage="install-release-systemd-units"',
  'deploy_stage="quiesce-space-automation-runtime"',
  'deploy_stage="smoke-release"',
  '"failure_stage": deploy_failure_stage',
  '"exit_status": int(deploy_failure_status or "0")',
  '"safe_failure"',
  "run_promotion\n  status=$?",
  'deploy_failure_stage="$deploy_stage"',
  'deploy_failure_status="$status"',
  'if [[ "$promoted_current" == "true"',
  "refresh_promoted_current",
  '--expected-current-sha "$release_sha"',
  '--expected-previous-sha "$original_current_sha"',
  "rollback_args+=(--restore-previous-absent)",
  "rollback failed",
  "rollback succeeded",
  "hermes-profile-erhua requires exactly hermes-erhua",
  "production-activation must be the only release scope",
  "production-activation requires exactly qintopia-system-services",
  "production-activation requires rollback_on_smoke_failure=false",
  "space-automation-runtime must be the sole activation target when selected",
  "activation metadata is only allowed for production-activation",
  "production-observation must be the only release scope",
  "production-observation requires exactly qintopia-system-services",
  "production-observation requires rollback_on_smoke_failure=false",
  "observation metadata is only allowed for production-observation",
  "production-hermes-cron-apply must be the only release scope",
  "production-hermes-cron-apply requires exactly qintopia-system-services",
  "production-hermes-cron-apply requires rollback_on_smoke_failure=false",
  "hermes_cron_apply metadata is only allowed for production-hermes-cron-apply",
  "production-legacy-cron-retirement must be the only release scope",
  "production-legacy-cron-retirement requires exactly qintopia-system-services",
  "production-legacy-cron-retirement requires rollback_on_smoke_failure=false",
  "legacy_cron_retirement metadata is only allowed for production-legacy-cron-retirement",
  "production-runtime-one-shot must be the only release scope",
  "production-runtime-one-shot requires exactly qintopia-system-services",
  "production-runtime-one-shot requires rollback_on_smoke_failure=false",
  "runtime_one_shot metadata is only allowed for production-runtime-one-shot",
  "validate_current_activation_release",
  "validate_current_observation_release",
  "validate_current_hermes_cron_apply_release",
  "validate_current_retirement_release",
  "validate_current_runtime_one_shot_release",
  "observe_erhua_legacy_cron",
  "observe_xiaoman_legacy_cron",
  "observe_enabled_erhua_morning_brief_timer_for_one_shot",
  "run_production_activation",
  "run_production_observation",
  "run_production_hermes_cron_apply",
  "run_production_legacy_cron_retirement",
  "run_production_runtime_one_shot",
  "production-timer-activation",
  "production-observation",
  "production-hermes-cron-apply",
  "production-legacy-cron-retirement",
  "production-runtime-one-shot",
  "runtime_one_shot.backfill_date",
  "qiwe-webhook-ingress-production.sh",
  "approved-production-qiwe-webhook-ingress-apply",
  "approved-production-qiwe-webhook-ingress-rollback",
  "approved-production-space-automation-runtime",
  "approved-production-space-automation-runtime-rollback",
  "approved-production-welcome-card-install",
  "approved-production-welcome-card-rollback",
  "activate-erhua-morning-brief-production.sh",
  "erhua-morning-brief-one-shot-production.sh",
  "retire-erhua-legacy-cron-production.sh",
  "retire-xiaoman-legacy-cron-production.sh",
  "activate-xiaoman-weekly-recruitment-production.sh",
  "activate-xiaoman-weekly-plan-confirmation-production.sh",
  "activate-xiaoman-weekly-preview-production.sh",
  "xiaoman-daily-case-report-auto-publish-backfill.sh",
  "repair-xiaoman-daily-case-report-production-approval.sh",
  "repair-xiaoman-daily-case-report-read-through-production.sh",
  "repair-xiaoman-daily-case-report-chat-id-production.sh",
  "enable-qiwe-image-send-intro-text-production.sh",
  "activate-xiaoman-daily-case-report-auto-publish-production.sh",
  "qiwe-image-send-production-observation-smoke.sh",
  "activate-space-automation-runtime-production.sh",
  "rollback-space-automation-runtime-production.sh",
  "space-automation-runtime-production-observation-smoke.sh",
  "xiaoman-daily-case-report-auto-publish-production-observation-smoke.sh",
  "production-worker-run-evidence-smoke.sh",
  "hermes-cron-snapshot-observation-smoke.sh",
  "hermes-cron-live-parity-observation-smoke.sh",
  "apply-erhua-morning-brief-hermes-cron.sh",
  "apply-erhua-activity-recruitment-hermes-cron.sh",
  "apply-xiaoman-daily-case-report-hermes-cron.sh",
  "apply-xiaoman-weekly-recruitment-hermes-cron.sh",
  "apply-xiaoman-weekly-plan-confirmation-hermes-cron.sh",
  "apply-xiaoman-weekly-preview-hermes-cron.sh",
  "approved-production-erhua-morning-brief-hermes-cron",
  "approved-production-erhua-activity-recruitment-hermes-cron",
  "approved-production-xiaoman-daily-case-report-hermes-cron",
  "approved-production-xiaoman-weekly-recruitment-hermes-cron",
  "approved-production-xiaoman-weekly-plan-confirmation-hermes-cron",
  "approved-production-xiaoman-weekly-preview-hermes-cron",
  "hermes_cron_apply_failure_detail",
  "activation_failure_detail",
  "qintopia_activation_safe_failure=",
  "qintopia_hermes_cron_apply_safe_failure=",
  "hermes_cron_apply.mode",
  "run_worker_run_evidence_observation",
  "QINTOPIA_PRODUCTION_WORKER_RUN_EVIDENCE_ENABLE",
  "validate_current_profile_release",
  "activate-erhua-profile.sh",
  "rollback-erhua-profile.sh",
  "assert_current_profile_release",
  ".smoke.json",
]) {
  if (!runnerText.includes(fragment)) {
    addError(`deploy/runner/qintopia-agent-os-deploy-runner: missing ${fragment}`);
  }
}

const hermesWecomParityText = exists("deploy/runner/check-hermes-wecom-parity.sh")
  ? readText("deploy/runner/check-hermes-wecom-parity.sh")
  : "";
for (const fragment of [
  "/home/ubuntu/.hermes",
  "/home/ubuntu/.local/state/qintopia-agentos/hermes-core-staging",
  "--candidate-home",
  "/usr/bin/env -i",
  "check-hermes-wecom-parity.mjs",
]) {
  if (!hermesWecomParityText.includes(fragment)) {
    addError(`deploy/runner/check-hermes-wecom-parity.sh: missing ${fragment}`);
  }
}
const hermesWecomParityCommands = stripCommentOnlyLines(hermesWecomParityText);
for (const forbidden of [
  "source ",
  "systemctl ",
  "git ",
  "curl ",
  "ssh ",
  "rm ",
  "mv ",
]) {
  if (hermesWecomParityCommands.includes(forbidden)) {
    addError(
      `deploy/runner/check-hermes-wecom-parity.sh: read-only parity contains ${forbidden}`
    );
  }
}

const hermesWecomParityCheckerText = exists(
  "tools/deploy/check-hermes-wecom-parity.mjs"
)
  ? readText("tools/deploy/check-hermes-wecom-parity.mjs")
  : "";
for (const fragment of [
  "loadHermesProfileRegistry",
  'key.startsWith("WECOM_")',
  "wecom_config_mismatch",
  "wecom_env_mismatch",
  "production_baseline_must_be_fixed",
  "production_candidate_outside_staging_root",
  "hermes_wecom_parity=",
]) {
  if (!hermesWecomParityCheckerText.includes(fragment)) {
    addError(`tools/deploy/check-hermes-wecom-parity.mjs: missing ${fragment}`);
  }
}

const quiesceCall = '"${RUNNER_DIR}/quiesce-space-automation-runtime.sh"';
const quiesceCallIndex = runnerText.indexOf(quiesceCall);
const promoteCallIndex = runnerText.indexOf('"${RUNNER_DIR}/promote-release.sh"');
if (
  quiesceCallIndex < 0 ||
  promoteCallIndex < 0 ||
  quiesceCallIndex > promoteCallIndex ||
  !runnerText.includes(
    'if [[ "$dry_run" != "true" ]]; then\n    deploy_stage="quiesce-space-automation-runtime"'
  )
) {
  addError(
    "deploy runner must quiesce Space runtime only for non-dry-run ordinary releases and before promotion"
  );
}

const spaceRuntimeQuiescePath = "deploy/runner/quiesce-space-automation-runtime.sh";
const spaceRuntimeQuiesceText = exists(spaceRuntimeQuiescePath)
  ? readText(spaceRuntimeQuiescePath)
  : "";
for (const fragment of [
  'SYSTEMCTL="/usr/bin/systemctl"',
  'DISPATCHER_TIMER="qintopia-agentos-automation-dispatcher.timer"',
  'DISPATCHER_SERVICE="qintopia-agentos-automation-dispatcher.service"',
  'EXECUTION_WORKER="qintopia-agentos-space-automation-execution-worker.service"',
  '"$SYSTEMCTL" disable --now "$DISPATCHER_TIMER"',
  '"$SYSTEMCTL" disable --now "$EXECUTION_WORKER"',
  '"$SYSTEMCTL" stop "$DISPATCHER_SERVICE"',
  "--property=LoadState",
  "--property=UnitFileState",
  "--property=ActiveState",
  "could not prove the pre-promotion Space automation runtime is disabled",
]) {
  if (!spaceRuntimeQuiesceText.includes(fragment)) {
    addError(`${spaceRuntimeQuiescePath}: missing ${fragment}`);
  }
}
for (const forbidden of ["eval ", "source ", "systemctl_bin", "SYSTEMCTL:-"]) {
  if (spaceRuntimeQuiesceText.includes(forbidden)) {
    addError(`${spaceRuntimeQuiescePath}: forbidden fragment ${forbidden}`);
  }
}

const promoteText = exists("deploy/runner/promote-release.sh")
  ? readText("deploy/runner/promote-release.sh")
  : "";
for (const fragment of [
  "existing release manifest",
  "validate_release_tree",
  "release tree owner mismatch",
  "release tree path is group/world writable",
  "release tree directory is not group/world accessible",
  "release tree contains unsupported file type",
  "release tree mode mismatch",
  'install -d -m 0755 "$release_root"',
  'validate_release_tree "$staging_dir"',
  'validate_release_tree "$release_dir"',
  'current_target" != "$release_target',
  "staging_dir/manifest.json",
  '"runtime_sha"',
  '"runtime_artifact_profile"',
  'if [[ "$runtime_artifact_profile" != "huabaosi-production" ]]',
  'companion_runtime_artifact_profile="qiwe-production"',
  'companion_relative_dir="sidecar-profiles/${companion_runtime_artifact_profile}"',
  'QINTOPIA_SIDECAR_ARTIFACT_PROFILE="huabaosi-production"',
  'QINTOPIA_SIDECAR_ARTIFACT_PROFILE="$companion_runtime_artifact_profile"',
  '--output-dir "${staging_dir}/${companion_relative_dir}"',
  '"companion_runtime_artifact_profiles": ["qiwe-production"]',
  'test -x "${staging_dir}/${companion_relative_dir}/qintopia-message-sidecar"',
  "companion_install_active=true",
  '"${release_dir}/sidecar-profiles/${companion_runtime_artifact_profile}"',
  '"deploy_bundle_sha"',
  '"commit_sha"',
  '"release_scope"',
  '"restart_targets"',
  "existing release sidecar artifact manifest profile is unavailable",
  'repair_existing_release_metadata "$release_dir" "$staging_dir"',
  "existing release content differs from freshly verified artifacts",
  'PROMOTER_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"',
  'FETCH_COS_ARTIFACT="${REPOSITORY_ROOT}/deploy/sidecar/scripts/fetch-cos-artifact.sh"',
  '"$FETCH_COS_ARTIFACT"',
  'python_bytecode_relative_dir="runtime/hermes/__pycache__"',
  "validate_existing_python_bytecode_cache",
  "existing Hermes bytecode cache contents are invalid",
  "quarantine_existing_python_bytecode_cache",
  'chown -hR root:root "$existing_dir"',
  "sha256sum -c SHA256SUMS",
]) {
  if (!promoteText.includes(fragment)) {
    addError(`deploy/runner/promote-release.sh: missing ${fragment}`);
  }
}
for (const forbidden of [
  'manifest.get("release_sha") != sys.argv[2]',
  'python3 - "$release_dir/manifest.json" "$release_sha"',
]) {
  if (promoteText.includes(forbidden)) {
    addError(`deploy/runner/promote-release.sh: forbidden fragment ${forbidden}`);
  }
}

const rollbackReadmeText = exists("deploy/rollback/README.md")
  ? readText("deploy/rollback/README.md")
  : "";
for (const fragment of [
  "no release tag or commit SHA is hardcoded",
  "invalid, unpublished, prerelease, off-`master`, or incomplete target fails",
  "Huabaosi primary sidecar, QiWe companion sidecar, and deploy",
  "`runtime_artifact_profile=huabaosi-production`",
  "global profile choice.",
]) {
  if (!rollbackReadmeText.includes(fragment)) {
    addError(`deploy/rollback/README.md: missing ${fragment}`);
  }
}

const fetchCosArtifactText = exists("deploy/sidecar/scripts/fetch-cos-artifact.sh")
  ? readText("deploy/sidecar/scripts/fetch-cos-artifact.sh")
  : "";
for (const fragment of [
  'tar --no-same-owner -xzf "${output_dir}/qintopia-message-sidecar.tar.gz"',
  'tar --no-same-owner -xzf "${output_dir}/qintopia-agent-os-deploy-bundle.tar.gz"',
  "chmod 0444 artifact-manifest.json SHA256SUMS",
  "chmod 0444 qintopia-message-sidecar.tar.gz",
  "chmod 0444 qintopia-agent-os-deploy-bundle.tar.gz",
  "chmod 0755 qintopia-message-sidecar",
  "QINTOPIA_HUABAOSI_PRODUCTION_FEATURE_CONTRACT",
  "QINTOPIA_LEGACY_RUNNER_BOOTSTRAP_RUNTIME_SHA",
  "legacy-runner-bootstrap",
  "legacy runner bootstrap requires an exact deployed runtime SHA binding",
]) {
  if (!fetchCosArtifactText.includes(fragment)) {
    addError(`deploy/sidecar/scripts/fetch-cos-artifact.sh: missing ${fragment}`);
  }
}

const pollerText = exists("deploy/runner/poll-deploy-requests.sh")
  ? readText("deploy/runner/poll-deploy-requests.sh")
  : "";
for (const fragment of [
  'prefix="qintopia-agent-os"',
  'pointer_key="${prefix}/deploy-requests/production/current.json"',
  "pointer_identity",
  "require_env DEPLOY_REQUEST_SIGNING_KEY",
  "require_env DEPLOY_REQUEST_SIGNING_KEY_ID",
  "request_id_pattern",
  "actual_request_key",
  "request_key == actual_request_key",
  "deploy request key or identity is invalid",
  "is_object_missing_error",
  "No deploy request pointer found; idle",
  "Deploy request pointer download failed",
  "Deploy request result already exists; idle",
  "Deploy request result probe failed",
  "Deploy request already processed; idle",
  "Deploy request already failed; idle",
  "/failed",
  "deploy request failed before promotion result was written",
]) {
  if (!pollerText.includes(fragment)) {
    addError(`deploy/runner/poll-deploy-requests.sh: missing ${fragment}`);
  }
}
for (const forbidden of [
  'coscli_path" ls',
  "$NF ~ /\\.json$/",
  "pending_prefix",
  "deploy request was already consumed",
  "archive_key=",
  '"$coscli_path" rm "cos://${bucket_alias}/${request_key}"',
  "awk '/\\\\.json$/",
  'request_id="$parsed_request_id"',
  'result_key="$parsed_result_key"',
]) {
  if (pollerText.includes(forbidden)) {
    addError(`deploy/runner/poll-deploy-requests.sh: forbidden fragment ${forbidden}`);
  }
}

const createRequestText = exists("tools/deploy/create-deploy-request.mjs")
  ? readText("tools/deploy/create-deploy-request.mjs")
  : "";
for (const fragment of [
  'const fixedCosPrefix = "qintopia-agent-os"',
  "signRequest",
  "signingEnvelope",
  "canonicalJson",
  "signature",
  "DEPLOY_REQUEST_SIGNING_KEY_ID",
  "DEPLOY_OBSERVATION_TARGETS",
  "request.observation",
  "DEPLOY_HERMES_CRON_APPLY_TARGETS",
  "DEPLOY_HERMES_CRON_APPLY_MODE",
  "request.hermes_cron_apply",
  "DEPLOY_RUNTIME_ONE_SHOT_TARGETS",
  "DEPLOY_RUNTIME_ONE_SHOT_BACKFILL_DATE",
  "DEPLOY_RUNTIME_ONE_SHOT_PAYLOAD_SHA256",
  "DEPLOY_RUNTIME_ONE_SHOT_APPROVAL",
  "request.runtime_one_shot",
  "DEPLOY_ROLLBACK_EXPECTED_CURRENT_SHA",
  "DEPLOY_ROLLBACK_EXPECTED_PREVIOUS_SHA",
  "request.release_rollback",
  "requireSha",
  "forbidCosPrefixOverride",
]) {
  if (!createRequestText.includes(fragment)) {
    addError(`tools/deploy/create-deploy-request.mjs: missing ${fragment}`);
  }
}

const smokeText = exists("deploy/runner/smoke-release.sh")
  ? readText("deploy/runner/smoke-release.sh")
  : "";
for (const fragment of [
  "restart_hermes_service",
  "runuser -l",
  "hermes-gateway-erhua.service",
  "hermes-gateway-wenyuange.service",
  "hermes-gateway-xiaoman.service",
  "hermes-gateway-silaoshi.service",
  "hermes-gateway-huabaosi.service",
  "hermes-gateway-guanerye.service",
  "unsupported restart target",
  "qintopia_smoke_release_safe_failure=",
  "smoke_erhua_profile",
  "--profile erhua doctor",
  "not a recognized provider",
  "unknown provider",
  "--evidence-output",
  '"doctor_succeeded"',
  "verify_runtime_provider.py",
  "verify-activated",
  "export PYTHONDONTWRITEBYTECODE=1",
]) {
  if (!smokeText.includes(fragment)) {
    addError(`deploy/runner/smoke-release.sh: missing ${fragment}`);
  }
}

const activateErhuaText = exists("deploy/runner/activate-erhua-profile.sh")
  ? readText("deploy/runner/activate-erhua-profile.sh")
  : "";
for (const fragment of [
  "--release-sha",
  "profile-dry-runs",
  "matching Erhua dry-run evidence is required before activation",
  "Erhua runtime state changed after the reviewed dry run",
  "requires PyYAML for the root Python runtime",
  "--expected-config-sha",
  "--dry-run-request-id",
  "older than 24 hours",
  "verify_runtime_provider.py",
  "validate_hermes_python.py",
  'runtime_verify_dir="$(mktemp -d)"',
  "/usr/sbin/runuser -u ubuntu -- /usr/bin/env -i",
  "HOME=/home/ubuntu",
  "PATH=/usr/local/bin:/usr/bin:/bin",
]) {
  if (activateErhuaText && !activateErhuaText.includes(fragment)) {
    addError(`deploy/runner/activate-erhua-profile.sh: missing ${fragment}`);
  }
}
for (const forbidden of [
  'chmod 0711 "$work_dir"',
  "/usr/sbin/runuser -u ubuntu -- /usr/bin/env PYTHONDONTWRITEBYTECODE=1",
]) {
  if (activateErhuaText.includes(forbidden)) {
    addError(`deploy/runner/activate-erhua-profile.sh: forbidden ${forbidden}`);
  }
}
const rollbackReleaseText = exists("deploy/runner/rollback-release.sh")
  ? readText("deploy/runner/rollback-release.sh")
  : "";
for (const fragment of [
  "os.replace",
  "os.fsync",
  "rollback current target verification failed",
  "current release does not match expected current SHA",
  "previous release does not match expected previous SHA",
  "current manifest previous SHA mismatch",
  "rollback previous target verification failed",
  "rollback previous absence verification failed",
  "restore previous SHA and restore previous absent are mutually exclusive",
  "--restore-previous-absent",
  "extract_unit_manifest",
  '"$previous_installer" --release-root "$release_root" --release-sha "$previous_sha"',
  '"$systemctl_bin" disable --now "$unit_name"',
  'rm -f -- "${unit_dir}/${unit_name}"',
]) {
  if (rollbackReleaseText && !rollbackReleaseText.includes(fragment)) {
    addError(`deploy/runner/rollback-release.sh: missing ${fragment}`);
  }
}

const runnerServiceText = exists(
  "deploy/runner/qintopia-agent-os-deploy-runner.service"
)
  ? readText("deploy/runner/qintopia-agent-os-deploy-runner.service")
  : "";
const normalizeReadWritePathToken = (pathToken) => {
  const token = pathToken.trim().replace(/^-/, "");
  if (!token.startsWith("/")) {
    return token.replace(/\/+$/, "") || "/";
  }
  return path.posix.normalize(token).replace(/\/+$/, "") || "/";
};
const readWritePathCovers = (candidatePath, targetPath) =>
  candidatePath === targetPath || targetPath.startsWith(`${candidatePath}/`);
const runnerReadWritePaths = runnerServiceText
  .split("\n")
  .filter((line) => line.startsWith("ReadWritePaths="))
  .flatMap((line) =>
    line.slice("ReadWritePaths=".length).trim().split(/\s+/).filter(Boolean)
  )
  .map(normalizeReadWritePathToken);
if (
  runnerServiceText &&
  !runnerServiceText.split("\n").some((line) => line.trim() === "ProtectSystem=strict")
) {
  addError("deploy runner service must enforce ProtectSystem=strict");
}
if (
  runnerServiceText &&
  runnerServiceText
    .split("\n")
    .some((line) => /^ProtectSystem=(?:false|no|yes|full)$/i.test(line.trim()))
) {
  addError("deploy runner service must not weaken ProtectSystem below strict");
}
const qintopiaAgentosStatePath = "/home/ubuntu/.local/state/qintopia-agentos";
const systemdUnitPath = "/etc/systemd/system";
const ubuntuUserSystemdUnitPath = "/home/ubuntu/.config/systemd/user";
const hermesCronSnapshotPath =
  "/home/ubuntu/.local/state/qintopia-agentos/hermes-cron-snapshot";
const xiaomanCreativeProfileCandidatesPath =
  "/home/ubuntu/.local/state/qintopia-agentos/xiaoman-creative-profile-candidates";
const sidecarEnvPath = "/etc/qintopia/message-sidecar.env";
for (const bypassFixture of [
  "/home/ubuntu/.local/state/qintopia-agentos/",
  "/home/ubuntu/.local/state//qintopia-agentos/.",
  "/home/ubuntu/.local/state/qintopia-agentos/hermes-cron-snapshot/..",
  "/home/ubuntu/.local/state/qintopia-agentos/../qintopia-agentos",
  "/home/ubuntu/.local/state",
]) {
  if (
    !readWritePathCovers(
      normalizeReadWritePathToken(bypassFixture),
      qintopiaAgentosStatePath
    )
  ) {
    addError(
      `deploy runner ReadWritePaths normalization missed unsafe state path fixture: ${bypassFixture}`
    );
  }
}
if (
  readWritePathCovers(
    normalizeReadWritePathToken(hermesCronSnapshotPath),
    qintopiaAgentosStatePath
  )
) {
  addError(
    "deploy runner ReadWritePaths normalization rejected the fixed snapshot repo"
  );
}
if (runnerServiceText && !runnerReadWritePaths.includes(systemdUnitPath)) {
  addError(
    "deploy runner service must explicitly allow fixed systemd unit installation"
  );
}
if (
  runnerServiceText &&
  runnerReadWritePaths.some(
    (candidatePath) =>
      candidatePath !== systemdUnitPath &&
      readWritePathCovers(candidatePath, systemdUnitPath)
  )
) {
  addError("deploy runner service must not grant broader system configuration writes");
}
if (
  runnerServiceText &&
  !runnerReadWritePaths.includes("/home/ubuntu/.hermes/profiles/erhua")
) {
  addError("deploy runner service must explicitly allow governed Erhua profile writes");
}
if (
  runnerServiceText &&
  !runnerReadWritePaths.includes("/home/ubuntu/.hermes/profiles/erhua/scripts")
) {
  addError(
    "deploy runner service must explicitly allow fixed Erhua profile-local Hermes wrapper installs"
  );
}
if (
  runnerServiceText &&
  !runnerReadWritePaths.includes("/home/ubuntu/.hermes/profiles/xiaoman/cron")
) {
  addError(
    "deploy runner service must explicitly allow fixed Xiaoman cron retirement writes"
  );
}
if (
  runnerServiceText &&
  !runnerReadWritePaths.includes("/home/ubuntu/.hermes/profiles/xiaoman/scripts")
) {
  addError(
    "deploy runner service must explicitly allow fixed Xiaoman profile-local Hermes wrapper installs"
  );
}
if (
  runnerServiceText &&
  !runnerReadWritePaths.includes("/home/ubuntu/.hermes/scripts")
) {
  addError(
    "deploy runner service must explicitly allow fixed legacy/global Hermes helper compatibility"
  );
}
if (runnerServiceText && !runnerReadWritePaths.includes(ubuntuUserSystemdUnitPath)) {
  addError(
    "deploy runner service must explicitly allow fixed ubuntu user systemd unit installs"
  );
}
if (runnerServiceText && !runnerReadWritePaths.includes(hermesCronSnapshotPath)) {
  addError(
    "deploy runner service must explicitly allow fixed Hermes cron snapshot writes"
  );
}
if (
  runnerServiceText &&
  !runnerReadWritePaths.includes(xiaomanCreativeProfileCandidatesPath)
) {
  addError(
    "deploy runner service must explicitly allow fixed Xiaoman creative-profile candidate payload access"
  );
}
if (runnerServiceText && !runnerReadWritePaths.includes(sidecarEnvPath)) {
  addError(
    "deploy runner service must explicitly allow fixed Xiaoman daily report approval repair env writes"
  );
}
if (
  runnerServiceText &&
  runnerReadWritePaths.some(
    (candidatePath) =>
      candidatePath === "/etc/qintopia" ||
      readWritePathCovers(candidatePath, "/etc/qintopia")
  )
) {
  addError("deploy runner service must not allow whole /etc/qintopia writes");
}
if (
  runnerServiceText &&
  runnerReadWritePaths.includes("/home/ubuntu/.hermes/profiles/xiaoman")
) {
  addError("deploy runner service must not allow whole Xiaoman profile writes");
}
if (
  runnerServiceText &&
  runnerReadWritePaths.some((candidatePath) =>
    readWritePathCovers(candidatePath, qintopiaAgentosStatePath)
  )
) {
  addError(
    "deploy runner service must not allow whole or parent qintopia-agentos state writes"
  );
}
if (
  smokeText.includes('echo "Smoke checks passed') &&
  !smokeText.includes("restart_hermes_service")
) {
  addError(
    "deploy/runner/smoke-release.sh: must not report Hermes smoke without restart checks"
  );
}

const uploadRequestText = exists("deploy/runner/upload-deploy-request.sh")
  ? readText("deploy/runner/upload-deploy-request.sh")
  : "";
for (const fragment of [
  "pointer_key",
  "deploy-requests/production/current.json",
  "Uploaded deploy request pointer",
]) {
  if (!uploadRequestText.includes(fragment)) {
    addError(`deploy/runner/upload-deploy-request.sh: missing ${fragment}`);
  }
}
if (
  uploadRequestText.includes(
    '${TENCENT_COS_SESSION_TOKEN:+--session_token "$TENCENT_COS_SESSION_TOKEN"}'
  )
) {
  addError(
    "deploy/runner/upload-deploy-request.sh: session token must use an auth_args array"
  );
}

const waitResultText = exists("deploy/runner/wait-deploy-result.sh")
  ? readText("deploy/runner/wait-deploy-result.sh")
  : "";
for (const fragment of [
  "DEPLOY_RESULT_TIMEOUT_SECONDS",
  "DEPLOY_RESULT_POLL_SECONDS",
  "DEPLOY_REQUEST_SIGNING_KEY",
  "DEPLOY_REQUEST_SIGNING_KEY_ID",
  "qintopia-deploy-runner",
  "deploy result signature verification failed",
  "qintopia-agent-os/deploy-results/production",
  "deploy result {key} mismatch",
  "deploy-request-validation",
  '"runtime_artifact_profile"',
  '"deploy_bundle_sha"',
  "deploy result release_scope mismatch",
  "deploy result restart_targets mismatch",
  "succeeded|dry_run_succeeded",
  "failed|rolled_back",
  "Timed out after",
  "print_sanitized_coscli_output",
]) {
  if (!waitResultText.includes(fragment)) {
    addError(`deploy/runner/wait-deploy-result.sh: missing ${fragment}`);
  }
}
if (waitResultText.includes("ssh ")) {
  addError("deploy/runner/wait-deploy-result.sh: must not SSH to production");
}

const restartRules = exists("deploy/restart-target-rules.yaml")
  ? readYaml("deploy/restart-target-rules.yaml")
  : {};
const ruleTargets = new Set((restartRules.rules ?? []).map((rule) => rule.target));
const allowedRuleTargets = new Set(restartRules.allowed_targets ?? []);
const schemaTargets = new Set(
  deployRequestSchema?.properties?.restart_targets?.items?.enum ?? []
);

for (const target of allowedRuleTargets) {
  if (!schemaTargets.has(target)) {
    addError(`deploy/restart-target-rules.yaml: target ${target} missing from schema`);
  }
  if (!ruleTargets.has(target)) {
    addError(`deploy/restart-target-rules.yaml: target ${target} has no path rule`);
  }
}
for (const target of schemaTargets) {
  if (!allowedRuleTargets.has(target)) {
    addError(
      `deploy/runner/deploy-request.schema.json: target ${target} missing from restart rules`
    );
  }
}
for (const [target, scope] of Object.entries(restartRules.independent_targets ?? {})) {
  const contract = deployRequestSchema.allOf.find(
    (entry) =>
      JSON.stringify(entry.if?.properties?.release_scope?.const) ===
      JSON.stringify([scope])
  );
  if (
    JSON.stringify(contract?.then?.properties?.restart_targets?.const) !==
    JSON.stringify([target])
  ) {
    addError(
      `independent target ${target} must match the exclusive ${scope} schema contract`
    );
  }
}
const erhuaRestartRule = (restartRules.rules ?? []).find(
  (rule) => rule.target === "hermes-erhua"
);
const hermesPythonRestartTargets = (restartRules.rules ?? [])
  .filter((rule) =>
    Array.isArray(rule?.paths)
      ? rule.paths.includes("runtime/hermes/validate_hermes_python.py")
      : false
  )
  .map((rule) => rule.target);
if (
  !Array.isArray(erhuaRestartRule?.paths) ||
  hermesPythonRestartTargets.length !== 1 ||
  hermesPythonRestartTargets[0] !== "hermes-erhua"
) {
  addError(
    "deploy/restart-target-rules.yaml: validate_hermes_python.py must belong only to hermes-erhua paths"
  );
}

const assertUnmanagedAgent = (entry, manifest) => {
  const id = entry.id.replace(/^agents\//, "");
  const target = `hermes-${id}`;
  const service = `hermes-gateway-${id}.service`;
  const runtime = manifest.runtime ?? {};
  if (Object.keys(runtime).some((key) => key !== "management")) {
    addError(`${entry.manifest}: unmanaged Agent must not declare deployment fields`);
  }
  const profiles = readYaml("runtime/hermes/profile-registry.yaml").profiles ?? [];
  const rules = readYaml("deploy/restart-target-rules.yaml");
  const schema = JSON.parse(readText("deploy/runner/deploy-request.schema.json"));
  const inProfile = profiles.some(
    (p) =>
      p.id === id ||
      p.agent_manifest === entry.manifest ||
      p.systemd_user_service === service
  );
  const inRules =
    (rules.allowed_targets ?? []).includes(target) ||
    (rules.rules ?? []).some(
      (r) =>
        r.target === target ||
        (r.paths ?? []).some(
          (pattern) =>
            pattern.startsWith(`${entry.path}/`) ||
            [
              entry.manifest,
              `${entry.path}/profile.template.yaml`,
              `${entry.path}/__init__.py`,
            ].some((file) => path.matchesGlob(file, pattern))
        )
    );
  const inSchema = JSON.stringify(schema).includes(`"${target}"`);
  const inSmoke =
    readText("deploy/runner/smoke-release.sh").includes(`${target})`) ||
    readText("deploy/runner/smoke-release.sh").includes(service);
  const inPayload = readText("tools/deploy/build-deploy-bundle.mjs").includes(
    `"${entry.path}`
  );
  if (inProfile || inRules || inSchema || inSmoke || inPayload) {
    addError(
      `${entry.manifest}: unmanaged Agent must not enter managed production lists`
    );
  }
};

const agentRegistry = exists("registry/agents.yaml")
  ? readYaml("registry/agents.yaml")
  : { entries: [] };
for (const entry of agentRegistry.entries ?? []) {
  if (entry.id === "agents/default") {
    if (
      entry.manifest &&
      exists(entry.manifest) &&
      readYaml(entry.manifest).runtime?.management === "unmanaged"
    ) {
      addError(`${entry.manifest}: default runtime contract is unchanged`);
    }
    continue;
  }
  if (!entry.manifest || !exists(entry.manifest)) {
    continue;
  }
  const agentManifest = readYaml(entry.manifest);
  if (agentManifest.runtime?.management === "unmanaged") {
    assertUnmanagedAgent(entry, agentManifest);
    continue;
  }
  if (
    agentManifest.runtime?.management !== undefined &&
    agentManifest.runtime.management !== "managed"
  ) {
    addError(`${entry.manifest}: unknown runtime management`);
  }
  const target = agentManifest.runtime?.restart_target;
  const service = agentManifest.runtime?.systemd_user_service;
  if (!target || !service) {
    addError(`${entry.manifest}: runtime restart target and service are required`);
    continue;
  }
  if (!schemaTargets.has(target)) {
    addError(`${entry.manifest}: runtime.restart_target ${target} missing from schema`);
  }
  if (!allowedRuleTargets.has(target) || !ruleTargets.has(target)) {
    addError(
      `${entry.manifest}: runtime.restart_target ${target} missing from restart rules`
    );
  }
  if (!smokeText.includes(`${target})`)) {
    addError(`deploy/runner/smoke-release.sh: missing case for ${target}`);
  }
  if (!smokeText.includes(service)) {
    addError(`deploy/runner/smoke-release.sh: missing service ${service}`);
  }
}

const resolverText = exists("tools/deploy/resolve-restart-targets.mjs")
  ? readText("tools/deploy/resolve-restart-targets.mjs")
  : "";
for (const fragment of [
  "deploy/restart-target-rules.yaml",
  "RELEASE_DEPLOY_RESTART_TARGETS_OVERRIDE",
  "Restart Impact",
  "unmatched production-adjacent",
  "latestPreviousReleaseTag",
  "--github-output",
]) {
  if (!resolverText.includes(fragment)) {
    addError(`tools/deploy/resolve-restart-targets.mjs: missing ${fragment}`);
  }
}

const hermesCoreReadinessText = exists("deploy/runner/check-hermes-core-readiness.sh")
  ? readText("deploy/runner/check-hermes-core-readiness.sh")
  : "";
for (const fragment of [
  "NousResearch/hermes-agent",
  "status --porcelain",
  '[[ "$branch" != "main" ]]',
  "@{upstream}",
  "origin/main..HEAD",
  "readonly MIN_FREE_KB=5242880",
  '[[ "$exec_start" != *"$HERMES_PYTHON"* ]]',
  "hermes_core_readiness=blocked",
  "hermes_core_readiness=ready",
  "hermes-profile-registry.mjs",
  "--services",
  '[[ "${#units[@]}" -ne 7 ]]',
  "/usr/sbin/runuser -u ubuntu",
  "XDG_RUNTIME_DIR=/run/user/1000",
  "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus",
  '"${USER_SYSTEMCTL[@]}" is-active --quiet',
  '"${USER_SYSTEMCTL[@]}" show',
]) {
  if (!hermesCoreReadinessText.includes(fragment)) {
    addError(`deploy/runner/check-hermes-core-readiness.sh: missing ${fragment}`);
  }
}
const hermesCoreReadinessCommands = stripCommentOnlyLines(hermesCoreReadinessText);
for (const forbidden of [
  "git fetch",
  "systemctl restart",
  "systemctl stop",
  "rm -",
  "mv ",
]) {
  if (hermesCoreReadinessCommands.includes(forbidden)) {
    addError(
      `deploy/runner/check-hermes-core-readiness.sh: read-only preflight contains ${forbidden}`
    );
  }
}

const hermesWecomReadinessText = exists("deploy/runner/check-hermes-wecom-readiness.sh")
  ? readText("deploy/runner/check-hermes-wecom-readiness.sh")
  : "";
for (const fragment of [
  "/home/ubuntu/.hermes",
  "--staging-home",
  "staging_home_is_production_home",
  "/usr/bin/env -i",
  "check-hermes-wecom-readiness.mjs",
]) {
  if (!hermesWecomReadinessText.includes(fragment)) {
    addError(`deploy/runner/check-hermes-wecom-readiness.sh: missing ${fragment}`);
  }
}
const hermesWecomReadinessCommands = stripCommentOnlyLines(hermesWecomReadinessText);
for (const forbidden of [
  "source ",
  "systemctl ",
  "git ",
  "curl ",
  "ssh ",
  "rm ",
  "mv ",
]) {
  if (hermesWecomReadinessCommands.includes(forbidden)) {
    addError(
      `deploy/runner/check-hermes-wecom-readiness.sh: read-only preflight contains ${forbidden}`
    );
  }
}

const hermesWecomCheckerText = exists("tools/deploy/check-hermes-wecom-readiness.mjs")
  ? readText("tools/deploy/check-hermes-wecom-readiness.mjs")
  : "";
for (const fragment of [
  "loadHermesProfileRegistry",
  "profile_registry_invalid",
  'bot_id: "WECOM_BOT_ID"',
  'secret: "WECOM_SECRET"',
  "uniqueKeys: true",
  "config_symlink",
  "env_symlink",
  "hermes_wecom_readiness=",
]) {
  if (!hermesWecomCheckerText.includes(fragment)) {
    addError(`tools/deploy/check-hermes-wecom-readiness.mjs: missing ${fragment}`);
  }
}

const hermesProfileRegistryText = exists("runtime/hermes/profile-registry.yaml")
  ? readText("runtime/hermes/profile-registry.yaml")
  : "";
for (const fragment of [
  "schema_version: 1",
  "id: default",
  "systemd_user_service: hermes-gateway.service",
  "id: erhua",
  "systemd_user_service: hermes-gateway-erhua.service",
  "id: guanerye",
  "id: huabaosi",
  "id: silaoshi",
  "id: wenyuange",
  "id: xiaoman",
  "expected_enabled: true",
  "expected_enabled: false",
  "qiwe_platform:",
  "preserve: true",
]) {
  if (!hermesProfileRegistryText.includes(fragment)) {
    addError(`runtime/hermes/profile-registry.yaml: missing ${fragment}`);
  }
}

const hermesCoreArtifactVerifierText = exists(
  "tools/deploy/verify-hermes-core-artifact.mjs"
)
  ? readText("tools/deploy/verify-hermes-core-artifact.mjs")
  : "";
for (const fragment of [
  "NousResearch/hermes-agent",
  "expectedManifestSha256",
  "artifact_identity_sha256",
  "artifact_symlink_rejected",
  "artifact_hardlink_rejected",
  "artifact_inventory_mismatch",
  "checksum_inventory_mismatch",
  "hermes_core_artifact_verification=blocked",
  "hermes_core_artifact_verification=ready",
]) {
  if (!hermesCoreArtifactVerifierText.includes(fragment)) {
    addError(`tools/deploy/verify-hermes-core-artifact.mjs: missing ${fragment}`);
  }
}
for (const forbidden of ['from "ajv', 'from "yaml"', "node_modules"]) {
  if (hermesCoreArtifactVerifierText.includes(forbidden)) {
    addError(
      `tools/deploy/verify-hermes-core-artifact.mjs: production verifier contains runtime dependency ${forbidden}`
    );
  }
}

const hermesCoreFetchText = exists("deploy/runner/fetch-hermes-core-artifact.sh")
  ? readText("deploy/runner/fetch-hermes-core-artifact.sh")
  : "";
for (const fragment of [
  "readonly STATE_ROOT=/var/lib/qintopia-agent-os-deploy",
  "readonly INGRESS_ROOT=",
  "readonly COS_OBJECT_PREFIX=qintopia-agent-os/hermes-core",
  "--expected-archive-sha256",
  'object_key="${COS_OBJECT_PREFIX}/${expected_commit}/hermes-core-${expected_commit}.tar.gz"',
  'exec 9<>"$INGRESS_LOCK"',
  '"$FLOCK_BIN" -n 9',
  "state_space_insufficient",
  ".staging-${expected_commit}.XXXXXX",
  "result_code=commit_uncertain",
  "readonly MAX_ARCHIVE_BYTES=$((512 * 1024 * 1024))",
  "readonly DOWNLOAD_TIMEOUT_SECONDS=600",
  "readonly MAX_FAILED_QUARANTINES=2",
  "readonly TIMEOUT_BIN=/usr/bin/timeout",
  "readonly PRLIMIT_BIN=/usr/bin/prlimit",
  "result_code=coscli_override_rejected",
  "result_code=quarantine_capacity_reached",
  "result_code=existing_artifact_commit_uncertain",
  '--fsize="${MAX_ARCHIVE_BYTES}:${MAX_ARCHIVE_BYTES}"',
]) {
  if (!hermesCoreFetchText.includes(fragment)) {
    addError(`deploy/runner/fetch-hermes-core-artifact.sh: missing ${fragment}`);
  }
}
for (const forbidden of [
  "--object-key",
  "--archive-path",
  "TENCENT_COS_PREFIX",
  "systemctl",
]) {
  if (hermesCoreFetchText.includes(forbidden)) {
    addError(`deploy/runner/fetch-hermes-core-artifact.sh: contains ${forbidden}`);
  }
}

const hermesCoreExtractorText = exists("tools/deploy/extract-hermes-core-artifact.py")
  ? readText("tools/deploy/extract-hermes-core-artifact.py")
  : "";
for (const fragment of [
  "MAX_ARCHIVE_BYTES",
  "MAX_UNCOMPRESSED_ARCHIVE_BYTES",
  "MAX_EXTENDED_HEADER_TOTAL_BYTES",
  "MAX_EXTENDED_HEADERS",
  "_prescan_tar_headers",
  "archive_digest_mismatch",
  "archive_truncated",
  "archive_link_rejected",
  "archive_special_file_rejected",
  "archive_sparse_rejected",
  "archive_extension_total_invalid",
  "archive_duplicate_path",
  "os.O_EXCL",
  "commit_uncertain",
]) {
  if (!hermesCoreExtractorText.includes(fragment)) {
    addError(`tools/deploy/extract-hermes-core-artifact.py: missing ${fragment}`);
  }
}
for (const forbidden of ["extractall(", "extract(", "subprocess", "systemctl"]) {
  if (hermesCoreExtractorText.includes(forbidden)) {
    addError(`tools/deploy/extract-hermes-core-artifact.py: contains ${forbidden}`);
  }
}

const hermesCoreBootstrapText = exists("tools/deploy/bootstrap-hermes-core-root.mjs")
  ? readText("tools/deploy/bootstrap-hermes-core-root.mjs")
  : "";
for (const fragment of [
  'FIXED_CORE_ROOT = "/var/lib/qintopia-hermes-core"',
  "FIXED_BOOTSTRAP_LOCK_PATH =",
  'FIXED_PENDING_ROOT_NAME = ".qintopia-hermes-core.bootstrap.pending"',
  "verifyCurrentReceiptBinding",
  "bootstrap_commit_uncertain",
  "bootstrap_quarantine_commit_uncertain",
  "bootstrap_space_insufficient",
  "legacyCheckoutTouched: false",
  "serviceChanges: 0",
]) {
  if (!hermesCoreBootstrapText.includes(fragment)) {
    addError(`tools/deploy/bootstrap-hermes-core-root.mjs: missing ${fragment}`);
  }
}
for (const forbidden of ["systemctl", "child_process", "execFile", "spawn", "rmSync"]) {
  if (hermesCoreBootstrapText.includes(forbidden)) {
    addError(`tools/deploy/bootstrap-hermes-core-root.mjs: contains ${forbidden}`);
  }
}

const hermesCoreBootstrapRunnerText = exists(
  "deploy/runner/bootstrap-hermes-core-root.sh"
)
  ? readText("deploy/runner/bootstrap-hermes-core-root.sh")
  : "";
for (const fragment of [
  "readonly STATE_ROOT=/var/lib/qintopia-agent-os-deploy",
  "readonly FLOCK_BIN=/usr/bin/flock",
  'exec 9<>"${LOCK_FILE}"',
  '"${FLOCK_BIN}" -n 9',
  "QINTOPIA_HERMES_CORE_BOOTSTRAP_LOCK_HELD=1",
  "os.O_CREAT | os.O_EXCL",
  "os.fsync(parent_descriptor)",
  "lock_fd_identity=",
  "/usr/bin/env -i",
]) {
  if (!hermesCoreBootstrapRunnerText.includes(fragment)) {
    addError(`deploy/runner/bootstrap-hermes-core-root.sh: missing ${fragment}`);
  }
}

const hermesCorePlannerText = exists("tools/deploy/plan-hermes-core-release.mjs")
  ? readText("tools/deploy/plan-hermes-core-release.mjs")
  : "";
for (const fragment of [
  'FIXED_CORE_ROOT = "/var/lib/qintopia-hermes-core"',
  'FIXED_TRUSTED_PARENT = "/var/lib"',
  "MIN_FREE_BYTES = 5 * 1024 * 1024 * 1024",
  "computeHermesCoreLineageFingerprint",
  'path.join(lineageRoot, "active")',
  "expectedTopLevelTarget = `lineage/active/${role}`",
  "validateInheritedLock",
  "manager_lock_not_held",
  "candidate_lineage_binding_invalid",
  "pointerChanges: 0",
  "serviceChanges: 0",
  "--dry-run",
  "hermes_core_release_dry_run=ready",
  "hermes_core_release_dry_run=blocked",
]) {
  if (!hermesCorePlannerText.includes(fragment)) {
    addError(`tools/deploy/plan-hermes-core-release.mjs: missing ${fragment}`);
  }
}
for (const forbidden of [
  "--core-root",
  "systemctl",
  "child_process",
  "execFile",
  "spawn",
  "rmSync",
  "renameSync",
  "symlinkSync",
  'from "ajv',
  'from "yaml"',
]) {
  if (hermesCorePlannerText.includes(forbidden)) {
    addError(
      `tools/deploy/plan-hermes-core-release.mjs: dry-run planner contains forbidden ${forbidden}`
    );
  }
}

const hermesCorePlanRunnerText = exists("deploy/runner/plan-hermes-core-release.sh")
  ? readText("deploy/runner/plan-hermes-core-release.sh")
  : "";
for (const fragment of [
  "readonly CORE_ROOT=/var/lib/qintopia-hermes-core",
  "readonly FLOCK_BIN=/usr/bin/flock",
  'exec 9<>"${LOCK_FILE}"',
  '"${FLOCK_BIN}" -n 9',
  "QINTOPIA_HERMES_CORE_LOCK_HELD=1",
  "/usr/bin/env -i",
]) {
  if (!hermesCorePlanRunnerText.includes(fragment)) {
    addError(`deploy/runner/plan-hermes-core-release.sh: missing ${fragment}`);
  }
}

const hermesCoreStagerText = exists("tools/deploy/stage-hermes-core-release.mjs")
  ? readText("tools/deploy/stage-hermes-core-release.mjs")
  : "";
for (const fragment of [
  'FIXED_CORE_ROOT = "/var/lib/qintopia-hermes-core"',
  '"/var/lib/qintopia-agent-os-deploy/hermes-core-ingress"',
  "validateInheritedLock",
  "verifyHermesCoreArtifact",
  "COPYFILE_EXCL",
  "fs.fsyncSync",
  "fs.renameSync(temporaryPath, candidatePath)",
  "quarantinePartial",
  "candidate_quarantine_failed",
  "candidate_quarantine_commit_uncertain",
  "candidate_staging_commit_uncertain",
  "alreadyStaged: true",
  "pointerChanges: 0",
  "serviceChanges: 0",
  "--stage",
  "hermes_core_candidate_staging=ready",
  "hermes_core_candidate_staging=blocked",
]) {
  if (!hermesCoreStagerText.includes(fragment)) {
    addError(`tools/deploy/stage-hermes-core-release.mjs: missing ${fragment}`);
  }
}
for (const forbidden of [
  "--core-root",
  "--source",
  "systemctl",
  "child_process",
  "execFile",
  "spawn",
  "rmSync",
  "symlinkSync",
  'from "ajv',
  'from "yaml"',
]) {
  if (hermesCoreStagerText.includes(forbidden)) {
    addError(
      `tools/deploy/stage-hermes-core-release.mjs: stager contains forbidden ${forbidden}`
    );
  }
}

const hermesCoreStageRunnerText = exists("deploy/runner/stage-hermes-core-release.sh")
  ? readText("deploy/runner/stage-hermes-core-release.sh")
  : "";
for (const fragment of [
  "readonly CORE_ROOT=/var/lib/qintopia-hermes-core",
  "readonly FLOCK_BIN=/usr/bin/flock",
  'exec 9<>"${LOCK_FILE}"',
  '"${FLOCK_BIN}" -n 9',
  "QINTOPIA_HERMES_CORE_LOCK_HELD=1",
  "/usr/bin/env -i",
]) {
  if (!hermesCoreStageRunnerText.includes(fragment)) {
    addError(`deploy/runner/stage-hermes-core-release.sh: missing ${fragment}`);
  }
}

const hermesCoreSystemdInstallerText = exists(
  "deploy/runner/install-hermes-core-systemd-units.sh"
)
  ? readText("deploy/runner/install-hermes-core-systemd-units.sh")
  : "";
for (const fragment of [
  "INSTALL_ROOT=/usr/local/libexec",
  "qintopia-hermes-core-launcher",
  "USER_UNIT_ROOT=/etc/systemd/user",
  "--service-map",
  "render-hermes-core-systemd-unit.mjs",
  "20-qintopia-hermes-core.conf",
  "chown root:root",
  "chmod 0444",
  "daemon-reload",
  "hermes_core_systemd_install=ready",
]) {
  if (!hermesCoreSystemdInstallerText.includes(fragment)) {
    addError(`deploy/runner/install-hermes-core-systemd-units.sh: missing ${fragment}`);
  }
}
for (const forbidden of ["eval ", "bash -c", "ssh "]) {
  if (hermesCoreSystemdInstallerText.includes(forbidden)) {
    addError(
      `deploy/runner/install-hermes-core-systemd-units.sh: contains ${forbidden}`
    );
  }
}

const hermesCoreSystemdRendererText = exists(
  "tools/deploy/render-hermes-core-systemd-unit.mjs"
)
  ? readText("tools/deploy/render-hermes-core-systemd-unit.mjs")
  : "";
for (const fragment of [
  "loadHermesProfileRegistry",
  'FIXED_LAUNCHER = "/usr/local/libexec/qintopia-hermes-core-launcher"',
  "ExecStart=",
  "HERMES_HOME=/home/ubuntu/.hermes",
]) {
  if (!hermesCoreSystemdRendererText.includes(fragment)) {
    addError(`tools/deploy/render-hermes-core-systemd-unit.mjs: missing ${fragment}`);
  }
}

const hermesCoreProductionControllerText = exists(
  "tools/deploy/run-hermes-core-release-production.mjs"
)
  ? readText("tools/deploy/run-hermes-core-release-production.mjs")
  : "";
for (const fragment of [
  "executeHermesCoreReleaseTransaction",
  "fetch-hermes-core-artifact.sh",
  "stageHermesCoreRelease",
  "install-hermes-core-systemd-units.sh",
  "previous_commit_mismatch",
  "previous_version_mismatch",
  "QINTOPIA_HERMES_CORE_COMMIT",
  "verifyHermesCoreLineage",
  "commitHermesCoreLineage",
  "restoreHermesCoreLineage",
  "hermes_core_production=blocked",
]) {
  if (!hermesCoreProductionControllerText.includes(fragment)) {
    addError(
      `tools/deploy/run-hermes-core-release-production.mjs: missing ${fragment}`
    );
  }
}
if (
  hermesCoreProductionControllerText.includes(
    "executeHermesCoreReleaseTransactionForTest"
  )
) {
  addError(
    "tools/deploy/run-hermes-core-release-production.mjs: production must not call the test-only Hermes core transaction entry point"
  );
}
for (const forbidden of [
  "process.env.CORE_ROOT",
  "--core-root",
  "--service",
  "shell: true",
]) {
  if (hermesCoreProductionControllerText.includes(forbidden)) {
    addError(
      `tools/deploy/run-hermes-core-release-production.mjs: contains ${forbidden}`
    );
  }
}

const hermesCoreProductionRunnerText = exists(
  "deploy/runner/run-hermes-core-release.sh"
)
  ? readText("deploy/runner/run-hermes-core-release.sh")
  : "";
for (const fragment of [
  "CORE_ROOT=/var/lib/qintopia-hermes-core",
  "state/manager.lock",
  "QINTOPIA_HERMES_CORE_LOCK_HELD=1",
  '"$FLOCK_BIN" -n 9',
  "run-hermes-core-release-production.mjs",
]) {
  if (!hermesCoreProductionRunnerText.includes(fragment)) {
    addError(`deploy/runner/run-hermes-core-release.sh: missing ${fragment}`);
  }
}

const hermesCoreLauncherText = exists("deploy/runner/qintopia-hermes-core-launcher")
  ? readText("deploy/runner/qintopia-hermes-core-launcher")
  : "";
for (const fragment of [
  "ACTIVE_GENERATION_LINK=",
  "runtime/venv/bin/python",
  "runtime/hermes-core-launcher.py",
  "unset PYTHONPATH PYTHONHOME PYTHONINSPECT PYTHONSTARTUP VIRTUAL_ENV",
  'exec "$runtime_python" -I "$runtime_launcher"',
]) {
  if (!hermesCoreLauncherText.includes(fragment)) {
    addError(`deploy/runner/qintopia-hermes-core-launcher: missing ${fragment}`);
  }
}

const hermesCoreLineageCommitText = exists(
  "tools/deploy/commit-hermes-core-lineage.mjs"
)
  ? readText("tools/deploy/commit-hermes-core-lineage.mjs")
  : "";
for (const fragment of [
  "commitHermesCoreLineage",
  "verifyHermesCoreManagerLockBoundary",
  "candidate_lineage_binding_invalid",
  "release_install_commit_uncertain",
  "generation_commit_uncertain",
  "generation_quarantine_commit_uncertain",
  "lineage_commit_uncertain",
  "lineage_recovery_commit_uncertain",
  "restoreHermesCoreLineage",
  "lineage_rollback_identity_invalid",
  "lineage_rollback_commit_uncertain",
  'path.join(lineageRoot, ".active.pending")',
  "pointerChanges: 1",
  "serviceChanges: 0",
]) {
  if (!hermesCoreLineageCommitText.includes(fragment)) {
    addError(`tools/deploy/commit-hermes-core-lineage.mjs: missing ${fragment}`);
  }
}

const hermesCoreTransactionText = exists(
  "tools/deploy/run-hermes-core-release-transaction.mjs"
)
  ? readText("tools/deploy/run-hermes-core-release-transaction.mjs")
  : "";
for (const fragment of [
  "executeHermesCoreReleaseTransactionForTest",
  "executeHermesCoreReleaseTransaction",
  "loadHermesProfileRegistry",
  'path.join(resolvedRoot, "state", "transactions")',
  "rollback_stopping_candidate",
  "rollback_restoring_lineage",
  "rollback_starting_original",
  "[...profiles].reverse()",
  "hermes_core_transaction_rollback_failed",
  "hermes_core_transaction_rollback_journal_uncertain",
  "HermesCoreTransactionCrash",
  "started_candidate_services",
  "load_state",
  "active_state",
  "unit_file_state",
  "restoreUnitFileState",
  "exec_start_sha256",
]) {
  if (!hermesCoreTransactionText.includes(fragment)) {
    addError(
      `tools/deploy/run-hermes-core-release-transaction.mjs: missing ${fragment}`
    );
  }
}
for (const forbidden of [
  "systemctl",
  "child_process",
  "execFile",
  "spawn",
  "runuser",
  "process.argv",
  "--service",
  "--core-root",
]) {
  if (hermesCoreTransactionText.includes(forbidden)) {
    addError(
      `tools/deploy/run-hermes-core-release-transaction.mjs: repository-only coordinator contains forbidden ${forbidden}`
    );
  }
}
for (const forbidden of [
  "systemctl",
  "child_process",
  "execFile",
  "spawn",
  "rmSync",
  'from "ajv',
  'from "yaml"',
]) {
  if (hermesCoreLineageCommitText.includes(forbidden)) {
    addError(
      `tools/deploy/commit-hermes-core-lineage.mjs: low-level commit contains forbidden ${forbidden}`
    );
  }
}

for (const script of requiredFiles.filter((file) =>
  file.startsWith("deploy/runner/")
)) {
  if (!exists(script)) {
    continue;
  }
  if (
    script.endsWith(".json") ||
    script.endsWith(".yaml") ||
    script.endsWith(".md") ||
    script.endsWith(".service") ||
    script.endsWith(".timer")
  ) {
    continue;
  }
  const mode = fs.statSync(path.join(repoRoot, script)).mode & 0o111;
  if (mode === 0) {
    addError(`${script}: must be executable`);
  }
}

try {
  execFileSync("bash", ["-n", "deploy/runner/qintopia-agent-os-deploy-runner"], {
    cwd: repoRoot,
  });
  execFileSync("bash", ["-n", "deploy/runner/check-hermes-core-readiness.sh"], {
    cwd: repoRoot,
  });
  execFileSync("bash", ["-n", "deploy/runner/check-hermes-wecom-readiness.sh"], {
    cwd: repoRoot,
  });
  execFileSync("bash", ["-n", "deploy/runner/check-hermes-wecom-parity.sh"], {
    cwd: repoRoot,
  });
  execFileSync(process.execPath, ["tools/deploy/test-hermes-profile-registry.mjs"], {
    cwd: repoRoot,
    stdio: "inherit",
  });
  execFileSync(process.execPath, ["tools/deploy/test-hermes-wecom-readiness.mjs"], {
    cwd: repoRoot,
    stdio: "inherit",
  });
  execFileSync(process.execPath, ["tools/deploy/test-hermes-wecom-parity.mjs"], {
    cwd: repoRoot,
    stdio: "inherit",
  });
  execFileSync(
    process.execPath,
    ["tools/deploy/test-hermes-core-artifact-verifier.mjs"],
    {
      cwd: repoRoot,
      stdio: "inherit",
    }
  );
  execFileSync("bash", ["-n", "deploy/runner/fetch-hermes-core-artifact.sh"], {
    cwd: repoRoot,
  });
  execFileSync(
    process.execPath,
    ["tools/deploy/test-extract-hermes-core-artifact.mjs"],
    {
      cwd: repoRoot,
      stdio: "inherit",
    }
  );
  execFileSync(process.execPath, ["tools/deploy/test-fetch-hermes-core-artifact.mjs"], {
    cwd: repoRoot,
    stdio: "inherit",
  });
  execFileSync("bash", ["-n", "deploy/runner/bootstrap-hermes-core-root.sh"], {
    cwd: repoRoot,
  });
  execFileSync(process.execPath, ["tools/deploy/test-bootstrap-hermes-core-root.mjs"], {
    cwd: repoRoot,
    stdio: "inherit",
  });
  execFileSync(process.execPath, ["tools/deploy/test-plan-hermes-core-release.mjs"], {
    cwd: repoRoot,
    stdio: "inherit",
  });
  execFileSync(
    process.execPath,
    ["tools/deploy/test-hermes-core-release-transaction.mjs"],
    {
      cwd: repoRoot,
      stdio: "inherit",
    }
  );
  execFileSync(
    process.execPath,
    ["tools/deploy/test-hermes-core-release-production.mjs"],
    {
      cwd: repoRoot,
      stdio: "inherit",
    }
  );
  execFileSync("bash", ["-n", "deploy/runner/plan-hermes-core-release.sh"], {
    cwd: repoRoot,
  });
  execFileSync("bash", ["-n", "deploy/runner/stage-hermes-core-release.sh"], {
    cwd: repoRoot,
  });
  execFileSync(
    process.execPath,
    ["tools/deploy/test-deploy-bundle-runtime-dependencies.mjs"],
    {
      cwd: repoRoot,
      stdio: "inherit",
    }
  );
  execFileSync("bash", ["-n", "deploy/runner/poll-deploy-requests.sh"], {
    cwd: repoRoot,
  });
  execFileSync("bash", ["-n", "deploy/runner/promote-release.sh"], { cwd: repoRoot });
  execFileSync("bash", ["-n", "deploy/runner/install-release-systemd-units.sh"], {
    cwd: repoRoot,
  });
  execFileSync("bash", ["-n", "deploy/runner/quiesce-space-automation-runtime.sh"], {
    cwd: repoRoot,
  });
  execFileSync("bash", ["-n", "deploy/runner/rollback-release.sh"], { cwd: repoRoot });
  execFileSync("bash", ["-n", "deploy/runner/smoke-release.sh"], { cwd: repoRoot });
  execFileSync("bash", ["-n", "deploy/runner/upload-deploy-request.sh"], {
    cwd: repoRoot,
  });
  execFileSync("bash", ["-n", "deploy/runner/activate-erhua-profile.sh"], {
    cwd: repoRoot,
  });
  execFileSync("bash", ["-n", "deploy/runner/rollback-erhua-profile.sh"], {
    cwd: repoRoot,
  });
  for (const scriptPath of [
    "deploy/sidecar/scripts/erhua-legacy-cron-observation-smoke.sh",
    "deploy/sidecar/scripts/retire-erhua-legacy-cron-production.sh",
    "deploy/sidecar/scripts/retire-xiaoman-legacy-cron-production.sh",
    "deploy/sidecar/scripts/erhua-morning-brief-timer-observation-smoke.sh",
    "deploy/sidecar/scripts/erhua-morning-brief-worker.sh",
    "deploy/sidecar/scripts/erhua-morning-brief-one-shot-production.sh",
    "deploy/sidecar/scripts/activate-erhua-morning-brief-production.sh",
    "deploy/sidecar/scripts/rollback-erhua-morning-brief-production.sh",
    "deploy/sidecar/scripts/qiwe-webhook-ingress-production.sh",
    "deploy/sidecar/scripts/qiwe-webhook-provider-callback-reviewed-command.sh",
  ]) {
    execFileSync("bash", ["-n", scriptPath], { cwd: repoRoot });
  }
  execFileSync("bash", ["-n", "deploy/runner/wait-deploy-result.sh"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-resolve-restart-targets.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-collect-release-deploy-results.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-wait-deploy-result.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-resolve-release-restart-targets.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-resolve-release-deploy-base.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-validate-legacy-runner-bootstrap.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-deploy-runner-poller.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-deploy-runner-promotion.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-pre-promotion-space-runtime-quiesce.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-production-timer-activation-runner.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-production-observation-runner.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-production-worker-run-evidence-smoke.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-smoke-release-erhua-profile-gate.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-production-hermes-cron-apply-runner.mjs"], {
    cwd: repoRoot,
  });
  execFileSync(
    "node",
    ["tools/deploy/test-production-legacy-cron-retirement-runner.mjs"],
    {
      cwd: repoRoot,
    }
  );
  execFileSync("node", ["tools/deploy/test-production-runtime-one-shot-runner.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("python3", ["-I", "-B", "tools/deploy/test_welcome_card_lifecycle.py"], {
    cwd: repoRoot,
  });
  execFileSync(
    "node",
    ["tools/deploy/test-xiaoman-creative-profile-candidates-production-apply.mjs"],
    {
      cwd: repoRoot,
    }
  );
  execFileSync("node", ["tools/deploy/test-hermes-cron-snapshot-install.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-hermes-cron-snapshot-observation.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-promote-release-tree.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-promote-existing-release-metadata.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-fetch-cos-artifact-permissions.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-release-systemd-install.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-release-systemd-rollback.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-erhua-legacy-cron-observation.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-erhua-legacy-cron-retirement.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-xiaoman-legacy-cron-retirement.mjs"], {
    cwd: repoRoot,
  });
  execFileSync(
    "node",
    ["tools/deploy/test-erhua-morning-brief-production-activation.mjs"],
    { cwd: repoRoot }
  );
  execFileSync(
    "node",
    ["tools/deploy/test-staging-runtime-prerequisite-observation.mjs"],
    { cwd: repoRoot }
  );
  execFileSync("node", ["tools/deploy/test-staging-runtime-values-observation.mjs"], {
    cwd: repoRoot,
  });
  execFileSync(
    "node",
    ["tools/deploy/test-huabaosi-image-production-observation.mjs"],
    { cwd: repoRoot }
  );
  execFileSync("node", ["tools/deploy/test-huabaosi-image-production-canary.mjs"], {
    cwd: repoRoot,
  });
  execFileSync(
    "node",
    ["tools/deploy/test-huabaosi-image-production-canary-evidence.mjs"],
    { cwd: repoRoot }
  );
  execFileSync("node", ["tools/deploy/test-huabaosi-image-staging-readiness.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-huabaosi-image-production-activation.mjs"], {
    cwd: repoRoot,
  });
  execFileSync(
    "node",
    ["tools/deploy/test-huabaosi-feishu-mirror-production-observation.mjs"],
    { cwd: repoRoot }
  );
  execFileSync(
    "node",
    ["tools/deploy/test-huabaosi-feishu-mirror-production-activation.mjs"],
    { cwd: repoRoot }
  );
  execFileSync("node", ["tools/deploy/test-huabaosi-wecom-observation.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-huabaosi-wecom-canary-observation.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-qiwe-image-staging-smoke.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-qiwe-image-production-observation.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-space-automation-runtime-production.mjs"], {
    cwd: repoRoot,
  });
  execFileSync("node", ["tools/deploy/test-xiaoman-image-send-staging-evidence.mjs"], {
    cwd: repoRoot,
  });
  execFileSync(
    "node",
    ["tools/deploy/test-xiaoman-production-observation-contracts.mjs"],
    { cwd: repoRoot }
  );
  execFileSync("node", ["tools/deploy/test-xiaoman-profile-bundle-observation.mjs"], {
    cwd: repoRoot,
  });
} catch (error) {
  addError(`deploy runner shell syntax check failed: ${error.message}`);
}

const packageJson = JSON.parse(readText("package.json"));
if (!packageJson.scripts?.["deploy:runner:check"]) {
  addError("package.json: missing deploy:runner:check");
}
if (!packageJson.scripts?.["check:light"]?.includes("pnpm deploy:runner:check")) {
  addError("package.json: check:light must include pnpm deploy:runner:check");
}

if (exists("tools/deploy/build-deploy-bundle.mjs")) {
  const builder = readText("tools/deploy/build-deploy-bundle.mjs");
  for (const fragment of [
    "deploy/runner/qintopia-agent-os-deploy-runner",
    "deploy/runner/poll-deploy-requests.sh",
    "deploy/runner/install-release-systemd-units.sh",
    "deploy/runner/install-hermes-core-systemd-units.sh",
    "deploy/runner/qintopia-hermes-core-launcher",
    "deploy/runner/quiesce-space-automation-runtime.sh",
    "deploy/runner/deploy-request.schema.json",
    "agents/erhua/config.template.yaml",
    "runtime/hermes/render_profile_overlay.py",
    "runtime/hermes/migrate_erhua_livecool_env.py",
    "runtime/hermes/profile_transaction.py",
    "runtime/hermes/verify_runtime_provider.py",
    "deploy/runner/wait-deploy-result.sh",
    "deploy/restart-target-rules.yaml",
    "tools/deploy/collect-release-deploy-results.mjs",
    "tools/deploy/resolve-release-deploy-base.mjs",
    "tools/deploy/resolve-release-restart-targets.mjs",
    "tools/deploy/resolve-restart-targets.mjs",
    "tools/deploy/render-hermes-core-systemd-unit.mjs",
    "deploy/sidecar/scripts/fetch-cos-artifact.sh",
    "deploy/sidecar/scripts/staging-runtime-prerequisite-observation-smoke.sh",
    "deploy/sidecar/scripts/huabaosi-image-generation-staging-readiness-smoke.sh",
    "deploy/sidecar/scripts/huabaosi-image-generation-staging-smoke.sh",
    "deploy/sidecar/scripts/huabaosi-image-generation-production-observation-smoke.sh",
    "deploy/sidecar/scripts/huabaosi-feishu-artifact-mirror-production-observation-smoke.sh",
    "deploy/sidecar/scripts/activate-huabaosi-feishu-artifact-mirror-production.sh",
    "deploy/sidecar/scripts/rollback-huabaosi-feishu-artifact-mirror-production.sh",
    "deploy/sidecar/scripts/apply-xiaoman-feishu-poster-production-config.py",
    "deploy/sidecar/scripts/apply-xiaoman-conversation-policies-production.py",
    "deploy/sidecar/scripts/xiaoman-shared-db-password-rollover-production.py",
    "deploy/sidecar/scripts/huabaosi-wecom-canary-observation-smoke.sh",
    "deploy/sidecar/scripts/huabaosi-wecom-gateway-observation-smoke.sh",
    "deploy/sidecar/scripts/install-coscli.sh",
    "deploy/sidecar/scripts/qiwe-image-send-staging-readiness-smoke.sh",
    "deploy/sidecar/scripts/qiwe-image-send-staging-smoke.sh",
    "deploy/sidecar/scripts/qiwe-image-send-production-observation-smoke.sh",
    "deploy/sidecar/scripts/activate-qiwe-image-callback-bridge-production.sh",
    "deploy/sidecar/scripts/rollback-qiwe-image-callback-bridge-production.sh",
    "deploy/sidecar/scripts/erhua-legacy-cron-observation-smoke.sh",
    "deploy/sidecar/scripts/retire-erhua-legacy-cron-production.sh",
    "deploy/sidecar/scripts/retire-xiaoman-legacy-cron-production.sh",
    "deploy/sidecar/scripts/erhua-morning-brief-timer-observation-smoke.sh",
    "deploy/sidecar/scripts/erhua-morning-brief-worker.sh",
    "deploy/sidecar/scripts/erhua-morning-brief-one-shot-production.sh",
    "deploy/sidecar/scripts/activate-erhua-morning-brief-production.sh",
    "deploy/sidecar/scripts/rollback-erhua-morning-brief-production.sh",
    "deploy/sidecar/scripts/erhua-activity-recruitment-worker.sh",
    "deploy/sidecar/scripts/apply-erhua-activity-recruitment-hermes-cron.sh",
    "deploy/sidecar/scripts/activate-qiwe-image-send-production.sh",
    "deploy/sidecar/scripts/rollback-qiwe-image-send-production.sh",
    "deploy/sidecar/scripts/activate-space-automation-runtime-production.sh",
    "deploy/sidecar/scripts/rollback-space-automation-runtime-production.sh",
    "deploy/sidecar/scripts/space-automation-runtime-production-observation-smoke.sh",
    "runtime/nginx/templates/qiwe-webhook.location.conf.template",
    "runtime/nginx/templates/qiwe-webhook.disabled.conf",
    "deploy/sidecar/scripts/apply-xiaoman-activity-read-through-production-config.py",
    "deploy/sidecar/scripts/apply-xiaoman-daily-case-report-production-config.py",
    "deploy/sidecar/scripts/xiaoman-daily-case-report-auto-publish-worker.sh",
    "deploy/sidecar/scripts/xiaoman-daily-case-report-auto-publish-backfill.sh",
    "deploy/sidecar/scripts/repair-xiaoman-daily-case-report-production-approval.sh",
    "deploy/sidecar/scripts/repair-xiaoman-daily-case-report-read-through-production.sh",
    "deploy/sidecar/scripts/repair-xiaoman-daily-case-report-chat-id-production.sh",
    "deploy/sidecar/scripts/enable-qiwe-image-send-intro-text-production.sh",
    "deploy/sidecar/scripts/xiaoman-daily-case-report-auto-publish-production-observation-smoke.sh",
    "deploy/sidecar/scripts/activate-xiaoman-daily-case-report-auto-publish-production.sh",
    "deploy/sidecar/scripts/rollback-xiaoman-daily-case-report-auto-publish-production.sh",
    "deploy/sidecar/scripts/production-worker-run-evidence-smoke.sh",
    "deploy/sidecar/scripts/hermes-cron-snapshot-observation-smoke.sh",
    "deploy/sidecar/scripts/hermes-cron-live-parity-observation-smoke.sh",
    "deploy/sidecar/scripts/apply-xiaoman-weekly-recruitment-production-config.sh",
    "deploy/sidecar/scripts/xiaoman-weekly-recruitment-worker.sh",
    "deploy/sidecar/scripts/xiaoman-weekly-recruitment-production-observation-smoke.sh",
    "deploy/sidecar/scripts/activate-xiaoman-weekly-recruitment-production.sh",
    "deploy/sidecar/scripts/rollback-xiaoman-weekly-recruitment-production.sh",
    "deploy/sidecar/scripts/apply-xiaoman-weekly-plan-confirmation-production-config.sh",
    "deploy/sidecar/scripts/xiaoman-weekly-plan-confirmation-worker.sh",
    "deploy/sidecar/scripts/xiaoman-weekly-plan-confirmation-production-observation-smoke.sh",
    "deploy/sidecar/scripts/activate-xiaoman-weekly-plan-confirmation-production.sh",
    "deploy/sidecar/scripts/rollback-xiaoman-weekly-plan-confirmation-production.sh",
    "deploy/sidecar/scripts/operations-downstream-timers-observation-smoke.sh",
    "deploy/sidecar/scripts/operations-group-send-ready-timer-observation-smoke.sh",
    "deploy/sidecar/scripts/erhua-morning-brief-worker.sh",
    "deploy/sidecar/scripts/erhua-morning-brief-timer-observation-smoke.sh",
    "deploy/sidecar/scripts/activate-erhua-morning-brief-production.sh",
    "deploy/sidecar/scripts/rollback-erhua-morning-brief-production.sh",
    "deploy/sidecar/scripts/qiwe-webhook-ingress-production.sh",
    "deploy/sidecar/scripts/qiwe-webhook-provider-callback-reviewed-command.sh",
    "deploy/sidecar/scripts/xiaoman-activity-downstream-observation-smoke.sh",
    "deploy/sidecar/scripts/xiaoman-activity-image-generation-starter-observation-smoke.sh",
    "deploy/sidecar/scripts/xiaoman-activity-production-preflight-smoke.sh",
    "deploy/sidecar/scripts/xiaoman-activity-promotion-starter-timer-observation-smoke.sh",
    "deploy/sidecar/scripts/xiaoman-activity-send-request-starter-observation-smoke.sh",
    "deploy/sidecar/scripts/xiaoman-activity-signal-timer-observation-smoke.sh",
    "deploy/sidecar/scripts/xiaoman-profile-bundle-observation-smoke.sh",
    "agents/xiaoman/profile-bundle",
    "workflows/erhua-morning-brief",
    "workflows/xiaoman-daily-case-report",
    "workflows/xiaoman-weekly-loop",
    "skills/qintopia-weather/scripts/qintopia-erhua-weather-broadcast.py",
    "workflows/erhua-morning-brief",
  ]) {
    if (!builder.includes(fragment)) {
      addError(`tools/deploy/build-deploy-bundle.mjs: must package ${fragment}`);
    }
  }
}

if (exists("deploy/runner/qintopia-agent-os-deploy-runner")) {
  const runner = readText("deploy/runner/qintopia-agent-os-deploy-runner");
  for (const fragment of [
    "install-release-systemd-units.sh",
    '--release-root "$RELEASE_ROOT"',
    '--release-sha "$release_sha"',
  ]) {
    if (!runner.includes(fragment)) {
      addError(`deploy runner must install release systemd units (${fragment})`);
    }
  }
}

if (exists("deploy/runner/install-release-systemd-units.sh")) {
  const installer = readText("deploy/runner/install-release-systemd-units.sh");
  for (const fragment of [
    "render-systemd-units.sh",
    '--qiwe-artifact-dir "${release_dir}/sidecar-profiles/qiwe-production"',
    "qintopia-agentos-xiaoman-activity-signal-worker.timer",
    "qintopia-agentos-xiaoman-activity-promotion-starter-worker.timer",
    "qintopia-agentos-xiaoman-activity-image-generation-starter-worker.timer",
    "qintopia-agentos-xiaoman-activity-send-request-starter-worker.timer",
    "qintopia-agentos-erhua-morning-brief.service",
    "qintopia-agentos-erhua-morning-brief.timer",
    "qintopia-agentos-operations-intake.service",
    "qintopia-agentos-xiaoman-poster-notification-starter.service",
    "qintopia-agentos-xiaoman-poster-notification-starter.timer",
    "qintopia-agentos-xiaoman-feishu-poster-preflight.service",
    "qintopia-agentos-xiaoman-feishu-poster-delivery.service",
    "qintopia-agentos-xiaoman-feishu-poster-delivery.timer",
    "qintopia-agentos-xiaoman-feishu-internal-group-poster-preflight.service",
    "qintopia-agentos-xiaoman-feishu-internal-group-poster-delivery.service",
    "qintopia-agentos-xiaoman-feishu-internal-group-poster-delivery.timer",
    "qintopia-agentos-xiaoman-poster-review-callback.service",
    "qintopia-agentos-operations-group-send-ready.timer",
    "qintopia-agentos-xiaoman-daily-case-report-auto-publish.service",
    "qintopia-agentos-xiaoman-daily-case-report-auto-publish.timer",
    '"$systemctl_bin" daemon-reload',
    "runner_unit_files=(",
    "qintopia-agent-os-deploy-runner.service",
    "qintopia-agent-os-deploy-runner.timer",
    'source_path="${release_dir}/deploy/runner/${unit_file}"',
    'sidecar_env_file="/etc/qintopia/message-sidecar.env"',
    "normalize_production_sidecar_env_metadata",
    'chown root:ubuntu "$env_file"',
    'chmod 0640 "$env_file"',
    'ubuntu_user_systemd_unit_dir="/home/ubuntu/.config/systemd/user"',
    'erhua_profile_scripts_dir="/home/ubuntu/.hermes/profiles/erhua/scripts"',
    'xiaoman_profile_scripts_dir="/home/ubuntu/.hermes/profiles/xiaoman/scripts"',
    'hermes_cron_snapshot_root="/home/ubuntu/.local/state/qintopia-agentos/hermes-cron-snapshot"',
    "prepare_ubuntu_owned_directory",
    "flags = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC",
    "os.O_NOFOLLOW",
    'current_fd = os.open("/", flags)',
    "next_fd = os.open(segment, flags, dir_fd=current_fd)",
    "os.mkdir(segment, leaf_mode if is_target else 0o755, dir_fd=current_fd)",
    "path components must be non-symlink directories",
    "os.fchown(target_fd, ubuntu_uid, ubuntu_gid)",
    "os.fchmod(target_fd, leaf_mode)",
    'pwd.getpwnam("ubuntu")',
    'grp.getgrnam("ubuntu")',
    "prepare_ubuntu_owned_directory \\",
    '"$ubuntu_user_systemd_unit_dir"',
    '"/home/ubuntu/.config/systemd/user"',
    '"ubuntu user systemd unit directory"',
    '"$erhua_profile_scripts_dir"',
    '"/home/ubuntu/.hermes/profiles/erhua/scripts"',
    '"Erhua profile-local Hermes scripts directory"',
    '"$xiaoman_profile_scripts_dir"',
    '"/home/ubuntu/.hermes/profiles/xiaoman/scripts"',
    '"Xiaoman profile-local Hermes scripts directory"',
    '"$hermes_cron_snapshot_root"',
    '"/home/ubuntu/.local/state/qintopia-agentos/hermes-cron-snapshot"',
    '"Hermes cron snapshot root"',
  ]) {
    if (!installer.includes(fragment)) {
      addError(`release systemd installer is missing ${fragment}`);
    }
  }
  for (const forbidden of ["eval ", "bash -c", "ssh "]) {
    if (installer.includes(forbidden)) {
      addError(`release systemd installer must not contain ${forbidden}`);
    }
  }
}

if (exists("deploy/runner/qintopia-agent-os-deploy-runner.service")) {
  const runnerService = readText(
    "deploy/runner/qintopia-agent-os-deploy-runner.service"
  );
  for (const fragment of [
    "User=root",
    "Group=root",
    "StateDirectory=qintopia-agent-os-deploy",
    "StateDirectoryMode=0700",
    "WorkingDirectory=/var/lib/qintopia-agent-os-deploy",
    "Environment=QINTOPIA_DEPLOY_RUNNER_STATE_DIR=/var/lib/qintopia-agent-os-deploy",
    "/var/lib/qintopia-agent-os-deploy",
    "/etc/nginx/snippets",
  ]) {
    if (!runnerService.includes(fragment)) {
      addError(`deploy runner service is missing ${fragment}`);
    }
  }
  if (
    runnerService.includes(
      "WorkingDirectory=/home/ubuntu/qintopia-agent-os-releases/current"
    )
  ) {
    addError("deploy runner service must not write COSCLI state under release/current");
  }
}

if (exists("deploy/sidecar/scripts/render-systemd-units.sh")) {
  const renderer = readText("deploy/sidecar/scripts/render-systemd-units.sh");
  for (const fragment of [
    'QIWE_BIN="${QIWE_ARTIFACT_DIR}/qintopia-message-sidecar"',
    "qintopia-agentos-qiwe-image-send-preflight.service",
    "qintopia-agentos-qiwe-image-send-worker.service",
    "qintopia-agentos-space-automation-execution-worker.service",
    "run-space-automation-execution-worker --apply",
    "qintopia-agentos-xiaoman-daily-case-report-auto-publish.service",
    "xiaoman-daily-case-report-auto-publish-worker.sh",
    "qintopia-agentos-xiaoman-daily-case-report-auto-publish.timer",
    "*-*-* 09:00:00",
    "run-xiaoman-feishu-poster-delivery --once --apply --conversation-scope direct",
    "run-xiaoman-feishu-poster-delivery --once --apply --conversation-scope group",
    "xiaoman-feishu-poster-preflight --conversation-scope direct",
    "xiaoman-feishu-poster-preflight --conversation-scope group",
    'grep -F " ${QIWE_BIN} "',
    'grep -F " ${BIN} "',
    "qintopia-agentos-erhua-morning-brief.service",
    "qintopia-agentos-erhua-morning-brief.timer",
    "erhua-morning-brief-worker.sh",
    "QINTOPIA_ERHUA_MORNING_BRIEF_PYTHON=/home/ubuntu/.hermes/hermes-agent/venv/bin/python",
  ]) {
    if (!renderer.includes(fragment)) {
      addError(`release systemd renderer is missing ${fragment}`);
    }
  }
  if (countExactOccurrences(renderer, '    "$QIWE_BIN"') !== 3) {
    addError(
      "release systemd renderer must bind exactly the QiWe preflight, image worker, and Space automation worker to the companion binary"
    );
  }
}

if (errors.length > 0) {
  console.error("Deploy runner check failed:");
  for (const error of errors) {
    console.error(`- ${error}`);
  }
  process.exit(1);
}

console.log("Deploy runner check passed.");
