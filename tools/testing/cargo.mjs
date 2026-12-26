import path from "node:path";
import {
  HarnessError,
  repoRoot,
  runProcess,
  sanitizeText,
  wasInterrupted,
} from "./lib.mjs";

// Only bypass Cargo's launcher for the single, statically selected Sidecar
// test binary. Unknown manifests and new argument shapes retain cargo test.
function buildKey({ executor, target }) {
  const args = target.args ?? [];
  if (
    executor !== "cargo" ||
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
  const programs = output
    .trim()
    .split("\n")
    .map((line) => JSON.parse(line))
    .filter((x) => x.reason === "compiler-artifact" && x.profile?.test && x.executable);
  const [artifact] = programs;
  if (
    programs.length !== 1 ||
    artifact.manifest_path !== path.resolve(repoRoot, manifest) ||
    artifact.target?.kind?.join() !== "bin" ||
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
  for (const group of groups.values()) {
    if (group.length < 2) continue;
    if (wasInterrupted()) throw new HarnessError("Interrupted", 130);
    const { manifest, features = [] } = group[0].target;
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
      { timeoutMs: 900000, display: false }
    );
    if (result.stderr) process.stdout.write(sanitizeText(result.stderr));
    if (
      result.code !== 0 ||
      result.timedOut ||
      result.outputTooLarge ||
      result.interrupted
    )
      throw new HarnessError(
        "Cargo test compilation failed",
        result.interrupted ? 130 : 2
      );
    const binary = soleBinary(result.stdout, manifest);
    if (binary) for (const scenario of group) binaries.set(scenario.id, binary);
  }
  return binaries;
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
