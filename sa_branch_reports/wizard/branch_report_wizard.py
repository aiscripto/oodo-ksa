from datetime import datetime, time
from odoo import _, api, fields, models
from .warehouse_helper import get_warehouse_maps, resolve_move_warehouse


class SaBranchReportWizard(models.TransientModel):
    _name = "sa.branch.report.wizard"
    _description = "Branch Stock, Transfer, Sales & VAT Report Wizard"

    report_type = fields.Selection(
        [
            ("stock_summary", "Stock Balance & Movement (Date Range)"),
            ("stock_receipts", "Stock Receipts Detail (From Vendor)"),
            ("stock_transfers", "Stock Transfers Detail (To Branch/Dept)"),
            ("sales_vat", "Branch Sales & VAT Report"),
            ("combined", "Combined Report (Excel / PDF)"),
        ],
        string="Report Type",
        required=True,
        default="stock_summary",
    )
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
    warehouse_ids = fields.Many2many(
        "stock.warehouse",
        "sa_branch_rpt_wh_rel",
        "wizard_id",
        "warehouse_id",
        string="Warehouses / Branches",
        help="Leave blank to include all warehouses you are allowed to access.",
    )
    product_ids = fields.Many2many(
        "product.product",
        "sa_branch_rpt_prod_rel",
        "wizard_id",
        "product_id",
        string="Products",
        domain="[('is_storable', '=', True)]",
        help="Leave blank to include all products.",
    )
    group_by = fields.Selection(
        [
            ("warehouse", "Branch / Warehouse -> Item"),
            ("product", "Item -> Branch / Warehouse"),
        ],
        string="Group By",
        required=True,
        default="warehouse",
    )

    stock_line_ids = fields.One2many("sa.stock.movement.line", "wizard_id", string="Stock Movement Lines")
    receipt_line_ids = fields.One2many("sa.stock.receipt.line", "wizard_id", string="Receipt Lines")
    transfer_line_ids = fields.One2many("sa.stock.transfer.line", "wizard_id", string="Transfer Lines")
    sales_line_ids = fields.One2many("sa.branch.sales.line", "wizard_id", string="Sales & VAT Lines")

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        user = self.env.user.sudo()
        if "warehouse_ids" in fields_list and user.restrict_department_access and user.allowed_warehouse_ids:
            res["warehouse_ids"] = [(6, 0, user.allowed_warehouse_ids.ids)]
        return res

    def _get_target_warehouses(self):
        self.ensure_one()
        user = self.env.user.sudo()
        domain = [("company_id", "=", self.company_id.id), ("active", "=", True)]
        if user.restrict_department_access:
            allowed = user.allowed_warehouse_ids.filtered(lambda w: w.company_id == self.company_id)
            domain.append(("id", "in", allowed.ids))
        all_allowed = self.env["stock.warehouse"].sudo().search(domain, order="id")
        if self.warehouse_ids:
            selected = all_allowed & self.warehouse_ids.sudo()
            return selected or all_allowed
        return all_allowed

    def _get_date_bounds_utc(self):
        self.ensure_one()
        dt_from = datetime.combine(self.date_from, time.min)
        dt_to = datetime.combine(self.date_to, time.max)
        return dt_from, dt_to

    def _get_move_unit_cost(self, move, svl_cache):
        svls = svl_cache.get(move.id)
        if svls:
            qty_sum = sum(abs(s.quantity) for s in svls)
            val_sum = sum(abs(s.value) for s in svls)
            if qty_sum:
                return val_sum / qty_sum
        return move.product_id.with_company(self.company_id).sudo().standard_price or 0.0

    def _build_svl_cache(self, moves):
        if not moves:
            return {}
        svls = self.env["stock.valuation.layer"].sudo().search([("stock_move_id", "in", moves.ids)])
        cache = {}
        for s in svls:
            cache.setdefault(s.stock_move_id.id, []).append(s)
        return cache

    def _populate_stock_summary(self, warehouses, dt_from, dt_to):
        self.stock_line_ids.unlink()
        wh_ids = set(warehouses.ids)
        if not wh_ids:
            return
        move_domain = [
            ("company_id", "=", self.company_id.id),
            ("state", "=", "done"),
            ("date", "<=", fields.Datetime.to_string(dt_to)),
            ("product_id.is_storable", "=", True),
        ]
        if self.product_ids:
            move_domain.append(("product_id", "in", self.product_ids.ids))

        moves = self.env["stock.move"].sudo().search(move_domain, order="date, id")
        svl_cache = self._build_svl_cache(moves)

        buckets = {}

        def get_bucket(wh_id, prod_id):
            key = (wh_id, prod_id)
            if key not in buckets:
                buckets[key] = {
                    "opening_qty": 0.0, "opening_value": 0.0,
                    "received_qty": 0.0, "received_value": 0.0,
                    "transfer_in_qty": 0.0, "transfer_in_value": 0.0,
                    "transfer_out_qty": 0.0, "transfer_out_value": 0.0,
                    "sold_qty": 0.0, "sold_value": 0.0,
                    "adjustment_qty": 0.0, "adjustment_value": 0.0,
                }
            return buckets[key]

        for m in moves:
            qty = m.product_qty
            if not qty:
                continue
            unit_cost = self._get_move_unit_cost(m, svl_cache)
            val = qty * unit_cost
            src_wh = m.location_id.warehouse_id.id if m.location_id.warehouse_id else False
            dst_wh = m.location_dest_id.warehouse_id.id if m.location_dest_id.warehouse_id else False
            src_u = m.location_id.usage
            dst_u = m.location_dest_id.usage
            is_opening = m.date < dt_from
            pid = m.product_id.id

            # Ignore internal movements inside the exact same warehouse
            if src_u == "internal" and dst_u == "internal" and src_wh == dst_wh:
                continue

            # Inbound to a tracked warehouse
            if dst_u == "internal" and dst_wh in wh_ids:
                b = get_bucket(dst_wh, pid)
                if is_opening:
                    b["opening_qty"] += qty
                    b["opening_value"] += val
                elif src_u == "supplier":
                    b["received_qty"] += qty
                    b["received_value"] += val
                elif src_u == "customer":
                    # Sales return reduces net sold
                    b["sold_qty"] -= qty
                    b["sold_value"] -= val
                elif src_u in ("internal", "transit"):
                    b["transfer_in_qty"] += qty
                    b["transfer_in_value"] += val
                else:
                    b["adjustment_qty"] += qty
                    b["adjustment_value"] += val

            # Outbound from a tracked warehouse
            if src_u == "internal" and src_wh in wh_ids:
                b = get_bucket(src_wh, pid)
                if is_opening:
                    b["opening_qty"] -= qty
                    b["opening_value"] -= val
                elif dst_u == "customer":
                    b["sold_qty"] += qty
                    b["sold_value"] += val
                elif dst_u == "supplier":
                    # Vendor return reduces net received
                    b["received_qty"] -= qty
                    b["received_value"] -= val
                elif dst_u in ("internal", "transit"):
                    b["transfer_out_qty"] += qty
                    b["transfer_out_value"] += val
                else:
                    b["adjustment_qty"] -= qty
                    b["adjustment_value"] -= val

        vals_list = []
        products = self.env["product.product"].sudo().browse({k[1] for k in buckets})
        prod_map = {p.id: p for p in products}
        for (wh_id, pid), d in sorted(buckets.items(), key=lambda x: (x[0][0], x[0][1])):
            closing_qty = (
                d["opening_qty"]
                + d["received_qty"]
                + d["transfer_in_qty"]
                - d["transfer_out_qty"]
                - d["sold_qty"]
                + d["adjustment_qty"]
            )
            closing_value = (
                d["opening_value"]
                + d["received_value"]
                + d["transfer_in_value"]
                - d["transfer_out_value"]
                - d["sold_value"]
                + d["adjustment_value"]
            )
            # Skip completely zero-activity rows
            if not any([
                d["opening_qty"], d["received_qty"], d["transfer_in_qty"],
                d["transfer_out_qty"], d["sold_qty"], d["adjustment_qty"], closing_qty,
            ]):
                continue
            prod = prod_map[pid]
            unit_cost = prod.with_company(self.company_id).standard_price or 0.0
            vals_list.append({
                "wizard_id": self.id,
                "company_id": self.company_id.id,
                "warehouse_id": wh_id,
                "product_id": pid,
                "unit_cost": unit_cost,
                **d,
                "closing_qty": closing_qty,
                "closing_value": closing_value,
            })
        if vals_list:
            self.env["sa.stock.movement.line"].create(vals_list)

    def _populate_receipts(self, warehouses, dt_from, dt_to):
        self.receipt_line_ids.unlink()
        domain = [
            ("company_id", "=", self.company_id.id),
            ("state", "=", "done"),
            ("date", ">=", fields.Datetime.to_string(dt_from)),
            ("date", "<=", fields.Datetime.to_string(dt_to)),
            ("location_id.usage", "=", "supplier"),
            ("location_dest_id.usage", "=", "internal"),
            ("location_dest_id.warehouse_id", "in", warehouses.ids),
            ("product_id.is_storable", "=", True),
        ]
        if self.product_ids:
            domain.append(("product_id", "in", self.product_ids.ids))
        moves = self.env["stock.move"].sudo().search(domain, order="date desc, id desc")
        svl_cache = self._build_svl_cache(moves)
        vals_list = []
        for m in moves:
            unit_cost = self._get_move_unit_cost(m, svl_cache)
            vals_list.append({
                "wizard_id": self.id,
                "company_id": self.company_id.id,
                "date": fields.Date.context_today(self, timestamp=m.date),
                "picking_id": m.picking_id.id,
                "origin": m.picking_id.origin or m.origin or "",
                "partner_id": m.picking_id.partner_id.id,
                "warehouse_id": m.location_dest_id.warehouse_id.id,
                "product_id": m.product_id.id,
                "qty": m.product_qty,
                "unit_cost": unit_cost,
                "total_value": m.product_qty * unit_cost,
            })
        if vals_list:
            self.env["sa.stock.receipt.line"].create(vals_list)

    def _populate_transfers(self, warehouses, dt_from, dt_to):
        self.transfer_line_ids.unlink()
        wh_ids = warehouses.ids
        domain = [
            ("company_id", "=", self.company_id.id),
            ("state", "=", "done"),
            ("date", ">=", fields.Datetime.to_string(dt_from)),
            ("date", "<=", fields.Datetime.to_string(dt_to)),
            ("location_id.usage", "in", ("internal", "transit")),
            ("location_dest_id.usage", "in", ("internal", "transit")),
            ("product_id.is_storable", "=", True),
            "|",
            ("location_id.warehouse_id", "in", wh_ids),
            ("location_dest_id.warehouse_id", "in", wh_ids),
        ]
        if self.product_ids:
            domain.append(("product_id", "in", self.product_ids.ids))
        moves = self.env["stock.move"].sudo().search(domain, order="date desc, id desc")
        svl_cache = self._build_svl_cache(moves)
        vals_list = []
        for m in moves:
            from_wh = m.location_id.warehouse_id.id
            to_wh = m.location_dest_id.warehouse_id.id
            if from_wh == to_wh:
                continue
            unit_cost = self._get_move_unit_cost(m, svl_cache)
            vals_list.append({
                "wizard_id": self.id,
                "company_id": self.company_id.id,
                "date": fields.Date.context_today(self, timestamp=m.date),
                "picking_id": m.picking_id.id,
                "origin": m.picking_id.origin or m.origin or "",
                "from_warehouse_id": from_wh,
                "from_location_name": m.location_id.complete_name,
                "to_warehouse_id": to_wh,
                "to_location_name": m.location_dest_id.complete_name,
                "product_id": m.product_id.id,
                "qty": m.product_qty,
                "unit_cost": unit_cost,
                "total_value": m.product_qty * unit_cost,
            })
        if vals_list:
            self.env["sa.stock.transfer.line"].create(vals_list)

    def _populate_sales_vat(self, warehouses):
        self.sales_line_ids.unlink()
        user = self.env.user.sudo()
        domain = [
            ("company_id", "=", self.company_id.id),
            ("state", "=", "posted"),
            ("move_type", "in", ("out_invoice", "out_refund")),
            ("invoice_date", ">=", self.date_from),
            ("invoice_date", "<=", self.date_to),
        ]
        if user.restrict_department_access:
            if user.department_fiscal_position_id:
                domain += ["|", ("fiscal_position_id", "=", user.department_fiscal_position_id.id), ("invoice_user_id", "=", user.id)]
            else:
                domain.append(("invoice_user_id", "=", user.id))

        moves = self.env["account.move"].sudo().search(domain, order="invoice_date desc, id desc")
        fp_to_wh, dept_to_wh, main_wh = get_warehouse_maps(self.env, self.company_id)
        target_wh_ids = set(warehouses.ids) if self.warehouse_ids else False
        vals_list = []
        for inv in moves:
            inv_wh, branch_name = resolve_move_warehouse(inv, fp_to_wh, dept_to_wh, main_wh)
            if target_wh_ids and (not inv_wh or inv_wh.id not in target_wh_ids):
                continue
            sign = -1.0 if inv.move_type == "out_refund" else 1.0
            for line in inv.invoice_line_ids.filtered(lambda l: l.display_type == "product"):
                if self.product_ids and line.product_id not in self.product_ids:
                    continue
                untaxed = line.price_subtotal * sign
                total = line.price_total * sign
                vat = (line.price_total - line.price_subtotal) * sign
                vals_list.append({
                    "wizard_id": self.id,
                    "company_id": self.company_id.id,
                    "date": inv.invoice_date,
                    "move_id": inv.id,
                    "move_type": inv.move_type,
                    "warehouse_id": inv_wh.id if inv_wh else False,
                    "branch_name": branch_name,
                    "fiscal_position_id": inv.fiscal_position_id.id,
                    "salesperson_id": inv.invoice_user_id.id,
                    "partner_id": inv.partner_id.id,
                    "product_id": line.product_id.id,
                    "account_id": line.account_id.id,
                    "qty": line.quantity * sign,
                    "untaxed_amount": untaxed,
                    "vat_amount": vat,
                    "total_amount": total,
                })
        if vals_list:
            self.env["sa.branch.sales.line"].create(vals_list)

    def _generate_all_data(self):
        self.ensure_one()
        warehouses = self._get_target_warehouses()
        dt_from, dt_to = self._get_date_bounds_utc()
        if self.report_type in ("stock_summary", "combined"):
            self._populate_stock_summary(warehouses, dt_from, dt_to)
        if self.report_type in ("stock_receipts", "combined"):
            self._populate_receipts(warehouses, dt_from, dt_to)
        if self.report_type in ("stock_transfers", "combined"):
            self._populate_transfers(warehouses, dt_from, dt_to)
        if self.report_type in ("sales_vat", "combined"):
            self._populate_sales_vat(warehouses)

    def action_view_screen(self):
        self.ensure_one()
        self._generate_all_data()
        group_ctx = {}
        if self.report_type in ("stock_summary", "combined"):
            group_ctx = {"search_default_group_wh": 1} if self.group_by == "warehouse" else {"search_default_group_prod": 1}
            return {
                "name": _("Stock Balance & Movement (%s to %s)", self.date_from, self.date_to),
                "type": "ir.actions.act_window",
                "res_model": "sa.stock.movement.line",
                "view_mode": "list,pivot",
                "domain": [("wizard_id", "=", self.id)],
                "context": group_ctx,
            }
        if self.report_type == "stock_receipts":
            group_ctx = {"search_default_group_wh": 1} if self.group_by == "warehouse" else {"search_default_group_prod": 1}
            return {
                "name": _("Stock Receipts Detail (%s to %s)", self.date_from, self.date_to),
                "type": "ir.actions.act_window",
                "res_model": "sa.stock.receipt.line",
                "view_mode": "list,pivot",
                "domain": [("wizard_id", "=", self.id)],
                "context": group_ctx,
            }
        if self.report_type == "stock_transfers":
            group_ctx = {"search_default_group_to_wh": 1} if self.group_by == "warehouse" else {"search_default_group_prod": 1}
            return {
                "name": _("Stock Transfers Detail (%s to %s)", self.date_from, self.date_to),
                "type": "ir.actions.act_window",
                "res_model": "sa.stock.transfer.line",
                "view_mode": "list,pivot",
                "domain": [("wizard_id", "=", self.id)],
                "context": group_ctx,
            }
        group_ctx = {"search_default_group_branch": 1} if self.group_by == "warehouse" else {"search_default_group_prod": 1}
        return {
            "name": _("Branch Sales & VAT (%s to %s)", self.date_from, self.date_to),
            "type": "ir.actions.act_window",
            "res_model": "sa.branch.sales.line",
            "view_mode": "list,pivot",
            "domain": [("wizard_id", "=", self.id)],
            "context": group_ctx,
        }

    def action_export_xlsx(self):
        self.ensure_one()
        self._generate_all_data()
        return self.env.ref("sa_branch_reports.action_report_branch_xlsx").report_action(self)

    def action_print_pdf(self):
        self.ensure_one()
        self._generate_all_data()
        return self.env.ref("sa_branch_reports.action_report_branch_pdf").report_action(self)


class SaStockMovementLine(models.TransientModel):
    _name = "sa.stock.movement.line"
    _description = "Stock Movement Summary Line"
    _order = "warehouse_id, product_id"

    wizard_id = fields.Many2one("sa.branch.report.wizard", ondelete="cascade", index=True)
    company_id = fields.Many2one("res.company")
    currency_id = fields.Many2one(related="company_id.currency_id")
    warehouse_id = fields.Many2one("stock.warehouse", string="Branch / Warehouse")
    product_id = fields.Many2one("product.product", string="Product")
    default_code = fields.Char(related="product_id.default_code", string="Item Code", store=True)
    uom_id = fields.Many2one(related="product_id.uom_id", string="Unit")
    unit_cost = fields.Monetary(string="Avg Cost", currency_field="currency_id")

    opening_qty = fields.Float(string="Opening Qty")
    opening_value = fields.Monetary(string="Opening Value", currency_field="currency_id")
    received_qty = fields.Float(string="Received Qty")
    received_value = fields.Monetary(string="Received Value", currency_field="currency_id")
    transfer_in_qty = fields.Float(string="Transfer In Qty")
    transfer_in_value = fields.Monetary(string="Transfer In Value", currency_field="currency_id")
    transfer_out_qty = fields.Float(string="Transfer Out Qty")
    transfer_out_value = fields.Monetary(string="Transfer Out Value", currency_field="currency_id")
    sold_qty = fields.Float(string="Sold Qty")
    sold_value = fields.Monetary(string="Sold Value", currency_field="currency_id")
    adjustment_qty = fields.Float(string="Adj. Qty")
    adjustment_value = fields.Monetary(string="Adj. Value", currency_field="currency_id")
    closing_qty = fields.Float(string="Closing Qty")
    closing_value = fields.Monetary(string="Closing Value", currency_field="currency_id")


class SaStockReceiptLine(models.TransientModel):
    _name = "sa.stock.receipt.line"
    _description = "Stock Receipt Detail Line"
    _order = "date desc, id desc"

    wizard_id = fields.Many2one("sa.branch.report.wizard", ondelete="cascade", index=True)
    company_id = fields.Many2one("res.company")
    currency_id = fields.Many2one(related="company_id.currency_id")
    date = fields.Date(string="Date")
    picking_id = fields.Many2one("stock.picking", string="Receipt #")
    origin = fields.Char(string="Source / PO")
    partner_id = fields.Many2one("res.partner", string="From Vendor")
    warehouse_id = fields.Many2one("stock.warehouse", string="To Warehouse")
    product_id = fields.Many2one("product.product", string="Product")
    default_code = fields.Char(related="product_id.default_code", string="Item Code", store=True)
    qty = fields.Float(string="Qty Received")
    unit_cost = fields.Monetary(string="Unit Cost", currency_field="currency_id")
    total_value = fields.Monetary(string="Total Value", currency_field="currency_id")


class SaStockTransferLine(models.TransientModel):
    _name = "sa.stock.transfer.line"
    _description = "Stock Transfer Detail Line"
    _order = "date desc, id desc"

    wizard_id = fields.Many2one("sa.branch.report.wizard", ondelete="cascade", index=True)
    company_id = fields.Many2one("res.company")
    currency_id = fields.Many2one(related="company_id.currency_id")
    date = fields.Date(string="Date")
    picking_id = fields.Many2one("stock.picking", string="Transfer #")
    origin = fields.Char(string="Source Document")
    from_warehouse_id = fields.Many2one("stock.warehouse", string="From Warehouse")
    from_location_name = fields.Char(string="From Location")
    to_warehouse_id = fields.Many2one("stock.warehouse", string="To Department / Warehouse")
    to_location_name = fields.Char(string="To Location")
    product_id = fields.Many2one("product.product", string="Product")
    default_code = fields.Char(related="product_id.default_code", string="Item Code", store=True)
    qty = fields.Float(string="Qty Transferred")
    unit_cost = fields.Monetary(string="Unit Cost", currency_field="currency_id")
    total_value = fields.Monetary(string="Total Value", currency_field="currency_id")


class SaBranchSalesLine(models.TransientModel):
    _name = "sa.branch.sales.line"
    _description = "Branch Sales and VAT Detail Line"
    _order = "date desc, id desc"

    wizard_id = fields.Many2one("sa.branch.report.wizard", ondelete="cascade", index=True)
    company_id = fields.Many2one("res.company")
    currency_id = fields.Many2one(related="company_id.currency_id")
    date = fields.Date(string="Invoice Date")
    move_id = fields.Many2one("account.move", string="Invoice #")
    move_type = fields.Selection([("out_invoice", "Invoice"), ("out_refund", "Credit Note")], string="Type")
    warehouse_id = fields.Many2one("stock.warehouse", string="Warehouse")
    branch_name = fields.Char(string="Branch / Department")
    fiscal_position_id = fields.Many2one("account.fiscal.position", string="Fiscal Position")
    salesperson_id = fields.Many2one("res.users", string="Salesperson")
    partner_id = fields.Many2one("res.partner", string="Customer")
    product_id = fields.Many2one("product.product", string="Product")
    default_code = fields.Char(related="product_id.default_code", string="Item Code", store=True)
    account_id = fields.Many2one("account.account", string="Sales Account")
    qty = fields.Float(string="Qty")
    untaxed_amount = fields.Monetary(string="Untaxed Sales", currency_field="currency_id")
    vat_amount = fields.Monetary(string="VAT 15%", currency_field="currency_id")
    total_amount = fields.Monetary(string="Total (Incl. VAT)", currency_field="currency_id")
