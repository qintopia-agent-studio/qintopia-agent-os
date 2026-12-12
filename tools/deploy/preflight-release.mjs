import { execFileSync } from "node:child_process";
import fs from "node:fs";
import { readRules, resolveTargets } from "./resolve-restart-targets.mjs";

const git = (...args) => execFileSync("git", args, { encoding: "utf8" }).trimEnd();
const [commit, runtime, bundle, release, scope, targets, previous] =
  process.argv.slice(2);
function stop(reason) {
  fs.appendFileSync(
    process.env.GITHUB_STEP_SUMMARY,
    `\n**未下发：** ${reason}。请转专项审批，禁止删减重启目标或重放。\n`
  );
  process.exit(2);
}
if (
  !/^[a-f0-9]{40}$/.test(commit) ||
  [runtime, bundle, release].some((x) => x !== commit) ||
  scope.includes("hermes-profile-erhua")
) {
  stop("混合制品或 Profile 迁移需独立核验");
}
if (
  process.env.GITHUB_EVENT_NAME === "release" &&
  (scope !== "sidecar-runtime,deploy-bundle,hermes-plugins" || !previous)
)
  stop("普通 Release 范围或基线不完整");
const tag =
  previous ||
  git("describe", "--tags", "--abbrev=0", "--match", "v[0-9]*", `${commit}^`);
if (!/^v\d+\.\d+\.\d+$/.test(tag)) stop("没有稳定版本基线");
const base = git("rev-parse", `refs/tags/${tag}^{commit}`);
if (base === commit) stop("没有新的切换目标");
git("merge-base", "--is-ancestor", base, commit);
// A rename out of a consumer is still a deletion. Never let an override or log hide it.
const changedFiles = git("diff", "--no-renames", "--name-only", "-z", base, commit)
  .split("\0")
  .filter(Boolean);
const rules = readRules("deploy/restart-target-rules.yaml");
const impact = resolveTargets({ changedFiles, rules });
const consumers = new Set([...impact.targets, ...targets.split(",")]);
if (consumers.has("hermes-erhua"))
  stop("二花 Gateway 需排空停写、在途检查、备份和插件加载核验；系统服务重启不能替代");
if (
  impact.unmatched.length ||
  [...consumers].some((x) => x !== "qintopia-system-services")
)
  stop(`未覆盖或需独立重启的消费者：${[...consumers].join(", ")}`);
if (
  impact.matched.some(
    ({ file }) =>
      !file.startsWith("deploy/runner/") &&
      !file.startsWith("tools/deploy/") &&
      file !== "deploy/restart-target-rules.yaml"
  )
)
  stop("涉及九个系统服务以外的运行时、迁移或业务变更，缺少加载证明");
console.log(`verified-base=${base}`);
