#!/usr/bin/env bash
# Sourced only after validating dispatch ownership.
require_single_line() {
  local name="$1"
  local value="$2"
  if [[ "$value" == *$'\n'* || "$value" == *$'\r'* ]]; then
    echo "${name} must be a single-line value." >&2
    exit 2
  fi
}

normalize_csv_allowlist() {
  local name="$1"
  local value="$2"
  local allowed_csv="$3"
  require_single_line "$name" "$value"

  local -a allowed
  local -a parts
  local -a normalized
  local item
  local candidate
  local matched
  local duplicate
  IFS=',' read -r -a allowed <<< "$allowed_csv"
  IFS=',' read -r -a parts <<< "$value"

  if [[ "${#parts[@]}" -eq 0 ]]; then
    echo "${name} must not be empty." >&2
    exit 2
  fi

  for item in "${parts[@]}"; do
    item="$(printf '%s' "$item" | xargs)"
    if [[ -z "$item" ]]; then
      echo "${name} must not contain empty entries." >&2
      exit 2
    fi

    matched=false
    for candidate in "${allowed[@]}"; do
      if [[ "$item" == "$candidate" ]]; then
        matched=true
        break
      fi
    done
    if [[ "$matched" != "true" ]]; then
      echo "${name} contains unsupported entry: ${item}" >&2
      exit 2
    fi

    duplicate=false
    for candidate in "${normalized[@]:-}"; do
      if [[ "$item" == "$candidate" ]]; then
        duplicate=true
        break
      fi
    done
    if [[ "$duplicate" == "true" ]]; then
      echo "${name} contains duplicate entry: ${item}" >&2
      exit 2
    fi

    normalized+=("$item")
  done

  local joined
  joined="$(IFS=','; printf '%s' "${normalized[*]}")"
  printf '%s' "$joined"
}

require_allowed_value() {
  local name="$1"
  local value="$2"
  local allowed_csv="$3"
  local -a allowed
  local candidate
  require_single_line "$name" "$value"
  IFS=',' read -r -a allowed <<< "$allowed_csv"
  for candidate in "${allowed[@]}"; do
    if [[ "$value" == "$candidate" ]]; then
      printf '%s' "$value"
      return
    fi
  done
  echo "${name} contains unsupported entry: ${value}" >&2
  exit 2
}

release_sha="$INPUT_RELEASE_SHA"
require_single_line release_sha "$release_sha"
if [[ ! "$release_sha" =~ ^[0-9a-f]{40}$ ]]; then
  echo "release_sha must be a lowercase 40-character git SHA." >&2
  exit 2
fi
git fetch --no-tags origin master
git cat-file -e "${release_sha}^{commit}"
git merge-base --is-ancestor "$release_sha" origin/master
