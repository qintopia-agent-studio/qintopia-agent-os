#!/usr/bin/env node

import fs from "node:fs";
import crypto from "node:crypto";
import os from "node:os";
import path from "node:path";
import process from "node:process";
import Ajv2020 from "ajv/dist/2020.js";

const repoRoot = process.cwd();
const fixedCosPrefix = "qintopia-agent-os";
const shaPattern = /^[0-9a-f]{40}$/;
const runtimeArtifactProfiles = new Set(["huabaosi-production", "qiwe-production"]);

const argValue = (name, fallback = "") => {
  const index = process.argv.indexOf(name);
  return index >= 0 ? process.argv[index + 1] || "" : fallback;
};

const splitList = (value) =>
  String(value || "")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);

const requireValue = (name, value) => {
  if (!value) {
    console.error(`${name} is required`);
    process.exit(2);
  }
  return value;
};

const requireSha = (name, value) => {
  const normalized = requireValue(name, value);
  if (!shaPattern.test(normalized)) {
    console.error(`${name} must be a lowercase 40-character git SHA`);
    process.exit(2);
  }
  return normalized;
};

const requireRuntimeArtifactProfile = (name, value) => {
  const normalized = requireValue(name, value);
  if (!runtimeArtifactProfiles.has(normalized)) {
    console.error(
      `${name} must be one of ${Array.from(runtimeArtifactProfiles).join(", ")}`
    );
    process.exit(2);
  }
  return normalized;
};

const canonicalJson = (value) => {
  if (Array.isArray(value)) {
    return `[${value.map(canonicalJson).join(",")}]`;
  }
  if (value && typeof value === "object") {
    return `{${Object.keys(value)
      .sort()
      .map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key])}`)
      .join(",")}}`;
  }
  return JSON.stringify(value);
};

const signingEnvelope = (request, signatureMetadata) => ({
  request,
  signature: signatureMetadata,
});

const signRequest = (request, signatureMetadata, signingKey) =>
  crypto
    .createHmac("sha256", signingKey)
    .update(canonicalJson(signingEnvelope(request, signatureMetadata)))
    .digest("hex");

const forbidCosPrefixOverride = () => {
  const requestedPrefix = argValue(
    "--cos-prefix",
    process.env.TENCENT_COS_PREFIX || ""
  );
  const normalized = requestedPrefix.replace(/^\/+/, "").replace(/\/+$/, "");
  if (normalized && normalized !== fixedCosPrefix) {
    console.error(
      `COS deploy request prefix is fixed to ${fixedCosPrefix}; got ${normalized}`
    );
    process.exit(2);
  }
};

const isoNow = () => new Date().toISOString();
const expiresAt = (createdAt, minutes) =>
  new Date(Date.parse(createdAt) + Number(minutes) * 60 * 1000).toISOString();

const schemaPath = path.join(repoRoot, "deploy/runner/deploy-request.schema.json");
const schema = JSON.parse(fs.readFileSync(schemaPath, "utf8"));
const ajv = new Ajv2020({ allErrors: true });
ajv.addFormat("date-time", true);
const validate = ajv.compile(schema);

const releaseScope = splitList(
  argValue(
    "--release-scope",
    process.env.DEPLOY_RELEASE_SCOPE || "deploy-bundle,hermes-plugins"
  )
);
const isHermesCoreRelease =
  releaseScope.length === 1 && releaseScope[0] === "hermes-core-release";
const coreSha256 = (name, value) => {
  const normalized = requireValue(name, value);
  if (!/^[0-9a-f]{64}$/.test(normalized)) {
    console.error(`${name} must be a lowercase 64-character SHA-256`);
    process.exit(2);
  }
  return normalized;
};
const coreVersion = (name, value) => {
  const normalized = requireValue(name, value);
  if (!/^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$/.test(normalized)) {
    console.error(`${name} must be a valid Hermes version`);
    process.exit(2);
  }
  return normalized;
};
const hermesCore = isHermesCoreRelease
  ? {
      repository: "https://github.com/NousResearch/hermes-agent.git",
      tag: requireValue(
        "--hermes-core-tag",
        argValue("--hermes-core-tag", process.env.HERMES_CORE_TAG || "")
      ),
      commit_sha: requireSha(
        "--hermes-core-commit-sha",
        argValue("--hermes-core-commit-sha", process.env.HERMES_CORE_COMMIT_SHA || "")
      ),
      source_archive_sha256: coreSha256(
        "--hermes-core-source-archive-sha256",
        argValue(
          "--hermes-core-source-archive-sha256",
          process.env.HERMES_CORE_SOURCE_ARCHIVE_SHA256 || ""
        )
      ),
      artifact_identity_sha256: coreSha256(
        "--hermes-core-artifact-identity-sha256",
        argValue(
          "--hermes-core-artifact-identity-sha256",
          process.env.HERMES_CORE_ARTIFACT_IDENTITY_SHA256 || ""
        )
      ),
      artifact_manifest_sha256: coreSha256(
        "--hermes-core-artifact-manifest-sha256",
        argValue(
          "--hermes-core-artifact-manifest-sha256",
          process.env.HERMES_CORE_ARTIFACT_MANIFEST_SHA256 || ""
        )
      ),
      previous_version: coreVersion(
        "--hermes-core-previous-version",
        argValue(
          "--hermes-core-previous-version",
          process.env.HERMES_CORE_PREVIOUS_VERSION || ""
        )
      ),
      previous_commit_sha: requireSha(
        "--hermes-core-previous-commit-sha",
        argValue(
          "--hermes-core-previous-commit-sha",
          process.env.HERMES_CORE_PREVIOUS_COMMIT_SHA || ""
        )
      ),
      archive_sha256: coreSha256(
        "--hermes-core-archive-sha256",
        argValue(
          "--hermes-core-archive-sha256",
          process.env.HERMES_CORE_ARCHIVE_SHA256 || ""
        )
      ),
    }
  : null;
if (hermesCore && !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(hermesCore.tag)) {
  console.error("--hermes-core-tag must be a valid Hermes release tag");
  process.exit(2);
}
const commitSha = isHermesCoreRelease
  ? ""
  : requireSha(
      "--commit-sha",
      argValue(
        "--commit-sha",
        process.env.DEPLOY_COMMIT_SHA || process.env.GITHUB_SHA || ""
      )
    );
const runtimeSha = isHermesCoreRelease
  ? ""
  : requireSha(
      "--runtime-sha",
      argValue("--runtime-sha", process.env.DEPLOY_RUNTIME_SHA || commitSha)
    );
const runtimeArtifactProfile = isHermesCoreRelease
  ? ""
  : requireRuntimeArtifactProfile(
      "--runtime-artifact-profile",
      argValue(
        "--runtime-artifact-profile",
        process.env.DEPLOY_RUNTIME_ARTIFACT_PROFILE || "huabaosi-production"
      )
    );
const deployBundleSha = isHermesCoreRelease
  ? ""
  : requireSha(
      "--deploy-bundle-sha",
      argValue("--deploy-bundle-sha", process.env.DEPLOY_BUNDLE_SHA || commitSha)
    );
const releaseSha = isHermesCoreRelease
  ? ""
  : requireSha(
      "--release-sha",
      argValue("--release-sha", process.env.DEPLOY_RELEASE_SHA || deployBundleSha)
    );
const restartTargets = splitList(
  argValue(
    "--restart-targets",
    process.env.DEPLOY_RESTART_TARGETS || (isHermesCoreRelease ? "hermes-core" : "")
  )
);
const bucket = requireValue(
  "TENCENT_COS_BUCKET",
  argValue("--cos-bucket", process.env.TENCENT_COS_BUCKET || "")
);
const region = requireValue(
  "TENCENT_COS_REGION",
  argValue("--cos-region", process.env.TENCENT_COS_REGION || "")
);
forbidCosPrefixOverride();
const prefix = fixedCosPrefix;
const ttlMinutes = argValue(
  "--ttl-minutes",
  process.env.DEPLOY_REQUEST_TTL_MINUTES || "60"
);
const dryRun = argValue("--dry-run", process.env.DEPLOY_DRY_RUN || "false") === "true";
const rollbackOnSmokeFailure =
  argValue(
    "--rollback-on-smoke-failure",
    process.env.DEPLOY_ROLLBACK_ON_SMOKE_FAILURE || "true"
  ) === "true";
const rollbackExpectedCurrentInput = argValue(
  "--rollback-expected-current-sha",
  process.env.DEPLOY_ROLLBACK_EXPECTED_CURRENT_SHA || ""
);
const rollbackExpectedPreviousInput = argValue(
  "--rollback-expected-previous-sha",
  process.env.DEPLOY_ROLLBACK_EXPECTED_PREVIOUS_SHA || ""
);
if (Boolean(rollbackExpectedCurrentInput) !== Boolean(rollbackExpectedPreviousInput)) {
  console.error(
    "rollback expected current and previous SHAs must be supplied together"
  );
  process.exit(2);
}
const rollbackExpectedCurrentSha = rollbackExpectedCurrentInput
  ? requireSha("--rollback-expected-current-sha", rollbackExpectedCurrentInput)
  : "";
const rollbackExpectedPreviousSha = rollbackExpectedPreviousInput
  ? requireSha("--rollback-expected-previous-sha", rollbackExpectedPreviousInput)
  : "";
if (rollbackExpectedPreviousSha && rollbackExpectedPreviousSha !== releaseSha) {
  console.error("rollback expected previous SHA must equal the requested release SHA");
  process.exit(2);
}
if (
  rollbackExpectedCurrentSha &&
  rollbackExpectedCurrentSha === rollbackExpectedPreviousSha
) {
  console.error("rollback expected current and previous SHAs must differ");
  process.exit(2);
}
const requestedBy = requireValue(
  "requested_by",
  argValue("--requested-by", process.env.GITHUB_ACTOR || os.userInfo().username)
);
const notes = argValue("--notes", process.env.DEPLOY_NOTES || "");
const profileDryRunRequestId = argValue(
  "--profile-dry-run-request-id",
  process.env.DEPLOY_PROFILE_DRY_RUN_REQUEST_ID || ""
);
const activationTargets = splitList(
  argValue("--activation-targets", process.env.DEPLOY_ACTIVATION_TARGETS || "")
);
const spaceAutomationRuntimeApproval = argValue(
  "--space-automation-runtime-approval",
  process.env.DEPLOY_SPACE_AUTOMATION_RUNTIME_APPROVAL || ""
);
const observationTargets = splitList(
  argValue("--observation-targets", process.env.DEPLOY_OBSERVATION_TARGETS || "")
);
const legacyCronRetirementTargets = splitList(
  argValue(
    "--legacy-cron-retirement-targets",
    process.env.DEPLOY_LEGACY_CRON_RETIREMENT_TARGETS || ""
  )
);
const hermesCronApplyTargets = splitList(
  argValue(
    "--hermes-cron-apply-targets",
    process.env.DEPLOY_HERMES_CRON_APPLY_TARGETS || ""
  )
);
const hermesCronApplyMode = argValue(
  "--hermes-cron-apply-mode",
  process.env.DEPLOY_HERMES_CRON_APPLY_MODE || ""
);
const runtimeOneShotTargets = splitList(
  argValue(
    "--runtime-one-shot-targets",
    process.env.DEPLOY_RUNTIME_ONE_SHOT_TARGETS || ""
  )
);
const runtimeOneShotBackfillDate = argValue(
  "--runtime-one-shot-backfill-date",
  process.env.DEPLOY_RUNTIME_ONE_SHOT_BACKFILL_DATE || ""
);
const runtimeOneShotPayloadSha256 = argValue(
  "--runtime-one-shot-payload-sha256",
  process.env.DEPLOY_RUNTIME_ONE_SHOT_PAYLOAD_SHA256 || ""
);
const runtimeOneShotApproval = argValue(
  "--runtime-one-shot-approval",
  process.env.DEPLOY_RUNTIME_ONE_SHOT_APPROVAL || ""
);
const signingKey = requireValue(
  "DEPLOY_REQUEST_SIGNING_KEY",
  argValue("--signing-key", process.env.DEPLOY_REQUEST_SIGNING_KEY || "")
);
const createdAt = isoNow();
const timestamp = createdAt.replace(/[-:]/g, "").replace(/\.\d{3}Z$/, "Z");
const requestIdentitySha = isHermesCoreRelease ? hermesCore.commit_sha : commitSha;
const live = process.env.DEPLOY_LIVE_REQUEST === "1";
const suffix = live ? crypto.randomBytes(12).toString("hex") : "";
const requestId = `deploy-${timestamp}-${requestIdentitySha.slice(0, 12)}${suffix}`;
const requestKey = `${prefix}/deploy-requests/production/requests/${requestId}.json`;
const resultKey = `${prefix}/deploy-results/production/${requestId}.json`;
const outputPath = path.resolve(
  argValue(
    "--output",
    process.env.DEPLOY_REQUEST_OUTPUT || `dist/deploy-requests/${requestId}.json`
  )
);

const request = {
  schema_version: 1,
  request_id: requestId,
  environment: "production",
  repository: "qintopia-agent-studio/qintopia-agent-os",
  requested_by: requestedBy,
  created_at: createdAt,
  expires_at: expiresAt(createdAt, ttlMinutes),
  release_scope: releaseScope,
  restart_targets: restartTargets,
  rollback_on_smoke_failure: rollbackOnSmokeFailure,
  dry_run: dryRun,
  cos: {
    bucket,
    region,
    prefix,
    request_key: requestKey,
    result_key: resultKey,
  },
  github: {
    workflow: process.env.GITHUB_WORKFLOW || "",
    run_id: process.env.GITHUB_RUN_ID || "",
    run_attempt: process.env.GITHUB_RUN_ATTEMPT || "",
    ref: process.env.GITHUB_REF || "",
    sha: process.env.GITHUB_SHA || "",
  },
  notes,
};
if (isHermesCoreRelease) {
  request.hermes_core_release = hermesCore;
} else {
  Object.assign(request, {
    commit_sha: commitSha,
    runtime_sha: runtimeSha,
    runtime_artifact_profile: runtimeArtifactProfile,
    deploy_bundle_sha: deployBundleSha,
    release_sha: releaseSha,
  });
}
if (live && !dryRun) {
  request.schema_version = 2;
  request.verified_base = requireSha("verified base", process.env.DEPLOY_VERIFIED_BASE);
}
if (rollbackExpectedCurrentSha) {
  request.release_rollback = {
    expected_current_sha: rollbackExpectedCurrentSha,
    expected_previous_sha: rollbackExpectedPreviousSha,
  };
}
if (profileDryRunRequestId) {
  request.profile_dry_run_request_id = profileDryRunRequestId;
}
if (activationTargets.length > 0) {
  request.activation = { targets: activationTargets };
  if (activationTargets.includes("space-automation-runtime")) {
    request.activation.approval = spaceAutomationRuntimeApproval;
  }
}
if (observationTargets.length > 0) {
  request.observation = { targets: observationTargets };
}
if (legacyCronRetirementTargets.length > 0) {
  request.legacy_cron_retirement = { targets: legacyCronRetirementTargets };
}
if (hermesCronApplyTargets.length > 0) {
  request.hermes_cron_apply = {
    targets: hermesCronApplyTargets,
    mode: hermesCronApplyMode,
  };
}
if (runtimeOneShotTargets.length > 0) {
  request.runtime_one_shot = {
    targets: runtimeOneShotTargets,
    approval: runtimeOneShotApproval,
  };
  if (runtimeOneShotBackfillDate) {
    request.runtime_one_shot.backfill_date = runtimeOneShotBackfillDate;
  }
  if (runtimeOneShotPayloadSha256) {
    request.runtime_one_shot.payload_sha256 = runtimeOneShotPayloadSha256;
  }
}

const signatureMetadata = {
  algorithm: "hmac-sha256",
  issuer: "github-actions",
  key_id: process.env.DEPLOY_REQUEST_SIGNING_KEY_ID || "production",
  signed_at: isoNow(),
};
request.signature = {
  ...signatureMetadata,
  value: signRequest(request, signatureMetadata, signingKey),
};

if (!validate(request)) {
  console.error("Deploy request validation failed:");
  for (const error of validate.errors || []) {
    console.error(`- ${error.instancePath || "/"} ${error.message}`);
  }
  process.exit(1);
}

fs.mkdirSync(path.dirname(outputPath), { recursive: true });
fs.writeFileSync(outputPath, `${JSON.stringify(request, null, 2)}\n`);

console.log(`Deploy request: ${outputPath}`);
console.log(`Request key: ${requestKey}`);
console.log(`Result key: ${resultKey}`);
