import YAML from "yaml";
import { isDeepStrictEqual } from "node:util";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import { matchesAny, readRules, resolveTargets } from "./resolve-restart-targets.mjs";

const git = (...args) => execFileSync("git", args, { encoding: "utf8" }).trimEnd();
const [commit, runtime, bundle, release, scope, targets, releaseTag] =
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
  !scope ||
  scope.includes("hermes-profile-erhua")
) {
  stop("混合制品或 Profile 迁移需独立核验");
}
if (
  process.env.GITHUB_EVENT_NAME === "release" &&
  (scope !== "sidecar-runtime,deploy-bundle,hermes-plugins" || !releaseTag)
)
  stop("普通 Release 范围或基线不完整");
const base = process.env.VERIFIED_RELEASE_BASE;
if (!/^[a-f0-9]{40}$/.test(base || "")) stop("没有正式部署基线证据");
if (git("rev-parse", "HEAD") !== commit || git("rev-parse", "origin/master") !== commit)
  stop("master、检出或目标已发生变化");
if (
  process.env.GITHUB_EVENT_NAME === "release" &&
  (!/^v[0-9]+\.[0-9]+\.[0-9]+$/.test(releaseTag) ||
    git("rev-parse", "refs/tags/" + releaseTag + "^{commit}") !== commit)
)
  stop("发布标签与提交不一致");
if (base === commit) stop("没有新的切换目标");
git("merge-base", "--is-ancestor", base, commit);
// A rename out of a consumer is still a deletion. Never let an override or log hide it.
const changedFiles = git("diff", "--no-renames", "--name-only", "-z", base, commit)
  .split("\0")
  .filter(Boolean);
const rules = readRules("deploy/restart-target-rules.yaml");
const impact = resolveTargets({ changedFiles, rules });
if (!changedFiles.length) stop("没有可验证的变化");
const unknown = impact.ignored.filter(
  (file) =>
    !matchesAny(file, [
      ...(rules.no_restart_paths ?? []),
      ...(rules.per_invocation_paths ?? []),
    ])
);
if (unknown.length) stop("存在未登记路径，需确认部署归属");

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
const workers = changedFiles.filter((file) =>
  matchesAny(file, rules.per_invocation_paths ?? [])
);
for (const file of workers) {
  if (
    ![base, commit].every((ref) =>
      git("ls-tree", ref, "--", file).startsWith("100644 blob ")
    )
  )
    stop("按次读取入口增加、删除或类型变化需重新核验");
}
const comfort = "workflows/comfort-reminder/";
const manifest = comfort + "workflow.yaml";
if (workers.includes(manifest)) {
  const metadata = (ref) => {
    const { description, ...fields } = YAML.parse(git("show", ref + ":" + manifest));
    return fields;
  };
  if (!isDeepStrictEqual(metadata(base), metadata(commit)))
    stop("二花工作流入口或契约变化");
}
const scripts = workers.filter((file) => file !== manifest);
if (scripts.some((file) => file.startsWith(comfort))) {
  const prior = YAML.parse(git("show", base + ":deploy/restart-target-rules.yaml"));
  if (!Number.isSafeInteger(rules.comfort_ledger_version)) stop("二花账本版本缺失");
  if (prior.comfort_ledger_version !== rules.comfort_ledger_version) {
    fs.appendFileSync(
      process.env.GITHUB_STEP_SUMMARY,
      "\n首次账本切换需按二花运行手册停写、备份和人工核验。\n"
    );
    if (
      process.env.ADMISSION_PHASE !== "build" &&
      process.env.FORMAL_DEPLOYMENT !== "false"
    ) {
      const [prefix, old, next, time, digest, ...extra] = (
        process.env.INPUT_NOTES || ""
      ).split(":");
      const age = Math.floor(Date.now() / 1000) - Number(time);
      if (
        process.env.GITHUB_EVENT_NAME !== "workflow_dispatch" ||
        process.env.FORMAL_DEPLOYMENT !== "true" ||
        process.env.ROLLBACK_ENABLED !== "true" ||
        scope !== "sidecar-runtime,deploy-bundle,hermes-plugins" ||
        targets !== "qintopia-system-services" ||
        prefix !== "held" ||
        old !== base ||
        next !== commit ||
        extra.length ||
        !/^\d{10}$/.test(time) ||
        age < 0 ||
        age > 1800 ||
        !/^[a-f0-9]{64}$/.test(digest)
      )
        stop("缺少本次停写备份确认或完整回退条件");
    }
  }
}
if (!impact.matched.length && !scripts.length) stop("无运行版本变更，无需切换");
console.log(`verified-base=${base}`);
