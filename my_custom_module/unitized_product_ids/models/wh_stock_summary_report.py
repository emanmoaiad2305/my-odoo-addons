# -*- coding: utf-8 -*-
from odoo import _, fields, models, tools


class UnitizedWHStockSummaryReport(models.Model):
    """Snapshot counts of units in WH/Stock by condition/maintenance.

    This report is intentionally simple and uses stock.quants (on-hand) so it reflects
    what is physically present in WH/Stock at the moment.
    """

    _name = "unitized.wh.stock.summary.report"
    _description = "WH/Stock Summary (New/Used/Maintenance)"
    _auto = False
    _rec_name = "bucket"

    bucket = fields.Selection(
        selection=[
            ("new", "New"),
            ("used", "Used"),
            ("maintenance", "Maintenance"),
        ],
        string="Type",
        readonly=True,
    )

    units = fields.Integer(string="Units", readonly=True)

    def _bucket_product_ids(self, bucket):
        """Return product.product ids that belong to a given bucket.

        We intentionally mirror the SQL logic used in the view so the drilldown
        matches the counters.
        """
        self.ensure_one()
        bucket = bucket or self.bucket

        # Common filters
        base_where = """
            sq.quantity > 0
            AND sl.usage = 'internal'
            AND sl.complete_name ILIKE '%%WH/Stock%%'
        """

        if bucket == "maintenance":
            where = (
                base_where
                + """
                AND (
                    sl.complete_name ILIKE '%%WH/Stock%%/Maintenance%%'
                    OR COALESCE(pp.maintenance_active, FALSE) = TRUE
                    OR COALESCE(pp.maintenance_status, 'none') IN ('waiting', 'in_maintenance')
                )
                """
            )
        elif bucket == "new":
            where = (
                base_where
                + """
                AND sl.complete_name NOT ILIKE '%%WH/Stock%%/Maintenance%%'
                AND (COALESCE(pp.maintenance_active, FALSE) = FALSE AND COALESCE(pp.maintenance_status, 'none') = 'none')
                AND pt.product_condition = 'new'
                """
            )
        elif bucket == "used":
            where = (
                base_where
                + """
                AND sl.complete_name NOT ILIKE '%%WH/Stock%%/Maintenance%%'
                AND (COALESCE(pp.maintenance_active, FALSE) = FALSE AND COALESCE(pp.maintenance_status, 'none') = 'none')
                AND pt.product_condition = 'used'
                """
            )
        else:
            return []

        self.env.cr.execute(
            f"""
            SELECT DISTINCT pp.id
            FROM stock_quant sq
            JOIN stock_location sl ON sl.id = sq.location_id
            JOIN product_product pp ON pp.id = sq.product_id
            JOIN product_template pt ON pt.id = pp.product_tmpl_id
            WHERE {where}
            """
        )
        return [r[0] for r in self.env.cr.fetchall()]

    def action_view_products(self):
        """Drill-down from the summary row to the matching unit products."""
        self.ensure_one()
        ids = self._bucket_product_ids(self.bucket)
        bucket_label = dict(self._fields["bucket"].selection).get(self.bucket, self.bucket)

        return {
            "type": "ir.actions.act_window",
            "name": _(f"Products in WH/Stock - {bucket_label}"),
            "res_model": "product.product",
            "view_mode": "list,form",
            "domain": [("id", "in", ids or [0])],
            "context": {},
        }

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)

        # NOTE:
        # In Odoo, stock.location.complete_name may include top-level parents (e.g. "Physical Locations/")
        # depending on configuration/version.
        # To avoid missing sublocations like "WH/Stock/Maintenance", we match using ILIKE "%%WH/Stock%%"
        # and classify Maintenance based primarily on the location path (contains "/Maintenance") within WH/Stock.
        self.env.cr.execute(
            """
            CREATE OR REPLACE VIEW %s AS (
                -- New
                SELECT
                    1 AS id,
                    'new'::varchar AS bucket,
                    COALESCE(SUM(sq.quantity), 0)::int AS units
                FROM stock_quant sq
                JOIN stock_location sl ON sl.id = sq.location_id
                JOIN product_product pp ON pp.id = sq.product_id
                JOIN product_template pt ON pt.id = pp.product_tmpl_id
                WHERE sq.quantity > 0
                  AND sl.usage = 'internal'
                  AND sl.complete_name ILIKE '%%WH/Stock%%'
                  AND sl.complete_name NOT ILIKE '%%WH/Stock%%/Maintenance%%'
                  AND (COALESCE(pp.maintenance_active, FALSE) = FALSE AND COALESCE(pp.maintenance_status, 'none') = 'none')
                  AND pt.product_condition = 'new'

                UNION ALL

                -- Used
                SELECT
                    2 AS id,
                    'used'::varchar AS bucket,
                    COALESCE(SUM(sq.quantity), 0)::int AS units
                FROM stock_quant sq
                JOIN stock_location sl ON sl.id = sq.location_id
                JOIN product_product pp ON pp.id = sq.product_id
                JOIN product_template pt ON pt.id = pp.product_tmpl_id
                WHERE sq.quantity > 0
                  AND sl.usage = 'internal'
                  AND sl.complete_name ILIKE '%%WH/Stock%%'
                  AND sl.complete_name NOT ILIKE '%%WH/Stock%%/Maintenance%%'
                  AND (COALESCE(pp.maintenance_active, FALSE) = FALSE AND COALESCE(pp.maintenance_status, 'none') = 'none')
                  AND pt.product_condition = 'used'

                UNION ALL

                -- Maintenance
                -- 1) Any quant located under WH/Stock/.../Maintenance
                -- 2) OR any unit in WH/Stock (or its sublocations) flagged as waiting/in maintenance
                SELECT
                    3 AS id,
                    'maintenance'::varchar AS bucket,
                    COALESCE(SUM(sq.quantity), 0)::int AS units
                FROM stock_quant sq
                JOIN stock_location sl ON sl.id = sq.location_id
                JOIN product_product pp ON pp.id = sq.product_id
                JOIN product_template pt ON pt.id = pp.product_tmpl_id
                WHERE sq.quantity > 0
                  AND sl.usage = 'internal'
                  AND sl.complete_name ILIKE '%%WH/Stock%%'
                  AND (
                        sl.complete_name ILIKE '%%WH/Stock%%/Maintenance%%'
                        OR COALESCE(pp.maintenance_active, FALSE) = TRUE
                        OR COALESCE(pp.maintenance_status, 'none') IN ('waiting', 'in_maintenance')
                      )
            )
            """
            % self._table
        )
