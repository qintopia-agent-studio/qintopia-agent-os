import assert from "node:assert/strict";
import { batches, hasCargoConfig, runBatches } from "../cargo.mjs";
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
  prepareTemplate,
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
  cargoCase.target.args = ["--", "--exact"];
  delete cargoCase.target.filter;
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

test("only pair adjacent exact Postgres tests and always use native Cargo", () => {
  const { catalog } = validateCatalog();
  const selected = selectScenarios(catalog)
    .filter(
      ({ scenario: s }) =>
        s.executor === "cargo" &&
        s.requires.includes("postgres") &&
        s.target.features?.join() === "postgres-integration-tests"
    )
    .slice(0, 5);
  assert.equal(selected.length, 5);
  const plan = batches(selected, false);
  assert.deepEqual(
    plan.map((b) => b.length),
    [1, 2, 2]
  );
  assert.deepEqual(plan.flat(), selected);
  assert.ok(batches(selected, true).every((b) => b.length === 1));
  for (const { feature, scenario } of selected) {
    const { argv, env, cwd } = commandForScenario(feature, scenario, {
      runId: "trial",
      runDir: "/tmp/trial",
    });
    assert.deepEqual(argv, [
      "cargo",
      "test",
      "--locked",
      "--manifest-path",
      scenario.target.manifest,
      "--features",
      "postgres-integration-tests",
      scenario.target.filter,
      ...scenario.target.args,
    ]);
    assert.equal(env.QINTOPIA_TEST_SCENARIO_ID, scenario.id);
    assert.equal(cwd, repoRoot);
  }
  for (const modify of [
    (s) => {
      s.executor = "unittest";
    },
    (s) => {
      s.requires = ["rust"];
    },
    (s) => {
      s.target.manifest = "another/Cargo.toml";
    },
    (s) => {
      delete s.target.filter;
    },
    (s) => {
      s.target.features = [];
    },
    (s) => {
      s.target.args = ["--", "--include-ignored"];
    },
  ]) {
    const mixed = structuredClone(selected.slice(0, 3));
    modify(mixed[1].scenario);
    assert.deepEqual(
      batches(mixed, false).map((b) => b.length),
      [1, 1, 1]
    );
  }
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

test("pairing overlaps database preparation but never two rebuilds, even after a failing build", async () => {
  for (const failFirst of [false, true]) {
    const prepared = new Set();
    const launches = [];
    const overlap = [];
    let active;
    await runBatches(
      [["a"], ["b", "c"], ["d", "e"], ["f"]],
      async (id, lane) => {
        if (active) {
          assert.notEqual(active.lane, lane);
          overlap.push([active.id, id]);
        }
        prepared.add(id);
      },
      async (id, lane) => {
        assert.equal(active, undefined);
        assert.ok(prepared.delete(id));
        active = { id, lane };
        await new Promise((resolve) => setImmediate(resolve));
        // Normal compilation failures produce a result, not a runner error.
        launches.push([id, failFirst && id === "a" ? 101 : 0]);
        active = undefined;
      }
    );
    assert.deepEqual(overlap, [
      ["b", "c"],
      ["c", "d"],
      ["d", "e"],
    ]);
    assert.deepEqual(
      launches,
      [..."abcdef"].map((id) => [id, failFirst && id === "a" ? 101 : 0])
    );
  }
});

test("failed advance reset waits for the active test and stops the next launch", async () => {
  const completed = [];
  await assert.rejects(
    runBatches(
      [["a", "b"]],
      async (id) => {
        if (id === "b") throw new Error("foreign marker");
      },
      async (id) => {
        await new Promise((resolve) => setImmediate(resolve));
        completed.push(id);
      }
    ),
    /foreign marker/
  );
  assert.deepEqual(completed, ["a"]);
});

test("database metadata that cannot be cloned requires migration, unknown metadata blocks reuse", async () => {
  for (const answer of ["f", ""]) {
    const database = {
      runId: "owner",
      composeEnv: safeEnvironment(),
      base: [
        process.execPath,
        "-e",
        `
          const sql = process.argv.at(-1);
          if (sql === "SELECT run_id FROM public.harness_run") process.stdout.write("owner");
          else if (sql.startsWith("SELECT")) process.stdout.write(${JSON.stringify(answer)});
          else process.exit(91);
        `,
        "--",
      ],
    };
    if (answer === "") {
      await assert.rejects(prepareTemplate(database), /template compatibility/);
    } else {
      await prepareTemplate(database);
      assert.equal(database.remigrate, true);
    }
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
