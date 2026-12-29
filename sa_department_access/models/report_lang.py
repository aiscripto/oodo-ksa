from odoo import models


def get_selected_print_lang(record):
    """Return the user's selected session/UI language instead of partner_id.lang."""
    lang = record.env.context.get("lang") or record.env.user.lang
    if lang and record.env["res.lang"].sudo().search_count([("code", "=", lang), ("active", "=", True)]):
        return lang
    partner_lang = getattr(record, "partner_id", False) and record.partner_id.lang
    return partner_lang or "en_US"


def get_print_line_description(record, line):
    """Render product description in the active print language, keeping custom notes & discounts."""
    lang = record.env.context.get("lang") or get_selected_print_lang(record)
    raw_name = (line.name or "").strip()
    product = line.product_id
    if not product:
        return raw_name

    # Keep global discount lines verbatim (e.g. "Discount 10%") instead of shrinking to product name
    company = getattr(record, "company_id", False) or record.env.company
    discount_products = tuple(
        p
        for p in (
            getattr(company, "sale_discount_product_id", False),
            getattr(company, "purchase_discount_product_id", False),
        )
        if p
    )
    if product in discount_products:
        return raw_name

    product_t = product.with_context(lang=lang)
    display_name = (product_t.display_name or product_t.name or "").strip()
    if not display_name:
        return raw_name
    if not raw_name:
        return display_name

    lines = raw_name.splitlines()
    first_line = lines[0].strip()
    extra_lines = "\n".join(part for part in lines[1:] if part.strip())

    active_langs = record.env["res.lang"].sudo().search([("active", "=", True)]).mapped("code")
    known_titles = {display_name, (product_t.name or "").strip()}
    for lc in active_langs:
        p_lc = product.with_context(lang=lc)
        lc_disp = (p_lc.display_name or "").strip()
        lc_name = (p_lc.name or "").strip()
        if lc_disp:
            known_titles.add(lc_disp)
        if lc_name:
            known_titles.add(lc_name)
        if p_lc.default_code and lc_name:
            known_titles.add(f"[{p_lc.default_code}] {lc_name}".strip())

    code_prefix = f"[{product.default_code}]" if product.default_code else False
    is_product_snapshot = (first_line in known_titles) or bool(code_prefix and first_line.startswith(code_prefix))
    if is_product_snapshot:
        return f"{display_name}\n{extra_lines}" if extra_lines else display_name
    return raw_name


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _get_selected_print_lang(self):
        return get_selected_print_lang(self)

    def _get_print_line_description(self, line):
        return get_print_line_description(self, line)


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    def _get_selected_print_lang(self):
        return get_selected_print_lang(self)

    def _get_print_line_description(self, line):
        return get_print_line_description(self, line)


class AccountMove(models.Model):
    _inherit = "account.move"

    def _get_selected_print_lang(self):
        return get_selected_print_lang(self)

    def _get_print_line_description(self, line):
        return get_print_line_description(self, line)


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _get_selected_print_lang(self):
        return get_selected_print_lang(self)

    def _get_report_lang(self):
        return get_selected_print_lang(self)
