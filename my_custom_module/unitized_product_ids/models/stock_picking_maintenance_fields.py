from odoo import fields, models


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    maintenance_device_status = fields.Selection(
        selection=[
            ('done', 'Maintenance Done'),
            ('rejected', 'Maintenance Rejected'),
        ],
        string='Device Status',
        tracking=True,
        help="Outcome of the maintenance work for the returned device.",
    )

    maintenance_payment_status = fields.Selection(
        selection=[
            ('done', 'Done'),
            ('pending', 'Pending'),
            ('free', 'Free'),
        ],
        string='Maintenance Payment Status',
        tracking=True,
    )

    maintenance_description = fields.Text(
        string='Maintenance Description',
        tracking=True,
    )
