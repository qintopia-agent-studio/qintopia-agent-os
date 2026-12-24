import fs from "node:fs";
import { pathToFileURL } from "node:url";

const operations = {
  activate: ["activation_targets", "space_automation_runtime_approval"],
  apply: ["hermes_cron_apply_targets", "apply_mode"],
  retire: ["legacy_cron_retirement_targets"],
  observe: ["observation_targets"],
  once: ["runtime_one_shot_target", "approval", "backfill_date", "payload_sha256"],
};
function requireInput(value) {
  if (!value) throw Error("Invalid dispatch mode, missing target or unrelated input");
}
export function validate(inputs) {
  const used = (k) =>
    inputs[k] !== undefined &&
    inputs[k] !== "" &&
    !(["apply_mode", "runtime_one_shot_target"].includes(k) && inputs[k] === "none");
  if (Object.hasOwn(inputs, "operation")) {
    requireInput(Object.hasOwn(operations, inputs.operation));
    const fields = operations[inputs.operation];
    requireInput(/^[a-f0-9]{40}$/.test(inputs.release_sha) && used(fields[0]));
    for (const key of Object.keys(inputs)) {
      if (!["operation", "notes", "release_sha", ...fields].includes(key))
        requireInput(!used(key));
    }
    if (inputs.operation === "once") requireInput(inputs.approval?.trim());
    if (inputs.operation === "apply")
      requireInput(["install", "enable"].includes(inputs.apply_mode));
    return;
  }
  const enabled = (k) => inputs[k] === "true";
  const builds = [
    "build_sidecar",
    "build_qiwe_sidecar",
    "build_staging_sidecar",
    "build_deploy_bundle",
  ].some(enabled);
  if (inputs.mode === "deploy") {
    requireInput(
      !builds && !enabled("upload_cos") && /^[a-f0-9]{40}$/.test(inputs.commit_sha)
    );
    return;
  }
  requireInput(
    inputs.mode === "artifacts"
      ? builds
      : inputs.mode === "recovery" && !builds && !enabled("upload_cos")
  );
  requireInput(
    enabled("dry_run") &&
      enabled("rollback_on_smoke_failure") &&
      !enabled("legacy_runner_bootstrap")
  );
  requireInput(
    inputs.release_scope === "deploy-bundle,hermes-plugins" &&
      inputs.restart_targets === "qintopia-system-services"
  );
  for (const k of [
    "commit_sha",
    "runtime_sha",
    "deploy_bundle_sha",
    "release_sha",
    "profile_dry_run_request_id",
    "notes",
  ])
    requireInput(!used(k));
}
if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const event = JSON.parse(fs.readFileSync(process.env.GITHUB_EVENT_PATH, "utf8"));
  validate(event.inputs);
}
