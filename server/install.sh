#!/usr/bin/env bash
# Installs or updates the box backend on a fresh Debian 12/13 or Ubuntu 24.04 server. Run as root:
#   bash install.sh [web address]
# Without an address it uses <ip>.sslip.io, a free name that points at the server's IP, so HTTPS works without a domain.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run this as root (put sudo in front)."; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq git python3 python3-venv ffmpeg gh caddy ufw unattended-upgrades curl ca-certificates >/dev/null
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "Needs Python 3.11 or newer: use Debian 12/13 or Ubuntu 24.04."; exit 1; }

id box >/dev/null 2>&1 || useradd --system --home-dir /srv/box --shell /usr/sbin/nologin box
install -d -o box -g box -m 750 /srv/box
install -d -o root -g box -m 750 /etc/box /etc/box/projects /etc/box/secrets
install -D -m 755 "$HERE/box.py" /opt/box/box.py
ln -sf /opt/box/box.py /usr/local/bin/box
install -m 644 "$HERE/box.service" /etc/systemd/system/box.service

# Security updates install by themselves
printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' > /etc/apt/apt.conf.d/20auto-upgrades

# Web address: keep the one already set up unless a new one is given
ADDR="${1:-}"
[ -n "$ADDR" ] || ADDR="$(cat /etc/box/address 2>/dev/null || true)"
if [ -z "$ADDR" ]; then
  IP="$(curl -4 -fsS --max-time 20 https://api.ipify.org)"
  ADDR="${IP//./-}.sslip.io"
fi
echo "$ADDR" > /etc/box/address
install -d /etc/caddy/box.d
printf '%s {\n\treverse_proxy 127.0.0.1:8080\n}\n' "$ADDR" > /etc/caddy/box.d/box.caddy
if ! grep -qF 'import /etc/caddy/box.d/*.caddy' /etc/caddy/Caddyfile; then
  # Debian's example page would answer on port 80; a Caddyfile someone has edited is kept and only gets the import line
  if dpkg -V caddy 2>/dev/null | grep -q '/etc/caddy/Caddyfile'; then
    printf '\nimport /etc/caddy/box.d/*.caddy\n' >> /etc/caddy/Caddyfile
  else
    echo 'import /etc/caddy/box.d/*.caddy' > /etc/caddy/Caddyfile
  fi
fi

# Firewall: SSH (also on the port in use right now) and the web, nothing else
ufw allow 22/tcp >/dev/null
if [ -n "${SSH_CONNECTION:-}" ]; then ufw allow "${SSH_CONNECTION##* }/tcp" >/dev/null; fi
ufw allow 80/tcp >/dev/null
ufw allow 443/tcp >/dev/null
ufw --force enable >/dev/null

systemctl daemon-reload
systemctl enable --quiet box caddy
echo "Starting (an update waits here until running jobs finish)..."
systemctl restart box
systemctl reload-or-restart caddy
for _ in $(seq 30); do curl -fsS http://127.0.0.1:8080/health >/dev/null 2>&1 && break; sleep 1; done
curl -fsS http://127.0.0.1:8080/health && echo && echo "box is running at https://$ADDR"
