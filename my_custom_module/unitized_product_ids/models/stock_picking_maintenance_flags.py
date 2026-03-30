from odoo import api, fields, models


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    # True only for Maintenance -> WH/Stock transfers (required first step after maintenance)
    is_maintenance_to_stock_transfer = fields.Boolean(
        string='Maintenance → Stock',
        compute='_compute_is_maintenance_to_stock_transfer',
    )

    @api.depends('location_id', 'location_dest_id', 'picking_type_id')
    def _compute_is_maintenance_to_stock_transfer(self):
        for picking in self:
            maintenance_loc = False
            if hasattr(picking, '_get_maintenance_location'):
                maintenance_loc = picking._get_maintenance_location(create=False)

            warehouse = picking.picking_type_id.warehouse_id if picking.picking_type_id else False
            stock_loc = warehouse.lot_stock_id if warehouse else False

            src = picking.location_id
            dst = picking.location_dest_id

            picking.is_maintenance_to_stock_transfer = bool(
                maintenance_loc
                and stock_loc
                and src
                and dst
                and src.id == maintenance_loc.id
                and dst.id == stock_loc.id
            )
