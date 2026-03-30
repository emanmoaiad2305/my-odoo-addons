# -*- coding: utf-8 -*-
from odoo import api, models, _
from odoo.exceptions import ValidationError

class StockMove(models.Model):
    _inherit = "stock.move"

    def _is_unique_device(self):
        self.ensure_one()
        return bool(self.product_id.product_tmpl_id.is_unique_device)

    @api.constrains("product_uom_qty")
    def _check_unique_device_planned_qty(self):
        for move in self:
            if move.product_id and move._is_unique_device():
                if (move.product_uom_qty or 0.0) > 1.0:
                    raise ValidationError(_(
                        "This product is a unique device (one product record = one device). "
                        "Requested quantity must be 1 only."
                    ))

    # -------------------------------------------------
    # Salesperson -> Merchant: restrict selectable products
    # -------------------------------------------------
    @api.onchange("picking_id", "location_id", "location_dest_id")
    def _onchange_product_domain_salesman_to_merchant(self):
        """UI-only domain enforcement.

        When the picking is Salesperson -> Merchant, only show products that:
        - exist in the salesperson (source) location
        - have quantity > 0 there
        """
        if self.picking_id and getattr(self.picking_id, "is_salesman_to_merchant_transfer", False):
            return {
                "domain": {
                    "product_id": [("id", "in", self.picking_id.allowed_product_ids.ids)]
                }
            }
        return {}

    @api.constrains("product_id", "picking_id")
    def _check_product_allowed_salesman_to_merchant(self):
        """Server-side enforcement (cannot be bypassed by RPC/import).

        For Salesperson -> Merchant transfers, the selected product must be currently available
        in the salesperson source location.
        """
        for move in self:
            picking = move.picking_id
            if not picking or not move.product_id:
                continue
            if not getattr(picking, "is_salesman_to_merchant_transfer", False):
                continue

            allowed = picking._get_allowed_products_salesman_to_merchant()
            if move.product_id not in allowed:
                raise ValidationError(_(
                    "You can only transfer products that are currently assigned to this staff member "
                    "(available in the source staff location) and not already moved to a merchant."
                ))
