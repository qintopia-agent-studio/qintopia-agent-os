#!/bin/sh
set -eu
umask 077
exec /usr/bin/python3 -B '{{REVIEWED_CLIENT}}' --request-tick --config '{{TRIGGER_CONFIG}}'
