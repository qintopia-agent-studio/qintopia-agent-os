#!/usr/bin/env node

import { spawnSync } from "node:child_process";
import process from "node:process";

const runResolver = (files, extraArgs = []) =>
  spawnSync(
    "node",
    [
      "tools/deploy/resolve-restart-targets.mjs",
      "--base-ref",
      "base",
      "--head-ref",
      "head",
      ...extraArgs,
    ],
    {
      cwd: process.cwd(),
      env: {
        ...process.env,
        RESTART_TARGET_CHANGED_FILES: files.join("\n"),
      },
      encoding: "utf8",
    }
  );

const assertSuccess = (name, files, expectedTargets, extraArgs = []) => {
  const result = runResolver(files, extraArgs);
  if (result.status !== 0) {
    throw new Error(
      `${name}: expected success, got ${result.status}\nstdout:\n${result.stdout}\nstderr:\n${result.stderr}`
    );
  }
  const actual = result.stdout.trim();
  const expected = expectedTargets.join(",");
  if (actual !== expected) {
    throw new Error(`${name}: expected ${expected}, got ${actual}`);
  }
};

const assertFailure = (name, files) => {
  const result = runResolver(files);
  if (result.status === 0) {
    throw new Error(`${name}: expected failure, got success ${result.stdout}`);
  }
  if (!result.stderr.includes("unmatched production-adjacent")) {
    throw new Error(`${name}: failure did not mention unmatched files`);
  }
};

assertSuccess("docs-only", ["docs/operations/production-deploy-runner.md"], []);
assertSuccess("nested-readme", ["deploy/runner/README.md"], []);
assertSuccess("ci-metadata", [".github/workflows/ci.yml", "package.json"], []);
assertSuccess(
  "xiaoman-observation-profile-bundle",
  [
    "agents/xiaoman/agent.yaml",
    "agents/xiaoman/profile.template.yaml",
    "agents/xiaoman/profile-bundle/bundle.json",
    "agents/xiaoman/profile-bundle/templates/SOUL.md.template",
    "runtime/hermes/manifest.yaml",
  ],
  []
);
assertSuccess(
  "erhua-only",
  ["skills/qintopia-tools/variants/erhua/__init__.py"],
  ["hermes-erhua"]
);
assertSuccess(
  "erhua-csv-skill",
  ["skills/erhua-csv/__init__.py", "skills/erhua-csv/manifest.yaml"],
  ["hermes-erhua"]
);
assertSuccess(
  "qintopia-tools-manifest-metadata",
  ["skills/qintopia-tools/manifest.yaml"],
  []
);
assertSuccess(
  "erhua-runtime-validator",
  ["runtime/hermes/validate_hermes_python.py"],
  ["hermes-erhua"]
);
assertSuccess(
  "xiaoman-shared-database-entrypoints",
  [
    "deploy/sidecar/scripts/apply-xiaoman-feishu-poster-production-config.py",
    "deploy/sidecar/scripts/xiaoman-shared-db-password-rollover-production.py",
  ],
  ["hermes-erhua", "qintopia-system-services"]
);
assertSuccess(
  "sidecar-only",
  ["runtime/sidecar/src/context_tools.rs"],
  ["hermes-erhua", "qintopia-system-services"]
);
assertSuccess(
  "postgres-context-contract",
  ["skills/postgres-context/fixtures/answer-context-prepare.json"],
  ["hermes-erhua", "qintopia-system-services"]
);
assertSuccess(
  "xiaoman-activity-skill",
  [
    "skills/xiaoman-activity/__init__.py",
    "skills/xiaoman-activity/manifest.yaml",
    "skills/xiaoman-activity/plugin.yaml",
    "skills/xiaoman-activity/tests/test_xiaoman_activity.py",
  ],
  ["hermes-xiaoman"]
);
assertSuccess(
  "erhua-and-sidecar",
  ["agents/erhua/agent.yaml", "runtime/sidecar/src/context_tools.rs"],
  ["hermes-erhua", "qintopia-system-services"]
);
assertSuccess(
  "override",
  ["agents/erhua/agent.yaml"],
  ["hermes-wenyuange"],
  ["--override", "hermes-wenyuange"]
);
assertSuccess(
  "anan-managed-capability",
  [
    "agents/anan/agent.yaml",
    "agents/anan/profile.template.yaml",
    "skills/pms-operations/client.py",
  ],
  ["hermes-anan"]
);
assertSuccess(
  "shared-foundation-consumers",
  ["skills/person-foundation/__init__.py"],
  ["hermes-anan", "hermes-erhua"]
);
const welcomeCard = "skills/resident-welcome-card";
const welcomeGateways = ["hermes-anan", "hermes-silaoshi"];
const welcomeCardRoutes = [
  [welcomeGateways, ["__init__.py", "plugin.yaml"]],
  [[...welcomeGateways, "qintopia-system-services"], ["profile_access.py"]],
  [["hermes-anan"], ["profiles/anan.json"]],
  [["hermes-silaoshi"], ["profiles/silaoshi.json"]],
  [
    ["qintopia-system-services"],
    [
      "adapters.py",
      "renderer_v10.py",
      "service.py",
      "systemd/qintopia-welcome-card.service",
      "welcome_host.py",
      "workflow_client.py",
    ],
  ],
  [
    [],
    [
      "manifest.yaml",
      "render_profile.py",
      "tests/official_hermes_smoke.py",
      "tests/support.py",
      "tests/test_adapters.py",
      "tests/test_profile_access.py",
      "tests/test_service.py",
    ],
  ],
];
for (const [targets, files] of welcomeCardRoutes) {
  for (const file of files) {
    assertSuccess(`welcome-card ${file}`, [`${welcomeCard}/${file}`], targets);
  }
}
assertFailure("unassigned-welcome-card-runtime", [`${welcomeCard}/new_worker.py`]);
const residentArrival = "skills/resident-arrival";
const residentArrivalRoutes = [
  [["hermes-erhua"], ["__init__.py", "plugin.yaml"]],
  [["hermes-erhua", "qintopia-system-services"], ["arrival_access.py"]],
  [["qintopia-system-services"], ["arrival_host.py", "arrival_service.py"]],
  [
    [],
    [
      "README.md",
      "SKILL.md",
      "manifest.yaml",
      "profile.template.json",
      "tests/ledger_journey.py",
      "tests/test_arrival.py",
    ],
  ],
];
for (const [targets, files] of residentArrivalRoutes) {
  for (const file of files) {
    assertSuccess(`resident-arrival ${file}`, [`${residentArrival}/${file}`], targets);
  }
}
assertSuccess(
  "resident-arrival-combined",
  residentArrivalRoutes.flatMap(([, files]) =>
    files.map((file) => `${residentArrival}/${file}`)
  ),
  ["hermes-erhua", "qintopia-system-services"]
);
assertFailure("unassigned-resident-arrival-runtime", [
  `${residentArrival}/new_worker.py`,
]);
assertSuccess(
  "shared-sensor-skill-consumers",
  ["skills/qintopia-tuya-sensors/manifest.yaml"],
  ["hermes-erhua", "hermes-silaoshi"]
);
assertSuccess(
  "alarm-message-consumers",
  ["skills/qintopia-tuya-sensors/references/alarm-messages.json"],
  ["hermes-erhua", "hermes-silaoshi", "qintopia-system-services"]
);
assertSuccess(
  "fireplace-dispatcher",
  ["workflows/fireplace-alarm/dispatch.py"],
  ["qintopia-system-services"]
);
assertFailure("unknown-agent", ["agents/newagent/agent.yaml"]);
assertFailure("unknown-skill", ["skills/new-skill/manifest.yaml"]);

assertSuccess(
  "comfort invocation scripts",
  [
    "comfort_settings",
    "judge",
    "ledger",
    "manual_invitation",
    "resident_delivery",
    "rules",
    "shadow",
  ].map((worker) => "workflows/comfort-reminder/" + worker + ".py"),
  []
);
assertSuccess(
  "new comfort consumer",
  ["workflows/comfort-reminder/new.py"],
  ["hermes-erhua"]
);
assertSuccess(
  "mixed comfort and plugin",
  ["workflows/comfort-reminder/shadow.py", "skills/qiwe/adapter.py"],
  ["hermes-erhua", "qintopia-system-services"]
);
console.log("Restart target resolver tests passed.");
