import assert from "node:assert/strict";
import fs from "node:fs";
import YAML from "yaml";
const read = (name) =>
  YAML.parse(fs.readFileSync(".github/workflows/" + name + ".yml", "utf8"));
assert.deepEqual(fs.readdirSync(".github/workflows").sort(), [
  "ci.yml",
  "deploy-production.yml",
  "operations.yml",
  "pr-agent.yml",
  "release-please.yml",
  "rollback-production.yml",
]);
const { plan } = await import("./impact.mjs");
assert.throws(() => plan([]));
assert.equal(plan(["README.md"]).tier, "docs");
assert.equal(plan(["workflows/fireplace-alarm/tests/test_alarm.py"]).tier, "python");
for (const file of [
  "runtime/sidecar/x.rs",
  "runtime/postgres/m.sql",
  "pnpm-lock.yaml",
  "mystery",
  "deploy/runner/x.sh",
]) {
  const impact = plan(["workflows/fireplace-alarm/alarm.py", file]);
  assert.equal(impact.tier, "full");
  assert.equal(impact.business, "all");
}
assert.equal(
  plan(["workflows/comfort-reminder/ledger.py"]).business,
  "comfort-reminder"
);
assert.equal(
  plan([
    "workflows/comfort-reminder/ledger.py",
    "workflows/erhua-morning-brief/weather.py",
  ]).business,
  "all"
);
assert.equal(plan(["README.md"], true).business, "all");
const morning = "workflows/erhua-morning-brief/tests/fixtures/qunmind-ai-report.md";
const comfort = "workflows/comfort-reminder/tests/test_journal.py";
const testUnion = "comfort-reminder erhua-morning-brief";
const guide = "workflows/erhua-morning-brief/tests/business/README.md";
assert.equal(plan([guide, "fixtures/qiwe/README.md"]).tier, "docs");
assert.equal(plan([guide, morning]).business, "erhua-morning-brief");
assert.equal(plan([morning]).business, "erhua-morning-brief");
assert.equal(plan([morning, comfort, morning, "docs/README.md"]).business, testUnion);
assert.equal(plan([comfort, morning]).business, testUnion);
assert.equal(
  plan([comfort, morning, "workflows/comfort-reminder/ledger.py"]).business,
  "all"
);
for (const shared of [
  "tools/testing/lib.mjs",
  "runtime/sidecar/fixtures/sample.md",
  "runtime/sidecar/fixtures/README.md",
  "runtime/postgres/next.sql",
  "workflows/mystery/tests/fixtures/input.md",
  ".github/workflows/ci.yml",
  "skills/qiwe/adapter.py",
  "unknown",
]) {
  const p = plan([comfort, morning, shared]);
  assert.equal(p.business, "all");
  assert.equal(p.heavy, true);
}
assert.equal(plan([morning, comfort], true).business, "all");
assert.equal(plan([comfort, "skills/qiwe/adapter.py"]).recovery, true);
assert.throws(() => plan(["runtime/sidecar/a.rs\nREADME.md"]));
const ci = read("ci");
assert.equal(ci.jobs.business.permissions.contents, "read");
assert.equal(ci.jobs.business.steps.at(-1).if, "always()");
assert.ok(!ci.jobs.check.needs.includes("business"));
assert.equal(ci.jobs["build-and-probe"].permissions.contents, "read");

import { spawnSync, execFileSync } from "node:child_process";
import os from "node:os";
import path from "node:path";
import { validate } from "./dispatch.mjs";
const sha = "a".repeat(40);
const ops = read("operations");
assert.deepEqual(Object.keys(ops.on), ["workflow_dispatch"]);
assert.equal(ops.concurrency.group, "production-deploy");
assert.equal(ops.concurrency["cancel-in-progress"], false);
const temp = fs.mkdtempSync(path.join(os.tmpdir(), "ci-delivery-"));
try {
  for (const [operation, field, target, more] of [
    ["activate", "activation_targets", "erhua-morning-brief", {}],
    [
      "apply",
      "hermes_cron_apply_targets",
      "erhua-morning-brief",
      { apply_mode: "install" },
    ],
    ["retire", "legacy_cron_retirement_targets", "erhua-legacy-cron", {}],
    ["observe", "observation_targets", "qiwe-image-send", {}],
    [
      "once",
      "runtime_one_shot_target",
      "erhua-morning-brief",
      { approval: "approved-production-erhua-morning-brief-one-shot" },
    ],
  ]) {
    const input = { operation, release_sha: sha, [field]: target, ...more };
    validate(input);
    assert.throws(() => validate({ ...input, [field]: "" }));
    assert.throws(() =>
      validate({
        ...input,
        [operation === "observe" ? "activation_targets" : "observation_targets"]:
          "unrelated",
      })
    );
    const jobs = Object.values(ops.jobs).filter((j) =>
      j.if?.includes("inputs.operation == '" + operation + "'")
    );
    assert.equal(jobs.length, 1);
    const [job] = jobs;
    assert.equal(job.needs, "validate");
    assert.equal(job.environment, "production");
    const wait = job.steps.find((s) => s.run?.includes("wait-deploy-result.sh"));
    assert.equal(wait.if, undefined);
    assert.equal(wait.env.DEPLOY_REQUEST_SIGNING_KEY_ID, "production");
    assert.equal(
      wait.env.DEPLOY_REQUEST_SIGNING_KEY,
      "${{ secrets.DEPLOY_REQUEST_SIGNING_KEY }}"
    );
    const resolve = job.steps.find((s) => s.id === "resolve");
    // Execute the real allowlist; only remote ancestry and UUID sources are simulated.
    function resolveInputs(fields) {
      const env = { PATH: process.env.PATH, GITHUB_OUTPUT: path.join(temp, "output") };
      for (const [key, expression] of Object.entries(resolve.env)) {
        const name = expression.match(/github.event.inputs\.(\w+)/)[1];
        env[key] = fields[name] ?? "";
      }
      return spawnSync(
        "bash",
        ["-c", "git(){ return 0; }\nuuidgen(){ echo abcd; }\n" + resolve.run],
        { env, encoding: "utf8" }
      );
    }
    const valid = resolveInputs(input);
    assert.equal(valid.status, 0, valid.stderr);
    assert.notEqual(resolveInputs({ ...input, [field]: "invalid" }).status, 0);
    if (operation === "once")
      assert.notEqual(resolveInputs({ ...input, approval: "" }).status, 0);
  }
  assert.throws(() => validate({ operation: "unsupported" }));
  const deploy = read("deploy-production");
  for (const workflow of [ci, deploy]) {
    const probe = workflow.jobs["build-and-probe"];
    assert.deepEqual(probe.permissions, { contents: "read" });
    assert.equal(probe.steps.at(-1).uses, "./.github/actions/probe-hermes-recovery");
  }
  for (const [id, job] of Object.entries(deploy.jobs)) {
    if (["request-deploy", "build-release-artifacts"].includes(id)) continue;
    assert.equal(job.environment, undefined);
    assert.doesNotMatch(
      JSON.stringify(job),
      /DEPLOY_REQUEST_SIGNING_KEY|deployments":\s*"write/
    );
    for (const step of job.steps) {
      if (JSON.stringify(step).includes("secrets.TENCENT_COS_SECRET"))
        assert.match(step.if, /upload-cos == 'true'/);
    }
  }
  // A build-only dispatch must never evict a pending production request.
  const group = deploy.concurrency.group.replace(/\s+/g, " ");
  assert.ok(
    group.includes(
      "github.event_name == 'workflow_dispatch' && inputs.mode == 'artifacts' && format('artifacts-{0}', github.ref)"
    )
  );
  assert.ok(
    group.includes(
      "github.event_name == 'workflow_dispatch' && inputs.mode == 'recovery' && github.run_id"
    )
  );
  assert.ok(group.endsWith("|| 'production-deploy' }}"));
  assert.equal(
    deploy.concurrency["cancel-in-progress"],
    "${{ github.event_name == 'workflow_dispatch' && inputs.mode == 'artifacts' }}"
  );
  const request = deploy.jobs["request-deploy"];
  assert.ok(
    request.if.includes("!cancelled()") &&
      request.if.includes("needs.build-release-artifacts.result == 'success'")
  );
  assert.ok(request.if.includes("inputs.mode == 'deploy'"));
  const build = {
    mode: "artifacts",
    dry_run: "true",
    rollback_on_smoke_failure: "true",
    release_scope: "deploy-bundle,hermes-plugins",
    restart_targets: "qintopia-system-services",
  };
  for (const name of [
    "build_sidecar",
    "build_qiwe_sidecar",
    "build_staging_sidecar",
    "build_deploy_bundle",
  ]) {
    validate({ ...build, [name]: "true" });
    assert.throws(() =>
      validate({ ...build, [name]: "true", mode: "deploy", commit_sha: sha })
    );
  }
  validate({ ...build, mode: "recovery" });
  assert.throws(() => validate({ ...build, mode: "recovery", upload_cos: "true" }));
  assert.throws(() => validate(build));
  for (const [name, job] of Object.entries(deploy.jobs)) {
    if (name !== "request-deploy") {
      assert.equal(job.environment, undefined);
      assert.doesNotMatch(
        JSON.stringify(job),
        /upload-deploy-request|DEPLOY_REQUEST_SIGNING_KEY/
      );
    }
  }
  const script = request.steps.find(
    (s) => s.name === "Validate deploy runner contracts"
  ).run;
  const identity = [
    execFileSync("git", ["rev-parse", "HEAD"]),
    process.version,
    "10.29.2",
    execFileSync("git", ["hash-object", "pnpm-lock.yaml"]),
  ]
    .map((x) => String(x).trim())
    .join("-");
  for (const [event, checked, expect] of [
    ["release", identity, ""],
    ["release", "", "check"],
    ["release", "other", "check"],
    ["workflow_dispatch", identity, "check"],
  ]) {
    const output = execFileSync(
      "bash",
      [
        "-ec",
        'pnpm(){ if [[ "$1" == -v ]]; then echo 10.29.2; else echo check; fi; }\n' +
          script,
      ],
      {
        env: { ...process.env, GITHUB_EVENT_NAME: event, CHECKED: checked },
        encoding: "utf8",
      }
    );
    assert.equal(output.trim(), expect);
  }
} finally {
  fs.rmSync(temp, { recursive: true, force: true });
}
console.log("Delivery routing, operation allowlists and release checks passed.");

const summary = ci.jobs.check.steps[0].run;
for (const [tier, full, runtime, exit] of [
  ["docs", "false", "skipped", 0],
  ["python", "false", "skipped", 0],
  ["full", "true", "success", 0],
  ["full", "true", "cancelled", 1],
  ["full", "true", "failure", 1],
  ["full", "true", "skipped", 1],
  ["full", "false", "skipped", 1],
]) {
  const r = spawnSync("bash", ["-c", summary], {
    env: {
      TIER: tier,
      CHANGES_RESULT: "success",
      LIGHT_RESULT: "success",
      FULL_CHECK: full,
      RUNTIME_RESULT: runtime,
      RUST_QUALITY_CHECK: "false",
      RUST_QUALITY_RESULT: "skipped",
      POSTGRES_INTEGRATION_CHECK: "false",
      POSTGRES_RESULT: "skipped",
    },
  });
  assert.equal(r.status, exit);
}
const runSelection = ci.jobs.business.steps.find(
  (s) => s.name === "Run selected business tests"
).run;
const scripts = JSON.parse(fs.readFileSync("package.json", "utf8")).scripts;
const businessCommand = "tools/testing/run.mjs business";
assert.equal(scripts["test:business"], "node " + businessCommand);
function runSuites(feature, fail = "", code = "2") {
  return spawnSync(
    "bash",
    [
      "-ec",
      'node() { echo "$*"; if [[ "$*" == "$FAIL" ]]; then return "$CODE"; fi; }\n' +
        runSelection,
    ],
    { encoding: "utf8", env: { FEATURE: feature, FAIL: fail, CODE: code } }
  );
}
const suites = testUnion
  .split(" ")
  .map((feature) => businessCommand + " --feature " + feature);
for (const [input, expected] of [
  ["all", [businessCommand]],
  ["comfort-reminder", suites.slice(0, 1)],
  [testUnion, suites],
]) {
  const actual = runSuites(input);
  assert.equal(actual.status, 0, actual.stderr);
  assert.deepEqual(actual.stdout.trim().split("\n"), expected);
  for (const command of expected) {
    const failed = runSuites(input, command);
    assert.equal(failed.status, 2);
    assert.deepEqual(failed.stdout.trim().split("\n"), expected);
  }
}
for (const code of [1, 128, 139, 255]) {
  const failed = runSuites(testUnion, suites[0], String(code));
  assert.equal(failed.status, code);
  assert.deepEqual(failed.stdout.trim().split("\n"), suites);
}
for (const code of [130, 137, 143]) {
  const cancelled = runSuites(testUnion, suites[0], String(code));
  assert.equal(cancelled.status, code);
  assert.equal(cancelled.stdout.trim(), suites[0]);
}
// A child that stays alive until notified catches a deferred foreground trap.
const blockingHarness = `
  if (process.ppid !== Number(process.env.STEP_PID)) process.exit(8);
  console.log(process.argv.slice(1).join(" "));
  // Inherited stdout can stay open after the step exits. Check parentage
  // after a non-instant cleanup, independently of when spawnSync returns.
  process.once("SIGTERM", () => {
    setTimeout(() => {
      if (process.ppid !== Number(process.env.STEP_PID)) process.exit(9);
      console.log("cleaned");
      process.exit(130);
    }, 150);
  });
  setTimeout(() => { console.log("expired"); process.exit(1); }, 3000);
  process.kill(process.ppid, process.env.SIGNAL);
`;
for (const [signal, code] of [
  ["SIGINT", 130],
  ["SIGTERM", 143],
]) {
  for (const feature of ["all", "comfort-reminder", testUnion]) {
    const step = spawnSync(
      "bash",
      [
        "-ec",
        'export STEP_PID=$$; node() { exec "$NODE" -e "$PROBE" "$@"; }\n' +
          runSelection,
      ],
      {
        encoding: "utf8",
        timeout: 6000,
        env: {
          FEATURE: feature,
          SIGNAL: signal,
          NODE: process.execPath,
          PROBE: blockingHarness,
        },
      }
    );
    assert.equal(step.status, code, step.stderr);
    assert.deepEqual(step.stdout.trim().split("\n"), [
      feature === "all" ? businessCommand : suites[0],
      "cleaned",
    ]);
  }
}
for (const bad of ["", " ", "none", "unknown\nall", "all *"])
  assert.notEqual(runSuites(bad).status, 0);
const light = ci.jobs["check-light"].steps.find((s) => s.name === "Light check").run;
for (const [tier, packages, commands] of [
  [
    "docs",
    "",
    [
      "format:check",
      "lint:md",
      "commitlint:check",
      "collaboration:check",
      "policy:check",
      "secrets:check",
    ],
  ],
  [
    "python",
    "fireplace-alarm",
    [
      "workflows:check",
      "test:qiwe",
      "-B -m unittest discover -s workflows/fireplace-alarm/tests -v",
    ],
  ],
  ["full", "", ["check:light"]],
]) {
  const script = light
    .replaceAll("${{ github.event_name }}", "push")
    .replaceAll("${{ needs.changes.outputs.release-please-pr }}", "false");
  const ran = execFileSync(
    "bash",
    ["-ec", 'pnpm(){ echo "$*"; }\npython3(){ echo "$*"; }\n' + script],
    { env: { TIER: tier, PACKAGES: packages }, encoding: "utf8" }
  )
    .trim()
    .split("\n");
  assert.deepEqual(ran.slice(-commands.length), commands);
  if (tier !== "full")
    assert.ok(!ran.includes("check:runtime") && !ran.includes("check:light"));
}
const repo = "org/project";
const generated = {
  state: "open",
  base: { ref: "master", sha },
  head: {
    repo: { full_name: repo },
    sha: "b".repeat(40),
    ref: "release-please--branches--master--components--qintopia-agent-os",
  },
  body: "This PR was generated with [Release Please]",
  user: { login: "github-actions[bot]" },
};

const scratch = fs.mkdtempSync(path.join(os.tmpdir(), "change-selection-"));
try {
  const git = (...args) =>
    execFileSync("git", args, { cwd: scratch, encoding: "utf8" }).trim();
  git("init", "-q");
  const bodyStep = ci.jobs.changes.steps.find((s) => s.name === "Validate PR body");
  const template = fs.readFileSync(".github/PULL_REQUEST_TEMPLATE.md", "utf8");
  const completed = template
    .replaceAll("- [ ] ", "- [x] ")
    .replace("## Summary\n", "## Summary\n\nExample\n")
    .replace("Branch:", "Branch: ci/example")
    .replace("```text\n\n", "```text\npnpm check\n")
    .replace("Notes:", "Notes: local only");
  const eventFile = path.join(scratch, "event.json");
  const {
    body: marker,
    head: { ref: release },
    user: { login: bot },
  } = generated;
  for (const [body, code, login = "contributor", ref = "feat/example"] of [
    ["", 1],
    [template, 1],
    [completed, 0],
    [marker, 0, bot, release],
    [marker, 0, "app/github-actions", release],
    [marker, 1, bot],
    [marker, 1, "contributor", release],
    [marker, 1],
    [template, 1, bot, release],
  ]) {
    fs.writeFileSync(
      eventFile,
      JSON.stringify({
        action: "edited",
        pull_request: { body, user: { login }, head: { ref } },
      })
    );
    const run = spawnSync("bash", ["-ec", bodyStep.run], {
      env: {
        ...process.env,
        GITHUB_EVENT_NAME: "pull_request",
        GITHUB_EVENT_PATH: eventFile,
      },
      encoding: "utf8",
    });
    assert.equal(run.status, code, `${login} ${ref}: ${run.stderr}`);
    if (code === 1) assert.match(run.stderr, /PR body check failed/);
    else if (body === marker) assert.match(run.stdout, /skipped for Release Please/);
    else assert.match(run.stdout, /PR body check passed/);
  }
  fs.unlinkSync(eventFile);
  const commit = () => {
    git("add", "-A");
    git(
      "-c",
      "user.name=CI",
      "-c",
      "user.email=ci@example.invalid",
      "-c",
      "commit.gpgsign=false",
      "commit",
      "-qm",
      "fixture"
    );
    return git("rev-parse", "HEAD");
  };
  const detect = (a, b) =>
    spawnSync(process.execPath, [path.resolve("tools/ci/impact.mjs"), a, b, "diff"], {
      cwd: scratch,
      encoding: "utf8",
    });
  fs.mkdirSync(path.join(scratch, "runtime/postgres"), { recursive: true });
  fs.writeFileSync(path.join(scratch, "runtime/postgres/x.sql"), "x");
  const a = commit();
  git("mv", "runtime/postgres/x.sql", "notes.md");
  const b = commit();
  assert.match(detect(a, b).stdout, /heavy=true/);
  assert.notEqual(detect(a, a).status, 0);
  assert.notEqual(detect(a, "0".repeat(40)).status, 0);
  fs.writeFileSync(path.join(scratch, "fix.rs"), "fix");
  const c = commit();

  // A gitlink change must stay visible in both the PR and follow-up inventories,
  // even if the checkout normally ignores submodules.
  const commitIndex = (parent) =>
    git(
      "-c",
      "user.name=CI",
      "-c",
      "user.email=ci@example.invalid",
      "-c",
      "commit.gpgsign=false",
      "commit-tree",
      git("write-tree"),
      "-p",
      parent,
      "-m",
      "fixture"
    );
  git("config", "diff.ignoreSubmodules", "all");
  const pointer = (oid) =>
    git("update-index", "--add", "--cacheinfo", "160000," + oid + ",extension");
  pointer(a);
  const linkBase = commitIndex(c);
  git(
    "update-index",
    "--add",
    "--cacheinfo",
    "100644," + git("rev-parse", c + ":fix.rs") + ",README.md"
  );
  const linkPrior = commitIndex(linkBase);
  pointer(b);
  const linkHead = commitIndex(linkPrior);
  const linkPlan = JSON.parse(
    execFileSync(
      process.execPath,
      [
        path.resolve("tools/ci/review-scope.mjs"),
        linkBase,
        linkHead,
        linkBase + ".." + linkPrior,
      ],
      { cwd: scratch, encoding: "utf8" }
    )
  );
  assert.deepEqual(linkPlan.all, ["README.md", "extension"]);
  assert.deepEqual(linkPlan.priority, ["extension"]);
  assert.match(detect(linkBase, linkHead).stdout, /heavy=true/);

  // Changing a gitlink or symlink under a test-like name must never narrow CI.
  const blob = git("rev-parse", c + ":fix.rs");
  const pair = (mode, oid) => {
    git("read-tree", c);
    git("update-index", "--add", "--cacheinfo", `100644,${blob},${morning}`);
    git("update-index", "--add", "--cacheinfo", `${mode},${oid},${comfort}`);
    return commitIndex(c);
  };
  const regular = pair("100755", blob);
  const submodule = pair("160000", a);
  const symlink = pair("120000", blob);
  assert.ok(detect(c, regular).stdout.includes("business=" + testUnion));
  for (const [base, tip] of [
    [c, submodule],
    [submodule, c],
    [submodule, pair("160000", b)],
    [c, symlink],
    [symlink, c],
    [regular, symlink],
    [submodule, regular],
  ]) {
    const run = detect(base, tip);
    assert.equal(run.status, 0, run.stderr);
    assert.match(run.stdout, /^business=all$/m);
    assert.match(run.stdout, /^tier=full$/m);
    assert.match(run.stdout, /^heavy=true$/m);
    assert.match(run.stdout, /^recovery=true$/m);
  }
  git("read-tree", c);

  const head = (previous, guide) =>
    JSON.parse(
      execFileSync(
        process.execPath,
        [path.resolve("tools/ci/review-scope.mjs"), a, c, previous, "--guide"],
        { cwd: scratch, input: guide, encoding: "utf8" }
      )
    );
  const { coverage } = await import("./review-scope.mjs");
  const reportFor = (guide) => coverage(guide, c);
  const prefix = "<!-- pr-agent:review:full -->\n/commit/";
  const result = head(
    a + ".." + b,
    prefix + c + "\n**Review coverage:** files missing:\n- `fix.rs`\n"
  );
  assert.deepEqual(result.all, ["fix.rs", "notes.md", "runtime/postgres/x.sql"]);
  assert.deepEqual(result.priority, ["fix.rs"]);
  assert.deepEqual(result.report.gaps[0].paths, ["`fix.rs`"]);
  assert.equal(result.report.headMatches, true);
  assert.match(result.report.action, /Inspect all/);
  assert.match(head(b, prefix + b).report.action, /Inspect all/);
  assert.match(head(b, prefix + c + "\n... and 12 more").report.action, /Inspect all/);
  assert.equal(result.revision, a + ".." + c);
  // The same head from a different target cannot establish coverage.
  for (const old of [
    b,
    c,
    b + ".." + c,
    b + ".." + b,
    a + ".." + c,
    a + ".." + "0".repeat(40),
  ]) {
    assert.deepEqual(head(old, prefix + c).priority, result.all);
  }
  const missing = head("0".repeat(40), prefix + c);
  assert.deepEqual(missing.priority, result.all);
  const spaced = head(
    b,
    prefix + c + "\n**Review coverage:** files missing:\n\n- x.rs\n\n- y.rs\n"
  );
  assert.deepEqual(spaced.report.gaps[0].paths, ["x.rs", "y.rs"]);
  assert.equal(spaced.report.listed, 2);
  assert.match(
    head(b, prefix + c + "\n**Review coverage:** missing list\n").report.action,
    /Inspect all/
  );
  const state =
    "\n<!-- pr-agent-review-state:v1\n" +
    JSON.stringify({
      last_run: { head_sha: c, complete: true, kind: "full", excluded_files: [] },
    }) +
    "\n-->";
  assert.equal(reportFor("<!-- pr-agent:review:full -->" + state).headMatches, true);
  assert.equal(reportFor(prefix + b + state).headMatches, false);
  const retargeted = head(b + ".." + c, prefix + c + state);
  assert.equal(retargeted.report.headMatches, true);
  assert.equal(retargeted.report.baseVerified, false);
  assert.deepEqual(retargeted.priority, result.all);
  assert.match(retargeted.report.action, /Inspect all files: no base recorded/);
  for (const path of [
    "a **Review coverage:** b.md",
    "a <!-- pr-agent-review-state: b.md",
    "a file.md",
  ]) {
    const report = head(
      a + ".." + b,
      prefix +
        c +
        "\n⚠️ **Review coverage:** omitted:\n- `" +
        path +
        "`<hr>\n\n- Follow-up note\n" +
        state.replace("[]", JSON.stringify([path]))
    ).report;
    assert.equal(report.headMatches, true);
    assert.equal(report.listed, 1);
    assert.deepEqual(report.gaps[0].paths, ["`" + path + "`"]);
  }
  for (const raw of ["notes<HR>", "notes<hr>", "<hr>", "a`<hr>", "`literal<hr>`"]) {
    const current = reportFor(
      prefix + c + "\n**Review coverage:** omitted:\n- " + raw + "\n- next.md\n"
    );
    assert.deepEqual(current.gaps[0].paths, [raw, "next.md"]);
  }
  for (const [item, display, name] of [
    ["notes.md <hr>", "notes.md", "notes.md"],
    ["`notes.md` <HR/>", "`notes.md`", "notes.md"],
    ["``a`b.md``<hr />", "``a`b.md``", "a`b.md"],
    ["`notes<hr>`<hr>", "`notes<hr>`", "notes<hr>"],
  ]) {
    const current = reportFor(
      prefix +
        c +
        "\n**Review coverage:** omitted:\n- " +
        item +
        "\n- Help\n" +
        state.replace("[]", JSON.stringify([name]))
    );
    assert.equal(current.listed, 1);
    assert.deepEqual(current.gaps[0].paths, [display]);
  }
  for (const bad of [
    "",
    state.slice(0, -4),
    state + state,
    state.replace("v1", "v2"),
    state.replace("true", "false"),
    state.replace('"full"', '"partial"'),
    state.replace("[]", '["fix.rs"]'),
    state.replace("excluded_files", "unknown"),
    "\n**Review coverage:** missing entries\n" + state,
    "\n**Review coverage:** omitted\n- fix.rs\n" + state,
    "\n... and 12 more" + state,
    "\n1 chunk(s) failed" + state,
  ])
    assert.match(
      reportFor(prefix + c + bad).action,
      /Inspect all files: unbound or incomplete/
    );
  const excluded = state.replace(
    "[]",
    JSON.stringify(["fix.rs", "notes.md", "a`b.rs", "notes.md"])
  );
  for (const footer of [
    state.slice(0, -5),
    "\n<!-- pr-agent-review-state:v1\n{bad json\n-->",
    state.replace("v1", "v2"),
    excluded.replace("head_sha", "missing"),
  ]) {
    const kept = reportFor(
      prefix + c + "\n**Review coverage:** missing:\n- fix.rs\n" + footer
    );
    assert.equal(kept.headMatches, true);
    assert.equal(kept.listed, 1);
    assert.deepEqual(kept.gaps[0].paths, ["fix.rs"]);
    assert.match(kept.action, /unbound or incomplete/);
  }
  const onlyState = reportFor(prefix + c + excluded);
  assert.equal(onlyState.listed, 3);
  assert.deepEqual(onlyState.gaps[0].paths, ["fix.rs", "notes.md", "a`b.rs"]);
  assert.match(onlyState.action, /Inspect all/);
  const clipped = head(
    b,
    prefix +
      c +
      "\n**Review coverage:** omitted:\n- `fix.rs`\n- ``a`b.rs``\n... and 1 more\n" +
      "**Review coverage:** clipped:\n- `runtime/postgres/x.sql`\n" +
      excluded
  ).report;
  assert.equal(clipped.listed, 4);
  assert.deepEqual(
    clipped.gaps.map((g) => g.paths),
    [["`fix.rs`", "``a`b.rs``"], ["`runtime/postgres/x.sql`"], ["notes.md"]]
  );
  assert.match(clipped.action, /Inspect all/);
  assert.equal(reportFor(prefix + c + excluded.replace(c, b)).listed, 0);
  const incomplete = head(
    b,
    prefix +
      c +
      "\n**Review coverage:** files missing:\n- x.rs\n" +
      state.replace('"complete":true', '"complete":false')
  );
  assert.equal(incomplete.report.listed, 1);
  assert.match(incomplete.report.action, /Inspect all/);
  // Exercise a real git diff larger than execFileSync's default pipe buffer.
  // Populate the scratch index only; no long working-tree paths are needed.
  const long = "x".repeat(215);
  const files = Array.from(
    { length: 2500 },
    (_, i) => long + "/" + long + "/" + String(i).padStart(4, "0") + ".rs"
  );
  assert.ok(Buffer.byteLength(files.join("\0")) > 1024 * 1024);
  execFileSync("git", ["update-index", "-z", "--index-info"], {
    cwd: scratch,
    input: files.map((name) => "100644 " + blob + "\t" + name + "\0").join(""),
  });
  const large = commitIndex(c);
  const list = JSON.parse(
    execFileSync(
      process.execPath,
      [path.resolve("tools/ci/review-scope.mjs"), c, large],
      { cwd: scratch, encoding: "utf8", maxBuffer: 4 * 1024 * 1024 }
    )
  );
  assert.deepEqual(list.all, files);
  assert.match(detect(c, large).stdout, /heavy=true/);

  for (const stale of [
    prefix + b + "\n**Review coverage:** missed\n- old.rs\n",
    prefix + b + "\n**Review coverage:** missed\n- old.rs\n" + excluded,
    prefix + c + "\n**Review coverage:** missed\n- old.rs\n" + excluded.replace(c, b),
    "<!-- pr-agent:review:full -->\n**Review coverage:** missed\n- unbound.rs\n",
  ]) {
    const { report } = head(a + ".." + b, stale);
    assert.equal(report.headMatches, false);
    assert.equal(report.listed, 0);
    assert.deepEqual(report.gaps, []);
    assert.match(report.action, /Inspect all/);
  }
  // Git paths are bytes. Never silently merge distinct names after decoding.
  execFileSync("git", ["update-index", "-z", "--index-info"], {
    cwd: scratch,
    input: Buffer.concat(
      [0xfe, 0xff].map((n) =>
        Buffer.concat([Buffer.from("100644 " + blob + "\t"), Buffer.from([n, 0])])
      )
    ),
  });
  const invalid = commitIndex(large);
  const badNames = spawnSync(
    process.execPath,
    [path.resolve("tools/ci/review-scope.mjs"), large, invalid],
    { cwd: scratch, encoding: "utf8" }
  );
  assert.notEqual(detect(large, invalid).status, 0);
  assert.equal(badNames.stdout, "");
  assert.notEqual(badNames.status, 0);
  assert.match(badNames.stderr, /ERR_ENCODING_INVALID_ENCODED_DATA|utf-8/i);
  execFileSync(process.execPath, [
    "--input-type=module",
    "-e",
    'await import("./tools/ci/review-scope.mjs")',
  ]);
  const agent = read("pr-agent");
  const writers = agent.jobs["pr-agent"].concurrency;
  assert.equal(writers.queue, "max");
  assert.ok(!writers["cancel-in-progress"]);
  assert.match(
    writers.group,
    /github\.event\.pull_request\.number\s*\|\|\s*github\.event\.issue\.number/
  );
  const readers = [
    ...writers.group.matchAll(/startsWith\(github\.event\.comment\.body, '(\/\w+)'\)/g),
  ].map((m) => m[1]);
  assert.deepEqual(readers, [
    "/ask",
    "/describe",
    "/update_changelog",
    "/config",
    "/settings",
    "/help",
    "/similar_issue",
    "/add_docs",
    "/generate_labels",
  ]);
  // Check the actual event guard, operator order and fallback as well as the prefixes.
  assert.equal(
    writers.group.replace(/\s+/g, " "),
    "${{ github.event_name == 'issue_comment' && (" +
      readers.map((c) => `startsWith(github.event.comment.body, '${c}')`).join(" || ") +
      ") && format('pr-agent-command-{0}', github.event.comment.id) || " +
      "format('review-publisher-{0}', github.event.pull_request.number || github.event.issue.number || github.ref) }}"
  );
  const independent = (body) => readers.some((c) => body.toLowerCase().startsWith(c));
  for (const ask of ["/ask why?", "/ASK_LINE question", "/help", "/describe_pr"])
    assert.ok(independent(ask));
  for (const writer of ["/review", "/review_pr", "/improve_code", "/improve", "/other"])
    assert.ok(!independent(writer));
  const group = agent.concurrency.group;
  assert.match(group, /github\.event_name/);
  assert.match(group, /github\.event\.pull_request\.number/);
  const env = agent.jobs["pr-agent"].steps.find((s) => s.name === "Run PR-Agent").env;
  assert.equal(env["config.max_model_tokens"], env["config.custom_model_max_tokens"]);
  assert.match(env["config.max_model_tokens"], /PR_AGENT_CUSTOM_MODEL_MAX_TOKENS/);
  await checkDeepReview(agent.jobs["deep-review"]);
  async function checkDeepReview(deep) {
    assert.equal(deep.steps.length, 3);
    assert.equal(deep["timeout-minutes"], 8);
    assert.equal(deep.needs, undefined);
    assert.equal(deep.concurrency.queue, "max");
    assert.ok(!deep.concurrency["cancel-in-progress"]);
    assert.match(deep.concurrency.group, /github.event.pull_request.number/);
    assert.match(
      deep.if,
      /github.event_name == 'pull_request' && vars.PR_DEEP_REVIEW_ENABLED == 'true'/
    );
    assert.deepEqual(deep.permissions, {
      contents: "read",
      "pull-requests": "read",
      issues: "write",
    });
    const [checkout, runDeep, post] = deep.steps;
    assert.match(checkout.uses, /^actions\/checkout@[a-f0-9]{40}$/);
    assert.deepEqual(checkout.with, {
      ref: "${{ github.event.pull_request.base.sha }}",
      "fetch-depth": 0,
      "persist-credentials": false,
    });
    assert.equal(runDeep.env.GH_TOKEN, "${{ github.token }}");
    assert.equal(post.env.API_KEY, undefined);
    assert.equal(post.env.GH_TOKEN, "${{ github.token }}");
    const { eligible, prepare, review, reviewCurrent, publish, render } =
      await import("./deep-review.mjs");
    const root = process.cwd();
    const simulated = "sampleValueForReviewOnly";
    const assignment = ["API", "KEY"].join("_") + "=" + simulated;
    const blockedPlans = [],
      connections = [];
    let plan,
      base,
      head,
      mixed,
      screened,
      moved,
      rewritten,
      docsHead,
      merged,
      indexed,
      network,
      aliasOnly,
      modifiedSource,
      rejectedName,
      splitMove,
      networkWithRemoval;
    try {
      process.chdir(scratch);
      git("init", "-q", "--initial-branch=main", "deep");
      process.chdir("deep");
      for (const step of [runDeep, post]) {
        assert.equal(step.if, "hashFiles('tools/ci/deep-review.mjs') != ''");
        assert.ok(!fs.existsSync("tools/ci/deep-review.mjs"));
        assert.ok(fs.existsSync(path.join(root, "tools/ci/deep-review.mjs")));
      }
      const snapshot = () => {
        execFileSync("git", ["add", "-A"]);
        execFileSync("git", [
          "-c",
          "user.name=CI",
          "-c",
          "user.email=ci@example.invalid",
          "-c",
          "commit.gpgsign=false",
          "commit",
          "-qm",
          "fixture",
        ]);
        return execFileSync("git", ["rev-parse", "HEAD"], { encoding: "utf8" }).trim();
      };
      fs.mkdirSync("runtime/test", { recursive: true });
      fs.writeFileSync("runtime/test/README.md", "Scope");
      fs.writeFileSync("runtime/test/old.rs", "before\n");
      fs.mkdirSync("skills/example", { recursive: true });
      fs.writeFileSync("skills/example/a.py", "def call(): return check_boundary()\n");
      fs.writeFileSync("skills/example/b.py", "def read_status(): return True\n");
      const initial = snapshot();
      fs.writeFileSync("runtime/test/README.md", "Rules");
      base = snapshot();
      assert.equal(prepare(initial, base, 160000), undefined);
      fs.writeFileSync("runtime/test/README.md", "Updated rules");
      docsHead = snapshot();
      fs.writeFileSync("runtime/test/README.md", "Rules");
      fs.renameSync("runtime/test/old.rs", "runtime/test/worker.rs");
      fs.writeFileSync(
        "runtime/test/confirm.py",
        "def check_boundary(): return read_status()\n"
      );
      for (const file of ["access", "provider"])
        fs.writeFileSync(`runtime/test/${file}.rs`, "after\n");
      head = snapshot();
      plan = prepare(base, head, 160000);
      assert.equal(plan.requests.length, 4);
      assert.deepEqual(plan.gaps, []);
      assert.deepEqual(
        plan.requests[0].related
          .filter((x) => x.path.startsWith("skills/"))
          .map((x) => x.path),
        ["skills/example/a.py", "skills/example/b.py"]
      );
      assert.equal(plan.requests.flatMap((r) => r.main).length, 5);
      assert.ok(plan.requests.every((r) => r.related.some((f) => f.text === "Rules")));
      const overBudget = prepare(base, head, 12100);
      assert.deepEqual(overBudget.requests, []);
      assert.deepEqual(overBudget.gaps, ["主审超限：5 项"]);
      fs.symlinkSync("worker.rs", "runtime/test/link.rs");
      fs.writeFileSync("runtime/test/secret.py", "excluded material");
      const prior = snapshot();
      const excluded = prepare(head, prior, 160000);
      assert.deepEqual(
        excluded.gaps.sort(),
        ["路径不在允许范围：1 项", "非普通文件：1 项"].sort()
      );
      assert.ok(!JSON.stringify(excluded.requests).includes("excluded material"));
      // With a deletion, a rejected addition may also be the other side of a move.
      blockedPlans.push(prepare(base, prior, 160000));
      for (const id of [1, 2, 3, 4])
        fs.writeFileSync(`runtime/test/worker${id}.rs`, "x".repeat(80000));
      const balanced = prepare(prior, snapshot(), 160000);
      assert.deepEqual(
        balanced.requests.map((r) => r.main.length),
        [1, 1, 1, 1]
      );
      assert.ok(!balanced.gaps.some((g) => g.includes("主审超限")));
      for (const req of balanced.requests) {
        assert.match(req.messages[0].content, /事务、并发、幂等/);
        assert.deepEqual(JSON.parse(req.messages[1].content).main[0].specialties, [
          "执行与持久化",
        ]);
      }
      fs.writeFileSync("runtime/test/README.md", assignment);
      const withContext = snapshot();
      fs.writeFileSync("runtime/test/worker.rs", "updated\n");
      fs.writeFileSync("runtime/test/guide.md", assignment);
      fs.writeFileSync("runtime/test/split.md", assignment.replace("=", "=\n  "));
      fs.writeFileSync(`runtime/test/${assignment}.md`, "mock");
      const beforeGeneric = snapshot();
      const filtered = prepare(withContext, beforeGeneric, 160000);
      assert.ok(filtered.requests.length > 0);
      assert.ok(filtered.gaps.includes("内容未通过筛查：2 项"));
      assert.ok(
        filtered.gaps.some((g) => g.includes("关联全文未纳入：内容未通过筛查：1 项"))
      );
      for (const refused of [simulated, "guide.md", "split.md", "README.md"])
        assert.ok(!JSON.stringify(filtered).includes(refused));
      fs.writeFileSync("skills/example/index.ts", "export const value = 1;\n");
      const generic = snapshot();
      assert.equal(prepare(beforeGeneric, generic, 160000), undefined);
      fs.writeFileSync(
        "skills/example/index.ts",
        "export const load = () => fetch('/example');\n"
      );
      const external = prepare(generic, snapshot(), 160000);
      assert.deepEqual(external.requests[0].main[0].specialties, ["外部数据"]);
      fs.writeFileSync(
        "skills/example/index.ts",
        "export const can = () => has_access();\n"
      );
      assert.deepEqual(
        prepare(generic, snapshot(), 160000).requests[0].main[0].specialties,
        ["配置与授权"]
      );
      const distant = "runtime/test/settings.ts";
      const prefix = assignment.split("=")[0] + " = `\n" + "padding\n".repeat(15);
      fs.writeFileSync(distant, prefix + simulated + "`\n");
      const old = snapshot();
      fs.writeFileSync(
        "skills/example/command.ts",
        "if (has_access()) fetch('/example');\n"
      );
      screened = prepare(old, snapshot(), 160000);
      fs.writeFileSync(distant, prefix + simulated + "Changed`\n");
      const next = snapshot();
      const unsafe = prepare(old, next, 160000);
      assert.deepEqual(unsafe.requests, []);
      assert.ok(unsafe.gaps.includes("内容未通过筛查：1 项"));
      assert.ok(!JSON.stringify(unsafe).includes(distant));
      blockedPlans.push(unsafe);
      mixed = screened.requests.find((r) =>
        r.main.some((m) => m.path.endsWith("command.ts"))
      );
      assert.deepEqual(JSON.parse(mixed.messages[1].content).main[0].specialties, [
        "入口与确认",
        "配置与授权",
        "外部数据",
      ]);
      const renamed = "runtime/test/new-settings.ts";
      fs.renameSync(distant, renamed);
      fs.writeFileSync(
        renamed,
        "const value = `\n" + "padding\n".repeat(15) + simulated + "Changed`\n"
      );
      fs.writeFileSync("runtime/test/provider.rs", "updated provider\n");
      moved = prepare(next, snapshot(), 160000);
      fs.writeFileSync(renamed, "// retained\n" + "padding\n".repeat(15));
      fs.writeFileSync(
        "runtime/test/provider.rs",
        `const VALUE: &str = "${simulated}";\n`
      );
      const splitHead = snapshot();
      assert.match(
        execFileSync("git", ["diff", "--name-status", "-M", next, splitHead], {
          encoding: "utf8",
        }),
        /^R\d+\t.*settings.ts/m
      );
      splitMove = prepare(next, splitHead, 160000);
      fs.writeFileSync("runtime/test/provider.rs", "updated provider\n");
      fs.writeFileSync(renamed, `export const example = '${simulated}';\n`);
      fs.renameSync("runtime/test/access.rs", "runtime/test/access-new.rs");
      const rewriteHead = snapshot();
      rewritten = prepare(next, rewriteHead, 160000);
      fs.writeFileSync(
        "runtime/test/provider.rs",
        `const VALUE: &str = "${simulated}";\n`
      );
      const mergeHead = snapshot();
      merged = prepare(next, mergeHead, 160000);
      fs.writeFileSync("skills/example/index.ts", "export const value = 1;\n");
      const neutral = snapshot();
      fs.writeFileSync(
        "skills/example/index.ts",
        `import {request as send} from 'node:https'; send(options);\n`
      );
      const netHead = snapshot();
      network = prepare(neutral, netHead, 160000);
      networkWithRemoval = prepare(mergeHead, netHead, 160000);
      for (const [i, key] of ['"API_KEY"', "'ACCESS_TOKEN'", "`PASSWORD`"].entries())
        fs.writeFileSync(
          `skills/example/config${i}.ts`,
          `process.env[ ${key} ] = "${simulated}";\n`
        );
      fs.writeFileSync("skills/example/worker.ts", "export const retained = true;\n");
      indexed = prepare(netHead, snapshot(), 160000);
      const aliasSource =
        "import {request as send} from 'node:https';\nexport function run(options) {\n" +
        "  // padding\n".repeat(20);
      fs.writeFileSync("skills/example/index.ts", aliasSource + "}\n");
      const imported = snapshot();
      fs.writeFileSync(
        "skills/example/index.ts",
        aliasSource + "  send(options);\n}\n"
      );
      const beforePath = snapshot();
      aliasOnly = prepare(imported, beforePath, 160000);
      const pathExample = "skills/example/transcripts/模拟私聊原话.md";
      fs.mkdirSync(path.dirname(pathExample), { recursive: true });
      fs.writeFileSync(pathExample, "mock");
      fs.writeFileSync("skills/example/worker.ts", "export const retained = false;\n");
      rejectedName = prepare(beforePath, snapshot(), 160000);
      fs.writeFileSync("skills/example/index.ts", "export const neutral = true;\n");
      const beforeSocket = snapshot();
      let withSocket;
      for (const kind of [
        "WebSocket",
        "EventSource",
        "XMLHttpRequest",
        "WebTransport",
      ]) {
        fs.writeFileSync("skills/example/index.ts", `new ${kind}(endpoint);\n`);
        withSocket = snapshot();
        connections.push(prepare(beforeSocket, withSocket, 160000));
        const alias =
          `const Open = globalThis.${kind};\nfunction run() {\n` +
          "  // context\n".repeat(20);
        fs.writeFileSync("skills/example/index.ts", alias + "}\n");
        const declared = snapshot();
        fs.writeFileSync(
          "skills/example/index.ts",
          alias + "  new Open(endpoint);\n}\n"
        );
        const invoked = prepare(declared, snapshot(), 160000);
        assert.ok(!invoked.requests[0].main[0].diff.includes(kind));
        connections.push(invoked);
      }
      fs.writeFileSync("skills/example/index.ts", "export const neutral = true;\n");
      connections.push(prepare(withSocket, snapshot(), 160000));
      fs.writeFileSync("skills/example/settings.ts", assignment);
      fs.writeFileSync("skills/example/provider.ts", "export const label = '';\n");
      const beforeMove = snapshot();
      fs.writeFileSync("skills/example/settings.ts", "export const updated = true;\n");
      fs.writeFileSync(
        "skills/example/provider.ts",
        `export const label = '${simulated}';\n`
      );
      const afterMove = snapshot();
      assert.deepEqual(
        execFileSync("git", ["diff", "--name-status", beforeMove, afterMove], {
          encoding: "utf8",
        })
          .trim()
          .split("\n")
          .map((x) => x[0]),
        ["M", "M"]
      );
      modifiedSource = prepare(beforeMove, afterMove, 160000);
      assert.ok(modifiedSource.gaps.includes("内容未通过筛查：1 项"));
      fs.writeFileSync(pathExample, "updated");
      fs.writeFileSync("skills/example/worker.ts", "export const retained = true;\n");
      const changedPrivate = snapshot();
      blockedPlans.push(prepare(afterMove, changedPrivate, 160000));
      fs.unlinkSync("runtime/test/link.rs");
      fs.writeFileSync("runtime/test/link.rs", "regular file\n");
      fs.writeFileSync("skills/example/worker.ts", "export const retained = false;\n");
      const changedType = snapshot();
      const typePlan = prepare(changedPrivate, changedType, 160000);
      assert.ok(typePlan.gaps.includes("非普通文件：1 项"));
      blockedPlans.push(typePlan);

      // Mode changes carry no text hunk. Check both blobs, but keep independent coverage.
      fs.mkdirSync("skills/limits");
      fs.writeFileSync("skills/limits/entry.ts", "export const label = 1;\n");
      fs.symlinkSync("entry.ts", "skills/limits/README.md");
      fs.writeFileSync("skills/limits/test.ts", "x".repeat(160000));
      fs.writeFileSync("skills/limits/tests.ts", "x".repeat(160001));
      fs.writeFileSync("skills/limits/invalid.ts", Buffer.from([0xff]));
      fs.writeFileSync("skills/limits/at.ts", "a".repeat(2_000_000));
      fs.writeFileSync("skills/limits/over.ts", "b".repeat(2_000_001));
      execFileSync("git", ["config", "--local", "core.filemode", "true"]);
      const limits = snapshot();
      fs.chmodSync("skills/limits/entry.ts", 0o755);
      fs.writeFileSync("skills/limits/provider.ts", "fetch(endpoint);\n");
      const modeHead = snapshot();
      assert.match(
        execFileSync("git", ["diff", "--summary", limits, modeHead], {
          encoding: "utf8",
        }),
        /mode change 100644 => 100755 skills\/limits\/entry\.ts/
      );
      const mode = prepare(limits, modeHead, 160000);
      assert.equal(mode.requests.length, 1);
      assert.ok(mode.gaps.includes("仅元数据变化：1 项"));
      assert.ok(mode.gaps.some((g) => g.includes("关联全文未纳入：非普通文件：1 项")));
      assert.ok(mode.gaps.some((g) => g.includes("关联全文未纳入：文件超限：3 项")));
      assert.ok(mode.gaps.some((g) => g.includes("关联全文未纳入：为空或超限：1 项")));
      assert.ok(
        mode.gaps.some((g) => g.includes("关联全文未纳入：无法读取完整文件：1 项"))
      );
      assert.doesNotMatch(JSON.stringify(mode), /README\.md|invalid\.ts|tests?\.ts/);
      fs.writeFileSync("skills/limits/at.ts", "updated\n");
      const atLimit = snapshot();
      const large = prepare(limits, atLimit, 160000);
      assert.equal(large.requests.length, 1);
      assert.ok(large.gaps.includes("主审超限：1 项"));
      fs.writeFileSync("skills/limits/over.ts", "updated\n");
      const overLimit = snapshot();
      const oversize = prepare(limits, overLimit, 160000);
      assert.ok(oversize.gaps.includes("文件超限：1 项"));
      blockedPlans.push(oversize);
      fs.writeFileSync("skills/limits/invalid.ts", "updated\n");
      fs.writeFileSync("skills/limits/provider.ts", "fetch(other);\n");
      const unreadable = prepare(overLimit, snapshot(), 160000);
      assert.ok(unreadable.gaps.includes("无法读取完整文件：1 项"));
      blockedPlans.push(unreadable);
    } finally {
      process.chdir(root);
    }
    const settings = {
      API_BASE: "https://example.invalid/v1",
      API_KEY: "mock",
      PR_DEEP_REVIEW_MODEL: "openai/gpt-6.3-astra",
      PR_DEEP_REVIEW_ENABLED: "true",
      GITHUB_REPOSITORY: repo,
    };
    let calls = 0;
    const response = (body, overrides = {}) =>
      Response.json({
        model: "gpt-6.3-astra",
        choices: [
          { finish_reason: "stop", message: { content: JSON.stringify(body) } },
        ],
        ...overrides,
      });
    const bodies = [];
    const privacyResult = await review(rejectedName, settings, async (_, options) => {
      bodies.push(options.body);
      return response({ checked: [], gaps: [], findings: [] });
    });
    const privacyOutput = render(privacyResult, [], head, "run");
    assert.ok(bodies.length && privacyOutput.incomplete);
    assert.deepEqual(rejectedName.gaps, [
      "路径不在允许范围：1 项",
      "执行与持久化 关联全文未纳入：内容未通过筛查：3 项",
    ]);
    assert.ok(bodies.some((body) => body.includes("retained")));
    assert.doesNotMatch(
      JSON.stringify([bodies, rejectedName, privacyResult, privacyOutput]),
      /模拟私聊原话|\/config[0-2]\.ts|sampleValueForReviewOnly/
    );
    bodies.length = 0;
    for (const change of [
      modifiedSource,
      ...blockedPlans,
      ...connections,
      splitMove,
      moved,
      rewritten,
      merged,
      indexed,
      network,
      aliasOnly,
      networkWithRemoval,
    ]) {
      const requests = [];
      assert.ok(change, "missing network review");
      await review(change, settings, async (_, options) => {
        requests.push(options.body);
        return response({ checked: [], gaps: [], findings: [] });
      });
      if ([network, networkWithRemoval, aliasOnly, ...connections].includes(change)) {
        assert.equal(requests.length, 1);
        const main = JSON.parse(JSON.parse(requests[0]).messages[1].content).main;
        if (change === aliasOnly) assert.doesNotMatch(main[0].diff, /node:https/);
        assert.deepEqual(
          main[0].specialties,
          change === networkWithRemoval ? ["配置与授权", "外部数据"] : ["外部数据"]
        );
        continue;
      }
      assert.ok(
        requests.every((body) => !body.includes(simulated)),
        "renamed material was sent"
      );
      if (change === indexed) {
        assert.ok(requests.some((body) => body.includes("retained")));
        assert.ok(change.gaps.includes("内容未通过筛查：3 项"));
        assert.doesNotMatch(JSON.stringify(change), /\/config[0-2]\.ts/);
      } else {
        assert.equal(requests.length, 0);
        assert.doesNotMatch(
          JSON.stringify(change),
          /模拟私聊原话|sampleValueForReviewOnly/
        );
        assert.ok(change.gaps.some((g) => g.includes("人工核对")));
      }
    }
    const missing = await review(screened, settings, async (_, options) => {
      bodies.push(options.body);
      return response({
        checked: [
          {
            path: "skills/example/command.ts",
            specialties: ["入口与确认", "配置与授权"],
          },
        ],
        gaps: [],
        findings: [],
      });
    });
    assert.ok(bodies.length && bodies.every((body) => !body.includes(simulated)));
    assert.ok(
      missing.lanes.some((l) =>
        l.gaps.some((g) => g.includes("外部数据") && g.includes("command.ts"))
      )
    );
    const report = await review(plan, settings, async (url, options) => {
      calls++;
      assert.equal(url.href, "https://example.invalid/v1/chat/completions");
      assert.equal(options.redirect, "error");
      const { main } = JSON.parse(JSON.parse(options.body).messages[1].content);
      const f = {
        kind: "缺陷",
        path: main[0].path,
        side: main[0].ranges[1][2] ? "new" : "old",
        line: 1,
        contract: "审批须有授权",
        trigger: "撤权后确认",
        impact: "误批",
        control: "正常授权可确认",
      };
      await Promise.resolve();
      assert.equal(calls, 4);
      return response({
        checked: main.map(({ path, specialties }) => ({ path, specialties })),
        gaps: [],
        findings: [f, { ...f, impact: "重复执行" }],
      });
    });
    assert.equal(calls, 4);
    assert.equal(report.findings.length, 2);
    assert.equal(report.findings[0].evidence.length, 4);
    const phrase = "模拟私聊原话不得发布";
    const privacy = await review(plan, settings, async (_, options) => {
      const { main } = JSON.parse(JSON.parse(options.body).messages[1].content);
      return response({
        checked: main.map(({ path, specialties }) => ({ path, specialties })),
        gaps: [phrase],
        findings: [
          {
            kind: "待核",
            path: main[0].path,
            side: main[0].ranges[1][2] ? "new" : "old",
            line: 1,
            contract: phrase,
            trigger: phrase,
            impact: phrase,
            control: phrase,
          },
        ],
      });
    });
    const sanitized = render(privacy, [], head, "run");
    assert.ok(sanitized.incomplete);
    assert.equal(privacy.findings[0].evidence.length, 4);
    assert.ok(!JSON.stringify([privacy, sanitized]).includes(phrase));
    assert.match(sanitized.summary, /待核/);
    const suspicious = await review(plan, settings, async () =>
      response({ checked: [], gaps: [assignment], findings: [] })
    );
    const redacted = render(suspicious, [], head, "run");
    assert.ok(redacted.incomplete);
    assert.ok(
      !redacted.body.includes(simulated) && !redacted.summary.includes(simulated)
    );
    const echoed = await review(plan, settings, async (_, options) => {
      const { main } = JSON.parse(JSON.parse(options.body).messages[1].content);
      return response({
        checked: main.map(({ path, specialties }) => ({ path, specialties })),
        gaps: [],
        findings: [
          {
            kind: "缺陷",
            path: main[0].path,
            side: main[0].ranges[1][2] ? "new" : "old",
            line: 1,
            contract: "请求必须得到许可",
            trigger: simulated,
            impact: "错误写入",
            control: "正常拒绝",
          },
        ],
      });
    });
    assert.ok(
      echoed.lanes.every((l) => l.gaps.includes("发现缺少证据或位置不在材料中"))
    );
    assert.ok(!JSON.stringify(render(echoed, [], head, "run")).includes(simulated));
    const bare = await review(plan, settings, async () =>
      response({ checked: [], gaps: [simulated], findings: [] })
    );
    assert.ok(!JSON.stringify(render(bare, [], head, "run")).includes(simulated));
    const partial = await review(plan, settings, async () => {
      switch (++calls) {
        case 5:
          return new Response(null, { status: 429 });
        case 6:
          return response({}, { model: "fallback" });
        case 7:
          throw Error("gateway error");
        default:
          return response({
            checked: [],
            gaps: [],
            findings: [
              {
                ...report.findings[0],
                path: "outside",
                side: "new",
                line: 1,
                control: "test",
              },
            ],
          });
      }
    });
    assert.ok(partial.lanes.every((l) => l.gaps.length));
    assert.equal(partial.findings.length, 0);
    const local = { full_name: repo };
    const pr = {
      number: 7,
      state: "open",
      author_association: "MEMBER",
      user: { type: "User" },
      base: { ref: "master", sha: base, repo: local },
      head: { ref: "feat/a", sha: head, repo: local },
    };
    const event = { action: "opened", pull_request: pr };
    // Exercise the exact workflow shell against a local Git history, with all HTTP mocked.
    const cwd = path.join(scratch, "deep");
    execFileSync("git", ["switch", "--detach", "-q", base], { cwd });
    fs.mkdirSync(path.join(cwd, "tools/ci"), { recursive: true });
    for (const file of ["changed-paths.mjs", "review-scope.mjs", "deep-review.mjs"])
      fs.copyFileSync(
        path.join(root, "tools/ci", file),
        path.join(cwd, "tools/ci", file)
      );
    const mock = path.join(scratch, "http.cjs");
    fs.writeFileSync(
      mock,
      `const fs=require('node:fs');
      const env=process.env, mode=process.argv[2];
      const record = tag => fs.appendFileSync(env.RUNNER_TEMP+'/calls', tag+'\\n');
      if ((mode==='current') !== !!env.GH_TOKEN || (mode==='review') !== !!env.API_KEY || (mode==='review') !== !!env.API_BASE) throw Error('unexpected credentials');
      record(mode);
      global.fetch=async(url,opts)=>{
        if(String(url)==='https://api.github.com/repos/${repo}/pulls/7' && opts.headers.Authorization==='Bearer github'){
          record('github');
          if(env.CASE==='failure')return new Response('',{status:503});
          const pr=JSON.parse(fs.readFileSync(env.GITHUB_EVENT_PATH)).pull_request;
          if(env.CASE==='stale')pr.head.sha='0'.repeat(40);
          return Response.json(pr);
        }
        record('model');
        if(String(url)!=='https://example.invalid/v1/chat/completions'||opts.headers.Authorization!=='Bearer mock')throw Error('wrong target');
        const {main}=JSON.parse(JSON.parse(opts.body).messages[1].content);
        const checked=main.map(({path,specialties})=>({path,specialties}));
        return Response.json({model:'gpt-6.3-astra',choices:[{finish_reason:'stop',message:{content:JSON.stringify({checked,findings:[],gaps:[]})}}]});
      };`
    );
    for (const test of ["current", "failure", "stale", "docs", "privacy", "blocked"]) {
      const temp = fs.mkdtempSync(path.join(scratch, "entry-"));
      const eventPath = path.join(temp, "event.json");
      const input = structuredClone(event);
      if (test === "docs") input.pull_request.head.sha = docsHead;
      const fixture = { privacy: rejectedName, blocked: modifiedSource }[test];
      if (fixture) {
        const [from, to] = fixture.revision.split("..");
        execFileSync("git", ["switch", "--detach", "-q", from], { cwd });
        input.pull_request.base.sha = from;
        input.pull_request.head.sha = to;
      }
      fs.writeFileSync(eventPath, JSON.stringify(input));
      const result = spawnSync("bash", ["-e", "-c", runDeep.run], {
        cwd,
        encoding: "utf8",
        env: {
          ...settings,
          PATH: process.env.PATH,
          HOME: temp,
          CASE: test,
          GH_TOKEN: "github",
          RUNNER_TEMP: temp,
          MAX_CONTEXT: "160000",
          GITHUB_RUN_ID: "51",
          GITHUB_RUN_ATTEMPT: "1",
          GITHUB_EVENT_PATH: eventPath,
          GITHUB_EVENT_NAME: "pull_request",
          NODE_OPTIONS: `--require ${JSON.stringify(mock)}`,
        },
      });
      if (test === "docs") {
        assert.equal(result.status, 0, result.stderr);
        assert.match(result.stdout, /No additional high-risk review required/);
        assert.deepEqual(
          fs.readFileSync(path.join(temp, "calls"), "utf8").trim().split("\n"),
          ["prepare", "current", "review"]
        );
        assert.equal(
          JSON.parse(fs.readFileSync(path.join(temp, "deep-51-1.json"))),
          null
        );
        continue;
      }
      const ok = test === "current" || !!fixture;
      const expectedCalls = fixture ? (test === "blocked" ? 0 : 1) : 4;
      assert.equal(result.status, ok ? 0 : 1, result.stderr);
      assert.deepEqual(
        fs.readFileSync(path.join(temp, "calls"), "utf8").trim().split("\n"),
        [
          "prepare",
          "current",
          "github",
          ...(ok ? ["review", ...Array(expectedCalls).fill("model")] : []),
        ]
      );
      const resultFile = path.join(temp, "deep-51-1.json");
      assert.equal(fs.existsSync(resultFile), ok);
      if (!ok) continue;
      const stored = JSON.parse(fs.readFileSync(resultFile));
      if (!fixture) {
        assert.ok(!render(stored, [], head, "run").incomplete);
        continue;
      }
      const output = [];
      await assert.rejects(
        publish(
          stored,
          input,
          settings,
          async (route, method, body) => {
            if (method) return output.push(body);
            return route === "pulls/7" ? input.pull_request : [];
          },
          (text) => output.push(text)
        ),
        /Partial deep review/
      );
      assert.equal(output.length, 2);
      for (const text of output)
        assert.match(text, test === "blocked" ? /人工核对/ : /路径不在允许范围：1 项/);
      assert.doesNotMatch(
        JSON.stringify([fs.readFileSync(resultFile + ".plan", "utf8"), stored, output]),
        /模拟私聊原话|sampleValueForReviewOnly|skills\/example\/settings\.ts/
      );
    }
    let sent = 0;
    const countSend = async () => {
      sent++;
      return response({ checked: [], gaps: [], findings: [] });
    };
    for (const patch of [
      { state: "closed" },
      { head: { ...pr.head, sha: "0".repeat(40) } },
      { base: { ...pr.base, sha: "1".repeat(40) } },
    ]) {
      await assert.rejects(
        reviewCurrent(
          plan,
          event,
          settings,
          async () => ({ ...pr, ...patch }),
          countSend
        ),
        /Revision changed/
      );
    }
    await assert.rejects(
      reviewCurrent(
        plan,
        event,
        settings,
        async () => {
          throw Error("unavailable");
        },
        countSend
      ),
      /unavailable/
    );
    assert.equal(sent, 0);
    await reviewCurrent(plan, event, settings, async () => pr, countSend);
    assert.equal(sent, 4);
    for (const patch of [
      { state: "closed" },
      { author_association: "NONE" },
      { head: { ...pr.head, repo: { full_name: "another/repo" } } },
      { head: { ...pr.head, ref: release } },
      { user: { type: "Bot" } },
    ])
      assert.ok(!eligible({ ...event, pull_request: { ...pr, ...patch } }, repo));
    const writes = [];
    let current = pr,
      existing = [];
    const api = async (route, method, body) => {
      if (method) return writes.push({ route, method, body });
      if (route === "pulls/7") return current;
      if (route.startsWith("pulls/7/comments?"))
        return [
          {
            id: 18,
            commit_id: head,
            path: "runtime/test/confirm.py",
            side: "RIGHT",
            line: 1,
          },
        ];
      if (route.endsWith("page=1")) return Array(100).fill({});
      return existing;
    };
    const postReport = (data = report, env = settings) =>
      publish({ ...data, number: 7 }, event, env, api, () => {});
    await postReport(report, { ...settings, PR_DEEP_REVIEW_ENABLED: "false" });
    for (const prefix of ["issues/", "pulls/"]) {
      let saved = "";
      await assert.rejects(
        publish(
          { ...report, number: 7 },
          event,
          settings,
          async (route, ...args) => {
            if (route.startsWith(prefix)) throw Error("pagination timeout");
            return api(route, ...args);
          },
          (text) => {
            saved = text;
          }
        ),
        /pagination timeout/
      );
      assert.match(saved, /runtime\/test\/confirm\.py.*new:1/);
      assert.doesNotMatch(saved, /误批/);
    }
    assert.equal(writes.length, 0);
    await postReport();
    assert.equal(writes[0].method, "POST");
    assert.match(writes[0].body, /#discussion_r18/);
    assert.doesNotMatch(writes[0].body, /@person/);
    existing = [
      { id: 42, user: { login: bot }, body: writes[0].body },
      { id: 43, user: { login: "user" }, body: writes[0].body },
    ];
    await assert.rejects(postReport({ ...report, gaps: ["partial"] }), /Partial/);
    assert.equal(writes[1].route, "issues/comments/42");
    assert.equal(writes[1].method, "PATCH");
    assert.match(writes[1].body, /runtime\/test\/confirm\.py.*new:1/);
    assert.doesNotMatch(writes[1].body, /误批/);
    const late = { ...pr, head: { ...pr.head, sha: "1".repeat(40) } };
    await assert.rejects(
      publish(
        { ...report, number: 7, revision: `${base}..${late.head.sha}` },
        { ...event, pull_request: late },
        settings,
        api,
        () => {}
      ),
      /Revision changed/
    );
    assert.equal(writes.length, 2);
    for (const field of ["base", "head"]) {
      current = { ...pr, [field]: { ...pr[field], sha: "0".repeat(40) } };
      await assert.rejects(postReport(), /Revision changed/);
    }
    assert.equal(writes.length, 2);
    const largeReport = render(
      { ...report, gaps: ["x".repeat(65000)] },
      [],
      head,
      "run"
    );
    assert.ok(largeReport.body.length < 60000 && largeReport.summary.length > 65000);
  }
} finally {
  fs.rmSync(scratch, { recursive: true, force: true });
}

import { dispatchChecks } from "./dispatch-release-checks.mjs";
function simulate({
  pr = generated,
  file = ".release-please-manifest.json",
  moved = false,
  existing = false,
  mode = "100644",
} = {}) {
  const sent = [];
  let reads = 0;
  dispatchChecks(
    (route, body) => {
      if (route === "pulls/807")
        return moved && reads++
          ? { ...pr, head: { ...pr.head, sha: "c".repeat(40) } }
          : pr;
      if (route.startsWith("git/trees/"))
        return { tree: [{ path: file, mode, sha: route }] };
      if (route.includes("/runs?"))
        return { total_count: Number(existing && route.includes("ci.yml")) };
      assert.deepEqual(body, {
        ref: generated.head.ref,
        inputs: { release_please_pr_number: "807" },
      });
      sent.push(route);
    },
    repo,
    sha,
    "807"
  );
  return sent;
}
assert.deepEqual(simulate(), [
  "actions/workflows/ci.yml/dispatches",
  "actions/workflows/pr-agent.yml/dispatches",
]);
assert.deepEqual(simulate({ existing: true }), [
  "actions/workflows/pr-agent.yml/dispatches",
]);
for (const opts of [
  { file: ".github" },
  { mode: "120000" },
  { moved: true },
  ...[
    { state: "closed" },
    { body: "" },
    { user: { login: "other" } },
    { base: { ref: "master", sha: "old" } },
    { head: { ...generated.head, repo: { full_name: "fork" } } },
    { head: { ...generated.head, ref: "other" } },
  ].map((p) => ({ pr: { ...generated, ...p } })),
])
  assert.throws(() => simulate(opts), /release/);
