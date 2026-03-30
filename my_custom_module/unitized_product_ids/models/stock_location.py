# -*- coding: utf-8 -*-
from odoo import fields, models


class StockLocation(models.Model):
    _inherit = "stock.location"

    is_salesman_location = fields.Boolean(
        string="Staff Location",
        default=False,
        help="Enable this for locations that represent a staff stock/holding.",
        index=True,
    )

    supervisor_id = fields.Many2one(
        comodel_name="stock.supervisor",
        string="Supervisor",
        domain="[('active','=',True)]",
        help="Supervisor responsible for this staff location.",
        ondelete="set null",
        index=True,
    )
