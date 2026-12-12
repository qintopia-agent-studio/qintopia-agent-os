#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage:
  deploy/runner/wait-deploy-result.sh --request-file <file> [--result-file <file> --verify-archived-request]

Polls Tencent COS for the deploy result JSON referenced by a deploy request.
--result-file verifies a local result offline, including failed results, without COS.

Required environment:
  TENCENT_COS_BUCKET
  TENCENT_COS_REGION
  TENCENT_COS_SECRET_ID
  TENCENT_COS_SECRET_KEY
  DEPLOY_REQUEST_SIGNING_KEY
  DEPLOY_REQUEST_SIGNING_KEY_ID

Optional environment:
  TENCENT_COS_BUCKET_ALIAS
  TENCENT_COS_ENDPOINT
  TENCENT_COS_SESSION_TOKEN
  COSCLI_PATH
  DEPLOY_RESULT_TIMEOUT_SECONDS  Defaults to 900.
  DEPLOY_RESULT_POLL_SECONDS     Defaults to 15.
USAGE
}

request_file=""
offline_result_file=""
verify_archived_request=false
while [[ $# -gt 0 ]]; do
  case "$1" in
    --request-file)
      request_file="${2:-}"
      shift 2
      ;;
    --result-file)
      offline_result_file="${2:-}"
      shift 2
      ;;
    --verify-archived-request)
      verify_archived_request=true
      shift
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      echo "unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "$request_file" || ! -f "$request_file" ]]; then
  echo "--request-file must point to an existing JSON file" >&2
  exit 2
fi
if [[ -n "$offline_result_file" && ! -f "$offline_result_file" ]]; then
  echo "--result-file must point to an existing JSON file" >&2
  exit 2
fi
if [[ "$verify_archived_request" == true && -z "$offline_result_file" ]]; then
  echo "--verify-archived-request requires --result-file" >&2
  exit 2
fi
if [[ "$verify_archived_request" == true || -n "${DEPLOY_VERIFIED_RESULT:-}" ]]; then
  export QINTOPIA_VERIFY_ARCHIVED_REQUEST=1
else
  unset QINTOPIA_VERIFY_ARCHIVED_REQUEST
fi

require_env() {
  if [[ -z "${!1:-}" ]]; then
    echo "$1 is required" >&2
    exit 2
  fi
}

positive_int_env() {
  local name="$1"
  local default_value="$2"
  local value="${!name:-$default_value}"
  if ! [[ "$value" =~ ^[1-9][0-9]*$ ]]; then
    echo "${name} must be a positive integer" >&2
    exit 2
  fi
  printf '%s\n' "$value"
}

print_sanitized_coscli_output() {
  python3 - "$1" <<'PY'
import os
import sys

path = sys.argv[1]
with open(path, encoding="utf-8", errors="replace") as fh:
    output = fh.read()

for name in (
    "TENCENT_COS_SECRET_ID",
    "TENCENT_COS_SECRET_KEY",
    "TENCENT_COS_SESSION_TOKEN",
):
    value = os.environ.get(name, "")
    if value:
        output = output.replace(value, "***")

if output.strip():
    sys.stderr.write("COSCLI output:\n")
    sys.stderr.write(output)
    if not output.endswith("\n"):
        sys.stderr.write("\n")
PY
}

if [[ -z "$offline_result_file" ]]; then
  require_env TENCENT_COS_BUCKET
  require_env TENCENT_COS_REGION
  require_env TENCENT_COS_SECRET_ID
  require_env TENCENT_COS_SECRET_KEY
fi
require_env DEPLOY_REQUEST_SIGNING_KEY
require_env DEPLOY_REQUEST_SIGNING_KEY_ID

if [[ -z "$offline_result_file" ]]; then
  timeout_seconds="$(positive_int_env DEPLOY_RESULT_TIMEOUT_SECONDS 900)"
  poll_seconds="$(positive_int_env DEPLOY_RESULT_POLL_SECONDS 15)"
fi
bucket_alias="${TENCENT_COS_BUCKET_ALIAS:-qintopia-agent-os-artifacts}"

result_identity="$(python3 - "$request_file" <<'PY'
import json
import re
import sys

with open(sys.argv[1], encoding="utf-8") as fh:
    request = json.load(fh)

request_id = request.get("request_id", "")
result_key = request.get("cos", {}).get("result_key", "")
if not re.fullmatch(r"deploy-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{7,40}", request_id):
    raise SystemExit("deploy request id is invalid")
expected = f"qintopia-agent-os/deploy-results/production/{request_id}.json"
if result_key != expected:
    raise SystemExit("deploy result key is invalid")

print(f"{request_id}\t{result_key}")
PY
)"
request_id="${result_identity%%$'\t'*}"
result_key="${result_identity#*$'\t'}"

tmp_dir="$(mktemp -d)"
cleanup() {
  rm -rf "$tmp_dir"
}
trap cleanup EXIT
chmod 700 "$tmp_dir"

coscli_path="${COSCLI_PATH:-}"
if [[ -z "$offline_result_file" ]]; then
if [[ -z "$coscli_path" ]]; then
  if command -v coscli >/dev/null 2>&1; then
    coscli_path="$(command -v coscli)"
  else
    coscli_path="$(deploy/sidecar/scripts/install-coscli.sh --output "${tmp_dir}/coscli")"
  fi
fi

if [[ ! -x "$coscli_path" ]]; then
  echo "coscli is not executable: $coscli_path" >&2
  exit 2
fi

config_path="${tmp_dir}/cos.yaml"
touch "$config_path"
auth_args=(
  --mode SecretKey
  --secret_id "$TENCENT_COS_SECRET_ID"
  --secret_key "$TENCENT_COS_SECRET_KEY"
)
if [[ -n "${TENCENT_COS_SESSION_TOKEN:-}" ]]; then
  auth_args+=(--session_token "$TENCENT_COS_SESSION_TOKEN")
fi
"$coscli_path" config set \
  -c "$config_path" \
  "${auth_args[@]}" \
  --init-skip \
  --disable-log >/dev/null

bucket_config_args=(
  -b "$TENCENT_COS_BUCKET"
  -r "$TENCENT_COS_REGION"
  -a "$bucket_alias"
  -c "$config_path"
  --init-skip
  --disable-log
)
if [[ -n "${TENCENT_COS_ENDPOINT:-}" ]]; then
  bucket_config_args+=(-e "$TENCENT_COS_ENDPOINT")
fi
"$coscli_path" config add "${bucket_config_args[@]}" >/dev/null
fi

deadline=$((SECONDS + ${timeout_seconds:-1}))
result_file="${offline_result_file:-${tmp_dir}/deploy-result.json}"
last_error="${tmp_dir}/last-coscli-error.log"

if [[ -z "$offline_result_file" ]]; then
  echo "Waiting for deploy result ${request_id} at cos://${bucket_alias}/${result_key}"
fi

while [[ -n "$offline_result_file" ]] || (( SECONDS < deadline )); do
  status=0
  if [[ -z "$offline_result_file" ]]; then
    rm -f "$result_file" "$last_error"
    set +e
    "$coscli_path" cp "cos://${bucket_alias}/${result_key}" "$result_file" \
      -c "$config_path" \
      --disable-log \
      2>"$last_error" \
      1>>"$last_error"
    status=$?
    set -e
  fi

  if [[ "$status" -eq 0 ]]; then
    result_status="$(python3 - "$result_file" "$request_file" "$request_id" <<'PY'
import hashlib
import hmac
import json
import os
import re
import sys

sha_pattern = re.compile(r"^[0-9a-f]{40}$")
approved_profiles = {"huabaosi-production", "qiwe-production"}


def normalized_sha(value):
    value = str(value or "")
    return value if sha_pattern.fullmatch(value) else "0" * 40


def normalized_identity(request):
    runtime_artifact_profile = str(request.get("runtime_artifact_profile") or "")
    if runtime_artifact_profile not in approved_profiles:
        runtime_artifact_profile = "huabaosi-production"

    release_scope = request.get("release_scope")
    if not isinstance(release_scope, list) or not release_scope:
        release_scope = ["sidecar-runtime"]

    restart_targets = request.get("restart_targets")
    if not isinstance(restart_targets, list) or not restart_targets:
        restart_targets = ["qintopia-system-services"]

    return {
        "release_sha": normalized_sha(request.get("release_sha")),
        "commit_sha": normalized_sha(request.get("commit_sha")),
        "runtime_sha": normalized_sha(request.get("runtime_sha")),
        "runtime_artifact_profile": runtime_artifact_profile,
        "deploy_bundle_sha": normalized_sha(request.get("deploy_bundle_sha")),
        "release_scope": release_scope,
        "restart_targets": restart_targets,
    }


def validation_failed_result(result):
    if result.get("status") != "failed":
        return False
    checks = result.get("checks")
    if not isinstance(checks, list):
        return False
    for check in checks:
        if (
            isinstance(check, dict)
            and check.get("name") == "deploy-request-validation"
            and check.get("status") == "failed"
        ):
            return True
    return False


def hermes_core_request_identity(request):
    core = request.get("hermes_core_release")
    if request.get("release_scope") != ["hermes-core-release"] or not isinstance(core, dict):
        return None
    required = (
        "tag", "commit_sha", "source_archive_sha256",
        "artifact_identity_sha256", "artifact_manifest_sha256",
        "previous_commit_sha",
    )
    if any(not isinstance(core.get(key), str) or not core.get(key) for key in required):
        raise SystemExit("Hermes core validation failure has no trusted identity")
    return core


with open(sys.argv[1], encoding="utf-8") as fh:
    result = json.load(fh)
with open(sys.argv[2], encoding="utf-8") as fh:
    request = json.load(fh)

if os.environ.get("QINTOPIA_VERIFY_ARCHIVED_REQUEST") == "1":
    from datetime import datetime, timedelta, timezone

    request_signature = request.get("signature")
    if not isinstance(request_signature, dict):
        raise SystemExit("archived deploy request signature is missing")
    if (request_signature.get("algorithm"), request_signature.get("issuer"), request_signature.get("key_id")) != (
        "hmac-sha256", "github-actions", os.environ.get("DEPLOY_REQUEST_SIGNING_KEY_ID")
    ):
        raise SystemExit("archived deploy request signature identity mismatch")
    created = datetime.fromisoformat(request["created_at"].replace("Z", "+00:00"))
    expires = datetime.fromisoformat(request["expires_at"].replace("Z", "+00:00"))
    signed = datetime.fromisoformat(request_signature["signed_at"].replace("Z", "+00:00"))
    if (created.tzinfo is None or expires.tzinfo is None or signed.tzinfo is None
            or expires <= created or expires - created > timedelta(minutes=60)
            or abs(signed - created) > timedelta(minutes=5)
            or signed > datetime.now(timezone.utc) + timedelta(minutes=5)):
        raise SystemExit("archived deploy request original signing time is invalid")
    unsigned_request = dict(request)
    request_metadata = dict(unsigned_request.pop("signature"))
    request_value = request_metadata.pop("value", None)
    if not isinstance(request_value, str) or not re.fullmatch(r"[0-9a-f]{64}", request_value):
        raise SystemExit("archived deploy request signature value is invalid")
    def archived_canonical_json(value):
        if isinstance(value, list):
            return "[" + ",".join(archived_canonical_json(item) for item in value) + "]"
        if isinstance(value, dict):
            return "{" + ",".join(json.dumps(key, separators=(",", ":")) + ":" + archived_canonical_json(value[key]) for key in sorted(value)) + "}"
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    expected_request_value = hmac.new(
        os.environ["DEPLOY_REQUEST_SIGNING_KEY"].encode("utf-8"),
        archived_canonical_json({"request": unsigned_request, "signature": request_metadata}).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(request_value, expected_request_value):
        raise SystemExit("archived deploy request signature verification failed")

signature = result.get("signature")
if not isinstance(signature, dict):
    raise SystemExit("deploy result signature is missing")
if signature.get("algorithm") != "hmac-sha256":
    raise SystemExit("deploy result signature algorithm mismatch")
if signature.get("issuer") != "qintopia-deploy-runner":
    raise SystemExit("deploy result signature issuer mismatch")
expected_key_id = os.environ.get("DEPLOY_REQUEST_SIGNING_KEY_ID", "")
if signature.get("key_id") != expected_key_id:
    raise SystemExit("deploy result signature key id mismatch")
if signature.get("signed_at") != result.get("finished_at"):
    raise SystemExit("deploy result signature timestamp mismatch")
signature_value = signature.get("value")
if not isinstance(signature_value, str) or not re.fullmatch(r"[0-9a-f]{64}", signature_value):
    raise SystemExit("deploy result signature value is invalid")

def canonical_json(value):
    if isinstance(value, list):
        return "[" + ",".join(canonical_json(item) for item in value) + "]"
    if isinstance(value, dict):
        return "{" + ",".join(
            json.dumps(key, separators=(",", ":")) + ":" + canonical_json(value[key])
            for key in sorted(value)
        ) + "}"
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

unsigned_result = dict(result)
signature_metadata = dict(unsigned_result.pop("signature"))
signature_metadata.pop("value", None)
signing_key = os.environ.get("DEPLOY_REQUEST_SIGNING_KEY", "")
expected_signature = hmac.new(
    signing_key.encode("utf-8"),
    canonical_json({"result": unsigned_result, "signature": signature_metadata}).encode("utf-8"),
    hashlib.sha256,
).hexdigest()
if not hmac.compare_digest(signature_value, expected_signature):
    raise SystemExit("deploy result signature verification failed")

if result.get("schema_version") != 1:
    raise SystemExit("deploy result schema_version is invalid")
if result.get("request_id") != sys.argv[3]:
    raise SystemExit("deploy result request_id mismatch")
if result.get("environment") != "production":
    raise SystemExit("deploy result environment mismatch")

if validation_failed_result(result) and result.get("validation_failure") is True:
    expected_identity = None
elif validation_failed_result(result) and request.get("release_scope") == ["hermes-core-release"]:
    core = hermes_core_request_identity(request)
    result_core = result.get("hermes_core")
    if not isinstance(result_core, dict):
        raise SystemExit("deploy result Hermes core identity is missing")
    for key in (
        "tag", "commit_sha", "source_archive_sha256",
        "artifact_identity_sha256", "artifact_manifest_sha256",
        "previous_commit_sha",
    ):
        if result_core.get(key) != core.get(key):
            raise SystemExit(f"deploy result hermes_core {key} mismatch")
    if result_core.get("new_version") is not None or result_core.get("transaction_status") != "failed":
        raise SystemExit("deploy result Hermes core validation failure shape is invalid")
    expected_identity = request
else:
    expected_identity = normalized_identity(request) if validation_failed_result(result) else request

if expected_identity is None:
    if result.get("release_scope") != ["production-observation"]:
        raise SystemExit("validation failure result scope is invalid")
    if result.get("restart_targets") != ["qintopia-system-services"]:
        raise SystemExit("validation failure result restart target is invalid")
else:
    for key in (
        "release_sha",
        "commit_sha",
        "runtime_sha",
        "runtime_artifact_profile",
        "deploy_bundle_sha",
    ):
        if result.get(key) != expected_identity.get(key):
            raise SystemExit(f"deploy result {key} mismatch")
    if result.get("release_scope") != expected_identity.get("release_scope"):
        raise SystemExit("deploy result release_scope mismatch")
    if result.get("restart_targets") != expected_identity.get("restart_targets"):
        raise SystemExit("deploy result restart_targets mismatch")

# Export only authenticated bytes, never a second read of the downloaded file.
if os.environ.get("DEPLOY_VERIFIED_RESULT"):
    with open(os.environ["DEPLOY_VERIFIED_RESULT"], "x", encoding="utf-8") as verified:
        json.dump(result, verified)
    if result.get("status") in ("succeeded", "dry_run_succeeded") and (
            request["dry_run"] != (result["status"] == "dry_run_succeeded")):
        raise SystemExit("deploy result mode mismatch")
print(result.get("status", ""))
PY
)"
    case "$result_status" in
      succeeded|dry_run_succeeded)
        echo "Deploy result succeeded: ${result_status}"
        python3 -m json.tool "$result_file"
        exit 0
        ;;
      failed|rolled_back)
        echo "Deploy result failed: ${result_status}" >&2
        if [[ -n "$offline_result_file" ]]; then
          exit 0
        fi
        python3 -m json.tool "$result_file" >&2
        exit 1
        ;;
      *)
        echo "Unsupported deploy result status: ${result_status}" >&2
        python3 -m json.tool "$result_file" >&2
        exit 1
        ;;
    esac
  fi

  sleep "$poll_seconds"
done

echo "Timed out after ${timeout_seconds}s waiting for deploy result: ${request_id}" >&2
if [[ -f "$last_error" ]]; then
  print_sanitized_coscli_output "$last_error"
fi
exit 124
