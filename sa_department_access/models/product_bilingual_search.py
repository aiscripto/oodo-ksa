import re

from odoo import api, models
from odoo.osv import expression

_ARABIC_MAP_SRC = "أإآٱؤئىة"
_ARABIC_MAP_DST = "ااااوييه"
_ARABIC_STRIP_CHARS = "\u0640\u064b\u064c\u064d\u064e\u064f\u0650\u0651\u0652\u0653\u0654\u0655\u0670"
_SQL_TRANSLATE_SRC = _ARABIC_MAP_SRC + _ARABIC_STRIP_CHARS
_SQL_TRANSLATE_DST = _ARABIC_MAP_DST

_ARABIC_NORM_TRANS = str.maketrans(_ARABIC_MAP_SRC, _ARABIC_MAP_DST)
_ARABIC_STRIP_RE = re.compile(f"[{_ARABIC_STRIP_CHARS}]")
_BILINGUAL_OPERATORS = ("ilike", "like", "=ilike", "=like")


def _normalize_search_text(value):
    cleaned = _ARABIC_STRIP_RE.sub("", value or "")
    return cleaned.translate(_ARABIC_NORM_TRANS).lower()


def _find_template_ids_all_langs(env, operator, value):
    """Return product.template IDs whose name matches value in any stored language (AR/EN/etc.)."""
    raw = (value or "").strip()
    if not raw:
        return []
    norm_val = _normalize_search_text(raw)
    if not norm_val:
        return []

    if operator in ("ilike", "like"):
        pattern = f"%{norm_val}%"
    else:
        pattern = norm_val

    sql_op = "ILIKE" if operator in ("ilike", "=ilike") else "LIKE"
    sql = f"""
        SELECT pt.id
        FROM product_template pt
        WHERE pt.name IS NOT NULL
          AND EXISTS (
              SELECT 1
              FROM jsonb_each_text(pt.name) AS kv(k, v)
              WHERE translate(lower(kv.v), %s, %s) {sql_op} %s
          )
    """
    env["product.template"].flush_model(["name"])
    env.cr.execute(sql, (_SQL_TRANSLATE_SRC, _SQL_TRANSLATE_DST, pattern))
    return [row[0] for row in env.cr.fetchall()]


def _expand_bilingual_name_domain(env, domain, is_variant=False):
    """Expand positive ('name', ilike/like/=ilike/=like, str) leaves to match AR & EN names."""
    if not domain or env.context.get("sa_skip_bilingual_search"):
        return domain

    expanded = []
    changed = False
    id_field = "product_tmpl_id" if is_variant else "id"

    for token in domain:
        if (
            isinstance(token, (tuple, list))
            and len(token) == 3
            and token[0] == "name"
            and token[1] in _BILINGUAL_OPERATORS
            and isinstance(token[2], str)
            and token[2].strip()
        ):
            matched_ids = _find_template_ids_all_langs(env, token[1], token[2])
            if matched_ids:
                expanded.extend(["|", token, (id_field, "in", matched_ids)])
                changed = True
                continue
        expanded.append(token)

    return expanded if changed else domain


class ProductTemplateBilingualSearch(models.Model):
    _inherit = "product.template"

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None):
        domain = _expand_bilingual_name_domain(self.env, domain, is_variant=False)
        return super()._search(domain, offset=offset, limit=limit, order=order)

    @api.model
    def _search_display_name(self, operator, value):
        domain = super()._search_display_name(operator, value)
        if operator in _BILINGUAL_OPERATORS and isinstance(value, str) and value.strip():
            matched_ids = _find_template_ids_all_langs(self.env, operator, value)
            if matched_ids:
                return expression.OR([domain, [("id", "in", matched_ids)]])
        return domain


class ProductProductBilingualSearch(models.Model):
    _inherit = "product.product"

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None):
        domain = _expand_bilingual_name_domain(self.env, domain, is_variant=True)
        return super()._search(domain, offset=offset, limit=limit, order=order)

    @api.model
    def _search_display_name(self, operator, value):
        domain = super()._search_display_name(operator, value)
        if operator in _BILINGUAL_OPERATORS and isinstance(value, str) and value.strip():
            matched_ids = _find_template_ids_all_langs(self.env, operator, value)
            if matched_ids:
                return expression.OR([domain, [("product_tmpl_id", "in", matched_ids)]])
        return domain
