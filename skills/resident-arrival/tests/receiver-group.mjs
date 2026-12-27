import { setTimeout as delay } from "node:timers/promises";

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
  throw Error("receiver process group did not exit");
}
