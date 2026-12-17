#!/usr/bin/env python3
"""
Repeatable KSA Multi-Branch Clean Client Bootstrap for Odoo 18.

Run inside `odoo-bin shell` against a freshly initialized `--without-demo=all`
database (e.g. via deploy_vm.sh or Option 1 multi-DB setup).

Environment variables (all optional):
  SA_COMPANY_NAME : Company name (default: "SA Company")
  SA_VAT_NUMBER   : Saudi VAT number (optional)
  SA_MAIN_WH_CODE : Main warehouse short code (default: "MAIN")
  SA_MAIN_WH_NAME : Main warehouse name (default: "Main Warehouse")
  SA_BRANCHES     : Comma-separated CODE:Name pairs
                    (default: "JED:Jeddah,DMM:Dammam,MKH:Makkah,KHB:Khobar")
  SA_BASE_URL     : Optional public HTTPS URL for web.base.url
"""
import os

from odoo import SUPERUSER_ID

# Expects `env` from `odoo-bin shell`
company_name = os.environ.get("SA_COMPANY_NAME", "SA Company").strip() or "SA Company"
vat_number = os.environ.get("SA_VAT_NUMBER", "").strip()
main_wh_code = os.environ.get("SA_MAIN_WH_CODE", "MAIN").strip() or "MAIN"
main_wh_name = os.environ.get("SA_MAIN_WH_NAME", "Main Warehouse").strip() or "Main Warehouse"
branches_raw = os.environ.get("SA_BRANCHES", "JED:Jeddah,DMM:Dammam,MKH:Makkah,KHB:Khobar").strip()
base_url = os.environ.get("SA_BASE_URL", "").strip()

sa_country = env.ref("base.sa")
sar_currency = env.ref("base.SAR")
if not sar_currency.active:
    sar_currency.active = True

# 1. Configure main company as Saudi Arabia (SAR)
company = env["res.company"].sudo().search([], order="id", limit=1)
company_vals = {
    "name": company_name,
    "country_id": sa_country.id,
    "currency_id": sar_currency.id,
}
if vat_number:
    company_vals["vat"] = vat_number
company.write(company_vals)
company.partner_id.write({
    "country_id": sa_country.id,
    **({"vat": vat_number} if vat_number else {}),
})

env = env(user=SUPERUSER_ID, context={**env.context, "allowed_company_ids": [company.id]})
c_env = env["res.company"].with_company(company)

# 2. Load standard Saudi Arabia Chart of Accounts (`l10n_sa`) with NO demo data
if company.chart_template != "sa":
    env["account.chart.template"].with_company(company).try_loading(
        "sa", company=company, install_demo=False
    )

# Keep ZATCA cron disabled until client uploads their Fatoora CSID / keys
zatca_cron = env["ir.cron"].sudo().search(
    [("name", "ilike", "ZATCA"), ("active", "=", True)]
)
if zatca_cron:
    zatca_cron.write({"active": False})

# 3. Ensure default 15% Sales & Purchase VAT taxes & standard VAT GL accounts
tax_env = env["account.tax"].with_company(company)
sale_tax = tax_env.search(
    [("company_id", "=", company.id), ("type_tax_use", "=", "sale"), ("amount", "=", 15.0)],
    limit=1,
)
purch_tax = tax_env.search(
    [("company_id", "=", company.id), ("type_tax_use", "=", "purchase"), ("amount", "=", 15.0)],
    limit=1,
)
if sale_tax and not company.account_sale_tax_id:
    company.account_sale_tax_id = sale_tax
if purch_tax and not company.account_purchase_tax_id:
    company.account_purchase_tax_id = purch_tax
company.account_use_credit_limit = True

acc_env = env["account.account"].with_company(company)
base_sales_acc = (
    acc_env.search([("company_ids", "in", [company.id]), ("code", "=", "500001")], limit=1)
    or acc_env.search([("company_ids", "in", [company.id]), ("account_type", "=", "income")], order="code", limit=1)
)
base_cogs_acc = (
    acc_env.search([("company_ids", "in", [company.id]), ("code", "=", "400001")], limit=1)
    or acc_env.search([("company_ids", "in", [company.id]), ("account_type", "=", "expense_direct_cost")], order="code", limit=1)
)
vat_input_acc = acc_env.search(
    [("company_ids", "in", [company.id]), "|", ("code", "=", "104041"), ("name", "ilike", "VAT Input")],
    limit=1,
)
vat_output_acc = acc_env.search(
    [("company_ids", "in", [company.id]), "|", ("code", "=", "201017"), ("name", "ilike", "VAT Output")],
    limit=1,
)

# 4. Enable Multi-Warehouse, Storage Locations, Analytic Accounting & Pricelists for admin / internal users
enable_groups = []
for xmlid in [
    "analytic.group_analytic_accounting",
    "stock.group_stock_multi_warehouses",
    "stock.group_stock_multi_locations",
    "stock.group_adv_location",
    "product.group_product_pricelist",
    "account.group_account_user",
]:
    g = env.ref(xmlid, raise_if_not_found=False)
    if g:
        enable_groups.append(g.id)
if enable_groups:
    admin_user = env["res.users"].browse(SUPERUSER_ID)
    admin_user.write({"groups_id": [(4, gid) for gid in enable_groups]})

# 5. Analytic Plan: Departments
plan_env = env["account.analytic.plan"].sudo()
dept_plan = plan_env.search([("name", "=", "Departments")], limit=1)
if not dept_plan:
    dept_plan = plan_env.create({"name": "Departments"})

# 6. Main Warehouse & Profile
wh_env = env["stock.warehouse"].with_company(company).sudo()
main_wh = wh_env.search([("company_id", "=", company.id)], order="id", limit=1)
if main_wh:
    main_wh.write({"name": main_wh_name, "code": main_wh_code[:5]})
else:
    main_wh = wh_env.create({"name": main_wh_name, "code": main_wh_code[:5], "company_id": company.id})

prof_env = env["sa.department.profile"].with_company(company).sudo()
if not prof_env.search([("company_id", "=", company.id), ("warehouse_id", "=", main_wh.id)], limit=1):
    prof_env.create({
        "name": main_wh_name,
        "code": main_wh.code,
        "company_id": company.id,
        "warehouse_id": main_wh.id,
        "allowed_warehouse_ids": [(6, 0, [main_wh.id])],
        "restrict_department_access": False,
    })

# 7. Branch Warehouses, Branch Sales/COGS Accounts, Fiscal Positions, Analytic Accounts & Profiles
fp_env = env["account.fiscal.position"].with_company(company).sudo()
aa_env = env["account.analytic.account"].with_company(company).sudo()

next_code_offset = 97
branch_entries = [b.strip() for b in branches_raw.split(",") if b.strip()]
for item in branch_entries:
    if ":" in item:
        b_code, b_label = [x.strip() for x in item.split(":", 1)]
    else:
        b_label = item
        b_code = "".join(ch for ch in b_label.upper() if ch.isalnum())[:5] or "BRN"
    b_code = b_code[:5].upper()
    wh_name = b_label if "Branch" in b_label or "Warehouse" in b_label else f"{b_label} Branch"
    dept_name = b_label if "Dept" in b_label else f"{b_label} Dept"

    # Warehouse (avoid colliding on auto-generated short code for a different branch name)
    b_wh = wh_env.search([("company_id", "=", company.id), ("name", "=", wh_name)], limit=1)
    if not b_wh and ":" in item:
        b_wh = wh_env.search([("company_id", "=", company.id), ("code", "=", b_code)], limit=1)
    if not b_wh:
        candidate_code = b_code
        idx = 2
        while wh_env.search([("company_id", "=", company.id), ("code", "=", candidate_code)], limit=1):
            candidate_code = f"{b_code[:4]}{idx}"[:5]
            idx += 1
        b_code = candidate_code
        b_wh = wh_env.create({"name": wh_name, "code": b_code, "company_id": company.id})

    # Branch Income & COGS Accounts
    sales_acc_name = f"Sales - {dept_name}"
    b_sales_acc = acc_env.search([("company_ids", "in", [company.id]), ("name", "=", sales_acc_name)], limit=1)
    if not b_sales_acc:
        sales_code = str(500000 + next_code_offset)
        while acc_env.search([("company_ids", "in", [company.id]), ("code", "=", sales_code)], limit=1):
            next_code_offset += 1
            sales_code = str(500000 + next_code_offset)
        b_sales_acc = acc_env.create({
            "name": sales_acc_name,
            "code": sales_code,
            "account_type": "income",
            "company_ids": [(6, 0, [company.id])],
        })

    cogs_acc_name = f"COGS - {dept_name}"
    b_cogs_acc = acc_env.search([("company_ids", "in", [company.id]), ("name", "=", cogs_acc_name)], limit=1)
    if not b_cogs_acc:
        cogs_code = str(400000 + next_code_offset)
        while acc_env.search([("company_ids", "in", [company.id]), ("code", "=", cogs_code)], limit=1):
            next_code_offset += 1
            cogs_code = str(400000 + next_code_offset)
        b_cogs_acc = acc_env.create({
            "name": cogs_acc_name,
            "code": cogs_code,
            "account_type": "expense_direct_cost",
            "company_ids": [(6, 0, [company.id])],
        })
    next_code_offset += 1

    # Fiscal Position + Account Mapping
    fp = fp_env.search([("company_id", "=", company.id), ("name", "=", dept_name)], limit=1)
    if not fp:
        acc_map_cmds = []
        if base_sales_acc and b_sales_acc:
            acc_map_cmds.append((0, 0, {"account_src_id": base_sales_acc.id, "account_dest_id": b_sales_acc.id}))
        if base_cogs_acc and b_cogs_acc:
            acc_map_cmds.append((0, 0, {"account_src_id": base_cogs_acc.id, "account_dest_id": b_cogs_acc.id}))
        fp = fp_env.create({
            "name": dept_name,
            "company_id": company.id,
            "account_ids": acc_map_cmds,
        })

    # Link Warehouse -> Fiscal Position
    if hasattr(b_wh, "department_fiscal_position_id") and b_wh.department_fiscal_position_id != fp:
        b_wh.department_fiscal_position_id = fp.id

    # Analytic Account
    aa = aa_env.search([("company_id", "=", company.id), ("name", "=", dept_name)], limit=1)
    if not aa:
        aa = aa_env.create({
            "name": dept_name,
            "code": b_code,
            "plan_id": dept_plan.id,
            "company_id": company.id,
        })

    # Department Profile
    if not prof_env.search([("company_id", "=", company.id), ("name", "=", dept_name)], limit=1):
        prof_env.create({
            "name": dept_name,
            "code": b_code,
            "company_id": company.id,
            "warehouse_id": b_wh.id,
            "allowed_warehouse_ids": [(6, 0, [b_wh.id])],
            "fiscal_position_id": fp.id,
            "analytic_account_id": aa.id,
            "restrict_department_access": True,
        })

# 8. User Access Roles (`sa.user.role`)
ROLE_SPECS = [
    {
        "name": "Department Salesman",
        "allow_admin_assign": True,
        "restrict_department_access": True,
        "xmlids": [
            "account.group_account_invoice",
            "analytic.group_analytic_accounting",
            "base.group_allow_export",
            "base.group_partner_manager",
            "base.group_user",
            "product.group_product_pricelist",
            "sales_team.group_sale_salesman",
            "stock.group_stock_multi_locations",
            "stock.group_stock_multi_warehouses",
            "stock.group_stock_user",
        ],
    },
    {
        "name": "Department Accountant",
        "allow_admin_assign": True,
        "restrict_department_access": True,
        "xmlids": [
            "account.group_account_invoice",
            "account.group_account_user",
            "analytic.group_analytic_accounting",
            "base.group_allow_export",
            "base.group_partner_manager",
            "base.group_user",
        ],
    },
    {
        "name": "Department Manager",
        "allow_admin_assign": True,
        "restrict_department_access": True,
        "xmlids": [
            "account.group_account_invoice",
            "account.group_account_user",
            "analytic.group_analytic_accounting",
            "base.group_allow_export",
            "base.group_partner_manager",
            "base.group_user",
            "product.group_product_pricelist",
            "sales_team.group_sale_salesman_all_leads",
            "stock.group_stock_multi_locations",
            "stock.group_stock_multi_warehouses",
            "stock.group_stock_user",
        ],
    },
    {
        "name": "Main Warehouse / Purchase Officer",
        "allow_admin_assign": True,
        "restrict_department_access": False,
        "xmlids": [
            "analytic.group_analytic_accounting",
            "base.group_allow_export",
            "base.group_partner_manager",
            "base.group_user",
            "purchase.group_purchase_user",
            "stock.group_adv_location",
            "stock.group_stock_manager",
            "stock.group_stock_multi_locations",
            "stock.group_stock_multi_warehouses",
        ],
    },
    {
        "name": "Company Admin",
        "allow_admin_assign": False,
        "restrict_department_access": False,
        "xmlids": [
            "account.group_account_invoice",
            "account.group_account_user",
            "analytic.group_analytic_accounting",
            "base.group_allow_export",
            "base.group_partner_manager",
            "base.group_user",
            "product.group_product_pricelist",
            "purchase.group_purchase_user",
            "sa_department_access.group_department_admin",
            "sales_team.group_sale_salesman_all_leads",
            "stock.group_adv_location",
            "stock.group_stock_multi_locations",
            "stock.group_stock_multi_warehouses",
            "stock.group_stock_user",
        ],
    },
]

role_env = env["sa.user.role"].sudo()
for spec in ROLE_SPECS:
    gids = []
    for xid in spec["xmlids"]:
        g = env.ref(xid, raise_if_not_found=False)
        if g:
            gids.append(g.id)
    role = role_env.search([("name", "=", spec["name"])], limit=1)
    vals = {
        "name": spec["name"],
        "allow_admin_assign": spec["allow_admin_assign"],
        "restrict_department_access": spec["restrict_department_access"],
        "group_ids": [(6, 0, gids)],
    }
    if role:
        role.write(vals)
    else:
        role_env.create(vals)

if base_url:
    env["ir.config_parameter"].sudo().set_param("web.base.url", base_url.rstrip("/"))
    env["ir.config_parameter"].sudo().set_param("web.base.url.freeze", "True")

env.cr.commit()

print("=== KSA CLEAN BOOTSTRAP SUMMARY ===")
print("Company:", company.name, "| Country:", company.country_id.code, "| Currency:", company.currency_id.name, "| Chart:", company.chart_template)
print("Default Taxes: Sale=", company.account_sale_tax_id.name, "| Purchase=", company.account_purchase_tax_id.name)
print("VAT Accounts: Input=", vat_input_acc.code if vat_input_acc else None, "| Output=", vat_output_acc.code if vat_output_acc else None)
print("Warehouses:", wh_env.search([("company_id", "=", company.id)]).mapped(lambda w: f"{w.code}:{w.name}->FP:{w.department_fiscal_position_id.name or 'None'}"))
print("Profiles:", prof_env.search([("company_id", "=", company.id)]).mapped("name"))
print("Roles:", role_env.search([]).mapped("name"))
print("Transaction Counts:", {
    "invoices_bills": env["account.move"].search_count([("company_id", "=", company.id)]),
    "sale_orders": env["sale.order"].search_count([("company_id", "=", company.id)]),
    "purchase_orders": env["purchase.order"].search_count([("company_id", "=", company.id)]),
    "stock_pickings": env["stock.picking"].search_count([("company_id", "=", company.id)]),
    "stock_quants": env["stock.quant"].search_count([("company_id", "=", company.id), ("location_id.usage", "=", "internal")]),
})
