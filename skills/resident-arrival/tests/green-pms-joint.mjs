// Run from the Green PMS checkout with its tsx loader. Both databases must be disposable.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { realpath, stat } from "node:fs/promises";
import { createRequire } from "node:module";
import { connect } from "node:net";
import path from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath, pathToFileURL } from "node:url";

const pmsRoot = process.cwd();
const agentRoot = fileURLToPath(new URL("../../../", import.meta.url));
const require = createRequire(path.join(pmsRoot, "package.json"));
const pg = require("pg");
const { preparePms } = await import(
  pathToFileURL(path.join(pmsRoot, "tests/joint/pms-fixture.mjs"))
);
const { tlsProxy, until } = await import(
  pathToFileURL(path.join(pmsRoot, "tests/joint/support.mjs"))
);
const temp = await realpath(process.env.ARRIVAL_JOINT_DIR);
assert.equal(path.dirname(temp), await realpath("/tmp"));
assert.match(path.basename(temp), /^arr\.[a-zA-Z0-9]+$/);
const info = await stat(temp);
assert.ok(info.uid === process.getuid() && (info.mode & 0o077) === 0);
async function verifyCluster(port, user, directory, db) {
  const client = new pg.Client({ host: "127.0.0.1", port, user, database: "postgres" });
  await client.connect();
  try {
    assert.equal(
      (await client.query("SHOW data_directory")).rows[0].data_directory,
      path.join(temp, directory)
    );
    if (db)
      assert.equal(
        (await client.query("SELECT 1 FROM pg_database WHERE datname=$1", [db]))
          .rowCount,
        0
      );
  } finally {
    await client.end();
  }
}
await verifyCluster(55442, "qintopia", "pms", "qintopia_joint_test");
await verifyCluster(55443, "postgres", "agent");
let pms, proxy, receiver, finished;
try {
  pms = await preparePms();
  await pms.startApi();
  // Set aside catalog bootstrap deliveries inside this newly created fixture.
  await pms.publish();
  await pms.owner.query(
    "UPDATE integration_deliveries SET next_attempt_at=clock_timestamp()+interval '1 day'"
  );
  const { receipt } = await pms.booking();
  proxy = await tlsProxy();
  receiver = spawn(
    "cargo",
    [
      "test",
      "--offline",
      "--manifest-path",
      "runtime/sidecar/Cargo.toml",
      "--features",
      "postgres-integration-tests,welcome-synthetic-driver",
      "resident_welcome::foundation_tests::arrival_tests::arrival_green_pms_booking",
      "--",
      "--ignored",
      "--exact",
      "--nocapture",
    ],
    {
      cwd: agentRoot,
      env: {
        PATH: process.env.PATH,
        HOME: process.env.HOME,
        TMPDIR: temp,
        RUSTUP_TOOLCHAIN: "1.96.0",
        ARRIVAL_JOINT_ORDER: receipt.result.orderId,
        ARRIVAL_JOINT_SIGNING_KEY: pms.signingKey,
        ARRIVAL_JOINT_READ_TOKEN: pms.readToken,
        QINTOPIA_COLLABORATION_TEST_ENABLE: "1",
        QINTOPIA_COLLABORATION_TEST_DATABASE_URL:
          "postgres://postgres@127.0.0.1:55443/qintopia_test",
      },
      stdio: ["ignore", "pipe", "inherit"],
    }
  );
  let output = "";
  receiver.stdout.on("data", (chunk) => {
    output += chunk;
  });
  finished = new Promise((resolve, reject) => {
    receiver.once("error", reject);
    receiver.once("exit", (code) => resolve(code));
  });
  const ready = async () => {
    for (let i = 0; i < 600; i++) {
      const up = await new Promise((resolve) => {
        const socket = connect(18872, "127.0.0.1");
        socket.on("error", () => resolve(false));
        socket.on("connect", () => {
          socket.destroy();
          resolve(true);
        });
      });
      if (up) return;
      if (receiver.exitCode !== null) throw Error("receiver exited before readiness");
      await delay(100);
    }
    throw Error("receiver startup timeout");
  };
  await ready();
  await pms.resume();
  await pms.startWorker(proxy.ca);
  // Check in only after Agent OS has read and confirmed this booking.
  for (let i = 0; i < 600 && !output.includes("ARRIVAL_JOINT_PREVIEW_READY"); i++) {
    if (receiver.exitCode !== null) break;
    await delay(100);
  }
  assert.match(output, /ARRIVAL_JOINT_PREVIEW_READY/);
  const checkedIn = await pms.command("CHECK_IN", { orderId: receipt.result.orderId });
  await checkedIn.replay();
  assert.equal(await finished, 0, output);
  assert.match(output, /1 passed; 0 failed/);
  assert.match(output, /ARRIVAL_JOINT_FOUR_RECEIPTS/);
  const { rows } = await pms.owner.query(
    "SELECT event_id, body::jsonb->>'event_type' AS kind FROM integration_published_events WHERE body::jsonb->>'aggregate_id'=$1 ORDER BY publish_seq",
    [receipt.result.orderId]
  );
  assert.deepEqual(
    rows.map((r) => r.kind),
    ["pms.order.created", "pms.stay.checked_in"]
  );
  const [booking, checkIn] = rows.map((r) => r.event_id);
  assert.notEqual(booking, checkIn);
  function verifyDeliveries(records) {
    const accepted = new Set(
      records.filter((r) => r.status === 202).map((r) => r.eventId)
    );
    for (const { event_id, kind } of rows) {
      assert.ok(accepted.has(event_id), `missing 202 for ${kind}`);
    }
  }
  async function awaitDeliveries(records) {
    await until(
      () =>
        rows.every(({ event_id }) =>
          records.some((r) => r.eventId === event_id && r.status === 202)
        ),
      "timed out waiting for this booking and check-in to be accepted",
      10000
    );
    verifyDeliveries(records);
  }
  await awaitDeliveries(proxy.state.records);
  // Replay only local observations. A delayed response must be awaited
  // even when another event already has a 202.
  const delayed = proxy.state.records.map((r) =>
    r.eventId === checkIn ? { ...r, status: null } : r
  );
  delayed.push({ eventId: "unrelated", status: 202 });
  assert.throws(
    () => verifyDeliveries(delayed),
    /missing 202 for pms\.stay\.checked_in/
  );
  const recorded = delay(25).then(() =>
    delayed.push({ eventId: checkIn, status: 202 })
  );
  await awaitDeliveries(delayed);
  await recorded;
  for (const { event_id, kind } of rows) {
    const substituted = proxy.state.records.map((r) =>
      r.eventId === event_id ? { ...r, eventId: "unrelated" } : r
    );
    assert.throws(() => verifyDeliveries(substituted), {
      message: `missing 202 for ${kind}`,
    });
  }
  console.log(
    "PMS booking and check-in, signed delivery, independent Erhua readback and four simulated QiWe receipts passed"
  );
} finally {
  if (receiver && receiver.exitCode === null) receiver.kill();
  await finished;
  await pms?.close();
  await proxy?.close();
}
