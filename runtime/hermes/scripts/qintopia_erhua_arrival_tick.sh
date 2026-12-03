#!/bin/sh
set -eu
umask 077
exec /usr/bin/env -i PATH=/usr/bin:/bin /usr/bin/python3 -B \
  /opt/qintopia/resident-arrival/release/skills/resident-arrival/arrival_host.py \
  --request-tick --config /etc/qintopia/resident-arrival-trigger/client.json
