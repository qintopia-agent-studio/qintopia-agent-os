import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";

// PID 1 in a container may leave exited children in the process table.
// Only accept a nonempty group whose every remaining member is a zombie.
export function onlyExitedMembers(group) {
  if (process.platform !== "linux") return false;
  // Node does not expose getpgid. Use the local test interpreter to
  // determine group membership before opening any per-process file.
  const check = fileURLToPath(new URL("./receiver_group.py", import.meta.url));
  return (
    execFileSync("python3", ["-I", "-B", check, String(group)], {
      timeout: 1500,
      encoding: "utf8",
    }).trim() === "exited"
  );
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
