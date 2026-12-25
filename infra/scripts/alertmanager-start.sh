#!/bin/sh
set -eu

TARGET="${ALERTMANAGER_RENDER_ONLY_PATH:-/tmp/alertmanager.yml}"
SLACK_URL="${ALERT_SLACK_WEBHOOK_URL:-}"
SLACK_CHANNEL="${ALERT_SLACK_CHANNEL:-#maancamera-alerts}"
EMAIL_TO="${ALERT_EMAIL_TO:-}"
SMTP_HOST_VAL="${SMTP_HOST:-}"
SMTP_PORT_VAL="${SMTP_PORT:-587}"
SMTP_USER_VAL="${SMTP_USER:-}"
SMTP_PASS_VAL="${SMTP_PASSWORD:-}"
SMTP_FROM_VAL="${SMTP_FROM_EMAIL:-noreply@maancamera.com}"
SMTP_TLS_VAL="${SMTP_USE_TLS:-true}"
WEBHOOK_URL="${ALERT_WEBHOOK_URL:-}"

# Reject self-referencing or loopback sink URLs that discard alerts
case "${WEBHOOK_URL}" in
  *127.0.0.1:9093*|*localhost:9093*|*/-/healthy*)
    echo "ERROR: ALERT_WEBHOOK_URL cannot point to Alertmanager itself (${WEBHOOK_URL})." >&2
    exit 1
    ;;
esac

if [ -n "${EMAIL_TO}" ] && [ -z "${SMTP_HOST_VAL}" ]; then
  echo "ERROR: ALERT_EMAIL_TO requires SMTP_HOST to be configured." >&2
  exit 1
fi

HAS_RECEIVER=0
if [ -n "${SLACK_URL}" ] || { [ -n "${EMAIL_TO}" ] && [ -n "${SMTP_HOST_VAL}" ]; } || [ -n "${WEBHOOK_URL}" ]; then
  HAS_RECEIVER=1
fi

if [ "${HAS_RECEIVER}" -ne 1 ]; then
  echo "ERROR: No Alertmanager notification receiver configured." >&2
  echo "Configure at least one of ALERT_SLACK_WEBHOOK_URL, ALERT_EMAIL_TO (+ SMTP_HOST), or ALERT_WEBHOOK_URL." >&2
  exit 1
fi

# Escape double quotes in injected config strings
esc() {
  printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'
}

mkdir -p "$(dirname "${TARGET}")"
cat > "${TARGET}" <<'HEADER'
global:
  resolve_timeout: 5m

route:
  receiver: maancamera-alerts
  group_by: ["alertname", "severity"]
  group_wait: 30s
  group_interval: 5m
  repeat_interval: 4h

receivers:
  - name: maancamera-alerts
HEADER

if [ -n "${SLACK_URL}" ]; then
  {
    printf '    slack_configs:\n'
    printf '      - api_url: "%s"\n' "$(esc "${SLACK_URL}")"
    if [ -n "${SLACK_CHANNEL}" ]; then
      printf '        channel: "%s"\n' "$(esc "${SLACK_CHANNEL}")"
    fi
    printf '        send_resolved: true\n'
    cat <<'SLACK_TPL'
        title: '[{{ .Status | toUpper }}] {{ .CommonLabels.alertname }}'
        text: '{{ range .Alerts }}*{{ .Annotations.summary }}*{{ "\n" }}{{ .Annotations.description }}{{ "\n" }}{{ end }}'
SLACK_TPL
  } >> "${TARGET}"
fi

if [ -n "${EMAIL_TO}" ] && [ -n "${SMTP_HOST_VAL}" ]; then
  REQUIRE_TLS="true"
  if [ "${SMTP_TLS_VAL}" = "false" ] || [ "${SMTP_TLS_VAL}" = "0" ]; then
    REQUIRE_TLS="false"
  fi
  {
    printf '    email_configs:\n'
    printf '      - to: "%s"\n' "$(esc "${EMAIL_TO}")"
    printf '        from: "%s"\n' "$(esc "${SMTP_FROM_VAL}")"
    printf '        smarthost: "%s:%s"\n' "$(esc "${SMTP_HOST_VAL}")" "$(esc "${SMTP_PORT_VAL}")"
    if [ -n "${SMTP_USER_VAL}" ]; then
      printf '        auth_username: "%s"\n' "$(esc "${SMTP_USER_VAL}")"
      printf '        auth_identity: "%s"\n' "$(esc "${SMTP_USER_VAL}")"
    fi
    if [ -n "${SMTP_PASS_VAL}" ]; then
      printf '        auth_password: "%s"\n' "$(esc "${SMTP_PASS_VAL}")"
    fi
    printf '        require_tls: %s\n' "${REQUIRE_TLS}"
    printf '        send_resolved: true\n'
  } >> "${TARGET}"
fi

if [ -n "${WEBHOOK_URL}" ]; then
  {
    printf '    webhook_configs:\n'
    printf '      - url: "%s"\n' "$(esc "${WEBHOOK_URL}")"
    printf '        send_resolved: true\n'
  } >> "${TARGET}"
fi

if [ -n "${ALERTMANAGER_RENDER_ONLY_PATH:-}" ]; then
  echo "[alertmanager] Rendered fail-closed configuration to ${TARGET}"
  exit 0
fi

exec /bin/alertmanager --config.file="${TARGET}" --storage.path=/alertmanager
