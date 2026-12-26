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
    !/^\w+(?:::\w+)*$/.test(target.filter) ||
    !["-- --exact", "-- --ignored --exact", "-- --include-ignored --exact"].includes(
      args.join(" ")
    ) ||
    args.some((arg) => /\s/.test(arg))
  )
    return null;
  return JSON.stringify([target.manifest, target.features ?? []]);
}

// Run the first exact selection alone, so a second cold build isn't waiting
// on Cargo's lock. Cargo owns compilation, freshness, launch and the timeout
// remains attached to each original command.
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
