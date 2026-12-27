import { readFileSync, readdirSync } from "node:fs";
import { setTimeout as delay } from "node:timers/promises";

// PID 1 in a container may leave exited children in the process table.
// Only accept a nonempty group whose every remaining member is a zombie.
export function onlyExitedMembers(group) {
  if (process.platform !== "linux") return false;
  let found = false;
  for (const pid of readdirSync("/proc")) {
    if (!/^[0-9]+$/.test(pid)) continue;
    let stat;
    try {
      stat = readFileSync(`/proc/${pid}/stat`, "utf8");
    } catch (error) {
      if (error.code === "ENOENT" || error.code === "ESRCH") continue;
      throw error;
    }
    // The command name in parentheses can itself contain spaces or ')'.
    const [state, , pgid] = stat.slice(stat.lastIndexOf(")") + 2).split(" ");
    if (Number(pgid) !== group) continue;
    if (state !== "Z") return false;
    found = true;
  }
  return found;
}

// Only for the detached group created by the joint test. Neither Cargo's
// exit nor its pipe closing establishes that all its children have gone.
export async function stopReceiverGroup(pid) {
  if (!Number.isSafeInteger(pid) || pid <= 1) throw Error("invalid receiver group");
  function signalGroup(signal) {
    try {
      return process.kill(-pid, signal);
    } catch (error) {
      if (error.code === "ESRCH") return false;
      throw error;
    }
  }
  for (const signal of ["SIGTERM", "SIGKILL"]) {
    if (!signalGroup(signal)) return;
    const deadline = performance.now() + 2000;
    do {
      await delay(40);
      if (!signalGroup(0)) return;
    } while (performance.now() < deadline);
  }
  if (onlyExitedMembers(pid) || !signalGroup(0)) return;
  throw Error("receiver process group did not exit");
}
