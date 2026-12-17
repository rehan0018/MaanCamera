#!/bin/sh
set -eu

TEMPLATE="/etc/alertmanager/alertmanager.yml.tmpl"
TARGET="/tmp/alertmanager.yml"
WEBHOOK_URL="${ALERT_WEBHOOK_URL:-http://127.0.0.1:9093/-/healthy}"

sed "s|http://127.0.0.1:9093/-/healthy|${WEBHOOK_URL}|g" "${TEMPLATE}" > "${TARGET}"
exec /bin/alertmanager --config.file="${TARGET}" --storage.path=/alertmanager
