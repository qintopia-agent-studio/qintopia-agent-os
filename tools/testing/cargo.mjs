import fs from "node:fs";
import path from "node:path";

// Avoid concurrent use of a local runner or custom target configuration.
export function hasCargoConfig(cwd, env) {
  if (process.platform === "win32" || (!env.HOME && !env.CARGO_HOME)) return true;
  const dirs = [path.resolve(cwd, env.CARGO_HOME || path.join(env.HOME, ".cargo"))];
  for (let dir = cwd; ; dir = path.dirname(dir)) {
    dirs.push(path.join(dir, ".cargo"));
    if (dir === path.dirname(dir)) break;
  }
  try {
    return dirs.some((dir) =>
      ["config", "config.toml"].some((file) =>
        fs.lstatSync(path.join(dir, file), { throwIfNoEntry: false })
      )
    );
  } catch {
    return true;
  }
}

function buildKey({ executor, target, requires }) {
  const args = target.args ?? [];
  if (
    executor !== "cargo" ||
    !requires.includes("postgres") ||
    target.cwd ||
    target.manifest !== "runtime/sidecar/Cargo.toml" ||
    typeof target.filter !== "string" ||
    !/^\w+(?:::\w+)*$/.test(target.filter) ||
    !["-- --exact", "-- --ignored --exact", "-- --include-ignored --exact"].includes(
      args.join(" ")
    ) ||
    args.some((arg) => /\s/.test(arg))
  )
    return null;
  return JSON.stringify([target.manifest, target.features ?? []]);
}

// Keep the first selection on its own. Only adjacent matching tests
// may use the second disposable database for advance preparation.
export function batches(selected, configured) {
  const plan = [];
  const seen = new Set();
  for (let i = 0; i < selected.length; i++) {
    const current = selected[i];
    const batch = [current];
    const key = !configured && buildKey(current.scenario);
    if (key) {
      if (
        seen.has(key) &&
        i + 1 < selected.length &&
        buildKey(selected[i + 1].scenario) === key
      )
        batch.push(selected[++i]);
      seen.add(key);
    }
    plan.push(batch);
  }
  return plan;
}

// Preparation may overlap a command on the other database. Never launch
// simultaneous Cargo commands: even an exact test can trigger a rebuild.
export async function runBatches(plan, prepare, execute) {
  const steps = plan.flatMap((batch) =>
    batch.map((item, lane) => ({ item, lane, paired: batch.length > 1 }))
  );
  let ready = false;
  for (const [i, { item, lane, paired }] of steps.entries()) {
    if (!ready) await prepare(item, lane);
    const next = steps[i + 1];
    ready = paired && next?.paired && next.lane !== lane;
    const pending = [execute(item, lane, i + 1)];
    if (ready) pending.push(prepare(next.item, next.lane));
    // Wait for both before reporting a failure or tearing down resources.
    const results = await Promise.allSettled(pending);
    const failure = results.find((r) => r.status === "rejected");
    if (failure) throw failure.reason;
  }
}
