import { execFileSync } from "node:child_process";
import { pathToFileURL } from "node:url";

// Only packages with reviewed native tests may take the Python-only path.
// Registered scenarios retain their actual database and toolchain dependencies.
const native = new Set([
  "fireplace-alarm",
  "silaoshi-daily-ops",
  "comfort-reminder",
  "erhua-morning-brief",
]);
const registered = new Set(["comfort-reminder", "erhua-morning-brief"]);
export function plan(files, force = false) {
  if (!files.length && !force) throw Error("Unexpected empty diff");
  const packages = new Set();
  let full = force,
    heavy = force,
    recovery = force;
  for (const f of files) {
    if (!f || /[\r\n]/.test(f)) throw Error("Invalid change path");
    if (
      /^(skills\/qiwe\/|runtime\/hermes\/|tools\/deploy\/build-|\.github\/actions\/(?:build-hermes-dashboard|probe-hermes-recovery)\/|\.github\/workflows\/)/.test(
        f
      )
    )
      recovery = true;
    if (f.endsWith(".md")) continue;
    const match = /^workflows\/([^/]+)\/.+\.py$/.exec(f);
    if (match && native.has(match[1])) packages.add(match[1]);
    else {
      full = true;
      if (
        !/^(deploy\/runner\/|tools\/deploy\/|deploy\/rollback\/)/.test(f) ||
        /\.(sql|rs)$/.test(f)
      )
        heavy = true;
    }
  }
  const features = [...packages].filter((name) => registered.has(name));
  return {
    tier: full ? "full" : packages.size ? "python" : "docs",
    heavy,
    recovery,
    business: full || features.length > 1 ? "all" : features[0] || "none",
    packages: [...packages],
  };
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [base, head, mode] = process.argv.slice(2);
  const force = mode === "full";
  if (!force && ![base, head].every((x) => /^[a-f0-9]{40}$/.test(x)))
    throw Error("Missing diff identity");
  const files = force
    ? []
    : execFileSync(
        "git",
        ["diff", "--no-renames", "--name-only", "-z", base, head, "--"],
        { encoding: "utf8" }
      )
        .split("\0")
        .slice(0, -1);
  const p = plan(files, force);
  console.log("tier=" + p.tier);
  console.log("heavy=" + p.heavy);
  console.log("business=" + p.business);
  console.log("recovery=" + p.recovery);
  console.log("packages=" + p.packages.join(" "));
}
