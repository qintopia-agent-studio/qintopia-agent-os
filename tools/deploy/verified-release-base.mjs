// Read only a completed formal run whose receipt and process checks passed.
// The runner still checks its live pointer under the deployment lock.
import { execFileSync } from "node:child_process";
import { pathToFileURL } from "node:url";
import { extractDeployResultsFromLog } from "./collect-release-deploy-results.mjs";

export function verifiedBase(runs, readLog, currentRun) {
  const run = runs.find(
    (r) =>
      String(r.id) !== String(currentRun) &&
      r.display_title?.startsWith("正式部署 · 待核验 ") &&
      (r.event === "release" ||
        (r.event === "workflow_dispatch" && r.head_branch === "master"))
  );
  if (
    !run ||
    run.status !== "completed" ||
    run.conclusion !== "success" ||
    !Number.isSafeInteger(run.id) ||
    !/^[0-9a-f]{40}$/.test(run.head_sha)
  )
    throw Error("最近正式部署未确认，查原请求，禁止重放");
  const results = extractDeployResultsFromLog(readLog(run.id));
  const [r] = results;
  if (
    results.length !== 1 ||
    r.status !== "succeeded" ||
    r.environment !== "production" ||
    !["commit_sha", "release_sha", "runtime_sha", "deploy_bundle_sha"].every(
      (k) => r[k] === run.head_sha
    ) ||
    !r.current_target?.endsWith("/" + run.head_sha) ||
    r.rollback?.attempted !== false ||
    !r.checks?.some(
      (c) =>
        c.name === "release-processes" &&
        c.status === "passed" &&
        JSON.parse(c.detail).sha === run.head_sha
    )
  )
    throw Error("正式运行缺少同版本进程回执");
  return run.head_sha;
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const gh = (...args) =>
    execFileSync("gh", args, {
      encoding: "utf8",
      maxBuffer: 32 * 1024 * 1024,
      stdio: ["ignore", "pipe", "pipe"],
    });
  try {
    const runs = JSON.parse(
      gh(
        "api",
        "repos/" +
          process.env.GITHUB_REPOSITORY +
          "/actions/workflows/deploy-production.yml/runs?per_page=30"
      )
    ).workflow_runs;
    console.log(
      verifiedBase(
        runs,
        (id) => gh("run", "view", String(id), "--log"),
        process.env.GITHUB_RUN_ID
      )
    );
  } catch {
    console.error("缺少可核实的正式运行与回执，检查最近请求和生产指针，禁止重放。");
    process.exitCode = 2;
  }
}
