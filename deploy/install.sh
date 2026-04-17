#!/usr/bin/env bash
set -euo pipefail

REPO_URL="${REPO_URL:-}"
REPO_REF="${REPO_REF:-main}"
APP_DIR="${APP_DIR:-/opt/telegram-alert-bot}"
SERVICE_NAME="${SERVICE_NAME:-telegram-alert-bot}"
APP_PORT="${APP_PORT:-8002}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

require_root() {
  if [[ "${EUID}" -ne 0 ]]; then
    echo "Please run this installer as root."
    exit 1
  fi
}

require_repo_url() {
  if [[ -z "${REPO_URL}" ]]; then
    echo "REPO_URL is empty."
    echo "Example:"
    echo "  REPO_URL=https://github.com/<your-account>/telegram-alert-bot.git bash install.sh"
    exit 1
  fi
}

install_system_packages() {
  export DEBIAN_FRONTEND=noninteractive
  apt-get update
  apt-get install -y git curl "${PYTHON_BIN}" python3-venv
}

clone_or_update_repo() {
  mkdir -p "$(dirname "${APP_DIR}")"
  if [[ -d "${APP_DIR}/.git" ]]; then
    git -C "${APP_DIR}" fetch --all --tags
    git -C "${APP_DIR}" checkout "${REPO_REF}"
    git -C "${APP_DIR}" pull --ff-only origin "${REPO_REF}"
  else
    rm -rf "${APP_DIR}"
    git clone --branch "${REPO_REF}" "${REPO_URL}" "${APP_DIR}"
  fi
}

ensure_env_files() {
  mkdir -p "${APP_DIR}/.config" "${APP_DIR}/captures" "${APP_DIR}/data"

  if [[ ! -f "${APP_DIR}/.env" ]]; then
    cp "${APP_DIR}/.env.example" "${APP_DIR}/.env"
  fi

  if [[ ! -f "${APP_DIR}/.config/runtime.env" ]]; then
    cp "${APP_DIR}/.config/runtime.env.example" "${APP_DIR}/.config/runtime.env"
  fi

  local session_secret
  session_secret="$(python3 - <<'PY'
from secrets import token_urlsafe
print(token_urlsafe(32))
PY
)"

  python3 - "${APP_DIR}/.env" "${session_secret}" <<'PY'
from pathlib import Path
import sys

env_path = Path(sys.argv[1])
session_secret = sys.argv[2]
lines = env_path.read_text(encoding="utf-8").splitlines()
updated = []
found_session = False
found_capture = False
for line in lines:
    if line.startswith("SESSION_SECRET="):
        found_session = True
        if line.strip() == "SESSION_SECRET=":
            updated.append(f"SESSION_SECRET={session_secret}")
        else:
            updated.append(line)
    elif line.startswith("CAPTURE_DIR="):
        found_capture = True
        updated.append("CAPTURE_DIR=captures")
    else:
        updated.append(line)

if not found_session:
    updated.append(f"SESSION_SECRET={session_secret}")
if not found_capture:
    updated.append("CAPTURE_DIR=captures")

env_path.write_text("\n".join(updated) + "\n", encoding="utf-8")
PY

  if ! grep -q '^APP_DATA_DIR=' "${APP_DIR}/.env"; then
    printf 'APP_DATA_DIR=%s/data\n' "${APP_DIR}" >> "${APP_DIR}/.env"
  fi
}

setup_virtualenv() {
  "${PYTHON_BIN}" -m venv "${APP_DIR}/.venv"
  "${APP_DIR}/.venv/bin/pip" install --upgrade pip
  "${APP_DIR}/.venv/bin/pip" install -r "${APP_DIR}/requirements.txt"
}

write_service_file() {
  cat > "/etc/systemd/system/${SERVICE_NAME}.service" <<EOF
[Unit]
Description=Telegram Alert Bot
After=network.target

[Service]
Type=simple
WorkingDirectory=${APP_DIR}
EnvironmentFile=${APP_DIR}/.env
ExecStart=${APP_DIR}/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port ${APP_PORT}
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
}

start_service() {
  systemctl daemon-reload
  systemctl enable --now "${SERVICE_NAME}"
}

print_summary() {
  local host_ip
  host_ip="$(hostname -I 2>/dev/null | awk '{print $1}')"

  echo
  echo "Installation complete."
  echo "Service name: ${SERVICE_NAME}"
  echo "Project path: ${APP_DIR}"
  echo "Port: ${APP_PORT}"
  echo "Health check: http://${host_ip:-127.0.0.1}:${APP_PORT}/healthz"
  echo
  echo "Default admin login:"
  echo "  username: admin"
  echo "  password: admin888"
  echo
  echo "If needed, edit these files and restart the service:"
  echo "  ${APP_DIR}/.env"
  echo "  ${APP_DIR}/.config/runtime.env"
  echo "  systemctl restart ${SERVICE_NAME}"
}

main() {
  require_root
  require_repo_url
  install_system_packages
  clone_or_update_repo
  ensure_env_files
  setup_virtualenv
  write_service_file
  start_service
  print_summary
}

main "$@"
