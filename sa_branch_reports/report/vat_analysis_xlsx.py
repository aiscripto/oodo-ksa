from odoo import models


class SaVatAnalysisXlsx(models.AbstractModel):
    _name = "report.sa_branch_reports.vat_analysis_xlsx"
    _inherit = "report.report_xlsx.abstract"
    _description = "VAT Analysis (Sales vs Purchase) XLSX"

    def generate_xlsx_report(self, workbook, data, wizards):
        title_fmt = workbook.add_format({"bold": True, "font_size": 13, "font_color": "#1E293B"})
        sub_fmt = workbook.add_format({"italic": True, "font_size": 10, "font_color": "#475569"})
        hdr_fmt = workbook.add_format({"bold": True, "bg_color": "#1E3A5F", "font_color": "#FFFFFF", "border": 1, "align": "center", "valign": "vcenter", "text_wrap": True})
        txt_fmt = workbook.add_format({"border": 1, "valign": "vcenter"})
        date_fmt = workbook.add_format({"border": 1, "num_format": "yyyy-mm-dd", "valign": "vcenter"})
        money_fmt = workbook.add_format({"border": 1, "num_format": "#,##0.00", "valign": "vcenter"})
        tot_lbl = workbook.add_format({"bold": True, "bg_color": "#E2E8F0", "border": 1})
        tot_num = workbook.add_format({"bold": True, "bg_color": "#E2E8F0", "border": 1, "num_format": "#,##0.00"})

        for wiz in wizards:
            # Sheet 1: Executive Summary & Date-Wise VAT
            s1 = workbook.add_worksheet("Date-Wise VAT")
            s1.write(0, 0, "VAT Analysis Report — Sales VAT (Payable) vs Purchase VAT (Receivable)", title_fmt)
            s1.write(1, 0, f"Company: {wiz.company_id.name} | Period: {wiz.date_from} to {wiz.date_to} | Currency: {wiz.company_id.currency_id.name}", sub_fmt)

            # Summary KPIs
            s1.write(3, 0, "Summary Metric", hdr_fmt)
            s1.write(3, 1, f"Amount ({wiz.company_id.currency_id.name})", hdr_fmt)
            kpis = [
                ("Total Sales Taxable Base", wiz.total_sales_base),
                ("Total VAT on Sales (Output / Payable)", wiz.total_sales_vat),
                ("Total Purchase Taxable Base", wiz.total_purchase_base),
                ("Total VAT on Purchase (Input / Receivable)", wiz.total_purchase_vat),
                ("Net VAT Payable / (Receivable)", wiz.net_vat_payable),
            ]
            for i, (lbl, val) in enumerate(kpis):
                r = 4 + i
                s1.write(r, 0, lbl, tot_lbl if i == 4 else txt_fmt)
                s1.write_number(r, 1, val, tot_num if i == 4 else money_fmt)

            # Date-wise table
            row = 11
            headers = [
                "Date", "Docs", "Sales Taxable Base", "Sales VAT (Payable)",
                "Purchase Taxable Base", "Purchase VAT (Receivable)",
                "Net VAT Payable / (Receivable)", "Running Net VAT",
            ]
            for c, h in enumerate(headers):
                s1.write(row, c, h, hdr_fmt)
            s1.set_row(row, 28)

            for l in wiz.date_line_ids:
                row += 1
                s1.write(row, 0, str(l.date or ""), date_fmt)
                s1.write_number(row, 1, l.doc_count, txt_fmt)
                s1.write_number(row, 2, l.sales_base, money_fmt)
                s1.write_number(row, 3, l.sales_vat, money_fmt)
                s1.write_number(row, 4, l.purchase_base, money_fmt)
                s1.write_number(row, 5, l.purchase_vat, money_fmt)
                s1.write_number(row, 6, l.net_vat, money_fmt)
                s1.write_number(row, 7, l.cumulative_net_vat, money_fmt)

            row += 1
            s1.write(row, 0, "TOTAL", tot_lbl)
            s1.write(row, 1, "", tot_lbl)
            s1.write_number(row, 2, wiz.total_sales_base, tot_num)
            s1.write_number(row, 3, wiz.total_sales_vat, tot_num)
            s1.write_number(row, 4, wiz.total_purchase_base, tot_num)
            s1.write_number(row, 5, wiz.total_purchase_vat, tot_num)
            s1.write_number(row, 6, wiz.net_vat_payable, tot_num)
            s1.write_number(row, 7, wiz.net_vat_payable, tot_num)

            s1.set_column(0, 0, 38)
            s1.set_column(1, 7, 18)

            # Sheet 2: Detailed Transactions
            s2 = workbook.add_worksheet("VAT Transactions")
            s2.write(0, 0, "Detailed VAT Transactions (Invoices, Credit Notes & Vendor Bills)", title_fmt)
            s2.write(1, 0, f"Company: {wiz.company_id.name} | Period: {wiz.date_from} to {wiz.date_to}", sub_fmt)
            det_headers = [
                "Date", "Document #", "Type", "Branch / Dept", "Partner", "Tax", "VAT GL Account",
                "Taxable Base", "Sales VAT (Payable)", "Purchase VAT (Receivable)", "Net VAT",
            ]
            r2 = 3
            for c, h in enumerate(det_headers):
                s2.write(r2, c, h, hdr_fmt)
            for l in wiz.detail_line_ids:
                r2 += 1
                s2.write(r2, 0, str(l.date or ""), date_fmt)
                s2.write(r2, 1, l.move_id.name or "", txt_fmt)
                s2.write(r2, 2, dict(l._fields["move_type"].selection).get(l.move_type, ""), txt_fmt)
                s2.write(r2, 3, l.branch_name or "", txt_fmt)
                s2.write(r2, 4, l.partner_id.name or "", txt_fmt)
                s2.write(r2, 5, l.tax_id.name or "", txt_fmt)
                s2.write(r2, 6, l.account_id.display_name or "", txt_fmt)
                s2.write_number(r2, 7, l.tax_base_amount, money_fmt)
                s2.write_number(r2, 8, l.sales_vat, money_fmt)
                s2.write_number(r2, 9, l.purchase_vat, money_fmt)
                s2.write_number(r2, 10, l.net_vat, money_fmt)
            r2 += 1
            for c in range(8):
                s2.write(r2, c, "TOTAL" if c == 0 else "", tot_lbl)
            s2.write_number(r2, 8, wiz.total_sales_vat, tot_num)
            s2.write_number(r2, 9, wiz.total_purchase_vat, tot_num)
            s2.write_number(r2, 10, wiz.net_vat_payable, tot_num)
            s2.set_column(0, 6, 18)
            s2.set_column(7, 10, 16)
