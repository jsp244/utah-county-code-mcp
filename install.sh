#!/bin/bash
# Install countycode (Utah county codes) on Debian 12/13 or Ubuntu 24.04+ (a VM or container is fine). Run as root from the repo folder.
# Safe to run again: it updates the app files and keeps your settings and data.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run as root." >&2; exit 1; }
SRC=$(cd "$(dirname "$0")" && pwd)
export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

apt-get update -qq
apt-get install -y -qq postgresql python3-venv curl ca-certificates poppler-utils tesseract-ocr >/dev/null
PG=$(ls /usr/lib/postgresql | sort -V | tail -1)
apt-get install -y -qq "postgresql-$PG-pgvector" >/dev/null

id countycode >/dev/null 2>&1 || useradd --system --home /var/lib/countycode --shell /usr/sbin/nologin countycode
id countycode_ro >/dev/null 2>&1 || useradd --system --home /nonexistent --shell /usr/sbin/nologin countycode_ro
install -d -o countycode -g countycode -m 750 /var/lib/countycode
install -d -o countycode -g countycode -m 750 /var/lib/countycode/manual  # codes saved by hand (see README)
install -d -m 755 /opt/countycode
install -m 644 "$SRC"/app/*.py "$SRC"/app/schema.sql "$SRC"/app/sources.json /opt/countycode/
install -d -m 755 /opt/countycode/tests && install -m 644 "$SRC"/tests/*.py /opt/countycode/tests/
[ -x /opt/countycode/venv/bin/python ] || python3 -m venv /opt/countycode/venv
/opt/countycode/venv/bin/pip install -q --upgrade pip
/opt/countycode/venv/bin/pip install -q -r "$SRC/requirements.txt"
[ -f /etc/countycode.env ] || install -m 644 "$SRC/countycode.env.example" /etc/countycode.env
install -m 755 "$SRC/deploy/countycode" /usr/local/bin/countycode
install -m 755 "$SRC/deploy/countycode-token" /usr/local/sbin/countycode-token
install -d -m 750 -o root -g countycode_ro /etc/countycode

# Database: local socket only, peer login. countycode owns the data; countycode_ro (the server) can only read.
pg() { runuser -u postgres -- psql -qAt "$@"; }
[ "$(pg -c "select 1 from pg_roles where rolname='countycode'")" = 1 ] || pg -c "create role countycode login"
[ "$(pg -c "select 1 from pg_roles where rolname='countycode_ro'")" = 1 ] || pg -c "create role countycode_ro login"
[ "$(pg -c "select 1 from pg_database where datname='countycode'")" = 1 ] ||
  pg -c "create database countycode owner countycode encoding 'UTF8' locale 'C.UTF-8' template template0"
pg -d countycode -c "create extension if not exists vector; create extension if not exists pg_trgm;"
countycode init >/dev/null
pg -d countycode -c "grant usage on schema public to countycode_ro; grant select on all tables in schema public to countycode_ro;
                 alter default privileges for role countycode in schema public grant select on tables to countycode_ro;"

install -m 644 "$SRC"/deploy/countycode-mcp.service "$SRC"/deploy/countycode-update.service "$SRC"/deploy/countycode-update.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now countycode-update.timer
systemctl enable countycode-mcp.service
systemctl restart countycode-mcp.service
sleep 3
set -a; . /etc/countycode.env; set +a
echo "Server: $(curl -s "http://127.0.0.1:${COUNTYCODE_PORT:-8096}/health")"
cat <<EOF

Installed. Next:
  1. Check /etc/countycode.env (embedding service, which host names may reach the server, alerts).
  2. First load, 10 to 20 minutes with embeddings:   countycode update
     (try one code first if you like:              countycode update --codes wasatch-code)
  3. Point your MCP client at http://<this machine>:${COUNTYCODE_PORT:-8096}/mcp  (see README.md)
EOF
