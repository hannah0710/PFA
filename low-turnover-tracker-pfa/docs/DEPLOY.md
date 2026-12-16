# Deploy — `us.pfaworld.com/pfa-sales-monitor`

> **LIVE since 2026-08-29** at <https://us.pfaworld.com/pfa-sales-monitor/>.
> Backend: `low-turnover-tracker-pfa-backend.service` on `127.0.0.1:8001` (Python
> 3.12 venv). Nginx: three `location` blocks added to the existing
> `/etc/nginx/sites-available/low-turnover-tracker` server block (backup at
> `…low-turnover-tracker.bak-20260829-115934` on the box). The United Scents app
> at `/perfume-sales-monitor` (`:8000`) was verified unaffected. For routine
> updates jump to §7.

This app follows the **VPS Deployment Runbook** (bare Ubuntu VPS, systemd backend,
Nginx static frontend, certbot TLS). This file fills in the app-specific bits and
the one thing the runbook doesn't cover: living **under a sub-path on a domain
that already serves another app**.

| | |
|---|---|
| Server | `47.253.196.232` (US / Virginia), Ubuntu |
| Domain / path | `https://us.pfaworld.com/pfa-sales-monitor` |
| Backend | FastAPI via uvicorn, `127.0.0.1:8001`, systemd unit `low-turnover-tracker-pfa-backend` |
| Frontend | SvelteKit `adapter-static`, built **on the box**, served by Nginx from `frontend/build/` |
| App dir on box | `/home/deploy/apps/low-turnover-tracker-pfa/` |
| Persistent data | `backend/data/tracker.db` + `backend/static/images/` — **created on the box**, never rsynced, never in git |

The code is already configured for this path (`vite.config.ts` `base` = `/pfa-sales-monitor`;
`src/lib/api.ts` sends API calls to `<base>/api/...`). Nothing to change before shipping.

---

## 0. What I need you to run (I can't SSH)

Password SSH auth is something I'm not able to do, so **you run every command in
this file**. First, get onto the box and gather four facts — paste them back and
I'll finalize the Nginx snippet and confirm the port:

```bash
ssh root@47.253.196.232   # (the password you shared; step 1 replaces it with a key)

# a) Is there already an Nginx server block for the domain? (the sibling app)
grep -rl 'us.pfaworld.com' /etc/nginx/sites-available/ /etc/nginx/sites-enabled/ 2>/dev/null
cat /etc/nginx/sites-enabled/*us.pfaworld* 2>/dev/null

# b) What backend ports are already taken?
ss -ltnp | grep -E ':(8000|8001|8002)' || echo "8000-8002 all free"

# c) Does the deploy user already exist (from the sibling app)?
id deploy 2>/dev/null || echo "no deploy user yet"

# d) Python + Node versions
python3 --version; node --version 2>/dev/null || echo "no node"
```

- If **(a)** returns an existing block → the new app is added as **location blocks
  inside that block** (see §4, Case A). Do **not** create a second `server` block
  for the same `server_name`.
- If **(b)** shows `8001` taken → tell me a free port; update it in
  `deploy.sh`, the systemd unit, and the Nginx `proxy_pass`.

---

## 1. One-time server setup

Runbook stops **1–3** and **8**. Skip anything the sibling app already did
(deploy user, ufw, NodeSource, uv).

```bash
# --- stop 1: key instead of password ---
# ON YOUR LAPTOP:
ssh-keygen -t ed25519 -f ~/.ssh/pfaworld_deploy -N "" -C "pfaworld deploy key"
ssh-copy-id -i ~/.ssh/pfaworld_deploy.pub root@47.253.196.232   # type the password once
ssh -i ~/.ssh/pfaworld_deploy -o BatchMode=yes root@47.253.196.232 whoami   # must print: root

# --- stop 2: packages (skip any already present) ---
apt-get update && apt-get install -y \
  nginx python3-venv python3-pip git certbot python3-certbot-nginx ufw
curl -fsSL https://deb.nodesource.com/setup_22.x | bash - && apt-get install -y nodejs

# --- stop 3: deploy user (skip if `id deploy` already worked) ---
useradd -m -s /bin/bash deploy
mkdir -p /home/deploy/.ssh && cp /root/.ssh/authorized_keys /home/deploy/.ssh/
chown -R deploy:deploy /home/deploy/.ssh && chmod 700 /home/deploy/.ssh
usermod -aG sudo deploy
echo 'deploy ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/deploy
# Nginx (www-data) must be able to traverse into the app dir:
chmod o+x /home/deploy && mkdir -p /home/deploy/apps && chmod o+x /home/deploy/apps

# --- stop 8: firewall (skip if ufw already enabled) ---
ufw allow 'Nginx Full' && ufw allow OpenSSH && ufw --force enable
```

> **Also open inbound 80 + 443 in the Alibaba Cloud console security group** for
> this instance — `ufw` can't see the provider firewall. If HTTP hangs from
> outside while SSH works, this is why.

---

## 2. Ship the code

From the repo root on your laptop (`superpowers`/`low-turnover-tracker-pfa/`):

```bash
./deploy.sh
```

That rsyncs the working tree to `/home/deploy/apps/low-turnover-tracker-pfa/`,
excluding `.git`, `.venv`, `node_modules`, build output, both `.env` files, the
SQLite db, and the images dir. (`deploy.sh` reads `SSH_KEY`, `SSH_HOST`, `APP_DIR`
from the env if you need to override the defaults.)

---

## 3. Backend as a service (runbook stop 5)

```bash
ssh -i ~/.ssh/pfaworld_deploy deploy@47.253.196.232
cd /home/deploy/apps/low-turnover-tracker-pfa/backend

python3 -m venv .venv
.venv/bin/pip install -e .          # runtime deps only — no [dev] on the box

# real secrets live only here, never in git / never rsynced:
cat > .env <<'EOF'
WAREHOUSE_INVENTORY_URL=https://bizserv.pfa.com/api/warehouse/inventory
WAREHOUSE_COST_URL=https://bizserv.pfa.com/api/warehouse/cost
WAREHOUSE_API_AUTH=yunshu-api PASTE_THE_REAL_TOKEN_HERE
GOAL_TARGET_VALUE=0
GOAL_DEADLINE=2026-12-31
EOF
chmod 600 .env
```

> The token is the same `yunshu-api …` value used locally
> (`backend/.env` on your laptop, or the sibling app's `.env`). Set a real
> `GOAL_TARGET_VALUE` here whenever you have the year-end number — the gauge
> lights up on the next backend restart, no redeploy.

systemd unit — **run as root** (`sudo -i` or `exit` to root):

```bash
cat > /etc/systemd/system/low-turnover-tracker-pfa-backend.service <<'EOF'
[Unit]
Description=Low-Turnover Tracker (PFA) backend
After=network.target

[Service]
User=deploy
WorkingDirectory=/home/deploy/apps/low-turnover-tracker-pfa/backend
ExecStart=/home/deploy/apps/low-turnover-tracker-pfa/backend/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --root-path /pfa-sales-monitor
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now low-turnover-tracker-pfa-backend
systemctl status low-turnover-tracker-pfa-backend --no-pager
curl -s 127.0.0.1:8001/api/health      # {"status":"ok"}
```

---

## 4. Nginx — sub-path routing

The frontend calls `/pfa-sales-monitor/api/...`; Nginx strips the prefix and
proxies to `127.0.0.1:8001`. Static files come from `frontend/build/`.

### Build the frontend first (on the box — runbook stop 6)

```bash
ssh -i ~/.ssh/pfaworld_deploy deploy@47.253.196.232
cd /home/deploy/apps/low-turnover-tracker-pfa/frontend
npm install && npm run build      # writes ./build with the /pfa-sales-monitor base baked in
```

### Case A — a server block for `us.pfaworld.com` already exists (sibling app)

Edit that file (`/etc/nginx/sites-available/<its-name>`) and paste these
**three locations inside the existing `server { … }`** (the one that already has
`listen 443 … server_name us.pfaworld.com;` after certbot). Put them **above** the
sibling's catch-all `location /`:

```nginx
    # --- low-turnover-tracker-pfa ---
    location = /pfa-sales-monitor { return 301 /pfa-sales-monitor/; }

    location /pfa-sales-monitor/api/ {
        proxy_pass http://127.0.0.1:8001/api/;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location /pfa-sales-monitor/ {
        alias /home/deploy/apps/low-turnover-tracker-pfa/frontend/build/;
        try_files $uri $uri/ /pfa-sales-monitor/index.html;
    }
```

```bash
sudo nginx -t && sudo systemctl reload nginx
```

TLS already exists on that block — **nothing to do with certbot.**

### Case B — nothing serves the domain yet

Do runbook stops **7** and **9** in full, but with the sub-path locations above
plus a root `location /` that returns 404 or a placeholder, then:

```bash
sudo ln -s /etc/nginx/sites-available/pfaworld /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl restart nginx
sudo certbot --nginx -d us.pfaworld.com --non-interactive --agree-tos -m you@pfa.com --redirect
```

---

## 5. First data load

The seed reads `backend/data/source.xlsx` (rsynced, tracked in git), writes the
product roster + extracts ~540 images, then the first API refresh pulls real
stock + cost.

```bash
ssh -i ~/.ssh/pfaworld_deploy deploy@47.253.196.232
cd /home/deploy/apps/low-turnover-tracker-pfa/backend
.venv/bin/python -m app.seed                       # "Seeded 540 products."
curl -s -XPOST 127.0.0.1:8001/api/snapshots/import # products_imported ~540
sudo systemctl restart low-turnover-tracker-pfa-backend   # so the APScheduler daily job picks up
```

After this, the in-process scheduler refreshes daily at 08:00 America/Los_Angeles.
Optional belt-and-braces cron (as `deploy`): `crontab -e` →
`17 15 * * * curl -s -XPOST http://127.0.0.1:8001/api/snapshots/import >/dev/null`

---

## 6. Verify

```bash
curl -sI  https://us.pfaworld.com/pfa-sales-monitor/            | head -1   # HTTP/2 200
curl -s   https://us.pfaworld.com/pfa-sales-monitor/api/health              # {"status":"ok"}
curl -s   https://us.pfaworld.com/pfa-sales-monitor/api/metrics/summary     # total_value > 0
```

Then open `https://us.pfaworld.com/pfa-sales-monitor/` in a browser: dashboard
(540 SKUs, non-zero value), Products table with images + Origin column, a SKU
detail page, EN/中文 toggle — and check the console has no errors.

Also confirm the **sibling app still works** (`/perfume-sales-monitor` or
wherever it lives) — a mis-ordered `location` can shadow it.

---

## 7. Updates (runbook §3 loop)

```bash
./deploy.sh                     # from laptop
# then on the box, per what changed:
#   backend:  cd .../backend && .venv/bin/pip install -e . && sudo systemctl restart low-turnover-tracker-pfa-backend
#   frontend: cd .../frontend && npm install && npm run build      (nginx picks it up live)
```

---

## Gotchas (from the runbook, the ones that bite here)

- **`www-data` can't read `/home/deploy`** → `chmod o+x /home/deploy /home/deploy/apps`
  (done in §1). Symptom: 500 / 403 on the static files.
- **Provider security group** blocks 80/443 above `ufw`. Symptom: SSH fine, HTTPS
  hangs from outside. Fix in the Alibaba console.
- **certbot overwrites hand edits** — after adding the `location` blocks in Case A,
  if you later re-run certbot it may rewrite the file; keep a copy
  (`sudo cp /etc/nginx/sites-available/pfaworld{,.bak}`).
- **Never `git pull` on the box** over the live db. We don't — `deploy.sh` rsyncs
  the working tree and excludes `tracker.db` + `static/images/`. Keep it that way.
- **`alias` + `try_files`**: if deep links like `/pfa-sales-monitor/products/48261`
  404 on reload, swap the fallback line for
  `error_page 404 /pfa-sales-monitor/index.html;` inside that location.
