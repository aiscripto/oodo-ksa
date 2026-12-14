# Deploying a Clean KSA Client System (`oodo-ksa`)

This guide explains how to deploy all custom features (`sa_department_access` and `sa_branch_reports`) onto a **fresh, zero-transaction Saudi Arabia database** with only the standard `l10n_sa` Chart of Accounts, VAT accounts (`104041 VAT Input`, `201017 VAT Output`), branches, roles, and fiscal positions ready.

> **Why we never clone and delete transactions from a used DB:** Deleting posted invoices, ZATCA EDI logs, stock valuation layers, or sequence counters from a test/live database risks broken sequences and reconciliation artifacts. Always initialize `--without-demo=all` and run `bootstrap_ksa_client.py`.

---

## Option 2 — Fresh Database + Full Deployment on a New Ubuntu 24.04 VM (Recommended)

Run directly on the new Ubuntu 24.04 server (`DOMAIN` is optional — if omitted, the script auto-detects the VM public IP and configures `https://erp.<vm-ip>.sslip.io`):

```bash
curl -fsSL https://raw.githubusercontent.com/aiscripto/oodo-ksa/main/deploy/deploy_vm.sh | sudo env \
  DB_NAME="ClientERP" \
  SA_COMPANY_NAME="New Client Co" \
  SA_VAT_NUMBER="310000000000003" \
  SA_BRANCHES="JED:Jeddah,DMM:Dammam,MKH:Makkah,KHB:Khobar" \
  bash -s
```

What `deploy_vm.sh` sets up automatically:
1. PostgreSQL, Python 3.12 virtualenv, `wkhtmltopdf 0.12.6.1`, `rl-renderPM==4.0.3` (ensures ZATCA/VAT invoice QR codes render cleanly), and Caddy HTTPS reverse proxy.
2. Odoo 18 (`18.0`), required OCA modules (`report_xlsx`, `account_tax_balance`, `account_financial_report`, `account_usability`, etc.), and `oodo-ksa` (`sa_department_access`, `sa_branch_reports`).
3. Initializes a brand-new database with `--without-demo=all` and executes `deploy/bootstrap_ksa_client.py` to configure:
   - Company set to **Saudi Arabia (`SAR`)** + standard **`l10n_sa`** Chart of Accounts + `15%` Sales/Purchase VAT taxes
   - **`Main Warehouse`** + configurable **Branch Warehouses**, Branch Income/COGS accounts (`500097+`, `400097+`), **Fiscal Positions**, **Analytic Plan (`Departments`)**, and **Department Profiles**
   - **`5` User Roles** (`Department Salesman`, `Department Accountant`, `Department Manager`, `Main Warehouse / Purchase Officer`, `Company Admin`)
   - **Zero** sales orders, purchase orders, invoices, vendor bills, stock moves, or stock quants.

---

## Creating & Reusing a Clean Golden Backup Template (`pg_dump` + Filestore)

Once you build a clean untouched template database once (either via `deploy_vm.sh` or CLI), save an instant reusable backup:

```bash
# Create compressed clean database snapshot
sudo -u postgres pg_dump -Fc -f ksa_golden_template.dump ClientERP
tar -czf ksa_golden_filestore.tar.gz -C /opt/odoo18/.local/share/Odoo/filestore ClientERP

# Restore onto any new DB name (or new VM after code is installed)
sudo -u odoo18 createdb NewClientERP
sudo -u odoo18 pg_restore -d NewClientERP --no-owner ksa_golden_template.dump
mkdir -p /opt/odoo18/.local/share/Odoo/filestore/NewClientERP
tar -xzf ksa_golden_filestore.tar.gz -C /opt/odoo18/.local/share/Odoo/filestore/
```

---

## Option 1 — Adding a Second Clean Client Database on the Same VM

1. Initialize and bootstrap the new DB (e.g., `Client2ERP`):
   ```bash
   sudo -u odoo18 bash -c '
     PYTHONPATH=/opt/odoo18/odoo18 /opt/odoo18/odoo-venv/bin/python3 /opt/odoo18/odoo18/odoo-bin \
       -c /etc/odoo18.conf -d Client2ERP \
       -i base,web,contacts,sale_management,sale_stock,purchase,stock_account,account,analytic,l10n_sa,l10n_sa_edi,report_xlsx,account_tax_balance,account_financial_report,account_financial_report_sale,account_usability,sa_department_access,sa_branch_reports \
       --without-demo=all --stop-after-init --no-http
     SA_COMPANY_NAME="Client 2 Co" SA_BRANCHES="JED:Jeddah,DMM:Dammam" \
     PYTHONPATH=/opt/odoo18/odoo18 /opt/odoo18/odoo-venv/bin/python3 /opt/odoo18/odoo18/odoo-bin \
       shell -c /etc/odoo18.conf -d Client2ERP --no-http < /opt/odoo18/custom_addons_repo/deploy/bootstrap_ksa_client.py
   '
   ```
2. Add a second systemd service (e.g., `/etc/odoo18-client2.conf` on ports `8070`/`8073` with `dbfilter = ^Client2ERP$`) and a matching domain block in `/etc/caddy/Caddyfile` (leaving `ScriptoERP` untouched).
