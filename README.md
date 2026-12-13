# Odoo 18 KSA Multi-Branch & Department ERP Modules (`oodo-ksa`)

Custom Odoo 18 modules built for Saudi Arabia (KSA) centralized main-warehouse purchasing, branch stock transfers, department-scoped sales/accounting, and management/VAT reporting.

## Modules Included

### 1. `sa_department_access` (`v18.0.1.4.0`)
**SA Department Access & Defaults**
- **Depends:** `sale_stock`, `account`, `analytic`, `purchase`
- **Capabilities:**
  - 3-tier governance model: Super-Admin, Company Admin, and Department User roles (`Department Role` / `sa.department`).
  - Warehouse-to-Fiscal-Position auto-mapping on `stock.warehouse`, `sale.order`, and `account.move`.
  - User-level department isolation via `ir.rule` for warehouses, pickings, quants, sale orders, and customer invoices/credit notes.
  - Automatic defaults for user warehouse, fiscal position, analytic account, and invoice date.

### 2. `sa_branch_reports` (`v18.0.2.0.0`)
**SA Branch Inventory, Sales & VAT Reports**
- **Depends:** `sa_department_access`, `stock_account`, `sale_stock`, `account`, `report_xlsx`
- **Capabilities:**
  - **Branch Reports (`sa.branch.report.wizard`)**:
    - Stock Movement & Balance (Opening, Received, Transfer In, Transfer Out, Sold, Adjustment, Closing Qty & Value)
    - Stock Receipts (vendor receipts into Main Warehouse / branches)
    - Stock Transfers (inter-warehouse transfers with source & destination warehouses)
    - Branch Sales & VAT breakdown (Main Warehouse + branches via fiscal positions/warehouses)
    - Screen List/Pivot views, Excel (`.xlsx`), and PDF exports.
  - **VAT Analysis (`sa.vat.analysis.wizard`)**:
    - Accessible under **Accounting → Reporting → VAT Analysis (Payable vs Receivable)** and **Branch Reports**.
    - GL-reconciled Date-Wise Summary and Detailed Transaction breakdown comparing Sales VAT (Output / Payable) vs Purchase VAT (Input / Receivable) and Running Net VAT, filterable by date range, scope, and Warehouses / Branches (`Main Warehouse` + Branches), with List, Pivot, Excel (`.xlsx`), and PDF exports.

## Installation

1. Add the repository path to your Odoo 18 `addons_path` in `odoo.conf` alongside OCA `report_xlsx`.
2. Update the module list and install `sa_department_access` and `sa_branch_reports`:
   ```bash
   odoo-bin -c /etc/odoo18.conf -d <your_db> -i sa_department_access,sa_branch_reports --stop-after-init
   ```

## Clean Client Deployment (New VM or New Database)

See [deploy/README_DEPLOY.md](deploy/README_DEPLOY.md) for:
- **`deploy/deploy_vm.sh`**: Full Ubuntu 24.04 server setup (Odoo 18 + OCA + `oodo-ksa` + PostgreSQL + `rl-renderPM` + `wkhtmltopdf` + Caddy HTTPS) and clean `--without-demo=all` database creation.
- **`deploy/bootstrap_ksa_client.py`**: Idempotent KSA Chart of Accounts (`l10n_sa`), `15%` VAT accounts, `Main Warehouse` + branch warehouses/fiscal positions/analytic accounts, and `5` user roles setup with zero transactional records.
