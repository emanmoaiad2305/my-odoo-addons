# -*- coding: utf-8 -*-
from odoo import fields, models


class StockPicking(models.Model):
    _inherit = "stock.picking"

    merchant_id = fields.Many2one("stock.merchant", string="Merchant")
    merchant_code = fields.Integer(related="merchant_id.merchant_code", store=True, readonly=True)
    merchant_name = fields.Char(related="merchant_id.name", store=True, readonly=True)
