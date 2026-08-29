#!/usr/bin/env bash
# Sync this app to the VPS. Run from the repo root on your laptop.
#
#   FIRST TIME: do the one-time server setup in docs/DEPLOY.md before running this.
#   EVERY UPDATE: ./deploy.sh   (then restart the backend / rebuild the frontend
#                                per the notes it prints)
#
# Overridable via env:
#   SSH_KEY   path to the deploy private key   (default ~/.ssh/pfaworld_deploy)
#   SSH_HOST  user@ip                          (default deploy@47.253.196.232)
#   APP_DIR   remote app dir                   (default /home/deploy/apps/low-turnover-tracker-pfa)
set -euo pipefail

SSH_KEY="${SSH_KEY:-$HOME/.ssh/pfaworld_deploy}"
SSH_HOST="${SSH_HOST:-deploy@47.253.196.232}"
APP_DIR="${APP_DIR:-/home/deploy/apps/low-turnover-tracker-pfa}"

echo "→ syncing $(pwd) to ${SSH_HOST}:${APP_DIR}"
rsync -az -e "ssh -i ${SSH_KEY}" \
  --exclude='.git/' \
  --exclude='.venv/' \
  --exclude='node_modules/' \
  --exclude='__pycache__/' \
  --exclude='.svelte-kit/' \
  --exclude='frontend/build/' \
  --exclude='frontend/.env' \
  --exclude='backend/.env' \
  --exclude='backend/data/tracker.db' \
  --exclude='backend/static/images/' \
  --exclude='.claude/' \
  --exclude='.DS_Store' \
  --exclude='产品库存信息.xlsx' \
  --exclude='docs/' \
  ./ "${SSH_HOST}:${APP_DIR}/"

cat <<EOF

✓ files synced. On the box (ssh -i ${SSH_KEY} ${SSH_HOST}):

  backend changed →  cd ${APP_DIR}/backend && .venv/bin/pip install -e . \\
                     && sudo systemctl restart low-turnover-tracker-pfa-backend
  frontend changed → cd ${APP_DIR}/frontend && npm install && npm run build
                     (nginx serves the new files immediately, no restart)

  then: curl -sI https://us.pfaworld.com/pfa-sales-monitor/ | head -1
        curl -s  https://us.pfaworld.com/pfa-sales-monitor/api/health
EOF
