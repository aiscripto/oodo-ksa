from collections import defaultdict
from odoo import models


class SaBranchReportXlsx(models.AbstractModel):
    _name = "report.sa_branch_reports.branch_report_xlsx"
    _inherit = "report.report_xlsx.abstract"
    _description = "Branch Stock, Receipts, Transfers & Sales/VAT XLSX"

    def _styles(self, workbook):
        return {
            "title": workbook.add_format({"bold": True, "font_size": 13, "font_color": "#1E293B"}),
            "subtitle": workbook.add_format({"italic": True, "font_size": 10, "font_color": "#475569"}),
            "header": workbook.add_format({"bold": True, "bg_color": "#1E3A5F", "font_color": "#FFFFFF", "border": 1, "align": "center", "valign": "vcenter", "text_wrap": True}),
            "text": workbook.add_format({"border": 1, "valign": "vcenter"}),
            "qty": workbook.add_format({"border": 1, "num_format": "#,##0.00", "valign": "vcenter"}),
            "money": workbook.add_format({"border": 1, "num_format": "#,##0.00", "valign": "vcenter"}),
            "date": workbook.add_format({"border": 1, "num_format": "yyyy-mm-dd", "valign": "vcenter"}),
            "total_lbl": workbook.add_format({"bold": True, "bg_color": "#E2E8F0", "border": 1}),
            "total_num": workbook.add_format({"bold": True, "bg_color": "#E2E8F0", "border": 1, "num_format": "#,##0.00"}),
        }

    def _write_title(self, sheet, st, title, wiz):
        sheet.write(0, 0, title, st["title"])
        sheet.write(1, 0, f"Company: {wiz.company_id.name} | Period: {wiz.date_from} to {wiz.date_to} | Currency: {wiz.company_id.currency_id.name}", st["subtitle"])

    def _write_stock_sheet(self, workbook, st, wiz):
        sheet = workbook.add_worksheet("Stock Balance")
        self._write_title(sheet, st, "Stock Balance & Movement Report (Qty & Value)", wiz)
        headers = [
            "Branch / Warehouse", "Item Code", "Product",
            "Opening Qty", "Opening Value",
            "Received Qty", "Received Value",
            "Transfer In Qty", "Transfer In Value",
            "Transfer Out Qty", "Transfer Out Value",
            "Sold Qty", "Sold Value",
            "Adj. Qty", "Adj. Value",
            "Closing Qty", "Closing Value",
        ]
        row = 3
        for col, h in enumerate(headers):
            sheet.write(row, col, h, st["header"])
        sheet.set_row(row, 28)

        lines = wiz.stock_line_ids
        if wiz.group_by == "product":
            lines = lines.sorted(key=lambda l: (l.product_id.name or "", l.warehouse_id.name or ""))
        else:
            lines = lines.sorted(key=lambda l: (l.warehouse_id.name or "", l.product_id.name or ""))

        totals = [0.0] * 14
        for l in lines:
            row += 1
            sheet.write(row, 0, l.warehouse_id.name or "", st["text"])
            sheet.write(row, 1, l.default_code or "", st["text"])
            sheet.write(row, 2, l.product_id.display_name or "", st["text"])
            vals = [
                l.opening_qty, l.opening_value,
                l.received_qty, l.received_value,
                l.transfer_in_qty, l.transfer_in_value,
                l.transfer_out_qty, l.transfer_out_value,
                l.sold_qty, l.sold_value,
                l.adjustment_qty, l.adjustment_value,
                l.closing_qty, l.closing_value,
            ]
            for idx, v in enumerate(vals):
                sheet.write_number(row, 3 + idx, v, st["qty"] if idx % 2 == 0 else st["money"])
                totals[idx] += v

        row += 1
        sheet.write(row, 0, "TOTAL", st["total_lbl"])
        sheet.write(row, 1, "", st["total_lbl"])
        sheet.write(row, 2, "", st["total_lbl"])
        for idx, t in enumerate(totals):
            sheet.write_number(row, 3 + idx, t, st["total_num"])

        sheet.set_column(0, 0, 20)
        sheet.set_column(1, 1, 12)
        sheet.set_column(2, 2, 28)
        sheet.set_column(3, 16, 15)

    def _write_receipts_sheet(self, workbook, st, wiz):
        sheet = workbook.add_worksheet("Stock Receipts")
        self._write_title(sheet, st, "Stock Receipts Detail (From Vendor)", wiz)
        headers = ["Date", "Receipt #", "PO / Source", "From Vendor", "To Warehouse", "Item Code", "Product", "Qty", "Unit Cost", "Total Value"]
        row = 3
        for col, h in enumerate(headers):
            sheet.write(row, col, h, st["header"])
        tot_qty = tot_val = 0.0
        for l in wiz.receipt_line_ids:
            row += 1
            sheet.write(row, 0, str(l.date or ""), st["date"])
            sheet.write(row, 1, l.picking_id.name or "", st["text"])
            sheet.write(row, 2, l.origin or "", st["text"])
            sheet.write(row, 3, l.partner_id.name or "", st["text"])
            sheet.write(row, 4, l.warehouse_id.name or "", st["text"])
            sheet.write(row, 5, l.default_code or "", st["text"])
            sheet.write(row, 6, l.product_id.display_name or "", st["text"])
            sheet.write_number(row, 7, l.qty, st["qty"])
            sheet.write_number(row, 8, l.unit_cost, st["money"])
            sheet.write_number(row, 9, l.total_value, st["money"])
            tot_qty += l.qty
            tot_val += l.total_value
        row += 1
        for col in range(7):
            sheet.write(row, col, "TOTAL" if col == 0 else "", st["total_lbl"])
        sheet.write_number(row, 7, tot_qty, st["total_num"])
        sheet.write(row, 8, "", st["total_lbl"])
        sheet.write_number(row, 9, tot_val, st["total_num"])
        sheet.set_column(0, 6, 18)
        sheet.set_column(7, 9, 14)

    def _write_transfers_sheet(self, workbook, st, wiz):
        sheet = workbook.add_worksheet("Stock Transfers")
        self._write_title(sheet, st, "Stock Transfers Detail (From Warehouse -> To Branch)", wiz)
        headers = ["Date", "Transfer #", "Source", "From Warehouse", "From Location", "To Branch / Warehouse", "To Location", "Item Code", "Product", "Qty", "Unit Cost", "Total Value"]
        row = 3
        for col, h in enumerate(headers):
            sheet.write(row, col, h, st["header"])
        tot_qty = tot_val = 0.0
        for l in wiz.transfer_line_ids:
            row += 1
            sheet.write(row, 0, str(l.date or ""), st["date"])
            sheet.write(row, 1, l.picking_id.name or "", st["text"])
            sheet.write(row, 2, l.origin or "", st["text"])
            sheet.write(row, 3, l.from_warehouse_id.name or "", st["text"])
            sheet.write(row, 4, l.from_location_name or "", st["text"])
            sheet.write(row, 5, l.to_warehouse_id.name or "", st["text"])
            sheet.write(row, 6, l.to_location_name or "", st["text"])
            sheet.write(row, 7, l.default_code or "", st["text"])
            sheet.write(row, 8, l.product_id.display_name or "", st["text"])
            sheet.write_number(row, 9, l.qty, st["qty"])
            sheet.write_number(row, 10, l.unit_cost, st["money"])
            sheet.write_number(row, 11, l.total_value, st["money"])
            tot_qty += l.qty
            tot_val += l.total_value
        row += 1
        for col in range(9):
            sheet.write(row, col, "TOTAL" if col == 0 else "", st["total_lbl"])
        sheet.write_number(row, 9, tot_qty, st["total_num"])
        sheet.write(row, 10, "", st["total_lbl"])
        sheet.write_number(row, 11, tot_val, st["total_num"])
        sheet.set_column(0, 8, 18)
        sheet.set_column(9, 11, 14)

    def _write_sales_vat_sheet(self, workbook, st, wiz):
        sheet = workbook.add_worksheet("Branch Sales & VAT")
        self._write_title(sheet, st, "Branch Sales & VAT Summary and Detail", wiz)

        # Summary by Branch table at top
        summary = defaultdict(lambda: {"qty": 0.0, "untaxed": 0.0, "vat": 0.0, "total": 0.0})
        for l in wiz.sales_line_ids:
            b = summary[l.branch_name or "Other"]
            b["qty"] += l.qty
            b["untaxed"] += l.untaxed_amount
            b["vat"] += l.vat_amount
            b["total"] += l.total_amount

        row = 3
        for col, h in enumerate(["Branch / Department", "Total Qty", "Untaxed Sales", "VAT 15%", "Total Incl. VAT"]):
            sheet.write(row, col, h, st["header"])
        s_qty = s_untax = s_vat = s_tot = 0.0
        for bname, vals in sorted(summary.items()):
            row += 1
            sheet.write(row, 0, bname, st["text"])
            sheet.write_number(row, 1, vals["qty"], st["qty"])
            sheet.write_number(row, 2, vals["untaxed"], st["money"])
            sheet.write_number(row, 3, vals["vat"], st["money"])
            sheet.write_number(row, 4, vals["total"], st["money"])
            s_qty += vals["qty"]
            s_untax += vals["untaxed"]
            s_vat += vals["vat"]
            s_tot += vals["total"]
        row += 1
        sheet.write(row, 0, "TOTAL", st["total_lbl"])
        sheet.write_number(row, 1, s_qty, st["total_num"])
        sheet.write_number(row, 2, s_untax, st["total_num"])
        sheet.write_number(row, 3, s_vat, st["total_num"])
        sheet.write_number(row, 4, s_tot, st["total_num"])

        # Detailed Invoice Line table below
        row += 3
        det_headers = ["Date", "Invoice #", "Branch / Dept", "Salesperson", "Customer", "Sales Account", "Item Code", "Product", "Qty", "Untaxed", "VAT 15%", "Total"]
        for col, h in enumerate(det_headers):
            sheet.write(row, col, h, st["header"])
        for l in wiz.sales_line_ids:
            row += 1
            sheet.write(row, 0, str(l.date or ""), st["date"])
            sheet.write(row, 1, l.move_id.name or "", st["text"])
            sheet.write(row, 2, l.branch_name or "", st["text"])
            sheet.write(row, 3, l.salesperson_id.name or "", st["text"])
            sheet.write(row, 4, l.partner_id.name or "", st["text"])
            sheet.write(row, 5, l.account_id.display_name or "", st["text"])
            sheet.write(row, 6, l.default_code or "", st["text"])
            sheet.write(row, 7, l.product_id.display_name or "", st["text"])
            sheet.write_number(row, 8, l.qty, st["qty"])
            sheet.write_number(row, 9, l.untaxed_amount, st["money"])
            sheet.write_number(row, 10, l.vat_amount, st["money"])
            sheet.write_number(row, 11, l.total_amount, st["money"])

        sheet.set_column(0, 7, 18)
        sheet.set_column(8, 11, 14)

    def generate_xlsx_report(self, workbook, data, wizards):
        st = self._styles(workbook)
        for wiz in wizards:
            if wiz.report_type in ("stock_summary", "combined"):
                self._write_stock_sheet(workbook, st, wiz)
            if wiz.report_type in ("stock_receipts", "combined"):
                self._write_receipts_sheet(workbook, st, wiz)
            if wiz.report_type in ("stock_transfers", "combined"):
                self._write_transfers_sheet(workbook, st, wiz)
            if wiz.report_type in ("sales_vat", "combined"):
                self._write_sales_vat_sheet(workbook, st, wiz)
