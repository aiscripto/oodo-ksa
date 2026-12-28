import logging
import re

import requests

from odoo import _, api, models

_logger = logging.getLogger(__name__)

_ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_LATIN_CHAR_RE = re.compile(r"[A-Za-z]")
_CODE_OR_ABBR_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9*./#_-]*")
_AR_UNIT_EQUIVALENTS = {
    "PCS": ("قطعة", "قطع", "حبة", "حبات", "بالقطعة"),
    "PC": ("قطعة", "قطع", "حبة", "بالقطعة"),
    "YRD": ("ياردة", "يارد", "ياردات"),
    "YD": ("ياردة", "يارد", "ياردات"),
    "YDS": ("ياردة", "يارد", "ياردات"),
    "MM": ("مم", "ملم", "مليمتر", "مل"),
    "CM": ("سم", "سنتيمتر"),
    "M": ("متر", "أمتار"),
    "MTR": ("متر", "أمتار"),
    "KG": ("كجم", "كيلو", "كيلوجرام"),
    "GM": ("جم", "جرام"),
    "LTR": ("لتر", "لترات"),
    "PKT": ("باكت", "كيس", "أكياس", "عبوة"),
    "CTN": ("كرتون", "كرتونة", "كراتين"),
    "BOX": ("صندوق", "علبة", "صناديق"),
}


def _preserve_untranslated_tokens(source_text, translated, dst_iso):
    """Keep dropped uppercase abbreviations/codes (e.g. PCS, YRD, ASA, SKU codes) verbatim."""
    if not translated:
        return source_text
    result = translated.strip()
    upper_result = result.upper()
    preserved = []
    seen = set()

    for match in _CODE_OR_ABBR_TOKEN_RE.finditer(source_text or ""):
        tok = match.group(0)
        letters = "".join(ch for ch in tok if ch.isalpha())
        has_digits = any(ch.isdigit() for ch in tok)
        if not letters:
            continue
        is_abbr = len(letters) >= 2 and letters.isupper()
        is_alnum_code = has_digits and bool(letters)
        if not (is_abbr or is_alnum_code):
            continue

        tok_upper = tok.upper()
        if tok_upper in seen or tok_upper in upper_result:
            continue
        if dst_iso == "ar" and any(eq in result for eq in _AR_UNIT_EQUIVALENTS.get(tok_upper, ())):
            continue
        seen.add(tok_upper)
        preserved.append(tok)

    if preserved:
        return f"{result} {' '.join(preserved)}"
    return result


def _detect_text_lang_pair(env, text):
    """Return (src_iso, dst_iso, src_odoo_code, dst_odoo_code) or None if untranslatable."""
    if not text or not isinstance(text, str):
        return None
    stripped = text.strip()
    if not stripped:
        return None

    has_ar = bool(_ARABIC_CHAR_RE.search(stripped))
    has_en = bool(_LATIN_CHAR_RE.search(stripped))
    if not has_ar and not has_en:
        return None

    active_codes = env["res.lang"].sudo().search([("active", "=", True)]).mapped("code")
    en_code = next((c for c in active_codes if c.startswith("en")), False)
    ar_code = next((c for c in active_codes if c.startswith("ar")), False)
    if not en_code or not ar_code:
        return None

    # Prefer Arabic as source when text contains Arabic script (or primarily Arabic);
    # otherwise treat Latin text as English -> translate to Arabic.
    ar_count = len(_ARABIC_CHAR_RE.findall(stripped))
    en_count = len(_LATIN_CHAR_RE.findall(stripped))
    if has_ar and ar_count >= en_count:
        return ("ar", "en", ar_code, en_code)
    return ("en", "ar", en_code, ar_code)


def _translate_via_mymemory(text, src_iso, dst_iso, email=False, timeout=4):
    params = {"q": text, "langpair": f"{src_iso}|{dst_iso}"}
    if email:
        params["de"] = email
    resp = requests.get(
        "https://api.mymemory.translated.net/get",
        params=params,
        headers={"User-Agent": "OdooProductAutoTranslate/1.0"},
        timeout=timeout,
    )
    if resp.status_code != 200:
        return ""
    data = resp.json() or {}
    if data.get("responseStatus") != 200 or data.get("quotaFinished"):
        return ""
    translated = ((data.get("responseData") or {}).get("translatedText") or "").strip()
    if not translated or translated.upper().startswith("MYMEMORY WARNING"):
        return ""
    return translated


def _translate_via_google_gtx(text, src_iso, dst_iso, timeout=4):
    resp = requests.get(
        "https://translate.googleapis.com/translate_a/single",
        params={"client": "gtx", "sl": src_iso, "tl": dst_iso, "dt": "t", "q": text},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=timeout,
    )
    if resp.status_code != 200:
        return ""
    payload = resp.json()
    if not payload or not payload[0]:
        return ""
    return "".join(seg[0] for seg in payload[0] if seg and seg[0]).strip()


def _translate_via_google_cloud(text, src_iso, dst_iso, api_key, timeout=5):
    resp = requests.post(
        "https://translation.googleapis.com/language/translate/v2",
        params={"key": api_key},
        json={"q": text, "source": src_iso, "target": dst_iso, "format": "text"},
        timeout=timeout,
    )
    if resp.status_code != 200:
        return ""
    translations = ((resp.json() or {}).get("data") or {}).get("translations") or []
    return (translations[0].get("translatedText") or "").strip() if translations else ""


def _translate_via_openai(text, src_iso, dst_iso, api_key, timeout=8):
    target_name = "Arabic" if dst_iso == "ar" else "English"
    source_name = "Arabic" if src_iso == "ar" else "English"
    resp = requests.post(
        "https://api.openai.com/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": "gpt-4o-mini",
            "temperature": 0.1,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        f"Translate the following ERP product item name from {source_name} to {target_name}. "
                        "Keep numbers, dimensions, units, SKU codes, and brand symbols intact. "
                        "Return ONLY the translated product name, with no quotes or explanation."
                    ),
                },
                {"role": "user", "content": text},
            ],
        },
        timeout=timeout,
    )
    if resp.status_code != 200:
        return ""
    choices = (resp.json() or {}).get("choices") or []
    if not choices:
        return ""
    return ((choices[0].get("message") or {}).get("content") or "").strip()


def _translate_product_text(env, text, src_iso, dst_iso):
    """Translate text using configured provider with graceful fallback."""
    icp = env["ir.config_parameter"].sudo()
    provider = (icp.get_param("sa_department_access.translate_provider") or "auto").strip().lower()
    if provider == "disabled":
        return ""

    openai_key = (icp.get_param("sa_department_access.openai_api_key") or "").strip()
    google_key = (icp.get_param("sa_department_access.google_translate_api_key") or "").strip()
    mymemory_email = (icp.get_param("sa_department_access.mymemory_email") or "").strip()

    try:
        if provider == "openai" or (provider == "auto" and openai_key):
            if openai_key:
                res = _translate_via_openai(text, src_iso, dst_iso, openai_key)
                if res:
                    return res
        if provider == "google" or (provider == "auto" and google_key):
            if google_key:
                res = _translate_via_google_cloud(text, src_iso, dst_iso, google_key)
                if res:
                    return res
        if provider in ("auto", "mymemory"):
            res = _translate_via_mymemory(text, src_iso, dst_iso, email=mymemory_email)
            if res:
                return res
        if provider in ("auto", "gtx"):
            res = _translate_via_google_gtx(text, src_iso, dst_iso)
            if res:
                return res
    except Exception as exc:
        _logger.warning("Product auto-translation failed for %r (%s->%s): %s", text, src_iso, dst_iso, exc)
    return ""


class ProductTemplate(models.Model):
    _inherit = "product.template"

    def _auto_translate_name_translations(self, only_if_missing=False):
        """Populate missing or outdated opposite-language name translation (EN <-> AR)."""
        if self.env.context.get("sa_skip_auto_translate"):
            return
        provider = (
            self.env["ir.config_parameter"].sudo().get_param("sa_department_access.translate_provider") or "auto"
        ).strip().lower()
        if provider == "disabled":
            return
        cache = {}
        for tmpl in self:
            entries, _meta = tmpl.get_field_translations("name")
            by_lang = {e["lang"]: (e.get("value") or "").strip() for e in entries}
            raw_name = (tmpl.name or "").strip()
            if not raw_name:
                continue

            pair = _detect_text_lang_pair(self.env, raw_name)
            if not pair:
                continue
            src_iso, dst_iso, src_code, dst_code = pair

            if only_if_missing:
                src_existing = by_lang.get(src_code, "")
                dst_existing = by_lang.get(dst_code, "")
                # If both languages already differ and destination contains target script, skip
                dst_has_target_script = (
                    bool(_ARABIC_CHAR_RE.search(dst_existing))
                    if dst_iso == "ar"
                    else bool(_LATIN_CHAR_RE.search(dst_existing))
                )
                if src_existing and dst_existing and src_existing != dst_existing and dst_has_target_script:
                    continue

            cache_key = (src_iso, dst_iso, raw_name)
            if cache_key not in cache:
                raw_tr = _translate_product_text(self.env, raw_name, src_iso, dst_iso)
                if raw_tr:
                    cache[cache_key] = _preserve_untranslated_tokens(raw_name, raw_tr, dst_iso)
                else:
                    # Fallback to original text so untranslatable items always appear in both languages
                    cache[cache_key] = raw_name
            translated = cache[cache_key]

            tmpl.with_context(sa_skip_auto_translate=True).update_field_translations(
                "name",
                {
                    src_code: raw_name,
                    dst_code: translated,
                },
            )
            tmpl.invalidate_recordset(["name"])

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        if not self.env.context.get("sa_skip_auto_translate"):
            records._auto_translate_name_translations(only_if_missing=False)
        return records

    def _update_field_translations(self, field_name, translations, digest=None, source_lang=None):
        return super(ProductTemplate, self.with_context(sa_skip_auto_translate=True))._update_field_translations(
            field_name, translations, digest=digest, source_lang=source_lang
        )

    def write(self, vals):
        res = super().write(vals)
        if "name" in vals and not self.env.context.get("sa_skip_auto_translate"):
            self._auto_translate_name_translations(only_if_missing=False)
        return res

    def action_auto_translate_names(self):
        self._auto_translate_name_translations(only_if_missing=True)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Translation Complete"),
                "message": _("Checked %s product(s) and updated missing English/Arabic names.", len(self)),
                "type": "success",
                "sticky": False,
            },
        }


class ProductProduct(models.Model):
    _inherit = "product.product"

    def action_auto_translate_names(self):
        self.mapped("product_tmpl_id").action_auto_translate_names()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Translation Complete"),
                "message": _("Checked %s product variant(s) and updated missing English/Arabic names.", len(self)),
                "type": "success",
                "sticky": False,
            },
        }
