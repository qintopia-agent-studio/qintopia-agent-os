import { changedFiles } from "./changed-paths.mjs";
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
// These are instructions only. New Markdown under tests or fixtures may be
// an input even when named README.md, so it needs the owning tests by default.
const fixtureDocs = new Set([
  "fixtures/agents/anan/README.md",
  "fixtures/operations/README.md",
  "fixtures/qiwe/README.md",
  "fixtures/qiwe/event-mappings/_primitives/README.md",
  "fixtures/weather/README.md",
  "fixtures/xiaoman/README.md",
  "workflows/erhua-morning-brief/tests/business/README.md",
]);

export function plan(files, force = false) {
  if (!files.length && !force) throw Error("Unexpected empty diff");
  const packages = new Set();
  let testsOnly = true,
    full = force,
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
    // Fixtures may be compiled into a test or read by its business scenario.
    const sample = /(?:^|\/)(?:tests?|fixtures?)\/.+\.md$/.test(f);
    if (f.endsWith(".md") && (!sample || fixtureDocs.has(f))) continue;
    const match = /^workflows\/([^/]+)\/(.+)$/.exec(f);
    if (
      match &&
      native.has(match[1]) &&
      (f.endsWith(".py") || (sample && match[2].startsWith("tests/")))
    ) {
      packages.add(match[1]);
      if (!match[2].startsWith("tests/")) testsOnly = false;
    } else {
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
    business:
      full || (!testsOnly && features.length > 1)
        ? "all"
        : features.sort().join(" ") || "none",
    packages: [...packages],
  };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [base, head, mode] = process.argv.slice(2);
  const force = mode === "full";
  const files = force ? [] : changedFiles(base, head);
  const p = plan(
    files.map((file) => file.path),
    force || files.some((file) => !file.regular)
  );
  console.log("tier=" + p.tier);
  console.log("heavy=" + p.heavy);
  console.log("business=" + p.business);
  console.log("recovery=" + p.recovery);
  console.log("packages=" + p.packages.join(" "));
}
