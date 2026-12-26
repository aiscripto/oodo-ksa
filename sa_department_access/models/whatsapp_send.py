import re
from urllib.parse import quote

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_amount, format_date


_DIGITS_RE = re.compile(r"\D+")

_WHATSAPP_REPORT_MAP = {
    "sale.order": "sale.action_report_saleorder",
    "account.move": "account.account_invoices",
    "purchase.order": "purchase.action_report_purchase_order",
    "stock.picking": "stock.action_report_delivery",
}


def _format_whatsapp_phone(raw_phone, country_code="SA"):
    """Normalize phone/mobile numbers to international WhatsApp digits (defaults local SA numbers to 966)."""
    if not raw_phone:
        return ""
    raw = str(raw_phone).strip()
    has_plus = raw.startswith("+")
    digits = _DIGITS_RE.sub("", raw)
    if not digits:
        return ""
    if digits.startswith("00"):
        digits = digits[2:]
        has_plus = True

    if digits.startswith("9660") and len(digits) >= 13:
        digits = "966" + digits[4:]
    elif not has_plus:
        cc = (country_code or "SA").upper()
        if cc == "SA":
            if len(digits) == 10 and digits.startswith("05"):
                digits = "966" + digits[1:]
            elif len(digits) == 9 and digits.startswith("5"):
                digits = "966" + digits
            elif len(digits) == 10 and digits.startswith("0"):
                digits = "966" + digits[1:]
    elif digits.startswith("05") and len(digits) == 10:
        digits = "966" + digits[1:]

    return digits if len(digits) >= 7 else ""


def _resolve_partner_phone(partner):
    """Pick the best mobile/phone on the partner or its parent company."""
    if not partner:
        return ""
    for candidate in (partner, partner.parent_id):
        if candidate:
            if candidate.mobile:
                return candidate.mobile
            if candidate.phone:
                return candidate.phone
    return ""


def _open_whatsapp_wizard(record, partner, message_text):
    """Open the WhatsApp compose popup pre-filled for the target record and partner."""
    raw_phone = _resolve_partner_phone(partner)
    country_code = (partner.country_id.code if partner and partner.country_id else None) or (
        record.company_id.country_id.code if "company_id" in record._fields and record.company_id.country_id else "SA"
    )
    formatted = _format_whatsapp_phone(raw_phone, country_code=country_code)
    display_phone = f"+{formatted}" if formatted else (raw_phone or "")

    return {
        "type": "ir.actions.act_window",
        "name": _("Send via WhatsApp"),
        "res_model": "sa.whatsapp.wizard",
        "view_mode": "form",
        "target": "new",
        "context": {
            "default_res_model": record._name,
            "default_res_id": record.id,
            "default_partner_id": partner.id if partner else False,
            "default_mobile": display_phone,
            "default_message": message_text,
            "default_can_download_pdf": record._name in _WHATSAPP_REPORT_MAP,
        },
    }


class SaWhatsappWizard(models.TransientModel):
    _name = "sa.whatsapp.wizard"
    _description = "Send Document via WhatsApp Web / Desktop"

    res_model = fields.Char(string="Document Model")
    res_id = fields.Integer(string="Document ID")
    partner_id = fields.Many2one("res.partner", string="Recipient")
    mobile = fields.Char(string="WhatsApp Number", required=True)
    message = fields.Text(string="Message", required=True)
    can_download_pdf = fields.Boolean(string="Has PDF Report")

    def _get_target_record(self):
        self.ensure_one()
        if not self.res_model or not self.res_id or self.res_model not in self.env:
            return False
        rec = self.env[self.res_model].browse(self.res_id).exists()
        return rec

    def action_send_whatsapp(self):
        self.ensure_one()
        country_code = (self.partner_id.country_id.code if self.partner_id and self.partner_id.country_id else None) or "SA"
        phone_digits = _format_whatsapp_phone(self.mobile, country_code=country_code)
        if not phone_digits:
            raise UserError(_(
                "Please enter a valid mobile or phone number for WhatsApp "
                "(for example 05XXXXXXXX or +9665XXXXXXXX)."
            ))

        encoded_text = quote(self.message or "", safe="")
        wa_url = f"https://wa.me/{phone_digits}?text={encoded_text}"

        target = self._get_target_record()
        if target and hasattr(target, "message_post"):
            recipient_name = self.partner_id.display_name if self.partner_id else ""
            target.message_post(
                body=_("WhatsApp message opened for %(partner)s (+%(phone)s).", partner=recipient_name or "-", phone=phone_digits),
                message_type="comment",
                subtype_xmlid="mail.mt_note",
            )

        return {
            "type": "ir.actions.act_url",
            "url": wa_url,
            "target": "new",
        }

    def action_download_pdf(self):
        self.ensure_one()
        target = self._get_target_record()
        report_xmlid = _WHATSAPP_REPORT_MAP.get(self.res_model)
        if not target or not report_xmlid:
            raise UserError(_("PDF report is not available for this record."))
        return self.env.ref(report_xmlid).report_action(target)


class SaleOrderWhatsApp(models.Model):
    _inherit = "sale.order"

    def action_send_whatsapp(self):
        self.ensure_one()
        doc_label = _("Quotation") if self.state in ("draft", "sent") else _("Sales Order")
        base_url = self.get_base_url().rstrip("/")
        pdf_url = f"{base_url}{self.get_portal_url(report_type='pdf', download=True)}"
        total_str = format_amount(self.env, self.amount_total, self.currency_id)
        date_str = format_date(self.env, self.date_order.date()) if self.date_order else ""
        msg = _(
            "Hello %(partner)s,\n\n"
            "Please find your %(doc_type)s %(name)s from %(company)s:\n"
            "• Date: %(date)s\n"
            "• Total: %(total)s\n\n"
            "Download PDF: %(url)s\n\n"
            "Thank you!",
            partner=self.partner_id.name or "",
            doc_type=doc_label,
            name=self.name or "",
            company=self.company_id.name or self.env.company.name,
            date=date_str,
            total=total_str,
            url=pdf_url,
        )
        return _open_whatsapp_wizard(self, self.partner_id, msg)


class AccountMoveWhatsApp(models.Model):
    _inherit = "account.move"

    def action_send_whatsapp(self):
        self.ensure_one()
        if self.move_type == "out_invoice":
            doc_label = _("Tax Invoice")
        elif self.move_type == "out_refund":
            doc_label = _("Credit Note")
        elif self.move_type == "in_invoice":
            doc_label = _("Vendor Bill")
        elif self.move_type == "in_refund":
            doc_label = _("Vendor Credit Note")
        else:
            doc_label = _("Document")

        base_url = self.get_base_url().rstrip("/")
        pdf_url = f"{base_url}{self.get_portal_url(report_type='pdf', download=True)}"
        total_str = format_amount(self.env, self.amount_total, self.currency_id)
        doc_date = self.invoice_date or self.date
        date_str = format_date(self.env, doc_date) if doc_date else ""
        msg = _(
            "Hello %(partner)s,\n\n"
            "Please find your %(doc_type)s %(name)s from %(company)s:\n"
            "• Date: %(date)s\n"
            "• Amount: %(total)s\n\n"
            "Download PDF: %(url)s\n\n"
            "Thank you!",
            partner=self.partner_id.name or "",
            doc_type=doc_label,
            name=self.name or _("Draft"),
            company=self.company_id.name or self.env.company.name,
            date=date_str,
            total=total_str,
            url=pdf_url,
        )
        return _open_whatsapp_wizard(self, self.partner_id, msg)


class PurchaseOrderWhatsApp(models.Model):
    _inherit = "purchase.order"

    def action_send_whatsapp(self):
        self.ensure_one()
        doc_label = _("Request for Quotation") if self.state in ("draft", "sent", "to approve") else _("Purchase Order")
        base_url = self.get_base_url().rstrip("/")
        pdf_url = f"{base_url}{self.get_portal_url(report_type='pdf', download=True)}"
        total_str = format_amount(self.env, self.amount_total, self.currency_id)
        date_str = format_date(self.env, self.date_order.date()) if self.date_order else ""
        msg = _(
            "Hello %(partner)s,\n\n"
            "Please find our %(doc_type)s %(name)s from %(company)s:\n"
            "• Date: %(date)s\n"
            "• Total: %(total)s\n\n"
            "Download PDF: %(url)s\n\n"
            "Thank you!",
            partner=self.partner_id.name or "",
            doc_type=doc_label,
            name=self.name or "",
            company=self.company_id.name or self.env.company.name,
            date=date_str,
            total=total_str,
            url=pdf_url,
        )
        return _open_whatsapp_wizard(self, self.partner_id, msg)


class StockPickingWhatsApp(models.Model):
    _inherit = "stock.picking"

    def action_send_whatsapp(self):
        self.ensure_one()
        doc_label = _("Delivery Slip") if self.picking_type_code == "outgoing" else _("Stock Transfer")
        date_val = self.date_done or self.scheduled_date
        date_str = format_date(self.env, date_val.date()) if date_val else ""
        line_summaries = []
        for move in self.move_ids_without_package[:10]:
            qty = move.quantity if move.state == "done" else move.product_uom_qty
            uom_name = move.product_uom.name if move.product_uom else ""
            line_summaries.append(f"• {move.product_id.display_name}: {qty:g} {uom_name}".strip())
        items_block = "\n".join(line_summaries) if line_summaries else "-"
        ref_line = f"\n• Reference: {self.origin}" if self.origin else ""
        msg = _(
            "Hello %(partner)s,\n\n"
            "Update for %(doc_type)s %(name)s from %(company)s:\n"
            "• Date: %(date)s%(ref)s\n"
            "Items:\n%(items)s\n\n"
            "Thank you!",
            partner=self.partner_id.name or "",
            doc_type=doc_label,
            name=self.name or "",
            company=self.company_id.name or self.env.company.name,
            date=date_str,
            ref=ref_line,
            items=items_block,
        )
        return _open_whatsapp_wizard(self, self.partner_id, msg)


class ResPartnerWhatsApp(models.Model):
    _inherit = "res.partner"

    def action_send_whatsapp(self):
        self.ensure_one()
        msg = _(
            "Hello %(partner)s,\n\nMessage from %(company)s.",
            partner=self.name or "",
            company=self.env.company.name,
        )
        return _open_whatsapp_wizard(self, self, msg)
