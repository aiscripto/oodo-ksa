#!/usr/bin/env bash
set -euo pipefail

# Fresh Odoo 18 KSA Multi-Branch VM Deployment Installer (Ubuntu 24.04)
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/aiscripto/oodo-ksa/main/deploy/deploy_vm.sh | sudo env SA_COMPANY_NAME="Client Co" bash -s
# Optional env vars:
#   DOMAIN="erp.client.com"     (auto-detects erp.<vm-ip>.sslip.io if omitted)
#   DB_NAME="ClientERP"
#   SA_BRANCHES="JED:Jeddah,DMM:Dammam,MKH:Makkah,KHB:Khobar"
#   SA_VAT_NUMBER="3XXXXXXXXXXXXXX"
#   ADMIN_PASSWD="<strong-master-password>"
#   KSA_REPO_URL="https://github.com/aiscripto/oodo-ksa.git"

DOMAIN="${DOMAIN:-}"
if [[ -z "${DOMAIN}" ]]; then
  PUBLIC_IP="$(curl -4 -fsSL --max-time 5 https://api.ipify.org 2>/dev/null || curl -4 -fsSL --max-time 5 https://ifconfig.me 2>/dev/null || hostname -I | awk '{print $1}')"
  DOMAIN="erp.${PUBLIC_IP//./-}.sslip.io"
fi
DB_NAME="${DB_NAME:-ClientERP}"
SA_COMPANY_NAME="${SA_COMPANY_NAME:-SA Company}"
SA_BRANCHES="${SA_BRANCHES:-JED:Jeddah,DMM:Dammam,MKH:Makkah,KHB:Khobar}"
SA_VAT_NUMBER="${SA_VAT_NUMBER:-}"
ADMIN_PASSWD="${ADMIN_PASSWD:-$(openssl rand -hex 16)}"
KSA_REPO_URL="${KSA_REPO_URL:-https://github.com/aiscripto/oodo-ksa.git}"
ODOO_USER="odoo18"
ODOO_DIR="/opt/odoo18"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run as root (sudo)." >&2
  exit 1
fi

echo "==> Target Domain: ${DOMAIN} | DB: ${DB_NAME} | Company: ${SA_COMPANY_NAME}"
echo "==> [1/7] Installing system packages, PostgreSQL, Python 3.12, wkhtmltopdf & Caddy"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq \
  git curl gnupg lsb-release build-essential python3-dev python3-venv python3-pip \
  postgresql postgresql-client libxml2-dev libxslt1-dev libldap2-dev libsasl2-dev \
  libpq-dev libjpeg-dev zlib1g-dev libffi-dev libssl-dev libcairo2-dev fontconfig \
  xfonts-75dpi xfonts-base caddy

if ! command -v wkhtmltopdf >/dev/null 2>&1; then
  TMP_DEB="/tmp/wkhtmltox.deb"
  curl -fsSL -o "${TMP_DEB}" \
    "https://github.com/wkhtmltopdf/packaging/releases/download/0.12.6.1-3/wkhtmltox_0.12.6.1-3.jammy_amd64.deb"
  apt-get install -y -qq "${TMP_DEB}" || { dpkg -i "${TMP_DEB}" || true; apt-get -f install -y -qq; }
  rm -f "${TMP_DEB}"
fi

echo "==> [2/7] Creating system user & PostgreSQL role: ${ODOO_USER}"
id -u "${ODOO_USER}" >/dev/null 2>&1 || useradd -m -d "${ODOO_DIR}" -U -r -s /bin/bash "${ODOO_USER}"
mkdir -p "${ODOO_DIR}"
chown "${ODOO_USER}:${ODOO_USER}" "${ODOO_DIR}"
su - postgres -c "psql -tAc \"SELECT 1 FROM pg_roles WHERE rolname='${ODOO_USER}'\" | grep -q 1 || createuser -s ${ODOO_USER}"

echo "==> [3/7] Fetching Odoo 18, OCA addons & oodo-ksa"
if [[ ! -d "${ODOO_DIR}/odoo18" ]]; then
  su - "${ODOO_USER}" -c "git clone --depth 1 --branch 18.0 https://github.com/odoo/odoo.git ${ODOO_DIR}/odoo18"
fi

mkdir -p "${ODOO_DIR}/oca_sources" "${ODOO_DIR}/oca_addons"
chown -R "${ODOO_USER}:${ODOO_USER}" "${ODOO_DIR}/oca_sources" "${ODOO_DIR}/oca_addons"
clone_oca_repo() {
  local repo="$1"
  local dest="${ODOO_DIR}/oca_sources/${repo}"
  if [[ ! -d "${dest}" ]]; then
    su - "${ODOO_USER}" -c "git clone --depth 1 --branch 18.0 https://github.com/OCA/${repo}.git ${dest}"
  fi
}

clone_oca_repo reporting-engine
clone_oca_repo account-financial-reporting
clone_oca_repo account-financial-tools
clone_oca_repo account-reconcile
clone_oca_repo server-ux
clone_oca_repo mis-builder

# Link only the addon folders needed into oca_addons
for mod_path in \
  reporting-engine/report_xlsx \
  reporting-engine/report_xlsx_helper \
  account-financial-reporting/account_financial_report \
  account-financial-reporting/account_financial_report_sale \
  account-financial-reporting/account_tax_balance \
  account-financial-reporting/partner_statement \
  account-financial-tools/account_usability \
  account-financial-tools/account_fiscal_year \
  account-financial-tools/account_asset_management \
  account-financial-tools/account_lock_to_date \
  account-financial-tools/account_move_reconcile_forbid_cancel \
  account-reconcile/account_reconcile_oca \
  server-ux/date_range \
  server-ux/date_range_account \
  mis-builder/mis_builder
do
  mod_name="$(basename "${mod_path}")"
  if [[ -d "${ODOO_DIR}/oca_sources/${mod_path}" && ! -e "${ODOO_DIR}/oca_addons/${mod_name}" ]]; then
    ln -s "${ODOO_DIR}/oca_sources/${mod_path}" "${ODOO_DIR}/oca_addons/${mod_name}"
  fi
done

if [[ ! -d "${ODOO_DIR}/custom_addons_repo" ]]; then
  su - "${ODOO_USER}" -c "git clone ${KSA_REPO_URL} ${ODOO_DIR}/custom_addons_repo"
else
  su - "${ODOO_USER}" -c "git -C ${ODOO_DIR}/custom_addons_repo pull --ff-only"
fi
mkdir -p "${ODOO_DIR}/custom_addons"
ln -sfn "${ODOO_DIR}/custom_addons_repo/sa_department_access" "${ODOO_DIR}/custom_addons/sa_department_access"
ln -sfn "${ODOO_DIR}/custom_addons_repo/sa_branch_reports" "${ODOO_DIR}/custom_addons/sa_branch_reports"
chown -R "${ODOO_USER}:${ODOO_USER}" "${ODOO_DIR}/custom_addons" "${ODOO_DIR}/oca_addons"

echo "==> [4/7] Creating Python venv & installing dependencies (including rl-renderPM for QR codes)"
if [[ ! -d "${ODOO_DIR}/odoo-venv" ]]; then
  su - "${ODOO_USER}" -c "python3 -m venv ${ODOO_DIR}/odoo-venv"
fi
su - "${ODOO_USER}" -c "${ODOO_DIR}/odoo-venv/bin/pip install --upgrade pip wheel setuptools"
su - "${ODOO_USER}" -c "${ODOO_DIR}/odoo-venv/bin/pip install -r ${ODOO_DIR}/odoo18/requirements.txt"
su - "${ODOO_USER}" -c "${ODOO_DIR}/odoo-venv/bin/pip install rl-renderPM==4.0.3 xlsxwriter xlrd openpyxl openupgradelib"

echo "==> [5/7] Writing /etc/odoo18.conf, systemd service & Caddyfile"
mkdir -p /var/log/odoo18 "${ODOO_DIR}/.local/share/Odoo"
chown -R "${ODOO_USER}:${ODOO_USER}" /var/log/odoo18 "${ODOO_DIR}/.local"

cat > /etc/odoo18.conf <<EOF
[options]
admin_passwd = ${ADMIN_PASSWD}
db_host = False
db_port = False
db_user = ${ODOO_USER}
db_password = False
addons_path = ${ODOO_DIR}/odoo18/addons,${ODOO_DIR}/oca_addons,${ODOO_DIR}/custom_addons
logfile = /var/log/odoo18/odoo18.log
http_interface = 127.0.0.1
http_port = 8069
gevent_port = 8072
proxy_mode = True
workers = 3
max_cron_threads = 1
limit_time_cpu = 120
limit_time_real = 240
limit_memory_soft = 2147483648
limit_memory_hard = 2684354560
list_db = False
db_name = ${DB_NAME}
dbfilter = ^${DB_NAME}\$
EOF
chown "${ODOO_USER}:${ODOO_USER}" /etc/odoo18.conf
chmod 640 /etc/odoo18.conf

cat > /etc/systemd/system/odoo18.service <<EOF
[Unit]
Description=Odoo 18 KSA ERP
Requires=postgresql.service
After=network.target postgresql.service

[Service]
Type=simple
SyslogIdentifier=odoo18
PermissionsStartOnly=true
User=${ODOO_USER}
Group=${ODOO_USER}
ExecStart=${ODOO_DIR}/odoo-venv/bin/python3 ${ODOO_DIR}/odoo18/odoo-bin -c /etc/odoo18.conf
StandardOutput=journal+console
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/caddy/Caddyfile <<EOF
${DOMAIN} {
    encode gzip
    handle /websocket* {
        reverse_proxy 127.0.0.1:8072 {
            header_up X-Real-IP {remote_host}
            header_up X-Forwarded-Proto {scheme}
        }
    }
    handle {
        reverse_proxy 127.0.0.1:8069 {
            header_up X-Real-IP {remote_host}
            header_up X-Forwarded-Proto {scheme}
        }
    }
}
EOF

echo "==> [6/7] Initializing clean database (${DB_NAME}, --without-demo=all) & running KSA bootstrap"
INSTALL_MODULES="base,web,contacts,sale_management,sale_stock,purchase,stock_account,account,analytic,l10n_sa,l10n_sa_edi,report_xlsx,account_tax_balance,account_financial_report,account_financial_report_sale,account_usability,sa_department_access,sa_branch_reports"

su - "${ODOO_USER}" -s /bin/bash -c "PYTHONPATH=${ODOO_DIR}/odoo18 ${ODOO_DIR}/odoo-venv/bin/python3 ${ODOO_DIR}/odoo18/odoo-bin -c /etc/odoo18.conf -d ${DB_NAME} -i ${INSTALL_MODULES} --without-demo=all --stop-after-init --no-http"

SA_BASE_URL="https://${DOMAIN}"
if [[ "${DOMAIN}" == *localhost ]]; then
  SA_BASE_URL="http://localhost:8069"
fi

su - "${ODOO_USER}" -s /bin/bash -c "SA_COMPANY_NAME='${SA_COMPANY_NAME}' SA_VAT_NUMBER='${SA_VAT_NUMBER}' SA_BRANCHES='${SA_BRANCHES}' SA_BASE_URL='${SA_BASE_URL}' PYTHONPATH=${ODOO_DIR}/odoo18 ${ODOO_DIR}/odoo-venv/bin/python3 ${ODOO_DIR}/odoo18/odoo-bin shell -c /etc/odoo18.conf -d ${DB_NAME} --no-http < ${ODOO_DIR}/custom_addons_repo/deploy/bootstrap_ksa_client.py"

echo "==> [7/7] Enabling & starting services"
systemctl daemon-reload
systemctl enable --now odoo18
systemctl reload caddy || systemctl restart caddy
systemctl is-active odoo18 caddy postgresql

echo ""
echo "Deployment complete!"
echo "  URL             : ${SA_BASE_URL}"
echo "  Database        : ${DB_NAME} (clean, 0 transactions)"
echo "  Company         : ${SA_COMPANY_NAME}"
echo "  Default Login   : admin / admin (CHANGE IMMEDIATELY after first login!)"
echo "  Master Password : ${ADMIN_PASSWD}"
