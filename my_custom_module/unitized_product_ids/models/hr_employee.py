# -*- coding: utf-8 -*-
from odoo import fields, models


class HREmployee(models.Model):
    _inherit = "hr.employee"

    is_supervisor = fields.Boolean(
        string="Is Supervisor",
        default=False,
        help="Enable to allow selecting this employee as a Supervisor in Staff Locations.",
        index=True,
    )
