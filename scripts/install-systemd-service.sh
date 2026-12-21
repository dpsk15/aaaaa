#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UNIT_FILE="${PROJECT_DIR}/deploy/systemd/ncp-cmp.service"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run this script as root (sudo $0)." >&2
  exit 1
fi
if [[ "$(cat /proc/1/comm)" != "systemd" ]]; then
  echo "systemd is not PID 1. Enable WSL systemd and restart the distribution first." >&2
  exit 1
fi
if [[ ! -x "${PROJECT_DIR}/.venv/bin/uvicorn" ]]; then
  echo "Missing ${PROJECT_DIR}/.venv/bin/uvicorn. Install requirements first." >&2
  exit 1
fi
if [[ ! -f "${PROJECT_DIR}/.env" ]]; then
  echo "Missing ${PROJECT_DIR}/.env. Create it from .env.example and set APP_SECRET_KEY/admin credentials." >&2
  exit 1
fi

install -d -m 700 "${PROJECT_DIR}/data"
chmod 600 "${PROJECT_DIR}/.env"
install -m 644 "${UNIT_FILE}" /etc/systemd/system/ncp-cmp.service
systemctl daemon-reload
systemctl enable --now ncp-cmp.service
systemctl --no-pager --full status ncp-cmp.service
