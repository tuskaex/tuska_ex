#!/usr/bin/env bash
#
# Serve a white-label tenant's own domain.
#
# The branding service has always named this script as the operator step that
# takes a domain from DNS_VERIFIED to actually serving — see
# `verify_domain()` in backend/services/admin/services/branding_service.py.
# It was never written, so every tenant domain stopped at "DNS verified" and
# then fell through to the default vhost, which 301s to tuskaex.com. This is it.
#
# Usage:
#   ./deploy/scripts/connect-tenant-domain.sh <domain> [--app <sub>] [--admin <sub>]
#
#   apex mode       ./connect-tenant-domain.sh broker.com --admin admin
#                   → serves broker.com, www.broker.com, admin.broker.com
#   subdomain mode  ./connect-tenant-domain.sh broker.com --app app
#                   → serves app.broker.com only (apex left to the tenant)
#   split mode      ./connect-tenant-domain.sh broker.com --app trade --site --admin admin
#                   → broker.com + www (their website), trade.broker.com
#                     (client area), admin.broker.com; for a broker with an app
#                     subdomain AND the website switched on. The trader app
#                     decides per host what each one shows.
#
# Removal:
#   ./deploy/scripts/connect-tenant-domain.sh <domain> --remove
#
# Preview (prints the vhost it would write, changes nothing):
#   ./deploy/scripts/connect-tenant-domain.sh <domain> [--app <sub>] [--admin <sub>] --dry-run
#
# Normally you never run this by hand: tenant-provisioner.sh (systemd timer,
# install-tenant-provisioner.sh) runs it for every domain connected in the
# admin panel.
#
# ── TLS: this REQUIRES the domain to be proxied through Cloudflare ────────
# The certificate below is TuskaEx's Cloudflare Origin cert. It covers
# tuskaex.com and *.tuskaex.com and CANNOT cover a customer's domain. It works
# only because Cloudflare terminates TLS for the visitor and re-encrypts to us
# in Full (not Full strict) mode, where our certificate is
# encrypted-but-unverified.
#
# So the tenant must:
#   1. add their domain to the platform's Cloudflare account,
#   2. point its nameservers there at their registrar,
#   3. keep the A records PROXIED (orange cloud) → the origin IP.
#
# Grey-cloud it, or point DNS straight at the origin, and browsers get a
# certificate-name mismatch. If you ever need to serve a tenant domain without
# Cloudflare, that is the certbot route and this script is not it.
set -euo pipefail

NGINX_AVAILABLE=/etc/nginx/sites-available
NGINX_ENABLED=/etc/nginx/sites-enabled
DIR="${REPO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"

# TuskaEx's Cloudflare origin cert. The split backend VPS keeps it as
# tuskaex-origin.pem (it shares the box, and /etc/ssl/cloudflare, with another
# platform's infinitibull-origin.pem); a single-server install as origin.pem.
# Overridable, for a server that keeps it elsewhere:
#   CERT=/path/origin.pem CERT_KEY=/path/origin-key.pem ./connect-tenant-domain.sh broker.com --admin admin
if [ -z "${CERT:-}" ]; then
  for c in /etc/ssl/cloudflare/tuskaex-origin.pem /etc/ssl/cloudflare/origin.pem; do
    if [ -f "$c" ]; then CERT="$c"; CERT_KEY="${c%.pem}-key.pem"; break; fi
  done
fi
CERT="${CERT:-/etc/ssl/cloudflare/origin.pem}"
CERT_KEY="${CERT_KEY:-/etc/ssl/cloudflare/origin-key.pem}"

# Generated files are named tuskaex-tenant-<domain>.conf, not tenant-<domain>.conf:
# another platform on the same nginx runs this same provisioner design, and its
# clean-up removes every tenant-*.conf its own database does not list. A shared
# prefix would have each platform deleting the other's broker sites every minute.
CONF_PREFIX="tuskaex-tenant-"

die() { echo "✗ $*" >&2; exit 1; }

DOMAIN="${1:-}"
[ -n "$DOMAIN" ] || die "Usage: $0 <domain> [--app <sub>] [--admin <sub>] [--remove]"
shift

# Apex only — the admin form enforces the same shape, and a value with a scheme
# or a path would silently produce a server_name nginx never matches.
echo "$DOMAIN" | grep -qE '^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$' \
  || die "Not a bare domain: '$DOMAIN' (no https://, no www, no path)"

APP_SUB=""; ADMIN_SUB=""; REMOVE=0; ISSUE_CERT=0; DRY_RUN=0; WITH_SITE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --app)    APP_SUB="${2:-}"; shift 2 ;;
    --site)   WITH_SITE=1; shift ;;
    --admin)  ADMIN_SUB="${2:-}"; shift 2 ;;
    --remove) REMOVE=1; shift ;;
    --issue-cert) ISSUE_CERT=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    *) die "Unknown argument: $1" ;;
  esac
done

CONF_NAME="${CONF_PREFIX}${DOMAIN}.conf"
CONF="$NGINX_AVAILABLE/$CONF_NAME"

if [ "$REMOVE" -eq 1 ]; then
  sudo rm -f "$NGINX_ENABLED/$CONF_NAME" "$CONF"
  sudo nginx -t
  sudo systemctl reload nginx
  echo "✓ $DOMAIN removed and nginx reloaded"
  exit 0
fi

# ── Which nginx names are TuskaEx's on this box ──────────────────────────
# The split backend VPS is shared with another platform whose site file
# already owns the bare names (trader_frontend, gateway_api, web_limit, ...) on
# its own ports, so TuskaEx's config there (deploy/nginx/split-backend.conf)
# prefixes its names tx_. A tenant vhost pointed at a bare name on that box
# serves the OTHER platform's app on the broker's domain; pointed at a name
# nobody defines (admin_api), nginx -t fails. So the prefix is read from
# TuskaEx's own enabled site file (tuskaex*.conf), never assumed.
# Override: NGINX_PREFIX=tx_ (split) or NGINX_PREFIX= (single-server tuskaex.conf).
if [ -z "${NGINX_PREFIX+set}" ]; then
  for f in "$NGINX_ENABLED"/tuskaex*.conf; do
    [ -e "$f" ] || continue
    if grep -qE '^[[:space:]]*upstream[[:space:]]+tx_trader_frontend[[:space:]{]' "$f"; then NGINX_PREFIX=tx_; break; fi
    if grep -qE '^[[:space:]]*upstream[[:space:]]+trader_frontend[[:space:]{]' "$f"; then NGINX_PREFIX=; break; fi
  done
  [ -n "${NGINX_PREFIX+set}" ] || die "No TuskaEx upstreams found in $NGINX_ENABLED/tuskaex*.conf; set NGINX_PREFIX (tx_ or empty)"
fi
UP_TRADER="${NGINX_PREFIX}trader_frontend"
UP_ADMIN_FE="${NGINX_PREFIX}admin_frontend"
UP_GATEWAY="${NGINX_PREFIX}gateway_api"
UP_ADMIN_API="${NGINX_PREFIX}admin_api"
LIMIT_ZONE="${NGINX_PREFIX}web_limit"
echo "    nginx:  upstreams ${UP_TRADER}, ${UP_GATEWAY}, ${UP_ADMIN_API}, ${UP_ADMIN_FE}; zone ${LIMIT_ZONE}"

# A real certificate for THIS domain, if Let's Encrypt has issued one. The
# origin cert covers *.tuskaex.com and cannot cover a customer's domain, so
# without Cloudflare in front a browser shows "Not secure" — which on a login
# page is the one thing a broker cannot show their staff.
LE_DIR="/etc/letsencrypt/live/${DOMAIN}"
if [ -f "$LE_DIR/fullchain.pem" ]; then
  CERT="$LE_DIR/fullchain.pem"
  CERT_KEY="$LE_DIR/privkey.pem"
  echo "    tls:    Let's Encrypt (${DOMAIN})"
else
  echo "    tls:    origin cert — REQUIRES Cloudflare in front, or run --issue-cert"
fi

[ "$DRY_RUN" -eq 1 ] || [ -f "$CERT" ] || die "Certificate missing at $CERT"

# Which hostnames this tenant answers on. Mirrors hostnames_for() in
# branding_service.py — if these two ever disagree, DNS verifies green and the
# site still 404s, which is a miserable thing to debug.
if [ -n "$APP_SUB" ] && [ "$WITH_SITE" -eq 1 ]; then
  TRADER_NAMES="${APP_SUB}.${DOMAIN} ${DOMAIN} www.${DOMAIN}"
elif [ -n "$APP_SUB" ]; then
  TRADER_NAMES="${APP_SUB}.${DOMAIN}"
else
  TRADER_NAMES="${DOMAIN} www.${DOMAIN}"
fi

echo "▶ $DOMAIN"
echo "    trader: $TRADER_NAMES"
[ -n "$ADMIN_SUB" ] && echo "    admin:  ${ADMIN_SUB}.${DOMAIN}"

# nginx variable names allow only [A-Za-z0-9_], and every tenant file defines
# its own upgrade map — a shared name would be a duplicate-variable error the
# moment a second tenant is connected.
SLUG=$(echo "$DOMAIN" | tr '.-' '__')
# tuskaex_-prefixed too: the other platform on a shared nginx generates the
# same map per domain, and two maps defining one variable fail nginx -t.
UPGRADE_VAR="tuskaex_upgrade_${SLUG}"

# Visitors' real IPs. No file on the shared box applies Cloudflare's real-IP
# mapping at http level (TuskaEx's own site file sets it per server block), so
# without these every visitor behind Cloudflare would share an edge IP: one
# rate-limit bucket for a whole region, and Cloudflare's address in every login
# record. Inline rather than an include, because a missing include file is a
# hard nginx error and this file must never be the reason a reload fails. Only
# connections from these ranges are rewritten, so a grey-cloud (direct) domain
# keeps the true client address.
CF_REAL_IP=""
for r in 173.245.48.0/20 103.21.244.0/22 103.22.200.0/22 103.31.4.0/22 141.101.64.0/18 \
         108.162.192.0/18 190.93.240.0/20 188.114.96.0/20 197.234.240.0/22 198.41.128.0/17 \
         162.158.0.0/15 104.16.0.0/13 104.24.0.0/14 172.64.0.0/13 131.0.72.0/22 \
         2400:cb00::/32 2606:4700::/32 2803:f800::/32 2405:b500::/32 2405:8100::/32 \
         2a06:98c0::/29 2c0f:f248::/32; do
  CF_REAL_IP="${CF_REAL_IP}    set_real_ip_from ${r};
"
done
CF_REAL_IP="${CF_REAL_IP}    real_ip_header CF-Connecting-IP;"

TMP=$(mktemp)
cat > "$TMP" <<EOF
# ${DOMAIN} — white-label tenant. GENERATED by
# deploy/scripts/connect-tenant-domain.sh; re-run that rather than editing here.
#
# Cloudflare must front this domain: the certificate is TuskaEx's origin cert
# and cannot cover ${DOMAIN}. See the script header.

# Every proxy_set_header below sits at server level, because nginx's
# inheritance is all-or-nothing: one such directive inside a location discards
# the whole inherited set. A blanket "Connection: upgrade" on ordinary requests
# breaks keepalive, so it goes through this map.
map \$http_upgrade \$${UPGRADE_VAR} {
    default upgrade;
    ''      close;
}

server {
    listen 80;
    listen [::]:80;
    server_name ${TRADER_NAMES}$([ -n "$ADMIN_SUB" ] && echo " ${ADMIN_SUB}.${DOMAIN}");

    # Let's Encrypt HTTP-01. Must sit ABOVE the redirect: certbot fetches this
    # over plain HTTP, and a 301 to https would fail validation against a
    # certificate that does not exist yet — the chicken-and-egg this avoids.
    location ^~ /.well-known/acme-challenge/ {
        root /var/www/certbot;
        default_type "text/plain";
    }

    location / {
        return 301 https://\$host\$request_uri;
    }
}

server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name ${TRADER_NAMES};

    ssl_certificate     ${CERT};
    ssl_certificate_key ${CERT_KEY};
    ssl_protocols       TLSv1.2 TLSv1.3;
    ssl_ciphers         HIGH:!aNULL:!MD5;
    ssl_prefer_server_ciphers on;
    ssl_session_cache   shared:SSL:10m;
    ssl_session_timeout 10m;

    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
    add_header X-Frame-Options "SAMEORIGIN" always;

    gzip on;
    gzip_types text/plain text/css application/json application/javascript text/xml application/xml application/xml+rss text/javascript image/svg+xml;
    gzip_min_length 256;

    client_max_body_size 15M;
    limit_req zone=${LIMIT_ZONE} burst=40 nodelay;

${CF_REAL_IP}

    # Host is forwarded verbatim on purpose. The app reads it to decide which
    # tenant's branding to serve, and the gateway reads it (via X-Forwarded-Host
    # from the Next API proxy) to scope the auth cookie's Domain. Hard-code it
    # and every tenant would get TuskaEx's chrome and a cookie for the wrong
    # domain.
    proxy_http_version 1.1;
    proxy_set_header Host              \$host;
    proxy_set_header X-Real-IP         \$remote_addr;
    proxy_set_header X-Forwarded-For   \$proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header Upgrade           \$http_upgrade;
    proxy_set_header Connection        \$${UPGRADE_VAR};

    # Reachability probe for tenant-provisioner.sh behind Cloudflare.
    location ^~ /.well-known/acme-challenge/ {
        root /var/www/certbot;
        default_type "text/plain";
    }

    # Same-origin sockets. A tenant's cookie is scoped to its own domain and is
    # never sent to api.tuskaex.com, so /ws/trades would close 4003 there and
    # the terminal would silently stop receiving fills.
    location /ws/ {
        proxy_pass http://${UP_GATEWAY};
        proxy_read_timeout 86400;
        proxy_send_timeout 86400;
        proxy_buffering off;
    }

    # ── Branding, straight to the admin service ───────────────
    # The trader app proxies /api/v1/* to the GATEWAY, which has no branding
    # router — these two live on the admin service, so they have to bypass that
    # proxy or they 404. Both are unauthenticated by design: a visitor who has
    # not logged in yet still has to see whose site this is.
    #
    # Scoped to these exact prefixes on purpose. /api/v1/admin/* is otherwise
    # the authenticated admin API, and routing all of it here would expose the
    # back office on every tenant's domain.
    location /api/v1/public/branding/ {
        proxy_pass http://${UP_ADMIN_API};
        proxy_read_timeout 30;
    }
    location /api/v1/admin/branding/media/ {
        proxy_pass http://${UP_ADMIN_API};
        proxy_read_timeout 30;
        expires 7d;
    }

    location /_next/static/ {
        proxy_pass http://${UP_TRADER};
        expires 365d;
        add_header Cache-Control "public, immutable";
    }

    location /charting_library/ {
        proxy_pass http://${UP_TRADER};
        expires 365d;
        add_header Cache-Control "public, immutable";
    }

    location / {
        proxy_pass http://${UP_TRADER};
        proxy_read_timeout 86400;
        proxy_buffering off;
    }
}
EOF

if [ -n "$ADMIN_SUB" ]; then
cat >> "$TMP" <<EOF

server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name ${ADMIN_SUB}.${DOMAIN};

    ssl_certificate     ${CERT};
    ssl_certificate_key ${CERT_KEY};
    ssl_protocols       TLSv1.2 TLSv1.3;
    # Same as the trader block above. Without these two Cloudflare's handshake
    # fails with "bad cipher" and the broker's admin panel answers 525.
    ssl_ciphers         HIGH:!aNULL:!MD5;
    ssl_prefer_server_ciphers on;

    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
    add_header X-Frame-Options "SAMEORIGIN" always;

    client_max_body_size 15M;

${CF_REAL_IP}

    proxy_http_version 1.1;
    proxy_set_header Host              \$host;
    proxy_set_header X-Real-IP         \$remote_addr;
    proxy_set_header X-Forwarded-For   \$proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header Upgrade           \$http_upgrade;
    proxy_set_header Connection        \$${UPGRADE_VAR};

    # Same two branding endpoints as the trader host. The admin app's own
    # proxy only reaches /api/v1/admin/*, so a lookup that lives under
    # /api/v1/public/ cannot get there through it — without this the tenant's
    # own back office renders the parent platform's logo.
    location /api/v1/public/branding/ {
        proxy_pass http://${UP_ADMIN_API};
        proxy_read_timeout 30;
    }
    location /api/v1/admin/branding/media/ {
        proxy_pass http://${UP_ADMIN_API};
        proxy_read_timeout 30;
        expires 7d;
    }

    location /_next/static/ {
        proxy_pass http://${UP_ADMIN_FE};
        expires 365d;
        add_header Cache-Control "public, immutable";
    }

    location / {
        proxy_pass http://${UP_ADMIN_FE};
        proxy_read_timeout 300;
    }
}
EOF
fi

if [ "$DRY_RUN" -eq 1 ]; then
  echo "── would write $CONF ──"
  cat "$TMP"
  rm -f "$TMP"
  exit 0
fi

sudo cp "$TMP" "$CONF"
rm -f "$TMP"
sudo ln -sf "$CONF" "$NGINX_ENABLED/$CONF_NAME"

# Validate BEFORE reloading. A bad generated file would otherwise take every
# site on this box down, not just the tenant's.
if ! sudo nginx -t; then
  sudo rm -f "$NGINX_ENABLED/$CONF_NAME"
  die "nginx rejected the generated config; the tenant vhost was NOT enabled (everything else untouched)"
fi
sudo systemctl reload nginx

# ── Certificate ──────────────────────────────────────────────────────────
# Only on request. Issuing runs against Let's Encrypt's rate limits (5 per
# exact name set per week), so it must not fire on every re-run of this script.
#
# Ordering is deliberate: the vhost is already live and serving
# /.well-known/acme-challenge over plain HTTP by the time certbot asks for it.
# Issue first and validation fails against a site that is not up yet.
if [ "$ISSUE_CERT" -eq 1 ]; then
  echo "▶ Requesting a certificate for $DOMAIN"
  command -v certbot >/dev/null 2>&1 || {
    echo "  installing certbot…"
    sudo apt-get update -qq && sudo apt-get install -y -qq certbot
  }
  sudo mkdir -p /var/www/certbot

  CERT_NAMES=""
  for n in $TRADER_NAMES; do CERT_NAMES="$CERT_NAMES -d $n"; done
  [ -n "$ADMIN_SUB" ] && CERT_NAMES="$CERT_NAMES -d ${ADMIN_SUB}.${DOMAIN}"

  # webroot, not --nginx: this file is generated, and the nginx plugin rewrites
  # config in place, so the next run of this script would silently discard its
  # edits. Webroot leaves the vhost ours.
  if sudo certbot certonly --webroot -w /var/www/certbot       $CERT_NAMES --non-interactive --agree-tos       --register-unsafely-without-email --keep-until-expiring; then
    echo "✓ certificate issued — re-running to bind it"
    # Re-exec so the vhost is regenerated against the new cert paths. Without
    # --issue-cert, so this cannot loop.
    exec sudo bash "$0" "$DOMAIN"       $([ -n "$APP_SUB" ] && echo "--app $APP_SUB")       $([ "$WITH_SITE" -eq 1 ] && echo "--site")       $([ -n "$ADMIN_SUB" ] && echo "--admin $ADMIN_SUB")
  else
    echo "✗ certbot failed — the site stays up on the origin certificate."
    echo "  Check that ${DOMAIN} resolves to this server and port 80 is open."
  fi
fi

# ── Mark it live ─────────────────────────────────────────────────────────
# find_by_domain() only resolves a host whose status is READY, and nothing in
# the admin panel can set that — the UI stops at DNS_VERIFIED. Without this the
# tenant connects a domain, verifies DNS, sees green, and their branding still
# never appears, because the lookup that serves it rejects everything below
# READY.
#
# This script IS the provisioning step that READY is supposed to mean, so it
# says so here rather than leaving a manual API call nobody knows to make.
# Done after the reload: the status must not claim "serving" before nginx
# actually is.
# Database login from the deployment's .env (as tenant-provisioner.sh does);
# \r stripped because a .env saved on Windows has CRLF endings.
env_val() { sed -n "s/^$1=//p" "$DIR/.env" 2>/dev/null | tail -1 | tr -d "\"' \r"; }
PG_USER="$(env_val POSTGRES_USER)"; PG_DB="$(env_val POSTGRES_DB)"
ROWS=$(docker exec "${PG_CONTAINER:-tuskaex-postgres-1}" psql -U "${PG_USER:-tuskaex}" -d "${PG_DB:-tuskaex}" -tAc   "UPDATE users SET custom_domain_status='READY', custom_domain_provisioned_at=NOW()    WHERE custom_domain='${DOMAIN}' RETURNING 1" 2>/dev/null | grep -c 1 || true)

if [ "${ROWS:-0}" -gt 0 ]; then
  echo "✓ $DOMAIN is being served, and marked READY (branding is now live on it)."
else
  echo "✓ $DOMAIN is being served."
  echo "  NOTE: no account has this domain connected yet, so it was not marked"
  echo "  READY and its branding will not resolve. Connect + Verify it in the"
  echo "  admin panel, then re-run this script."
fi
echo "  Cloudflare: keep the records PROXIED (orange cloud), SSL/TLS = Full."
