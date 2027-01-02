import re

from odoo import models

_LEADING_CODE_RE = re.compile(r"^\[([^\]]+)\]\s*(.+)$")
_ARABIC_STRONG_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_LATIN_STRONG_RE = re.compile(r"[A-Za-z]")


def detect_text_direction(text):
    """Return 'rtl' if the first strong letter is Arabic, else 'ltr'."""
    for ch in (text or ""):
        if _ARABIC_STRONG_RE.match(ch):
            return "rtl"
        if _LATIN_STRONG_RE.match(ch):
            return "ltr"
    return "ltr"


def _make_print_parts(name, code="", extra=""):
    return {
        "name": name,
        "code": code,
        "extra": extra,
        "dir": detect_text_direction(name),
        "extra_dir": detect_text_direction(extra),
    }


def get_selected_print_lang(record):
    """Return the user's selected session/UI language instead of partner_id.lang."""
    lang = record.env.context.get("lang") or record.env.user.lang
    if lang and record.env["res.lang"].sudo().search_count([("code", "=", lang), ("active", "=", True)]):
        return lang
    partner_lang = getattr(record, "partner_id", False) and record.partner_id.lang
    return partner_lang or "en_US"


def _strip_leading_code(title, code):
    """Remove a leading '[code] ' prefix from a product display name when present."""
    clean = (title or "").strip()
    if code:
        prefix = f"[{code}]"
        if clean.startswith(prefix):
            return clean[len(prefix) :].strip()
    return clean


def get_print_product_parts(record, product, raw_name="", is_discount=False):
    """Return {'name': str, 'code': str, 'extra': str} in the active print language."""
    lang = record.env.context.get("lang") or get_selected_print_lang(record)
    raw = (raw_name or "").strip()

    if not product:
        m = _LEADING_CODE_RE.match(raw.splitlines()[0].strip()) if raw else None
        if m:
            extra = "\n".join(p for p in raw.splitlines()[1:] if p.strip())
            return _make_print_parts(m.group(2).strip(), m.group(1).strip(), extra)
        return _make_print_parts(raw)

    if is_discount:
        return _make_print_parts(raw)

    product_t = product.with_context(lang=lang)
    code = (product_t.default_code or "").strip()
    display_name = (product_t.display_name or product_t.name or "").strip()
    clean_display = _strip_leading_code(display_name, code) or (product_t.name or "").strip()

    if not display_name:
        return _make_print_parts(raw, code)
    if not raw:
        return _make_print_parts(clean_display, code)

    lines = raw.splitlines()
    first_line = lines[0].strip()
    extra_lines = "\n".join(part for part in lines[1:] if part.strip())

    active_langs = record.env["res.lang"].sudo().search([("active", "=", True)]).mapped("code")
    known_titles = {display_name, clean_display, (product_t.name or "").strip()}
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

    code_prefix = f"[{code}]" if code else False
    is_product_snapshot = (first_line in known_titles) or bool(code_prefix and first_line.startswith(code_prefix))
    if is_product_snapshot:
        return _make_print_parts(clean_display, code, extra_lines)

    m = _LEADING_CODE_RE.match(first_line)
    if m:
        return _make_print_parts(m.group(2).strip(), m.group(1).strip(), extra_lines)
    return _make_print_parts(first_line, code, extra_lines)


def get_print_line_parts(record, line):
    """Return {'name': str, 'code': str, 'extra': str} for a sale/purchase/invoice line."""
    product = line.product_id
    company = getattr(record, "company_id", False) or record.env.company
    discount_products = tuple(
        p
        for p in (
            getattr(company, "sale_discount_product_id", False),
            getattr(company, "purchase_discount_product_id", False),
        )
        if p
    )
    return get_print_product_parts(
        record,
        product,
        raw_name=line.name or "",
        is_discount=bool(product and product in discount_products),
    )


def get_print_line_description(record, line):
    """Return full single-string description in active print language (API compatibility)."""
    parts = get_print_line_parts(record, line)
    head = f"[{parts['code']}] {parts['name']}".strip() if parts["code"] else parts["name"]
    return f"{head}\n{parts['extra']}" if parts["extra"] else head


class PrintLangReportMixin(models.AbstractModel):
    _name = "sa.print.lang.mixin"
    _description = "Selected Print Language & Line Formatting Helpers"


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _get_selected_print_lang(self):
        return get_selected_print_lang(self)

    def _get_print_line_parts(self, line):
        return get_print_line_parts(self, line)

    def _get_print_line_description(self, line):
        return get_print_line_description(self, line)


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    def _get_selected_print_lang(self):
        return get_selected_print_lang(self)

    def _get_print_line_parts(self, line):
        return get_print_line_parts(self, line)

    def _get_print_line_description(self, line):
        return get_print_line_description(self, line)


class AccountMove(models.Model):
    _inherit = "account.move"

    def _get_selected_print_lang(self):
        return get_selected_print_lang(self)

    def _get_print_line_parts(self, line):
        return get_print_line_parts(self, line)

    def _get_print_line_description(self, line):
        return get_print_line_description(self, line)

    def _get_text_direction(self, text):
        return detect_text_direction(text)


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _get_selected_print_lang(self):
        return get_selected_print_lang(self)

    def _get_report_lang(self):
        return get_selected_print_lang(self)

    def _get_print_product_parts(self, product, raw_name=""):
        return get_print_product_parts(self, product, raw_name=raw_name)
