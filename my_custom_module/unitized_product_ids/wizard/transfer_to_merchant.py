# -*- coding: utf-8 -*-
from odoo import fields, models, _
from odoo.exceptions import UserError

class StockTransferToMerchantWizard(models.TransientModel):
    _name = "stock.transfer.to.merchant.wizard"
    _description = "Transfer to Merchant"

    product_id = fields.Many2one("product.product", string="Product", required=True)

    source_location_id = fields.Many2one(
        "stock.location",
        string="Salesman Location",
        required=True,
        domain=[("usage", "=", "internal"), ("is_salesman_location", "=", True)],
    )

    merchant_id = fields.Many2one(
        "stock.merchant",
        string="Merchant",
        required=True,
        ondelete="restrict",
    )

    transfer_status = fields.Selection(
        selection=[
            ("cash", "Cash"),
            ("installment", "Installment"),
            ("free", "Free"),
            ("insurance", "Insurance"),
            ("rent", "Rent"),
           ("ta2menat","Ta2menat"),
            ("replace","REPLACE"),
        ],
        string="Status",
        required=True,
        help="Commercial status for Staff -> Merchant transfers.",
    )


    def action_create_transfer(self):
        self.ensure_one()

        tmpl = self.product_id.product_tmpl_id
        if not tmpl.is_unique_device:
            raise UserError(_("This wizard is intended for unique-device products only."))

        picking_type = self.env["stock.picking.type"].search([("code", "=", "outgoing")], limit=1)
        if not picking_type:
            raise UserError(_("No outgoing picking type found."))

        dest_loc = self.env.ref("unitized_product_ids.location_merchants_customers")

        picking = self.env["stock.picking"].create({
            "picking_type_id": picking_type.id,
            "location_id": self.source_location_id.id,
            "location_dest_id": dest_loc.id,
            "merchant_id": self.merchant_id.id,
            "transfer_status": self.transfer_status,
        })

        self.env["stock.move"].create({
            "picking_id": picking.id,
            "product_id": self.product_id.id,
            "product_uom": self.product_id.uom_id.id,
            "product_uom_qty": 1.0,
            "location_id": self.source_location_id.id,
            "location_dest_id": dest_loc.id,
        })

        return {
            "type": "ir.actions.act_window",
            "res_model": "stock.picking",
            "res_id": picking.id,
            "view_mode": "form",
            "target": "current",
        }
