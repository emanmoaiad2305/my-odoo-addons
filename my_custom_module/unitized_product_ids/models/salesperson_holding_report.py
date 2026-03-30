# -*- coding: utf-8 -*-
from odoo import api, fields, models, tools


class UnitizedSalespersonHoldingReport(models.Model):
    """Read-only report: which unitized products are currently assigned to each staff location."""
    _name = "unitized.salesperson.holding.report"
    _description = "Staff Holding Report"
    _auto = False
    _rec_name = "product_id"
    _order = "assigned_salesman_location_id, product_id"

    product_id = fields.Many2one("product.product", string="Product", readonly=True)
    product_tmpl_id = fields.Many2one("product.template", string="Product Template", readonly=True)
    categ_id = fields.Many2one("product.category", string="Category", readonly=True)

    serial_no = fields.Char(string="Serial Number", readonly=True)
    imei1 = fields.Char(string="IMEI 1", readonly=True)
    imei2 = fields.Char(string="IMEI 2", readonly=True)

    product_condition = fields.Selection(
        selection=[
            ("new", "New"),
            ("used", "Used"),
        ],
        string="Product Condition",
        readonly=True,
    )

    assigned_salesman_location_id = fields.Many2one(
        "stock.location",
        string="Staff Location",
        readonly=True,
    )

    supervisor_id = fields.Many2one(
        "stock.supervisor",
        string="Supervisor",
        readonly=True,
    )

    assigned_transfer_status = fields.Selection(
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
        readonly=True,
    )

    from_maintenance = fields.Boolean(string="From Maintenance", readonly=True)
    maintenance_status = fields.Selection(
        selection=[
            ("none", "No Maintenance"),
            ("waiting", "Waiting for Maintenance"),
            ("in_maintenance", "In Maintenance"),
        ],
        string="Maintenance Status",
        readonly=True,
    )

    maintenance_device_status = fields.Selection(
        selection=[
            ("done", "Maintenance Done"),
            ("rejected", "Maintenance Rejected"),
        ],
        string="Device Status",
        readonly=True,
    )

    assigned_merchant_id = fields.Many2one("stock.merchant", string="Merchant", readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        # IMPORTANT:
        # Do not rely on pp.assigned_salesman_location_id for the report content.
        # In some flows/data migrations, this field may be empty even when the unit is physically in a salesperson
        # location. The report must reflect the *real* stock position.
        #
        # We therefore build the report from stock.quant (on-hand quantities) and resolve the salesperson location
        # from the quant's location.
        self.env.cr.execute(
            f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                SELECT
                    -- report row id (view models require an integer primary key)
                    row_number() OVER (ORDER BY sq.location_id, sq.product_id) AS id,
                    sq.product_id AS product_id,
                    pp.product_tmpl_id AS product_tmpl_id,
                    pt.categ_id AS categ_id,
                    pt.serial_no AS serial_no,
                    pt.imei1 AS imei1,
                    pt.imei2 AS imei2,
                    pt.product_condition AS product_condition,
                    sq.location_id AS assigned_salesman_location_id,
                    sl.supervisor_id AS supervisor_id,
                    pp.assigned_transfer_status AS assigned_transfer_status,
                    COALESCE(pp.maintenance_return_pending_assignment, FALSE) AS from_maintenance,
                    pp.maintenance_status AS maintenance_status,
                    pp.maintenance_last_device_status AS maintenance_device_status,
                    pp.assigned_merchant_id AS assigned_merchant_id
                FROM stock_quant sq
                JOIN stock_location sl ON sl.id = sq.location_id
                JOIN product_product pp ON pp.id = sq.product_id
                JOIN product_template pt ON pt.id = pp.product_tmpl_id
                WHERE
                    sq.quantity > 0
                    AND sl.usage = 'internal'
                    AND (
                        COALESCE(sl.is_salesman_location, FALSE) = TRUE
                        OR sl.complete_name ILIKE '%Salesperson%'
                        OR sl.complete_name ILIKE '%Salespersons%'
                        OR sl.name ILIKE 'SP-%'
                    )
            )
            """
        )
