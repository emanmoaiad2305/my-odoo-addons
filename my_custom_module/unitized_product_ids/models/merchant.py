# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
import re


class StockMerchant(models.Model):
    _name = "stock.merchant"
    _description = "Merchant"
    _order = "merchant_code"
    _rec_name = "display_name"

    display_name = fields.Char(
        string="Display Name",
        compute="_compute_display_name",
        store=False,
    )

    @api.depends("merchant_code_text", "name")
    def _compute_display_name(self):
        for rec in self:
            code = (rec.merchant_code_text or "").strip()
            nm = (rec.name or "").strip()
            if code and nm:
                rec.display_name = f"{code} - {nm}"
            elif code:
                rec.display_name = code
            else:
                rec.display_name = nm

    # Stored as INTEGER in DB (as requested)
    merchant_code = fields.Integer(string="Merchant ID", required=True, index=True)
    name = fields.Char(string="Merchant Name", required=True)
    phone = fields.Char(string="Phone")
    email = fields.Char(string="Email")

    # UI field to avoid thousands-separator formatting on integers in the web client.
    # This keeps the database field as Integer, but shows/edits it as plain text.
    merchant_code_text = fields.Char(
        string="Merchant ID",
        compute="_compute_merchant_code_text",
        inverse="_inverse_merchant_code_text",
        store=False,
    )

    partner_id = fields.Many2one(
        "res.partner",
        string="Related Contact (System)",
        readonly=True,
        ondelete="restrict",
    )

    # Odoo 18 compatibility
    _sql_constraints = [
        ("merchant_code_uniq", "unique(merchant_code)", "Merchant ID must be unique."),
    ]

    # Odoo 19+ supported constraint style (if present)
    if hasattr(models, "Constraint"):
        _merchant_code_uniq = models.Constraint(
            "unique (merchant_code)",
            "Merchant ID must be unique.",
        )

    # -------------------------
    # Merchant ID parsing/formatting
    # -------------------------
    def _parse_merchant_code(self, value):
        """Parse Merchant ID from UI / import.

        Accepts: int/float/str
        Rejects: decimals and non-digit characters.
        """
        if value in (None, False, ""):
            return False

        # Float from UI (e.g., pasted) -> only accept integer floats like 111.0
        if isinstance(value, float):
            if not value.is_integer():
                raise ValidationError(_("Merchant ID must be an integer (no decimals)."))  # noqa: E501
            return int(value)

        # Integer (already ok)
        if isinstance(value, int):
            return value

        # Strings: remove spaces (and optional grouping commas), then validate digits only
        s = str(value).strip()
        if not s:
            return False

        # If user pasted with separators, normalize (does NOT affect display, only parsing)
        s = s.replace(" ", "").replace(",", "")

        if "." in s:
            raise ValidationError(_("Merchant ID must be an integer (no decimals)."))

        if not re.fullmatch(r"\d+", s):
            raise ValidationError(_("Merchant ID must contain digits only."))

        return int(s)

    @api.depends("merchant_code")
    def _compute_merchant_code_text(self):
        for rec in self:
            rec.merchant_code_text = str(rec.merchant_code) if rec.merchant_code else False

    def _inverse_merchant_code_text(self):
        for rec in self:
            rec.merchant_code = rec._parse_merchant_code(rec.merchant_code_text)

    def _sanitize_merchant_code_in_vals(self, vals: dict):
        # Map UI input -> stored field for create/write
        if "merchant_code_text" in vals and "merchant_code" not in vals:
            vals["merchant_code"] = self._parse_merchant_code(vals.get("merchant_code_text"))
            vals.pop("merchant_code_text", None)

        if "merchant_code" in vals:
            vals["merchant_code"] = self._parse_merchant_code(vals.get("merchant_code"))

    @api.constrains("merchant_code")
    def _check_merchant_code(self):
        for rec in self:
            if rec.merchant_code is None:
                continue
            if rec.merchant_code <= 0:
                raise ValidationError(_("Merchant ID must be a positive integer."))

    # -------------------------
    # Optional partner linkage (system use only)
    # -------------------------
    def _ensure_partner(self):
        Partner = self.env["res.partner"]
        partner_fields = Partner._fields

        for rec in self:
            if rec.partner_id:
                continue

            vals = {"name": rec.name}
            if "phone" in partner_fields:
                vals["phone"] = rec.phone
            if "email" in partner_fields:
                vals["email"] = rec.email

            partner = Partner.create(vals)
            rec.partner_id = partner.id

    def _sync_partner(self):
        Partner = self.env["res.partner"]
        partner_fields = Partner._fields

        for rec in self:
            if not rec.partner_id:
                rec._ensure_partner()
                continue

            vals = {"name": rec.name}
            if "phone" in partner_fields:
                vals["phone"] = rec.phone
            if "email" in partner_fields:
                vals["email"] = rec.email

            rec.partner_id.write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._sanitize_merchant_code_in_vals(vals)
        records = super().create(vals_list)
        records._ensure_partner()
        return records

    def write(self, vals):
        self._sanitize_merchant_code_in_vals(vals)
        res = super().write(vals)
        if any(k in vals for k in ("name", "phone", "email", "merchant_code")):
            self._sync_partner()
        return res
    def name_get(self):
        res = []
        for rec in self:
            res.append((rec.id, rec.display_name or rec.name or ""))
        return res

