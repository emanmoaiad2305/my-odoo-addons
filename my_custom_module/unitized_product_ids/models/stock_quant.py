# -*- coding: utf-8 -*-
from odoo import api, models, _
from odoo.exceptions import ValidationError
from odoo.tools.float_utils import float_compare


class StockQuant(models.Model):
    _inherit = "stock.quant"

    @api.model
    def _get_total_internal_qty(self, product):
        data = self.read_group(
            domain=[
                ("product_id", "=", product.id),
                ("location_id.usage", "=", "internal"),
            ],
            fields=["quantity:sum"],
            groupby=[],
        )
        return (data and data[0].get("quantity_sum")) or 0.0

    def _check_total_internal_qty_le_one(self, product):
        tmpl = product.product_tmpl_id
        if not getattr(tmpl, "is_unique_device", False):
            return

        total = self._get_total_internal_qty(product)
        if float_compare(total, 1.0, precision_rounding=product.uom_id.rounding) > 0:
            raise ValidationError(_(
                "This product is a unique device and cannot have internal quantity > 1.\n"
                "Please correct stock moves / receipts / inventory adjustments."
            ))

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        for r in recs:
            if r.product_id:
                self._check_total_internal_qty_le_one(r.product_id)
        return recs

    def write(self, vals):
        res = super().write(vals)
        for r in self:
            if r.product_id:
                self._check_total_internal_qty_le_one(r.product_id)
        return res

    # Block inventory adjustments for unique products (Update Quantity)
    def _block_unique_inventory_adjustment(self):
        if self.env.context.get("allow_unique_inventory_adjustment"):
            return
        for q in self:
            p = q.product_id
            if not p:
                continue
            tmpl = p.product_tmpl_id
            if not getattr(tmpl, "is_unique_device", False):
                continue

            # inventory_quantity differs from quantity => user is trying to adjust stock manually
            if float_compare(q.inventory_quantity or 0.0, q.quantity or 0.0, precision_rounding=p.uom_id.rounding) != 0:
                raise ValidationError(_(
                    "Inventory adjustments are not allowed for unique device products.\n"
                    "Quantity is controlled only through receipts/transfers (and delivery will reduce it to 0)."
                ))

    def _apply_inventory(self):
        self._block_unique_inventory_adjustment()
        return super()._apply_inventory()

    def action_apply_inventory(self):
        self._block_unique_inventory_adjustment()
        return super().action_apply_inventory()
