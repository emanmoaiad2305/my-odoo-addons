# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class ResPartner(models.Model):
    _inherit = "res.partner"

    is_merchant = fields.Boolean(string="Is Merchant", default=False, index=True)
    merchant_code = fields.Integer(string="Merchant ID", index=True)

    _sql_constraints = [
        ("merchant_code_uniq", "unique(merchant_code)", "Merchant ID must be unique."),
    ]

    @api.constrains("is_merchant", "merchant_code")
    def _check_merchant_code(self):
        for rec in self:
            if rec.is_merchant:
                if not rec.merchant_code or rec.merchant_code <= 0:
                    raise ValidationError(_("Merchant ID must be a positive integer for merchants."))
