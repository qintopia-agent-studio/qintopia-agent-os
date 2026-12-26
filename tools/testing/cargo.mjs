import fs from "node:fs";
import path from "node:path";
import {
  HarnessError,
  pythonEnvironment,
  repoRoot,
  runProcess,
  sanitizeText,
  wasInterrupted,
} from "./lib.mjs";

// Cargo may supply a runner or environment in any enclosing configuration.
// Do not interpret user configuration or assume a local setup matches CI.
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

// Only bypass Cargo's launcher for the single, statically selected Sidecar
// test binary. Unknown manifests and new argument shapes retain cargo test.
function buildKey({ executor, target }) {
  const args = target.args ?? [];
  if (
    executor !== "cargo" ||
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

export function soleBinary(output, manifest) {
  const programs = [];
  // Cargo may interleave arbitrary proc-macro output with its JSON messages.
  for (const line of output.trim().split("\n")) {
    let row;
    try {
      row = JSON.parse(line);
    } catch {
      return null;
    }
    if (!row || typeof row.reason !== "string") return null;
    if (row.reason === "compiler-artifact" && row.profile?.test && row.executable)
      programs.push(row);
  }
  const [artifact] = programs;
  if (
    programs.length !== 1 ||
    artifact.manifest_path !== path.resolve(repoRoot, manifest) ||
    typeof artifact.executable !== "string" ||
    !Array.isArray(artifact.target?.kind) ||
    artifact.target.kind.join() !== "bin" ||
    artifact.target.name !== "qintopia-message-sidecar" ||
    path.dirname(artifact.executable) !==
      path.resolve(repoRoot, "runtime/sidecar/target/debug/deps")
  )
    return null;
  return artifact.executable;
}

export async function buildTests(selected, run = runProcess) {
  const groups = new Map();
  for (const { scenario } of selected) {
    const key = buildKey(scenario);
    if (!key) continue;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(scenario);
  }
  const binaries = new Map();
  const failures = new Map();
  const spent = new Map();
  for (const group of groups.values()) {
    if (group.length < 2) continue;
    if (wasInterrupted()) throw new HarnessError("Interrupted", 130);
    const first = group[0];
    const { manifest, features = [] } = first.target;
    const timeoutMs = first.timeout_seconds * 1000;
    console.log("Preparing", group.length, "exact tests:", manifest, features);
    const result = await run(
      [
        "cargo",
        "test",
        "--locked",
        "--manifest-path",
        manifest,
        "--features",
        features.join(","),
        "--no-run",
        "--message-format=json-render-diagnostics",
      ],
      { env: pythonEnvironment(), timeoutMs, display: false }
    );
    if (result.stderr) process.stdout.write(sanitizeText(result.stderr));
    if (result.interrupted || wasInterrupted())
      throw new HarnessError("Interrupted", 130);
    // The first cargo test previously paid for compilation. Charge it once,
    // even on fallback. Never pass a zero (= unlimited) timeout to runProcess.
    const elapsed = Math.max(0, result.durationMs ?? 0);
    if (result.timedOut || elapsed >= timeoutMs) {
      failures.set(first.id, {
        ...result,
        stdout: "",
        timedOut: true,
        launchError: "Cargo test compilation timed out",
      });
      continue;
    }
    if (result.outputTooLarge || result.code === 0) spent.set(first.id, elapsed);
    if (result.outputTooLarge) continue;
    if (result.code !== 0) {
      // Attach bounded diagnostics to each affected scenario, not a copy of
      // the entire compiler stream. Other features can still run.
      const failure = {
        ...result,
        stdout: "",
        stderr:
          "Cargo test compilation failed\n" +
          (result.stderr || result.stdout || "").slice(-20000),
        launchError: result.launchError || "Cargo test compilation failed",
      };
      for (const scenario of group) failures.set(scenario.id, failure);
      continue;
    }
    const binary = soleBinary(result.stdout, manifest);
    if (binary) for (const scenario of group) binaries.set(scenario.id, binary);
  }
  return { binaries, failures, spent };
}

export function batches(selected, binaries) {
  const batches = [];
  for (const item of selected) {
    const last = batches.at(-1);
    const binary = binaries.get(item.scenario.id);
    if (
      binary &&
      item.scenario.requires.includes("postgres") &&
      last?.length === 1 &&
      last[0].scenario.requires.includes("postgres") &&
      binaries.get(last[0].scenario.id) === binary
    )
      last.push(item);
    else batches.push([item]);
  }
  return batches;
}
