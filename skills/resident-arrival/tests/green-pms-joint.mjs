// Run from the Green PMS checkout with its tsx loader. Both databases must be disposable.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { stopReceiverGroup } from "./receiver-group.mjs";
import { randomUUID } from "node:crypto";
import { realpath, stat, writeFile } from "node:fs/promises";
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
const { eventSignature } = await import(
  pathToFileURL(path.join(pmsRoot, "packages/db/src/integration-worker.ts"))
);
const { hash, tlsProxy, until } = await import(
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
let pms, proxy, receiver, finished, spawnError, primaryFailure;
const waitForReceiver = (ms) =>
  Promise.race([finished, delay(ms, "timeout", { ref: false })]);

async function stopReceiver() {
  if (!receiver?.pid) return;
  try {
    await stopReceiverGroup(receiver.pid);
    if ((await waitForReceiver(1000)) === "timeout")
      throw Error("receiver streams did not close");
  } finally {
    receiver.stdout.destroy();
    receiver.unref();
  }
}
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
      detached: true,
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
  finished = new Promise((resolve) => {
    receiver.once("error", (error) => {
      spawnError = error;
    });
    receiver.once("close", resolve);
  });
  function checkReceiver(stage) {
    if (spawnError) throw spawnError;
    const reason = receiver.signalCode ?? receiver.exitCode;
    if (reason !== null)
      throw Error(`receiver exited (${reason}) before ${stage}\n${output}`);
  }
  async function milestone(name) {
    await until(
      () => {
        checkReceiver(name);
        return output.includes(name);
      },
      `timed out waiting for ${name}`,
      60000
    );
  }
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
      checkReceiver("readiness");
      if (up) return;
      await delay(100);
    }
    throw Error("receiver startup timeout");
  };
  await ready();
  await pms.resume();
  await pms.startWorker(proxy.ca);
  // Check in only after Agent OS has read and confirmed this booking.
  await milestone("ARRIVAL_JOINT_PREVIEW_READY");
  const checkedIn = await pms.command("CHECK_IN", { orderId: receipt.result.orderId });
  await checkedIn.replay();
  await milestone("ARRIVAL_JOINT_FOUR_RECEIPTS");
  const { rows } = await pms.owner.query(
    "SELECT event_id, body, body::jsonb->>'event_type' AS kind FROM integration_published_events WHERE body::jsonb->>'aggregate_id'=$1 ORDER BY publish_seq",
    [receipt.result.orderId]
  );
  assert.deepEqual(
    rows.map((r) => r.kind),
    ["pms.order.created", "pms.stay.checked_in"]
  );
  const [booking, checkIn] = rows.map((r) => r.event_id);
  assert.notEqual(booking, checkIn);
  const firstDelivery = (records, id) => records.find((r) => r.eventId === id);
  function verifyDeliveries(records) {
    for (const { event_id, kind } of rows) {
      assert.equal(
        firstDelivery(records, event_id)?.status,
        202,
        `missing first 202 for ${kind}`
      );
    }
  }
  async function awaitDeliveries(records) {
    // The proxy appends a row at request time and fills status in later.
    // A retry must not substitute for a pending or unsuccessful first try.
    await until(
      () =>
        rows.every(({ event_id }) => firstDelivery(records, event_id)?.status != null),
      "timed out waiting for the first booking and check-in responses",
      10000
    );
    verifyDeliveries(records);
  }
  await awaitDeliveries(proxy.state.records);
  // The command replay above exercises the PMS idempotency key. Independently
  // redeliver the published check-in bytes to the still-running local receiver.
  const body = rows[1].body;
  const delivered = firstDelivery(proxy.state.records, checkIn);
  assert.equal(hash(body), delivered.hash);
  const sent = String(Math.floor(Date.now() / 1000));
  const delivery = randomUUID();
  assert.notEqual(delivery, delivered.deliveryId);
  const response = await fetch("http://127.0.0.1:18872/api/v1/ingress/pms/events", {
    method: "POST",
    body,
    redirect: "error",
    signal: AbortSignal.timeout(6000),
    headers: {
      "content-type": "application/json",
      "x-qt-key-id": "local-synthetic",
      "x-qt-sent-at": sent,
      "x-qt-delivery-id": delivery,
      "x-qt-signature": eventSignature(body, sent, delivery, pms.signingKey),
    },
  });
  assert.equal(response.status, 200);
  const ack = await response.json();
  assert.equal(ack.status, "duplicate");
  assert.equal(ack.event_id, checkIn);
  assert.match(ack.receipt_id, /^[0-9a-f-]{36}$/);
  // The receiver will only resume for the original inbox receipt UUID.
  await writeFile(path.join(temp, ack.receipt_id + ".replayed"), "", { flag: "wx" });
  assert.equal(
    await waitForReceiver(60000),
    0,
    `receiver stopped (${receiver.signalCode ?? receiver.exitCode})\n${output}`
  );
  assert.match(output, /1 passed; 0 failed/);
  assert.match(output, /ARRIVAL_JOINT_REPLAY_UNCHANGED/);

  // A delayed response must be awaited
  // even when another event already has a 202.
  const delayed = proxy.state.records.map((r) =>
    r.eventId === checkIn ? { ...r, status: null } : r
  );
  delayed.push(
    { eventId: "unrelated", status: 202 },
    { eventId: checkIn, status: 202 }
  );
  assert.throws(
    () => verifyDeliveries(delayed),
    /missing first 202 for pms\.stay\.checked_in/
  );
  const recorded = delay(25).then(() => {
    firstDelivery(delayed, checkIn).status = 202;
  });
  await awaitDeliveries(delayed);
  await recorded;
  for (const { event_id, kind } of rows) {
    const rejectsFirst = (status) => (error) =>
      error.code === "ERR_ASSERTION" &&
      error.message.startsWith(`missing first 202 for ${kind}`) &&
      error.actual === status &&
      error.expected === 202;
    const failedFirst = [{ eventId: event_id, status: 500 }, ...proxy.state.records];
    await assert.rejects(() => awaitDeliveries(failedFirst), rejectsFirst(500));
    const substituted = proxy.state.records.map((r) =>
      r.eventId === event_id ? { ...r, eventId: "unrelated" } : r
    );
    assert.throws(() => verifyDeliveries(substituted), rejectsFirst(undefined));
  }
  console.log(
    "PMS booking and check-in, signed delivery, signed duplicate acknowledged, independent Erhua readback and four unchanged simulated QiWe receipts passed"
  );
} catch (error) {
  primaryFailure = error;
  throw error;
} finally {
  const cleanup = await Promise.allSettled(
    [stopReceiver, () => pms?.close(), () => proxy?.close()].map((close) =>
      Promise.resolve().then(close)
    )
  );
  const errors = cleanup
    .filter((step) => step.status === "rejected")
    .map((step) => step.reason);
  if (errors.length) {
    if (primaryFailure) errors.unshift(primaryFailure);
    throw new AggregateError(errors, "joint test cleanup failed", {
      cause: primaryFailure,
    });
  }
}
