import assert from "node:assert/strict";
import { verifiedBase } from "./verified-release-base.mjs";
import fs from "node:fs";
import YAML from "yaml";

const sha = "e".repeat(40);
const run = {
  display_title: "正式部署 · 待核验 v1.0.0",
  head_sha: sha,
  id: 3,
  event: "workflow_dispatch",
  head_branch: "master",
  status: "completed",
  conclusion: "success",
};
const preview = { ...run, id: 4, display_title: "预演 · 不切换生产 v1.0.1" };
const receipt = {
  status: "succeeded",
  environment: "production",
  commit_sha: sha,
  release_sha: sha,
  runtime_sha: sha,
  deploy_bundle_sha: sha,
  current_target: "/opt/releases/" + sha,
  rollback: { attempted: false },
  checks: [
    { name: "release-processes", status: "passed", detail: JSON.stringify({ sha }) },
  ],
};
const log = (r) => "Deploy result succeeded: succeeded\n" + JSON.stringify(r, null, 2);
assert.equal(
  verifiedBase([preview, run], (id) => {
    assert.equal(id, 3);
    return log(receipt);
  }),
  sha
);
assert.equal(
  verifiedBase([{ ...run, event: "release", head_branch: "v1.0.0" }], () =>
    log(receipt)
  ),
  sha
);
for (const r of [
  { status: "dry_run_succeeded" },
  { checks: [] },
  { current_target: "/other" },
  { runtime_sha: "f".repeat(40) },
  { rollback: { attempted: true } },
]) {
  assert.throws(() => verifiedBase([run], () => log({ ...receipt, ...r })));
}
for (const runs of [
  [preview],
  [],
  [{ ...run, conclusion: "failure" }, run],
  [{ ...run, head_branch: "other" }],
]) {
  assert.throws(() => verifiedBase(runs, () => log(receipt)));
}
assert.throws(() => verifiedBase([run], () => log(receipt) + "\n" + log(receipt)));
const workflow = YAML.parse(
  fs.readFileSync(".github/workflows/deploy-production.yml", "utf8")
);
const build = workflow.jobs["build-release-artifacts"];
const request = workflow.jobs["request-deploy"];
const admission = build.steps.findIndex((s) => s.id === "admission");
assert.ok(
  admission > 0 &&
    admission <
      build.steps.findIndex((s) => s.name === "Build release sidecar artifact")
);
assert.match(build.if, /!github.event.release.prerelease/);
for (const j of [build, request]) {
  assert.equal(j.steps[0].with.ref, "${{ github.sha }}");
  assert.equal(j.permissions.actions, "read");
}
assert.equal(request.environment.deployment, request.env.FORMAL_DEPLOYMENT);
assert.equal(workflow.on.workflow_dispatch.inputs.dry_run.default, true);
const resolve = request.steps.find((s) => s.id === "resolve");
assert.match(resolve.run, /VERIFIED_RELEASE_BASE=.*preflight-release/);
assert.match(resolve.env.RELEASE_DEPLOY_DRY_RUN, /\|\| 'true'/);
assert.match(resolve.run, /\$base" != "\$BUILT_BASE/);
console.log("Formal history and release admission passed.");
