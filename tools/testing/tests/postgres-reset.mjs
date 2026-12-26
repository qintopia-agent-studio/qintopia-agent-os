// Opt-in integration test. See docs/testing/README.md for prerequisites.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { setTimeout as delay } from "node:timers/promises";
import {
  databaseSpec,
  databaseSql,
  makeRunId,
  migrateDatabase,
  prepareTemplate,
  resetDatabase,
  startDatabase,
  stopDatabase,
} from "../lib.mjs";

const subscription = `DO $probe$ BEGIN
       IF NOT EXISTS (SELECT FROM pg_subscription WHERE subname='harness_local') THEN
         CREATE SUBSCRIPTION harness_local CONNECTION 'host=127.0.0.1 port=1 dbname=qintopia_test'
           PUBLICATION unused WITH (connect=false,slot_name=NONE);
       END IF;
     END $probe$;`;

const cases = [
  {
    name: "database-local objects use a clean template",
    migrations: ["CREATE TABLE qintopia_messages.probe (id integer);"],
    query: "SELECT count(*) FROM qintopia_messages.probe",
    change: ["INSERT INTO qintopia_messages.probe VALUES (1)"],
    before: "0",
    dirty: "1",
    mode: "template",
  },
  {
    name: "a role attribute requires real migration",
    migrations: ["ALTER ROLE postgres VALID UNTIL 'infinity';"],
    query:
      "SELECT (rolvaliduntil = 'infinity')::text FROM pg_roles WHERE rolname = 'postgres'",
    change: ["ALTER ROLE postgres VALID UNTIL '2099-06-15 12:00 UTC'"],
    before: "true",
    dirty: "false",
    mode: "migrate",
  },
  {
    name: "a disconnected subscription survives in-place reset",
    migrations: [subscription],
    query:
      "SELECT count(*) FROM pg_subscription WHERE subname='harness_local' AND NOT subenabled AND subslotname IS NULL",
    before: "1",
    mode: "schema",
  },
  {
    name: "an instance-wide physical slot removed by a scenario is restored",
    migrations: [
      `DO $probe$ BEGIN
      IF NOT EXISTS (SELECT FROM pg_replication_slots WHERE slot_name='harness_local') THEN
        PERFORM pg_create_physical_replication_slot('harness_local');
      END IF;
    END $probe$;`,
    ],
    query:
      "SELECT count(*) FROM pg_replication_slots WHERE slot_name='harness_local' AND slot_type='physical' AND datoid IS NULL",
    before: "1",
    change: ["SELECT pg_drop_replication_slot('harness_local')"],
    dirty: "0",
    mode: "schema",
  },
  {
    name: "a nontransactional migration restores the instance setting",
    migrations: [
      "-- no-transaction\nALTER SYSTEM SET statement_timeout='37s';",
      "SELECT pg_reload_conf();",
    ],
    query: "SHOW statement_timeout",
    change: ["ALTER SYSTEM SET statement_timeout='15s'", "SELECT pg_reload_conf()"],
    before: "37s",
    dirty: "15s",
    mode: "schema",
  },
];

for (const c of cases) {
  test(c.name, async (t) => {
    const runId = makeRunId();
    const runDir = fs.mkdtempSync(path.join(os.tmpdir(), "pg-reset-"));
    t.after(() => fs.rmSync(runDir, { recursive: true, force: true }));
    const db = databaseSpec({ runId, runDir });
    db.migrationsDir = path.join(runDir, "migrations");
    fs.mkdirSync(db.migrationsDir);
    c.migrations.forEach((sql, i) =>
      fs.writeFileSync(path.join(db.migrationsDir, i + 1 + "_probe.sql"), sql)
    );
    const query = (...sql) => databaseSql(db, "qintopia_test", ...sql);
    async function checkValue(expected) {
      // Reload is asynchronous. Each observation opens a separate session.
      const deadline = Date.now() + 5000;
      let value = await query(c.query);
      while (
        c.query.startsWith("SHOW ") &&
        value !== expected &&
        Date.now() < deadline
      ) {
        await delay(50);
        value = await query(c.query);
      }
      assert.equal(value, expected);
    }
    t.after(async () => {
      const cleanup = await stopDatabase(db);
      assert.equal(cleanup.error, undefined);
      assert.equal(cleanup.volumeRemoved, true);
    });
    await startDatabase(db);
    await migrateDatabase(db, db);
    await prepareTemplate(db);
    assert.equal(
      db.schemaReset ? "schema" : db.remigrate ? "migrate" : "template",
      c.mode
    );
    await checkValue(c.before);
    await query("CREATE TABLE qintopia_messages.transient_probe(id integer)");
    if (c.change) {
      await query(...c.change);
      await checkValue(c.dirty);
    }
    await resetDatabase(db);
    await checkValue(c.before);
    assert.equal(
      await query("SELECT to_regclass('qintopia_messages.transient_probe') IS NULL"),
      "t"
    );
    assert.equal(await query("SELECT run_id FROM public.harness_run"), runId);
    // Both DROP DATABASE paths must stop before a test-created subscription
    // can survive an unverified change of reset strategy.
    if (c.mode !== "schema") {
      await query(subscription);
      await assert.rejects(resetDatabase(db), /Replication state changed/);
      assert.equal(await query("SELECT run_id FROM public.harness_run"), runId);
    }
  });
}
