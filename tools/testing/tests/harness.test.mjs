import assert from "node:assert/strict";
import { hasCargoConfig } from "../cargo.mjs";
import test from "node:test";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {
  validateCatalog,
  selectScenarios,
  runCount,
  safeEnvironment,
  runProcess,
  databaseSpec,
  repoRoot,
  runDirectory,
  createAllureResult,
  commandForScenario,
  resetDatabase,
} from "../lib.mjs";

test("catalog resolves full, feature, alias and parameterized scenario without duplicate execution", () => {
  const { catalog } = validateCatalog();
  const all = selectScenarios(catalog);
  assert.equal(new Set(all.map((x) => x.scenario.id)).size, all.length);
  assert.equal(selectScenarios(catalog, { feature: "erhua-morning-brief" }).length, 5);
  assert.equal(selectScenarios(catalog, { feature: "二花早报" }).length, 5);
  const one = selectScenarios(catalog, {
    scenario: "erhua-morning-brief/duplicate-send",
  });
  assert.equal(one.length, 1);
  assert.equal(one[0].scenario.target.nodeid, "test_text_delivery[duplicate-send]");
  assert.throws(() => selectScenarios(catalog, { feature: "unknown" }));
  assert.throws(() =>
    selectScenarios(catalog, { feature: "qiwe", scenario: "unknown" })
  );
  const bad = structuredClone(catalog);
  bad.businesses[0].scenarios.push(bad.businesses[0].scenarios[0]);
  assert.throws(() => validateCatalog(bad), /duplicate|collides/);
  const missing = structuredClone(catalog);
  missing.businesses[0].scenarios[0].target.path = "not-present.py";
  assert.throws(() => validateCatalog(missing), /does not exist/);
  const broad = structuredClone(catalog);
  const cargoCase = broad.businesses
    .flatMap((x) => x.scenarios)
    .find((x) => x.executor === "cargo");
  cargoCase.target.args = ["--", "--ignored"];
  assert.throws(() => validateCatalog(broad), /exact filter/);
});

test("native test counts cannot turn zero matches or skips into execution", () => {
  const result = {
    stdout: "test result: ok. 0 passed; 0 failed; 0 ignored; 800 filtered out;",
    stderr: "",
  };
  assert.equal(runCount(result, "cargo").executed, 0);
  assert.equal(
    runCount({ stdout: "", stderr: "Ran 3 tests in 0.3s\nOK (skipped=1)" }, "unittest")
      .executed,
    2
  );
  assert.equal(
    runCount({ stdout: "# tests 2\n# skipped 1\n# fail 0", stderr: "" }, "node_test")
      .executed,
    1
  );
  assert.equal(runCount({ stdout: "successful", stderr: "" }, "cargo"), null);
});

test("test subprocesses omit ambient application environment", () => {
  process.env.QINTOPIA_SIDECAR_DATABASE_URL = "must-not-inherit";
  process.env.QIWE_TOKEN = "must-not-inherit";
  const env = safeEnvironment();
  assert.equal(env.QINTOPIA_SIDECAR_DATABASE_URL, undefined);
  assert.equal(env.QIWE_TOKEN, undefined);
  assert.equal(env.PYTEST_DISABLE_PLUGIN_AUTOLOAD, "1");
  delete process.env.QINTOPIA_SIDECAR_DATABASE_URL;
  delete process.env.QIWE_TOKEN;
});

test("process launch failure and resistant process timeout terminate", async () => {
  const missing = await runProcess(["qintopia-nonexistent-executable"], {
    display: false,
  });
  assert.ok(missing.launchError);
  const slow = await runProcess(
    [process.execPath, "-e", "process.on('SIGTERM',()=>{}); setInterval(()=>{},1000)"],
    { display: false, timeoutMs: 100 }
  );
  assert.equal(slow.timedOut, true);
  assert.ok(slow.durationMs < 5000);
  const failure = await runProcess([process.execPath, "-e", "process.exit(7)"], {
    display: false,
  });
  assert.equal(failure.code, 7);
});

test("database resources and report selection stay within run ownership", () => {
  const a = databaseSpec({
    runId: "20260913-a",
    runDir: path.join(repoRoot, ".local-testing/runs/a"),
  });
  const b = databaseSpec({
    runId: "20260913-b",
    runDir: path.join(repoRoot, ".local-testing/runs/b"),
  });
  assert.notEqual(a.volume, b.volume);
  assert.notEqual(a.project, b.project);
  assert.equal(a.composeEnv.QINTOPIA_TEST_RUN_ID, "20260913-a");
  assert.throws(() => runDirectory("../../"));
  assert.ok(
    fs
      .readFileSync(path.join(repoRoot, "tools/testing/compose.yml"), "utf8")
      .includes("127.0.0.1::5432")
  );
});

test("reports fail closed for empty, broken and required-skipped groups and preserve failure evidence", () => {
  const root = path.join(repoRoot, ".local-testing");
  fs.mkdirSync(root, { recursive: true });
  const directory = fs.mkdtempSync(path.join(root, "harness-report-"));
  const feature = { id: "sample", name: "示例" };
  const scenario = {
    id: "sample/case",
    name: "场景",
    required: true,
    executor: "node",
    boundary: { real: ["module"], simulated: ["channel"] },
  };
  const result = { code: 0, durationMs: 10, stdout: "observed", stderr: "" };
  const counts = { total: 1, executed: 1, skipped: 0, failed: 0 };
  try {
    for (const [patch, tally, expected] of [
      [{}, {}, "passed"],
      [{ code: 1, stderr: "expected 1 actual 2" }, { failed: 1 }, "failed"],
      [{}, { total: 0, executed: 0 }, "broken"],
      [{ timedOut: true }, {}, "broken"],
      [{ code: null }, {}, "broken"],
      [{}, { errors: 1 }, "broken"],
      [{}, { executed: 0, skipped: 1 }, "skipped"],
    ]) {
      const output = createAllureResult({
        feature,
        scenario,
        result: { ...result, ...patch },
        counts: { ...counts, ...tally },
        runContext: { allureResults: directory },
      });
      assert.equal(output.status, expected);
      const report = JSON.parse(
        fs.readFileSync(path.join(directory, output.uuid + "-result.json"))
      );
      assert.equal(report.status, expected);
      assert.ok(fs.existsSync(path.join(directory, report.attachments[0].source)));
    }
    assert.equal(
      fs.readdirSync(directory).filter((x) => x.endsWith("-result.json")).length,
      7
    );
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});

test("legacy QiWe tests get only their declared import directory", () => {
  const { catalog } = validateCatalog();
  const { feature, scenario } = selectScenarios(catalog, { feature: "qiwe" })[0];
  const command = commandForScenario(feature, scenario, {
    runId: "test",
    runDir: "/tmp/test",
  });
  assert.equal(command.env.PYTHONPATH, path.join(repoRoot, "skills/qiwe"));
  assert.ok(command.argv.includes(path.join(repoRoot, scenario.target.path)));
  assert.equal(command.cwd, path.join(repoRoot, "skills/qiwe"));
});

test("a foreign database ownership marker prevents reset before any mutation", async () => {
  const database = {
    runId: "this-run",
    composeEnv: safeEnvironment(),
    base: [
      process.execPath,
      "-e",
      `
      const sql = process.argv.at(-1);
      if (sql !== "SELECT run_id FROM public.harness_run") process.exit(91);
      process.stdout.write("foreign-run");
    `,
      "--",
    ],
  };
  await assert.rejects(resetDatabase(database), /marker mismatch; refusing reset/);
});

test("compile each repeated exact target once and execute individual filters", async () => {
  const { buildTests, batches } = await import("../cargo.mjs");
  const { catalog } = validateCatalog();
  const selected = selectScenarios(catalog)
    .filter(
      ({ scenario: s }) =>
        s.executor === "cargo" &&
        s.requires.includes("postgres") &&
        s.target.features?.join() === "postgres-integration-tests"
    )
    .slice(0, 3);
  assert.equal(selected.length, 3);
  const binary = path.join(
    repoRoot,
    "runtime/sidecar/target/debug/deps/qintopia_message_sidecar-1234"
  );
  const artifact = JSON.stringify({
    reason: "compiler-artifact",
    profile: { test: true },
    manifest_path: path.join(repoRoot, "runtime/sidecar/Cargo.toml"),
    target: { kind: ["bin"], name: "qintopia-message-sidecar" },
    executable: binary,
  });
  let calls = 0;
  const { binaries } = await buildTests(selected, async (argv) => {
    calls++;
    assert.ok(argv.includes("--locked") && argv.includes("--no-run"));
    assert.ok(argv.includes("postgres-integration-tests"));
    return { code: 0, stdout: artifact };
  });
  assert.equal(calls, 1);
  assert.deepEqual(
    batches(selected, binaries).map((x) => x.length),
    [2, 1]
  );
  for (const { feature, scenario } of selected) {
    const command = commandForScenario(feature, scenario, {
      binaries,
      runDir: "/tmp/test",
      runId: "unit",
    });
    assert.deepEqual(command.argv, [
      binary,
      scenario.target.filter,
      ...scenario.target.args.slice(1),
    ]);
    assert.equal(command.cwd, path.join(repoRoot, "runtime/sidecar"));
  }
  const mixed = structuredClone(selected);
  mixed[1].scenario.target.features = [];
  const { binaries: separate } = await buildTests(mixed, async () => ({
    code: 0,
    stdout: artifact,
  }));
  assert.equal(separate.has(mixed[1].scenario.id), false);
  assert.deepEqual(
    batches(mixed, separate).map((x) => x.length),
    [1, 1, 1]
  );
  for (const stdout of [
    artifact + "\n" + artifact,
    artifact + "\nmacro diagnostic",
    "null\n" + artifact,
  ]) {
    const fallback = await buildTests(selected, async () => ({ code: 0, stdout }));
    assert.equal(fallback.binaries.size, 0);
    assert.equal(fallback.failures.size, 0);
    assert.deepEqual(batches(selected, fallback.binaries).flat(), selected);
  }
  const short = structuredClone(selected);
  short[0].scenario.timeout_seconds = 1;
  const firstId = short[0].scenario.id;
  const overflow = await buildTests(short, async (argv, options) => {
    assert.equal(options.timeoutMs, 1000);
    return { code: null, outputTooLarge: true, durationMs: 480 };
  });
  assert.equal(overflow.binaries.size, 0);
  assert.equal(overflow.failures.size, 0);
  assert.deepEqual([...overflow.spent], [[firstId, 480]]);
  for (const result of [
    { code: null, timedOut: true, durationMs: 999 },
    { code: 0, stdout: artifact, durationMs: 1000 },
  ]) {
    const budget = await buildTests(short, async () => result);
    assert.equal(budget.binaries.size, 0);
    assert.equal(budget.failures.size, 1);
    assert.equal(budget.failures.get(firstId).timedOut, true);
  }
  const other = structuredClone(selected.slice(0, 2));
  for (const { scenario } of other) {
    scenario.target.features = [];
    scenario.id += "-other";
  }
  const python = selectScenarios(catalog).find(
    ({ scenario }) => scenario.executor === "unittest"
  );
  const partial = await buildTests([...selected, python, ...other], async (argv) =>
    argv.includes("postgres-integration-tests")
      ? { code: 101, stderr: "test build error" }
      : { code: 0, stdout: artifact }
  );
  assert.deepEqual(
    [...partial.binaries.keys()],
    other.map((x) => x.scenario.id)
  );
  assert.deepEqual(
    [...partial.failures.keys()],
    selected.map((x) => x.scenario.id)
  );
  for (const failure of partial.failures.values())
    assert.match(failure.stderr, /test build error/);
  await assert.rejects(
    buildTests(selected, async () => ({ code: null, interrupted: true })),
    { code: 130 }
  );
});

test("local and inherited Cargo settings retain Cargo's own launcher", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "cargo-test-config-"));
  try {
    fs.mkdirSync(path.join(root, "project", "src"), { recursive: true });
    const sub = path.join(root, "project", "src");
    const env = { HOME: path.join(root, "home") };
    const inherited = hasCargoConfig(sub, env);
    const link = path.join(root, "project", ".cargo");
    fs.mkdirSync(link);
    fs.writeFileSync(path.join(link, "config"), "[env]\n");
    assert.ok(hasCargoConfig(sub, env));
    fs.unlinkSync(path.join(link, "config"));
    fs.mkdirSync(path.join(env.HOME, ".cargo"), { recursive: true });
    fs.writeFileSync(path.join(env.HOME, ".cargo", "config.toml"), "[env]\n");
    assert.ok(hasCargoConfig(sub, env));
    assert.equal(hasCargoConfig(sub, { ...env, CARGO_HOME: "other" }), inherited);
    fs.mkdirSync(path.join(sub, "other"));
    fs.writeFileSync(path.join(sub, "other", "config.toml"), "[env]\n");
    assert.ok(hasCargoConfig(sub, { ...env, CARGO_HOME: "other" }));
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test("template reset checks both the old and the new ownership marker", async () => {
  const database = {
    runId: "owner",
    composeEnv: safeEnvironment(),
    base: [
      process.execPath,
      "-e",
      `
      const sql = process.argv.slice(1);
      if(!sql.includes("DROP DATABASE qintopia_test")) process.stdout.write("owner");
      else if(sql.includes("CREATE DATABASE qintopia_test TEMPLATE qintopia_seed") && sql.at(-1) === "SELECT run_id FROM public.harness_run") process.stdout.write("foreign");
      else process.exit(91);
    `,
      "--",
    ],
  };
  await assert.rejects(resetDatabase(database), /marker mismatch; refusing reset/);
});

test("interrupt stops both active process groups without waiting for their timeouts", async () => {
  const result = await runProcess(
    [
      process.execPath,
      "--input-type=module",
      "-e",
      `
    import { resetDatabase, runProcess, safeEnvironment } from "./tools/testing/lib.mjs";
    const reset = resetDatabase({
      runId: "owned",
      composeEnv: safeEnvironment(),
      base: [process.execPath, "-e", "setInterval(() => {}, 60000)", "--"],
    }).then(() => 0, err => err.code);
    const pending = [1, 2].map(() => runProcess(
      [process.execPath, "-e", "setInterval(() => {}, 60000)"],
      { display: false, timeoutMs: 4000 }
    ));
    const cleanup = runProcess([process.execPath, "-e", "process.stdout.write('complete')"],
      {display:false,cleanup:true,timeoutMs:4000});
    process.emit("SIGTERM");
    const proof = await cleanup;
    if (proof.code !== 0 || proof.stdout !== "complete" || !proof.interrupted) process.exit(4);
    const results = await Promise.all(pending);
    if (await reset !== 130) process.exit(3);
    if (!results.every(r => r.interrupted && !r.timedOut && !r.launchError && r.code !== 0)) process.exit(2);
  `,
    ],
    { timeoutMs: 10000, display: false }
  );
  assert.equal(result.code, 0, result.stderr);
});

test("a scenario without PostgreSQL cannot use a previous scenario's database", () => {
  const { catalog } = validateCatalog();
  const { feature, scenario } = selectScenarios(catalog).find(
    ({ scenario: s }) => !s.requires.includes("postgres")
  );
  const cmd = commandForScenario(feature, scenario, {
    runId: "one",
    runDir: "/tmp/test",
    databaseUrl: "postgres://127.0.0.1:3333/qintopia_test",
  });
  assert.equal(cmd.env.QINTOPIA_SIDECAR_DATABASE_URL, undefined);
});
