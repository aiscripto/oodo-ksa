from collections import defaultdict
from odoo import _, api, fields, models
from .warehouse_helper import get_warehouse_maps, resolve_move_warehouse


class SaVatAnalysisWizard(models.TransientModel):
    _name = "sa.vat.analysis.wizard"
    _description = "VAT Analysis Report (Sales vs Purchase - Payable & Receivable)"

    date_from = fields.Date(
        string="From Date",
        required=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1),
    )
    date_to = fields.Date(
        string="To Date",
        required=True,
        default=lambda self: fields.Date.context_today(self),
    )
    company_id = fields.Many2one(
        "res.company",
        string="Company",
        required=True,
        default=lambda self: self.env.company,
    )
    tax_scope = fields.Selection(
        [
            ("all", "All VAT (Sales & Purchase)"),
            ("sale", "Sales VAT Only (Output / Payable)"),
            ("purchase", "Purchase VAT Only (Input / Receivable)"),
        ],
        string="Scope",
        required=True,
        default="all",
    )
    warehouse_ids = fields.Many2many(
        "stock.warehouse",
        "sa_vat_rpt_wh_rel",
        "wizard_id",
        "warehouse_id",
        string="Warehouses / Branches",
        help="Leave blank to include Main Warehouse and all branches you can access.",
    )

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        user = self.env.user.sudo()
        if "warehouse_ids" in fields_list and user.restrict_department_access and user.allowed_warehouse_ids:
            res["warehouse_ids"] = [(6, 0, user.allowed_warehouse_ids.ids)]
        return res

    currency_id = fields.Many2one(related="company_id.currency_id")
    total_sales_base = fields.Monetary(string="Sales Taxable Base", currency_field="currency_id", readonly=True)
    total_sales_vat = fields.Monetary(string="VAT on Sales (Payable)", currency_field="currency_id", readonly=True)
    total_purchase_base = fields.Monetary(string="Purchase Taxable Base", currency_field="currency_id", readonly=True)
    total_purchase_vat = fields.Monetary(string="VAT on Purchase (Receivable)", currency_field="currency_id", readonly=True)
    net_vat_payable = fields.Monetary(string="Net VAT Payable / (Receivable)", currency_field="currency_id", readonly=True)

    date_line_ids = fields.One2many("sa.vat.date.line", "wizard_id", string="Date-Wise VAT Lines")
    detail_line_ids = fields.One2many("sa.vat.detail.line", "wizard_id", string="Detailed VAT Lines")

    def _get_tax_move_lines(self):
        self.ensure_one()
        user = self.env.user.sudo()
        domain = [
            ("company_id", "=", self.company_id.id),
            ("parent_state", "=", "posted"),
            ("tax_line_id", "!=", False),
            ("date", ">=", self.date_from),
            ("date", "<=", self.date_to),
        ]
        if self.tax_scope == "sale":
            domain.append(("tax_line_id.type_tax_use", "=", "sale"))
        elif self.tax_scope == "purchase":
            domain.append(("tax_line_id.type_tax_use", "=", "purchase"))
        else:
            domain.append(("tax_line_id.type_tax_use", "in", ("sale", "purchase")))

        if user.restrict_department_access:
            domain.append(("move_id.move_type", "in", ("out_invoice", "out_refund")))
            if user.department_fiscal_position_id:
                domain += ["|", ("move_id.fiscal_position_id", "=", user.department_fiscal_position_id.id), ("move_id.invoice_user_id", "=", user.id)]
            else:
                domain.append(("move_id.invoice_user_id", "=", user.id))

        return self.env["account.move.line"].sudo().search(domain, order="date asc, id asc")

    def _populate_vat_data(self):
        self.ensure_one()
        self.date_line_ids.unlink()
        self.detail_line_ids.unlink()

        amls = self._get_tax_move_lines()
        fp_to_wh, dept_to_wh, main_wh = get_warehouse_maps(self.env, self.company_id)
        user = self.env.user.sudo()
        if user.restrict_department_access:
            allowed_whs = user.allowed_warehouse_ids.filtered(lambda w: w.company_id == self.company_id)
            target_wh_ids = set((allowed_whs & self.warehouse_ids.sudo()).ids) if self.warehouse_ids else set(allowed_whs.ids)
        elif self.warehouse_ids:
            target_wh_ids = set(self.warehouse_ids.sudo().ids)
        else:
            target_wh_ids = False

        by_date = defaultdict(lambda: {
            "sales_base": 0.0, "sales_vat": 0.0,
            "purchase_base": 0.0, "purchase_vat": 0.0,
            "doc_ids": set(),
        })
        detail_vals = []
        tot_s_base = tot_s_vat = tot_p_base = tot_p_vat = 0.0
        move_wh_cache = {}

        for aml in amls:
            move = aml.move_id
            if move.id not in move_wh_cache:
                move_wh_cache[move.id] = resolve_move_warehouse(move, fp_to_wh, dept_to_wh, main_wh)
            move_wh, branch_name = move_wh_cache[move.id]
            if target_wh_ids and (not move_wh or move_wh.id not in target_wh_ids):
                continue
            tax = aml.tax_line_id
            # For sale tax: normal invoice has credit > 0 (balance < 0), credit note has debit > 0 (balance > 0)
            # For purchase tax: normal bill has debit > 0 (balance > 0), vendor refund has credit > 0 (balance < 0)
            is_refund = move.move_type in ("out_refund", "in_refund")
            base_sign = -1.0 if is_refund else 1.0
            base_amt = abs(aml.tax_base_amount) * base_sign

            if tax.type_tax_use == "sale":
                sales_vat = aml.credit - aml.debit
                purchase_vat = 0.0
                sales_base = base_amt
                purchase_base = 0.0
                vat_type = "sale"
            else:
                sales_vat = 0.0
                purchase_vat = aml.debit - aml.credit
                sales_base = 0.0
                purchase_base = base_amt
                vat_type = "purchase"

            d = by_date[aml.date]
            d["sales_base"] += sales_base
            d["sales_vat"] += sales_vat
            d["purchase_base"] += purchase_base
            d["purchase_vat"] += purchase_vat
            d["doc_ids"].add(move.id)

            tot_s_base += sales_base
            tot_s_vat += sales_vat
            tot_p_base += purchase_base
            tot_p_vat += purchase_vat

            detail_vals.append({
                "wizard_id": self.id,
                "company_id": self.company_id.id,
                "date": aml.date,
                "move_id": move.id,
                "move_type": move.move_type,
                "vat_type": vat_type,
                "warehouse_id": move_wh.id if move_wh else False,
                "branch_name": branch_name,
                "partner_id": move.partner_id.id,
                "tax_id": tax.id,
                "account_id": aml.account_id.id,
                "tax_base_amount": sales_base if vat_type == "sale" else purchase_base,
                "sales_vat": sales_vat,
                "purchase_vat": purchase_vat,
                "net_vat": sales_vat - purchase_vat,
            })

        running_net = 0.0
        date_vals = []
        for dt in sorted(by_date.keys()):
            d = by_date[dt]
            net_day = d["sales_vat"] - d["purchase_vat"]
            running_net += net_day
            date_vals.append({
                "wizard_id": self.id,
                "company_id": self.company_id.id,
                "date": dt,
                "doc_count": len(d["doc_ids"]),
                "sales_base": d["sales_base"],
                "sales_vat": d["sales_vat"],
                "purchase_base": d["purchase_base"],
                "purchase_vat": d["purchase_vat"],
                "net_vat": net_day,
                "cumulative_net_vat": running_net,
            })

        if date_vals:
            self.env["sa.vat.date.line"].create(date_vals)
        if detail_vals:
            self.env["sa.vat.detail.line"].create(detail_vals)

        self.write({
            "total_sales_base": tot_s_base,
            "total_sales_vat": tot_s_vat,
            "total_purchase_base": tot_p_base,
            "total_purchase_vat": tot_p_vat,
            "net_vat_payable": tot_s_vat - tot_p_vat,
        })

    def action_view_date_wise(self):
        self.ensure_one()
        self._populate_vat_data()
        return {
            "name": _("Date-Wise VAT Analysis (%s to %s)", self.date_from, self.date_to),
            "type": "ir.actions.act_window",
            "res_model": "sa.vat.date.line",
            "view_mode": "list,pivot",
            "domain": [("wizard_id", "=", self.id)],
        }

    def action_view_details(self):
        self.ensure_one()
        self._populate_vat_data()
        return {
            "name": _("Detailed VAT Transactions (%s to %s)", self.date_from, self.date_to),
            "type": "ir.actions.act_window",
            "res_model": "sa.vat.detail.line",
            "view_mode": "list,pivot",
            "domain": [("wizard_id", "=", self.id)],
        }

    def action_export_xlsx(self):
        self.ensure_one()
        self._populate_vat_data()
        return self.env.ref("sa_branch_reports.action_report_vat_xlsx").report_action(self)

    def action_print_pdf(self):
        self.ensure_one()
        self._populate_vat_data()
        return self.env.ref("sa_branch_reports.action_report_vat_pdf").report_action(self)


class SaVatDateLine(models.TransientModel):
    _name = "sa.vat.date.line"
    _description = "Date-Wise VAT Analysis Line"
    _order = "date asc"

    wizard_id = fields.Many2one("sa.vat.analysis.wizard", ondelete="cascade", index=True)
    company_id = fields.Many2one("res.company")
    currency_id = fields.Many2one(related="company_id.currency_id")
    date = fields.Date(string="Date")
    doc_count = fields.Integer(string="Docs")
    sales_base = fields.Monetary(string="Sales Taxable Base", currency_field="currency_id")
    sales_vat = fields.Monetary(string="Sales VAT (Payable)", currency_field="currency_id")
    purchase_base = fields.Monetary(string="Purchase Taxable Base", currency_field="currency_id")
    purchase_vat = fields.Monetary(string="Purchase VAT (Receivable)", currency_field="currency_id")
    net_vat = fields.Monetary(string="Net VAT Payable / (Receivable)", currency_field="currency_id")
    cumulative_net_vat = fields.Monetary(string="Running Net VAT", currency_field="currency_id")


class SaVatDetailLine(models.TransientModel):
    _name = "sa.vat.detail.line"
    _description = "Detailed VAT Transaction Line"
    _order = "date desc, id desc"

    wizard_id = fields.Many2one("sa.vat.analysis.wizard", ondelete="cascade", index=True)
    company_id = fields.Many2one("res.company")
    currency_id = fields.Many2one(related="company_id.currency_id")
    date = fields.Date(string="Date")
    move_id = fields.Many2one("account.move", string="Document #")
    move_type = fields.Selection([
        ("out_invoice", "Customer Invoice"),
        ("out_refund", "Customer Credit Note"),
        ("in_invoice", "Vendor Bill"),
        ("in_refund", "Vendor Credit Note"),
        ("entry", "Journal Entry"),
    ], string="Document Type")
    vat_type = fields.Selection([("sale", "Sales VAT (Output)"), ("purchase", "Purchase VAT (Input)")], string="VAT Type")
    warehouse_id = fields.Many2one("stock.warehouse", string="Warehouse")
    branch_name = fields.Char(string="Warehouse / Branch")
    partner_id = fields.Many2one("res.partner", string="Partner")
    tax_id = fields.Many2one("account.tax", string="Tax")
    account_id = fields.Many2one("account.account", string="VAT GL Account")
    tax_base_amount = fields.Monetary(string="Taxable Base", currency_field="currency_id")
    sales_vat = fields.Monetary(string="Sales VAT (Payable)", currency_field="currency_id")
    purchase_vat = fields.Monetary(string="Purchase VAT (Receivable)", currency_field="currency_id")
    net_vat = fields.Monetary(string="Net VAT", currency_field="currency_id")
