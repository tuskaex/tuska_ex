#!/usr/bin/env bash
#
# Install (or refresh) the systemd timer that runs tenant-provisioner.sh every
# minute. Idempotent: safe to re-run after a deploy.
#   sudo bash deploy/scripts/install-tenant-provisioner.sh
set -euo pipefail

DIR="${REPO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"

# It writes systemd units here and, every minute, nginx vhosts and
# certificates, so it has to be root; the deploy user is not.
[ "$(id -u)" -eq 0 ] || { echo "✗ run as root: sudo bash $0" >&2; exit 1; }

# certbot ahead of time, so the first domain does not wait on an apt run
# inside the provisioner; webroot for the HTTP-01 challenges.
command -v certbot >/dev/null 2>&1 || {
  echo "▶ installing certbot"
  apt-get update -qq && apt-get install -y -qq certbot >/dev/null
}
mkdir -p /var/www/certbot/.well-known/acme-challenge

cat > /etc/systemd/system/tuskaex-tenant-provisioner.service <<EOF
[Unit]
Description=TuskaEx white-label domain provisioner (nginx vhost + SSL)
After=network-online.target docker.service nginx.service

[Service]
Type=oneshot
Environment=REPO_DIR=$DIR
ExecStart=/bin/bash $DIR/deploy/scripts/tenant-provisioner.sh
EOF

cat > /etc/systemd/system/tuskaex-tenant-provisioner.timer <<'EOF'
[Unit]
Description=Run the TuskaEx white-label domain provisioner every minute

[Timer]
OnBootSec=60
OnUnitActiveSec=60
AccuracySec=5

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable --now tuskaex-tenant-provisioner.timer >/dev/null
# First pass now rather than at the next tick: domains already connected in the
# admin panel get their vhost straight away.
systemctl start --no-block tuskaex-tenant-provisioner.service
echo "✓ white-label domain provisioner active (every minute)"
echo "  logs: journalctl -u tuskaex-tenant-provisioner -n 50"
