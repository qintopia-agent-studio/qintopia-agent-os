#!/bin/bash
set -eu
umask 077
# No model response, DSN or other worker output may become cron delivery content.
exec >/dev/null 2>&1
profile=/home/ubuntu/.hermes/profiles/erhua
[[ "${HERMES_HOME:-}" == "$profile" ]] || exit 1
config=/home/ubuntu/.config/qintopia-agentos/erhua-comfort.env
[[ -f "$config" && ! -L "$config" && -O "$config" && "$(stat -c %a "$config")" == 600 ]] || exit 1
# Run with only this task's reviewed environment, independent of gateway channel credentials.
exec /usr/bin/env -i PATH=/usr/bin:/bin HOME=/home/ubuntu /bin/bash -eu -c '
  set -a
  source "$1"
  set +a
  [[ "${QINTOPIA_PROFILE_ID:-}" == erhua && "${QINTOPIA_ERHUA_COMFORT_ENABLED:-}" == 1 ]] || exit 1
  : "${QINTOPIA_ERHUA_COMFORT_QUIET:?}" "${SENSOR_HISTORY_DSN:?}" "${TUYA_DEVICES_FILE:?}"
  : "${QINTOPIA_ERHUA_COMFORT_LLM_MODEL:?}" "${QINTOPIA_ERHUA_COMFORT_LLM_API_KEY:?}" "${QINTOPIA_ERHUA_COMFORT_LLM_BASE_URL:?}"
  python_bin="${QINTOPIA_ERHUA_COMFORT_PYTHON:-/usr/bin/python3}"
  [[ "$python_bin" == /* && -x "$python_bin" ]] || exit 1
  "$python_bin" -I -c "import psycopg"
  worker=/home/ubuntu/qintopia-agent-os-releases/current/workflows/comfort-reminder/shadow.py
  state=/home/ubuntu/.local/state/qintopia-agentos/erhua-comfort
  mkdir -p "$state"
  exec "$python_bin" -B "$worker" --db "$state/ledger.sqlite3" --run shadow shadow --quiet "$QINTOPIA_ERHUA_COMFORT_QUIET"
' -- "$config"
