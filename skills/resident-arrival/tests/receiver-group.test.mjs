import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { onlyExitedMembers, stopReceiverGroup } from "./receiver-group.mjs";

test(
  "receiver child with closed pipes cannot survive cleanup",
  { timeout: 9000 },
  async (t) => {
    const child = `
    process.on("SIGTERM", () => {});
    setInterval(() => {}, 1000);
    process.send(process.pid);
  `;
    const leader = spawn(
      process.execPath,
      [
        "-e",
        `
    const c = require("node:child_process").spawn(process.execPath, ["-e", ${JSON.stringify(child)}], {
      stdio: ["ignore", "ignore", "ignore", "ipc"]
    });
    c.once("message", pid => { console.log(pid); process.exit(0); });
  `,
      ],
      { detached: true, stdio: ["ignore", "pipe", "inherit"] }
    );
    let pid = "";
    leader.stdout.on("data", (chunk) => {
      pid += chunk;
    });
    let stopped = false;
    t.after(() => {
      if (stopped || !leader.pid || leader.pid <= 1) return;
      try {
        process.kill(-leader.pid, "SIGKILL");
      } catch (error) {
        if (error.code !== "ESRCH") throw error;
      }
    });
    const [code] = await once(leader, "close", { signal: AbortSignal.timeout(3000) });
    assert.equal(code, 0);
    const orphan = Number(pid);
    assert.ok(Number.isSafeInteger(orphan) && orphan > 1);
    assert.equal(process.kill(orphan, 0), true);
    assert.equal(onlyExitedMembers(leader.pid), false);
    await stopReceiverGroup(leader.pid);
    if (process.platform === "linux") {
      try {
        const stat = readFileSync(`/proc/${orphan}/stat`, "utf8");
        assert.equal(
          stat.slice(stat.lastIndexOf(")") + 2, stat.lastIndexOf(")") + 3),
          "Z"
        );
      } catch (error) {
        if (error.code !== "ENOENT" && error.code !== "ESRCH") throw error;
      }
    } else {
      assert.throws(() => process.kill(orphan, 0), { code: "ESRCH" });
    }
    if (!onlyExitedMembers(leader.pid)) {
      assert.throws(() => process.kill(-leader.pid, 0), { code: "ESRCH" });
    }
    stopped = true;
  }
);
