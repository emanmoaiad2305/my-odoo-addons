# -*- coding: utf-8 -*-

from odoo import fields, models


class StockSupervisor(models.Model):
    """Supervisor master data.

    We intentionally do NOT depend on hr.employee to keep this module lightweight.
    Supervisors are maintained as a separate model and can be selected on Staff Locations.
    """

    _name = "stock.supervisor"
    _description = "Stock Supervisor"
    _order = "name"

    name = fields.Char(string="Supervisor Name", required=True, index=True)
    active = fields.Boolean(default=True)
