import assert from "node:assert/strict";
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
  startDatabase,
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

test("only a unique owned database container with one loopback port may receive SQL", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "database-client-"));
  try {
    const id = "a".repeat(64);
    const stub = path.join(root, "docker");
    fs.writeFileSync(
      stub,
      `#!/bin/sh
case "$1" in
  compose)
    case "$6" in
      up) exit 0 ;;
      ps) printf '%s\\n' "$IDS" ;;
      *) exit 92 ;;
    esac ;;
  inspect) printf '%s\\n' "$LABELS" ;;
  port) [ "$2" = "$EXPECTED_ID" ] || exit 93
        printf '%s\\n' "$BIND" ;;
  exec) [ "$2" = "$EXPECTED_ID" ] || exit 94
        echo query >> "$TRACE"
        echo "9:5" ;;
  *) exit 95 ;;
esac
`,
      { mode: 0o700 }
    );
    const trace = path.join(root, "queries");
    const start = (values = {}) => {
      const db = databaseSpec({ runId: "trial", runDir: root });
      Object.assign(db.composeEnv, {
        PATH: root,
        IDS: id,
        EXPECTED_ID: id,
        LABELS: "local-business-testing trial",
        BIND: "127.0.0.1:54322",
        TRACE: trace,
        ...values,
      });
      return startDatabase(db);
    };
    await assert.rejects(start({ IDS: "" }), /Expected one/);
    await assert.rejects(start({ IDS: id + "\n" + "b".repeat(64) }), /Expected one/);
    await assert.rejects(
      start({ LABELS: "local-business-testing other" }),
      /ownership mismatch/
    );
    await assert.rejects(start({ BIND: "0.0.0.0:54322" }), /loopback port/);
    await assert.rejects(
      start({ BIND: "0.0.0.0:54322\n127.0.0.1:54322" }),
      /loopback port/
    );
    assert.ok(!fs.existsSync(trace));
    assert.equal((await start()).port, 54322);
    assert.equal(fs.readFileSync(trace, "utf8"), "query\n");
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test("a foreign database ownership marker prevents reset before any mutation", async () => {
  const database = {
    runId: "this-run",
    composeEnv: safeEnvironment(),
    psql: [
      process.execPath,
      "-e",
      `
      const sql = process.argv.at(-1);
      if (sql !== "SELECT run_id FROM public.harness_run") process.exit(91);
      process.stdout.write("[]\\nforeign-run");
    `,
      "--",
    ],
  };
  await assert.rejects(resetDatabase(database), /marker mismatch; refusing reset/);
});

test("exact database scenarios retain the native Cargo command and environment", () => {
  const { catalog } = validateCatalog();
  const cases = selectScenarios(catalog).filter(
    ({ scenario }) =>
      scenario.executor === "cargo" && scenario.requires.includes("postgres")
  );
  assert.ok(cases.length > 0);
  for (const { feature, scenario } of cases) {
    const { argv, env, cwd } = commandForScenario(feature, scenario, {
      runId: "trial",
      runDir: "/tmp/trial",
    });
    const { target } = scenario;
    assert.deepEqual(argv, [
      "cargo",
      "test",
      "--locked",
      "--manifest-path",
      target.manifest,
      "--features",
      (target.features ?? []).join(","),
      target.filter,
      ...target.args,
    ]);
    assert.equal(env.QINTOPIA_TEST_SCENARIO_ID, scenario.id);
    assert.equal(env.QINTOPIA_TEST_RUN_ID, "trial");
    for (const key of ["TMPDIR", "TEMP", "TMP"])
      assert.equal(env[key], process.env[key]);
    assert.equal(cwd, target.cwd ? path.resolve(repoRoot, target.cwd) : repoRoot);
  }
});

test("database metadata that cannot be cloned requires migration, unknown metadata blocks reuse", async () => {
  for (const answer of ["f", ""]) {
    const database = {
      runId: "owner",
      migrationsDir: import.meta.dirname,
      composeEnv: safeEnvironment(),
      psql: [
        process.execPath,
        "-e",
        `
          const sql = process.argv.at(-1);
          if (sql === "SELECT run_id FROM public.harness_run") process.stdout.write("[]\\nowner");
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
      assert.equal(database.schemaReset, false);
    }
  }
});

test("a change in shared catalog versions prevents cloning a migrated database", async () => {
  const makeDatabase = (versions) => ({
    runId: "owner",
    initialVersions: "9:5\n12:5",
    migrationsDir: import.meta.dirname,
    composeEnv: safeEnvironment(),
    psql: [
      process.execPath,
      "-e",
      `
       const sql=process.argv.at(-1);
       if (sql === "SELECT run_id FROM public.harness_run") process.stdout.write("[]\\nowner");
       else if (sql.includes("pg_catalog.pg_authid")) process.stdout.write(${JSON.stringify(versions)});
       else if (sql.startsWith("SELECT")) process.stdout.write("t");
       else if (!sql.startsWith("CREATE DATABASE qintopia_seed") || ${JSON.stringify(versions)} !== "9:5\\n12:5") process.exit(91);
      `,
      "--",
    ],
  });
  for (const changed of ["9:5\n12:6", "9:5", "9:5\n12:5\n12:5"]) {
    const db = makeDatabase(changed);
    await prepareTemplate(db);
    assert.equal(db.remigrate, true);
  }
  const unchanged = makeDatabase("9:5\n12:5");
  await prepareTemplate(unchanged);
  assert.equal(unchanged.remigrate, false);
  await assert.rejects(prepareTemplate(makeDatabase("")), /shared database metadata/);
});

test("template reset checks both the old and the new ownership marker", async () => {
  const database = {
    replication: "[]",
    runId: "owner",
    composeEnv: safeEnvironment(),
    psql: [
      process.execPath,
      "-e",
      `
      const sql = process.argv.slice(1);
      if(!sql.includes("DROP DATABASE qintopia_test")) process.stdout.write("[]\\nowner");
      else if(sql.includes("CREATE DATABASE qintopia_test TEMPLATE qintopia_seed") && sql.at(-1) === "SELECT run_id FROM public.harness_run") process.stdout.write("[]\\nforeign");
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
      psql: [process.execPath, "-e", "setInterval(() => {}, 60000)", "--"],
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
