# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

class StockMoveLine(models.Model):
    _inherit = "stock.move.line"

    # Maintenance cost to be applied when the unit returns from maintenance.
    # This is kept on the move line (per unit) to support pickings that include multiple devices.
    maintenance_cost = fields.Float(
        string="Maintenance Cost",
        help="Additional cost to be capitalized into this unit's cost upon maintenance completion.",
    )

    def _done_qty_field(self):
        # Odoo 18 commonly uses qty_done, Odoo 19 can differ depending on build
        for fname in ("qty_done", "quantity", "quantity_done"):
            if fname in self._fields:
                return fname
        return None

    def _is_unique_device(self):
        self.ensure_one()
        move = self.move_id
        return bool(move and move.product_id.product_tmpl_id.is_unique_device)

    @api.constrains("move_id")
    def _check_unique_device_done_qty(self):
        qty_field = self._done_qty_field()
        if not qty_field:
            return

        for line in self:
            if line._is_unique_device():
                done = getattr(line, qty_field) or 0.0
                if done > 1.0:
                    raise ValidationError(_(
                        "This product is a unique device. Done quantity must be 1 only."
                    ))

                # For unique devices we also prevent negative / invalid maintenance cost.
                if (line.maintenance_cost or 0.0) < 0.0:
                    raise ValidationError(_("Maintenance Cost cannot be negative."))
