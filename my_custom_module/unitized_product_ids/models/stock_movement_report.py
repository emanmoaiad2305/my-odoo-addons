# -*- coding: utf-8 -*-

from odoo import fields, models, tools


class UnitizedStockMovementReport(models.Model):
    """Daily movement report (read-only).

    Implemented as a SQL view over stock.move.line + stock.picking, enriched with
    unit identity fields (Serial/IMEI) from product.template.

    Compatibility note:
    - Odoo 18/19 DB schemas can differ on the move line done quantity / date columns.
      We detect the available columns at init time and build the view accordingly.
    """

    _name = "unitized.stock.movement.report"
    _description = "Unitized Stock Movement Report"
    _auto = False
    _order = "movement_date desc, picking_id desc, move_line_id desc"

    # Keys
    move_line_id = fields.Many2one("stock.move.line", string="Move Line", readonly=True)
    picking_id = fields.Many2one("stock.picking", string="Transfer", readonly=True)

    # Dates / audit
    movement_date = fields.Datetime(string="Movement Date", readonly=True)
    created_on = fields.Datetime(string="Created On", readonly=True)
    created_by = fields.Many2one("res.users", string="Created By", readonly=True)

    # Product identity
    product_id = fields.Many2one("product.product", string="Product", readonly=True)
    product_tmpl_id = fields.Many2one("product.template", string="Product Template", readonly=True)
    product_category_id = fields.Many2one("product.category", string="Category", readonly=True)

    serial_no = fields.Char(string="Serial", readonly=True)
    imei1 = fields.Char(string="IMEI1", readonly=True)
    imei2 = fields.Char(string="IMEI2", readonly=True)
    product_condition = fields.Selection(
        selection=[("new", "New"), ("used", "Used")],
        string="Product Condition",
        readonly=True,
    )

    # Quantities / locations
    qty_done = fields.Float(string="Done Qty", readonly=True)
    uom_id = fields.Many2one("uom.uom", string="UoM", readonly=True)
    location_id = fields.Many2one("stock.location", string="Source Location", readonly=True)
    location_dest_id = fields.Many2one("stock.location", string="Destination Location", readonly=True)

    # Transfer attributes
    state = fields.Selection(
        selection=[
            ("draft", "Draft"),
            ("waiting", "Waiting"),
            ("confirmed", "Waiting"),
            ("assigned", "Ready"),
            ("done", "Done"),
            ("cancel", "Cancelled"),
        ],
        string="State",
        readonly=True,
    )

    merchant_id = fields.Many2one("stock.merchant", string="Merchant", readonly=True)
    merchant_code_text = fields.Char(string="Merchant ID", readonly=True)
    merchant_name = fields.Char(string="Merchant Name", readonly=True)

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
        readonly=True,
    )

    from_maintenance = fields.Boolean(string="From Maintenance", readonly=True)
    maintenance_transfer = fields.Boolean(string="Maintenance Intake", readonly=True)
    maintenance_return = fields.Boolean(string="Returned From Maintenance", readonly=True)
    malfunction = fields.Text(string="Malfunction", readonly=True)
    maintenance_cost = fields.Float(string="Maintenance Cost", readonly=True)
    maintenance_device_status = fields.Selection(
        selection=[
            ("done", "Maintenance Done"),
            ("rejected", "Maintenance Rejected"),
        ],
        string="Device Status",
        readonly=True,
    )

    # ---------------------------------------------------------------------
    # Helpers
    # ---------------------------------------------------------------------

    def _has_column(self, table, column):
        self.env.cr.execute(
            """
            SELECT 1
              FROM information_schema.columns
             WHERE table_name = %s
               AND column_name = %s
             LIMIT 1
            """,
            (table, column),
        )
        return bool(self.env.cr.fetchone())

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)

        # Done quantity column name varies by version/customizations.
        qty_expr = None
        for candidate in ("qty_done", "quantity_done", "quantity"):
            if self._has_column("stock_move_line", candidate):
                qty_expr = f"sml.{candidate}"
                break
        if not qty_expr:
            # Fallback: keep the view creatable (will show 0.0)
            qty_expr = "0.0"

        # Date column on move line may vary. Prefer a move line date if present.
        sml_date_expr = None
        for candidate in ("date", "date_done", "create_date"):
            if self._has_column("stock_move_line", candidate):
                sml_date_expr = f"sml.{candidate}"
                break
        if not sml_date_expr:
            sml_date_expr = "NULL"

        self.env.cr.execute(
            f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                SELECT
                    sml.id AS id,
                    sml.id AS move_line_id,
                    sp.id AS picking_id,

                    -- Prefer date_done when done; else scheduled_date; else move line timestamp
                    COALESCE(sp.date_done, sp.scheduled_date, {sml_date_expr}) AS movement_date,
                    sp.create_date AS created_on,
                    sp.create_uid AS created_by,

                    sml.product_id AS product_id,
                    pp.product_tmpl_id AS product_tmpl_id,
                    pt.categ_id AS product_category_id,

                    pt.serial_no AS serial_no,
                    pt.imei1 AS imei1,
                    pt.imei2 AS imei2,
                    pt.product_condition AS product_condition,

                    {qty_expr} AS qty_done,
                    sml.product_uom_id AS uom_id,
                    sml.location_id AS location_id,
                    sml.location_dest_id AS location_dest_id,

                    sp.state AS state,

                    sp.merchant_id AS merchant_id,
                    sp.merchant_code_text AS merchant_code_text,
                    sp.merchant_name AS merchant_name,

                    sp.transfer_status AS transfer_status,
                    sp.from_maintenance AS from_maintenance,
                    sp.maintenance_transfer AS maintenance_transfer,
                    sp.maintenance_return AS maintenance_return,
                    sp.malfunction AS malfunction,
                    sp.maintenance_cost AS maintenance_cost,
                    sp.maintenance_device_status AS maintenance_device_status

                FROM stock_move_line sml
                LEFT JOIN stock_picking sp ON sp.id = sml.picking_id
                LEFT JOIN product_product pp ON pp.id = sml.product_id
                LEFT JOIN product_template pt ON pt.id = pp.product_tmpl_id
                WHERE sml.picking_id IS NOT NULL
            )
            """
        )
