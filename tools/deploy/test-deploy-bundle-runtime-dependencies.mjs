#!/usr/bin/env node

import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";

const repoRoot = process.cwd();
const bundleRoot = path.join(
  repoRoot,
  "dist",
  "deploy-bundles",
  "qintopia-agent-os-deploy-bundle"
);
const payloadRoot = path.join(bundleRoot, "payload");
const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), "deploy-bundle-runtime-"));

try {
  const build = spawnSync(
    process.execPath,
    [path.join(repoRoot, "tools", "deploy", "build-deploy-bundle.mjs")],
    { cwd: repoRoot, encoding: "utf8" }
  );
  assert.equal(build.status, 0, build.stderr);

  const yamlRoot = path.join(payloadRoot, "node_modules", "yaml");
  const yamlPackage = JSON.parse(
    fs.readFileSync(path.join(yamlRoot, "package.json"), "utf8")
  );
  assert.equal(yamlPackage.name, "yaml");
  assert.equal(yamlPackage.version, "2.9.0");
  assert.deepEqual(yamlPackage.dependencies ?? {}, {});
  assertRegularTree(yamlRoot);

  const manifest = JSON.parse(
    fs.readFileSync(path.join(bundleRoot, "artifact-manifest.json"), "utf8")
  );
  const manifestPaths = manifest.files.map((entry) => entry.path);
  assert.equal(
    new Set(manifestPaths).size,
    manifestPaths.length,
    "actual deploy bundle manifest must contain unique target paths"
  );
  for (const entry of manifest.files) {
    const file = path.join(bundleRoot, entry.path);
    const content = fs.readFileSync(file);
    assert.equal(content.length, entry.size_bytes, `${entry.path} size mismatch`);
    assert.equal(
      crypto.createHash("sha256").update(content).digest("hex"),
      entry.sha256,
      `${entry.path} digest mismatch`
    );
  }
  if (process.env.QINTOPIA_HERMES_DASHBOARD_ARTIFACT_DIR) {
    const packaged = path.join(payloadRoot, "runtime/hermes/dashboard-artifact");
    assert.ok(fs.existsSync(path.join(packaged, "web_dist/index.html")));
    assert.ok(
      manifest.files.some(
        (entry) =>
          entry.path ===
          "payload/runtime/hermes/dashboard-artifact/dashboard-manifest.json"
      )
    );
    const validate = (root) =>
      spawnSync(
        "python3",
        [
          "-c",
          "import sys; from pathlib import Path; sys.path.insert(0,'runtime/hermes'); from dashboard_artifact import validate_payload,digest; p=Path(sys.argv[1]); validate_payload(p,digest(p/'dashboard-manifest.json'))",
          root,
        ],
        { cwd: repoRoot, encoding: "utf8" }
      );
    assert.equal(validate(packaged).status, 0);
    const damaged = path.join(tmpRoot, "dashboard");
    fs.cpSync(packaged, damaged, { recursive: true });
    fs.appendFileSync(path.join(damaged, "web_dist/index.html"), "tampered");
    assert.notEqual(validate(damaged).status, 0);
    fs.rmSync(path.join(damaged, "web_dist/index.html"));
    assert.notEqual(validate(damaged).status, 0);
    const rejected = spawnSync(
      process.execPath,
      [path.join(repoRoot, "tools/deploy/build-deploy-bundle.mjs")],
      {
        cwd: repoRoot,
        encoding: "utf8",
        env: {
          ...process.env,
          QINTOPIA_HERMES_DASHBOARD_ARTIFACT_DIR: path.join(tmpRoot, "missing"),
        },
      }
    );
    assert.notEqual(rejected.status, 0, "explicit missing artifact must block build");
    // Restore the valid bundle after deliberately testing the rejected build.
    const rebuilt = spawnSync(
      process.execPath,
      [path.join(repoRoot, "tools/deploy/build-deploy-bundle.mjs")],
      { cwd: repoRoot, encoding: "utf8" }
    );
    assert.equal(rebuilt.status, 0, rebuilt.stderr);
  }
  assert.deepEqual(manifest.validation.runtime_node_dependencies, [
    { name: "yaml", version: "2.9.0", dependencies: [] },
  ]);
  assert.ok(
    manifest.files.some(
      (entry) =>
        entry.path === "payload/node_modules/yaml/package.json" &&
        entry.source_path === "dependency:yaml@2.9.0/package.json"
    )
  );
  for (const relativePath of [
    "runtime/hermes/core-release-contracts/transaction-journal.schema.json",
    "tools/deploy/run-hermes-core-release-transaction.mjs",
    "tools/deploy/run-hermes-core-release-production.mjs",
    "deploy/runner/run-hermes-core-release.sh",
    "deploy/runner/install-hermes-core-systemd-units.sh",
    "deploy/runner/qintopia-hermes-core-launcher",
    "skills/qiwe/space_agent_completion.py",
    "skills/qiwe/text_delivery.py",
    "fixtures/qiwe/text-send.json",
    "runtime/hermes/repair_snapshot_permissions.py",
    "deploy/runner/install-hermes-dashboard.py",
    "deploy/runner/welcome-card-lifecycle.py",
    "skills/resident-welcome-card/systemd/qintopia-welcome-card.service",
    "skills/resident-welcome-card/welcome_host.py",
    "skills/resident-welcome-card/adapters.py",
    "skills/resident-welcome-card/profile_access.py",
    "skills/resident-welcome-card/service.py",
    "skills/resident-arrival/README.md",
    "skills/resident-arrival/SKILL.md",
    "skills/resident-arrival/__init__.py",
    "skills/resident-arrival/arrival_access.py",
    "skills/resident-arrival/arrival_host.py",
    "skills/resident-arrival/arrival_service.py",
    "skills/resident-arrival/manifest.yaml",
    "skills/resident-arrival/plugin.yaml",
    "skills/resident-arrival/profile.template.json",
    "runtime/postgres/migrations/202612010001_resident_arrival.sql",
    "skills/pms-operations/application_intake.py",
    "skills/pms-operations/production.py",
    "runtime/hermes/cron/reviewed-cron-jobs.json",
    "runtime/hermes/cron/xiaoman/weekly-plan-confirmation.job.json",
    "runtime/hermes/cron/erhua/morning-brief.job.json",
    "runtime/hermes/scripts/qintopia-hermes-cron-wrapper.template.sh",
    "runtime/hermes/scripts/qintopia_xiaoman_weekly_plan_confirmation.sh",
    "runtime/hermes/scripts/qintopia_erhua_morning_brief.sh",
  ]) {
    assert.ok(
      manifest.files.some((entry) => entry.path === `payload/${relativePath}`),
      `${relativePath} must be present in the deploy bundle`
    );
  }

  const isolatedEnvironment = {
    PATH: process.env.PATH ?? "",
    HOME: tmpRoot,
    NODE_PATH: "",
    LANG: "C",
  };
  // Check the packaged Python import graph, not the working tree. This catches
  // missing eager relative dependencies even when all parser unit tests pass.
  const pythonImports = spawnSync(
    "python3",
    [
      "-B",
      "-c",
      `
import ast, pathlib, sys
root = pathlib.Path(sys.argv[1])
package = root / 'skills/qiwe'
missing = []
for source in package.rglob('*.py'):
    if 'tests' in source.relative_to(package).parts:
        continue
    tree = ast.parse(source.read_text())
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom) or not node.level or not node.module:
            continue
        parent = source.parent
        for _ in range(node.level - 1):
            parent = parent.parent
        target = parent.joinpath(*node.module.split('.'))
        if not target.with_suffix('.py').is_file() and not (target / '__init__.py').is_file():
            missing.append(str(target.relative_to(root)))
assert not missing, 'packaged QiWe dependencies missing: ' + ', '.join(sorted(set(missing)))
print('packaged_qiwe_import_graph=passed')
`,
      payloadRoot,
    ],
    { cwd: tmpRoot, encoding: "utf8", env: isolatedEnvironment }
  );
  assert.equal(pythonImports.status, 0, pythonImports.stderr);
  const arrivalImports = spawnSync(
    "python3",
    [
      "-I",
      "-B",
      "-c",
      `
import importlib.util, json, pathlib, sys
root = pathlib.Path(sys.argv[1]).resolve()
package = root / 'skills/resident-arrival'
sys.path.insert(0, str(package))
import arrival_access, arrival_service, arrival_host
spec = importlib.util.spec_from_file_location('_packaged_resident_arrival', package / '__init__.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)
assert not plugin.enabled(), 'packaged tool must remain disabled by default'
assert json.loads(plugin.handle({})) == {'ok': False, 'error': 'tool_disabled'}
grants = json.loads((package / 'profile.template.json').read_text())['profiles']
assert grants['erhua']['enabled'] is False
assert grants['erhua']['worker_enabled'] is False
sys.path.insert(0, str(root / 'skills/resident-welcome-card'))
import adapters, profile_access, service
intake = adapters.load_intake()
for module in (arrival_access, arrival_service, arrival_host, plugin, plugin.access,
               adapters, profile_access, service, intake):
    assert pathlib.Path(module.__file__).resolve().is_relative_to(root), module.__name__
assert callable(adapters.FeishuWelcomeStore.arrival_material)
assert callable(adapters.RegisteredWeComSender)
print('packaged_resident_arrival_imports=passed')
`,
      payloadRoot,
    ],
    { cwd: tmpRoot, encoding: "utf8", env: isolatedEnvironment }
  );
  assert.equal(arrivalImports.status, 0, arrivalImports.stderr);
  const registry = runPayloadTool(
    "tools/deploy/hermes-profile-registry.mjs",
    ["--services"],
    isolatedEnvironment
  );
  assert.equal(registry.status, 0, registry.stderr);
  assert.equal(registry.stdout.trim().split("\n").length, 7);

  const readiness = runPayloadTool(
    "tools/deploy/check-hermes-wecom-readiness.mjs",
    ["--staging-home", path.join(tmpRoot, "missing-staging-home")],
    isolatedEnvironment
  );
  assert.notEqual(readiness.status, 0);
  const readinessOutput = `${readiness.stdout}\n${readiness.stderr}`;
  assert.match(readinessOutput, /hermes_wecom_readiness=blocked/);
  assert.doesNotMatch(readinessOutput, /ERR_MODULE_NOT_FOUND/);

  const parity = runPayloadTool(
    "tools/deploy/check-hermes-wecom-parity.mjs",
    [],
    isolatedEnvironment
  );
  assert.equal(parity.status, 2);
  const parityOutput = `${parity.stdout}\n${parity.stderr}`;
  assert.match(parityOutput, /hermes_wecom_parity=blocked/);
  assert.doesNotMatch(parityOutput, /ERR_MODULE_NOT_FOUND/);

  for (const [relativePath, marker] of [
    [
      "tools/deploy/plan-hermes-core-release.mjs",
      "hermes_core_release_error=invalid_invocation",
    ],
    [
      "tools/deploy/stage-hermes-core-release.mjs",
      "hermes_core_candidate_staging_error=invalid_invocation",
    ],
    [
      "tools/deploy/bootstrap-hermes-core-root.mjs",
      "hermes_core_bootstrap_error=invalid_invocation",
    ],
  ]) {
    const result = runPayloadTool(relativePath, [], isolatedEnvironment);
    assert.equal(result.status, 2, result.stderr);
    const output = `${result.stdout}\n${result.stderr}`;
    assert.match(output, new RegExp(marker));
    assert.doesNotMatch(output, /ERR_MODULE_NOT_FOUND/);
  }
} finally {
  fs.rmSync(tmpRoot, { recursive: true, force: true });
}

console.log("Deploy bundle runtime dependency test passed.");

function runPayloadTool(relativePath, args, env) {
  return spawnSync(
    process.execPath,
    [path.join(payloadRoot, ...relativePath.split("/")), ...args],
    { cwd: tmpRoot, encoding: "utf8", env }
  );
}

function assertRegularTree(root) {
  const visit = (directoryPath) => {
    for (const name of fs.readdirSync(directoryPath)) {
      const entryPath = path.join(directoryPath, name);
      const metadata = fs.lstatSync(entryPath);
      assert.equal(metadata.isSymbolicLink(), false, `${name} must not be a symlink`);
      if (metadata.isDirectory()) {
        visit(entryPath);
      } else {
        assert.equal(metadata.isFile(), true, `${name} must be a regular file`);
      }
    }
  };
  visit(root);
}
