import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import format_amount


_ARABIC_NORM_TRANS = str.maketrans({
    "أ": "ا",
    "إ": "ا",
    "آ": "ا",
    "ٱ": "ا",
    "ؤ": "و",
    "ئ": "ي",
    "ى": "ي",
    "ة": "ه",
})
_ARABIC_DIACRITICS_RE = re.compile(r"[\u064b-\u065f\u0670\u0640]")
_NON_WORD_RE = re.compile(r"[^\w\u0600-\u06FF]+", re.UNICODE)


def _normalize_product_text(text):
    if not text:
        return ""
    cleaned = _ARABIC_DIACRITICS_RE.sub("", text).translate(_ARABIC_NORM_TRANS).lower()
    cleaned = _NON_WORD_RE.sub(" ", cleaned)
    return " ".join(cleaned.split())


def _is_code_used(env, code, check_barcode=True):
    prod_model = env["product.product"].sudo().with_context(active_test=False)
    tmpl_model = env["product.template"].sudo().with_context(active_test=False)
    if prod_model.search_count([("default_code", "=", code)], limit=1) or tmpl_model.search_count(
        [("default_code", "=", code)], limit=1
    ):
        return True
    if check_barcode and prod_model.search_count([("barcode", "=", code)], limit=1):
        return True
    return False


def _next_available_product_code(env):
    """Return the next unused product code from the sa.product.default.code sequence."""
    seq = env["ir.sequence"].sudo()
    for _attempt in range(100):
        code = seq.next_by_code("sa.product.default.code")
        if not code:
            return False
        if not _is_code_used(env, code, check_barcode=True):
            return code
    return seq.next_by_code("sa.product.default.code")


def _resolve_auto_barcode(env, preferred_code=False):
    """Return preferred_code if unused as a product barcode, else next sequence code."""
    prod_model = env["product.product"].sudo().with_context(active_test=False)
    if preferred_code and not prod_model.search_count([("barcode", "=", preferred_code)], limit=1):
        return preferred_code
    return _next_available_product_code(env)


def _find_duplicate_products(env, name=False, default_code=False, barcode=False, exclude_tmpl_ids=()):
    """Return list of (tmpl, reasons) matching exact normalized name, code, or barcode."""
    tmpl_model = env["product.template"].sudo().with_context(active_test=False)
    prod_model = env["product.product"].sudo().with_context(active_test=False)
    excl = list(exclude_tmpl_ids or ())
    conflicts = {}

    def _add(tmpl, reason):
        if not tmpl or tmpl.id in excl:
            return
        entry = conflicts.setdefault(tmpl.id, [tmpl, []])
        if reason not in entry[1]:
            entry[1].append(reason)

    norm_name = _normalize_product_text(name)
    if norm_name:
        tokens = [t for t in norm_name.split() if len(t) >= 2]
        active_langs = env["res.lang"].sudo().search([("active", "=", True)]).mapped("code") or [env.lang or "en_US"]
        base_domain = [("id", "not in", excl)] if excl else []
        ascii_tokens = [t for t in tokens if t.isascii()]
        candidates = tmpl_model
        if ascii_tokens:
            longest = max(ascii_tokens, key=len)
            for lc in active_langs:
                candidates |= tmpl_model.with_context(lang=lc).search(base_domain + [("name", "ilike", longest)])
        else:
            candidates |= tmpl_model.search(base_domain)
        for cand in candidates:
            if any(_normalize_product_text(cand.with_context(lang=lc).name) == norm_name for lc in active_langs):
                _add(cand, _("Same Name"))

    raw_code = (default_code or "").strip()
    if raw_code:
        for t in tmpl_model.search([("default_code", "=ilike", raw_code), ("id", "not in", excl)]):
            _add(t, _("Same Product Code"))
        for p in prod_model.search([("default_code", "=ilike", raw_code), ("product_tmpl_id", "not in", excl)]):
            _add(p.product_tmpl_id, _("Same Product Code"))

    raw_bc = (barcode or "").strip()
    if raw_bc:
        for p in prod_model.search([("barcode", "=", raw_bc), ("product_tmpl_id", "not in", excl)]):
            _add(p.product_tmpl_id, _("Same Barcode"))

    return list(conflicts.values())


def _format_duplicate_product_error(env, label, matches):
    lines = []
    for tmpl, reasons in matches[:8]:
        code_part = f"[{tmpl.default_code}] " if tmpl.default_code else ""
        uom_name = tmpl.uom_id.name if tmpl.uom_id else ""
        arch_tag = _(" [Archived]") if not tmpl.active else ""
        reason_str = ", ".join(reasons)
        lines.append(
            f"- {code_part}{tmpl.name}{arch_tag} ({reason_str}) | "
            f"Unit: {uom_name or '-'} | On Hand: {tmpl.qty_available or 0.0:.2f} | "
            f"Cost: {tmpl.standard_price or 0.0:.2f} | Price: {tmpl.list_price or 0.0:.2f}"
        )
    return _(
        "Duplicate Product!\n\n"
        "Cannot save '%(item)s' because an existing item matches:\n%(matches)s\n\n"
        "Please open the existing item or enter a unique Name, Product Code, or Barcode.",
        item=label or "",
        matches="\n".join(lines),
    )


class ProductTemplate(models.Model):
    _inherit = "product.template"

    is_storable = fields.Boolean(
        default=lambda self: self.env.context.get("default_type", "consu") == "consu",
    )
    purchase_tax_string = fields.Char(compute="_compute_purchase_tax_string")

    @api.depends("supplier_taxes_id", "standard_price")
    @api.depends_context("company")
    def _compute_purchase_tax_string(self):
        for record in self:
            record.purchase_tax_string = record._construct_purchase_tax_string(
                record.standard_price,
                currency=record.cost_currency_id or record.currency_id,
                product=record,
            )

    def _construct_purchase_tax_string(self, cost, currency=None, product=None):
        currency = currency or self.cost_currency_id or self.currency_id
        product = product or self
        res = self.supplier_taxes_id._filter_taxes_by_company(self.env.company).compute_all(
            cost, product=product, partner=self.env["res.partner"]
        )
        joined = []
        included = res["total_included"]
        if currency.compare_amounts(included, cost):
            joined.append(_("%(amount)s Incl. Taxes", amount=format_amount(self.env, included, currency)))
        excluded = res["total_excluded"]
        if currency.compare_amounts(excluded, cost):
            joined.append(_("%(amount)s Excl. Taxes", amount=format_amount(self.env, excluded, currency)))
        return f"(= {', '.join(joined)})" if joined else " "

    @api.model
    def sa_search_similar_products(self, query="", exclude_tmpl_id=False, default_code="", barcode="", limit=8):
        """Return existing products matching entered name, code, or barcode for live duplicate checks."""
        raw_q = (query or "").strip()
        raw_code = (default_code or "").strip()
        raw_barcode = (barcode or "").strip()
        norm_q = _normalize_product_text(raw_q)
        tokens = [t for t in norm_q.split() if len(t) >= 2]
        # Preserve unique tokens in order (cap at 6 for bounded OR domain)
        seen = set()
        tokens = [t for t in tokens if not (t in seen or seen.add(t))][:6]

        if not norm_q and not raw_code and not raw_barcode:
            return []
        if len(raw_q) < 2 and not raw_code and not raw_barcode:
            return []

        exact_or_clauses = []
        if len(raw_q) >= 2:
            exact_or_clauses.append([("name", "ilike", raw_q)])
        if raw_code:
            exact_or_clauses.append([("default_code", "=ilike", raw_code)])
            exact_or_clauses.append([("barcode", "=", raw_code)])
        if raw_barcode:
            exact_or_clauses.append([("barcode", "=", raw_barcode)])
            exact_or_clauses.append([("default_code", "=ilike", raw_barcode)])

        or_clauses = list(exact_or_clauses)
        for tok in tokens:
            or_clauses.append([("name", "ilike", tok)])
            or_clauses.append([("default_code", "ilike", tok)])
            or_clauses.append([("barcode", "ilike", tok)])

        if not or_clauses:
            return []

        def _combine_or(clauses):
            dom = []
            for _ in range(len(clauses) - 1):
                dom.append("|")
            for c in clauses:
                dom.extend(c)
            if exclude_tmpl_id:
                dom = ["&", ("id", "!=", int(exclude_tmpl_id))] + dom
            return dom

        active_langs = self.env["res.lang"].sudo().search([("active", "=", True)]).mapped("code") or [
            self.env.lang or "en_US"
        ]
        candidates = self.env["product.template"]
        if exact_or_clauses:
            for lc in active_langs:
                candidates |= self.with_context(active_test=False, lang=lc).search(_combine_or(exact_or_clauses), limit=40)

        for lc in active_langs:
            candidates |= self.with_context(active_test=False, lang=lc).search(_combine_or(or_clauses), limit=80)

        # Also catch Arabic Alef/Teh-Marbuta variations missed by SQL ilike when query is >= 3 chars
        if len(norm_q) >= 3 and len(candidates) < 20:
            extra_domain = [("id", "!=", int(exclude_tmpl_id))] if exclude_tmpl_id else []
            extra_pool = self.with_context(active_test=False).search(extra_domain, limit=250)
            candidates |= extra_pool

        meaningful_tokens = [t for t in tokens if len(t) >= 2]
        min_hits = 1 if len(meaningful_tokens) <= 2 else max(2, len(meaningful_tokens) // 2)

        scored = []
        for tmpl in candidates:
            t_code = (tmpl.default_code or "").strip()
            t_bc = (tmpl.barcode or "").strip()

            code_match = bool(
                (raw_code and (t_code.lower() == raw_code.lower() or t_bc.lower() == raw_code.lower()))
                or (raw_barcode and (t_bc.lower() == raw_barcode.lower() or t_code.lower() == raw_barcode.lower()))
            )

            best_score = 0
            best_match_type = None
            for lc in active_langs:
                norm_name = _normalize_product_text(tmpl.with_context(lang=lc).name)
                exact_name = bool(norm_q and norm_name == norm_q)
                haystack = f"{norm_name} {t_code.lower()} {t_bc.lower()}"
                hits = sum(1 for tok in meaningful_tokens if tok in haystack)

                cand_type = None
                cand_score = 0
                if exact_name:
                    cand_type = "exact"
                    cand_score = 100
                elif code_match:
                    cand_type = "code"
                    cand_score = 95
                elif norm_q and len(norm_q) >= 2 and norm_q in norm_name:
                    cand_type = "high" if len(meaningful_tokens) >= 2 else "similar"
                    cand_score = 88 if len(meaningful_tokens) >= 2 else 72
                elif meaningful_tokens and hits >= min_hits:
                    ratio = hits / len(meaningful_tokens)
                    if hits == len(meaningful_tokens):
                        cand_type = "high"
                        cand_score = 82
                    elif ratio >= 0.5:
                        cand_type = "similar"
                        cand_score = int(45 + ratio * 30)

                if cand_score > best_score:
                    best_score = cand_score
                    best_match_type = cand_type

            if best_match_type:
                scored.append((best_score, tmpl.qty_available or 0.0, tmpl, best_match_type))

        scored.sort(key=lambda item: (-item[0], -item[1], item[2].id))
        company_currency = self.env.company.currency_id
        results = []
        for score, _qty, tmpl, match_type in scored[: int(limit or 8)]:
            results.append({
                "id": tmpl.id,
                "name": tmpl.name,
                "default_code": tmpl.default_code or "",
                "barcode": tmpl.barcode or "",
                "uom_name": tmpl.uom_id.name if tmpl.uom_id else "",
                "qty_available": float(tmpl.qty_available or 0.0),
                "standard_price": float(tmpl.standard_price or 0.0),
                "list_price": float(tmpl.list_price or 0.0),
                "currency_symbol": (tmpl.currency_id or company_currency).symbol or "SAR",
                "active": bool(tmpl.active),
                "match_type": match_type,
                "score": score,
            })
        return results

    @api.constrains("name", "default_code", "barcode")
    def _check_duplicate_product(self):
        for tmpl in self:
            matches = _find_duplicate_products(
                self.env,
                name=tmpl.name,
                default_code=tmpl.default_code,
                barcode=tmpl.barcode,
                exclude_tmpl_ids=[tmpl.id],
            )
            if matches:
                raise ValidationError(_format_duplicate_product_error(self.env, tmpl.name, matches))

    def copy(self, default=None):
        default = dict(default or {})
        default.setdefault("default_code", False)
        default.setdefault("barcode", False)
        return super().copy(default=default)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("type") and vals["type"] != "consu":
                vals["is_storable"] = False
            if not vals.get("attribute_line_ids"):
                if not vals.get("default_code"):
                    code = _next_available_product_code(self.env)
                    if code:
                        vals["default_code"] = code
                if not vals.get("barcode"):
                    bc = _resolve_auto_barcode(self.env, vals.get("default_code"))
                    if bc:
                        vals["barcode"] = bc
            matches = _find_duplicate_products(
                self.env,
                name=vals.get("name"),
                default_code=vals.get("default_code"),
                barcode=vals.get("barcode"),
            )
            if matches:
                raise ValidationError(
                    _format_duplicate_product_error(self.env, vals.get("name") or vals.get("default_code"), matches)
                )
        return super().create(vals_list)


class ProductProduct(models.Model):
    _inherit = "product.product"

    purchase_tax_string = fields.Char(compute="_compute_purchase_tax_string")

    @api.depends("standard_price", "product_tmpl_id", "supplier_taxes_id")
    @api.depends_context("company")
    def _compute_purchase_tax_string(self):
        for record in self:
            record.purchase_tax_string = record.product_tmpl_id._construct_purchase_tax_string(
                record.standard_price,
                currency=record.cost_currency_id or record.currency_id,
                product=record,
            )

    @api.constrains("default_code", "barcode")
    def _check_duplicate_variant_code(self):
        for prod in self:
            matches = _find_duplicate_products(
                self.env,
                default_code=prod.default_code,
                barcode=prod.barcode,
                exclude_tmpl_ids=[prod.product_tmpl_id.id] if prod.product_tmpl_id else [],
            )
            if matches:
                raise ValidationError(
                    _format_duplicate_product_error(self.env, prod.display_name or prod.name, matches)
                )

    def copy(self, default=None):
        default = dict(default or {})
        default.setdefault("default_code", False)
        default.setdefault("barcode", False)
        return super().copy(default=default)

    @api.model_create_multi
    def create(self, vals_list):
        tmpl_model = self.env["product.template"].sudo()
        for vals in vals_list:
            if vals.get("type") and vals["type"] != "consu":
                vals["is_storable"] = False
            if not vals.get("default_code"):
                tmpl_id = vals.get("product_tmpl_id")
                tmpl = tmpl_model.browse(tmpl_id) if tmpl_id else tmpl_model
                if not (tmpl.exists() and tmpl.default_code):
                    code = _next_available_product_code(self.env)
                    if code:
                        vals["default_code"] = code
            if not vals.get("barcode"):
                tmpl_id = vals.get("product_tmpl_id")
                tmpl = tmpl_model.browse(tmpl_id) if tmpl_id else tmpl_model
                # Skip overwriting single-variant template's own auto-barcode
                if not (tmpl.exists() and len(tmpl.product_variant_ids) <= 1 and tmpl.barcode):
                    bc = _resolve_auto_barcode(self.env, vals.get("default_code"))
                    if bc:
                        vals["barcode"] = bc
            tmpl_id = vals.get("product_tmpl_id")
            excl_ids = [tmpl_id] if tmpl_id else []
            matches = _find_duplicate_products(
                self.env,
                name=vals.get("name"),
                default_code=vals.get("default_code"),
                barcode=vals.get("barcode"),
                exclude_tmpl_ids=excl_ids,
            )
            if matches:
                raise ValidationError(
                    _format_duplicate_product_error(
                        self.env, vals.get("name") or vals.get("default_code") or vals.get("barcode"), matches
                    )
                )
        return super().create(vals_list)
