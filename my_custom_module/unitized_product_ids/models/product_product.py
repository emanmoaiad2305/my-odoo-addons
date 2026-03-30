# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ProductProduct(models.Model):
    _inherit = "product.product"

    serial_no = fields.Char(related="product_tmpl_id.serial_no", store=False, readonly=True)
    imei1 = fields.Char(related="product_tmpl_id.imei1", store=False, readonly=True)
    imei2 = fields.Char(related="product_tmpl_id.imei2", store=False, readonly=True)

    # -------------------------------------------------
    # Custody / lifecycle tracking (per unique unit)
    # -------------------------------------------------
    assigned_salesman_location_id = fields.Many2one(
        "stock.location",
        string="Assigned Staff Location",
        ondelete="restrict",
        index=True,
        copy=False,
    )

    assigned_merchant_id = fields.Many2one(
        "stock.merchant",
        string="Assigned Merchant",
        ondelete="restrict",
        index=True,
        copy=False,
    )



    # Status used for Warehouse -> Staff transfers (Cycle 2)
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
        string="Assigned Status",
        copy=False,
        index=True,
        help="Status chosen when the unit was assigned from Stock to Staff.",
    )

    # Snapshot of the status when maintenance starts, used to force same status on maintenance return.
    maintenance_old_transfer_status = fields.Selection(
        selection=[
            ("cash", "Cash"),
            ("installment", "Installment"),
            ("free", "Free"),
            ("insurance", "Insurance"),
            ("rent", "Rent"),
            ("ta2menat","Ta2menat"),
            ("replace","REPLACE"),
        ],
        string="Old Status (Maintenance)",
        copy=False,
    )
    maintenance_active = fields.Boolean(
        string="In Maintenance",
        default=False,
        index=True,
        copy=False,
    )

    # Detailed maintenance state (supports reporting and correct cycle enforcement)
    maintenance_status = fields.Selection(
        selection=[
            ("none", "No Maintenance"),
            ("waiting", "Waiting for Maintenance"),
            ("in_maintenance", "In Maintenance"),
        ],
        string="Maintenance Status",
        default="none",
        index=True,
        copy=False,
        help="Lifecycle state of the unit within the maintenance cycle.",
    )

    maintenance_company = fields.Selection(
        selection=[
            ("see", "SEE"),
            ("geidea", "Geidea"),
            ("gama", "Gama"),
            ("gadara", "Gadara"),
        ],
        string="Maintenance Company",
        copy=False,
        index=True,
        help="The maintenance company assigned when the unit is sent from WH/Stock to Maintenance.",
    )

    # Flag set when a unit returns from maintenance back to WH/Stock and is pending re-assignment.
    # This enables reporting and conditional UI behavior ("From Maintenance") on subsequent
    # Stock -> Salesperson transfers.
    maintenance_return_pending_assignment = fields.Boolean(
        string="Maintenance Return Pending Assignment",
        default=False,
        index=True,
        copy=False,
        help="Set to True when the unit is returned from Maintenance to Stock and awaits reassignment.",
    )

    maintenance_old_salesman_location_id = fields.Many2one(
        "stock.location",
        string="Old Staff Location (Maintenance)",
        ondelete="restrict",
        copy=False,
    )

    maintenance_old_merchant_id = fields.Many2one(
        "stock.merchant",
        string="Old Merchant (Maintenance)",
        ondelete="restrict",
        copy=False,
    )

    maintenance_last_cost = fields.Float(
        string="Last Maintenance Cost",
        default=0.0,
        copy=False,
        help="Last maintenance cost applied to this unit's cost.",
    )

    maintenance_last_cost_date = fields.Datetime(
        string="Last Maintenance Cost Date",
        copy=False,
        readonly=True,
    )

    # Maintenance return bookkeeping (captured on Maintenance -> Stock)
    maintenance_last_payment_status = fields.Selection(
        selection=[
            ("done", "Done"),
            ("pending", "Pending"),
            ("free", "Free"),
        ],
        string="Last Maintenance Payment Status",
        copy=False,
        index=True,
    )

    maintenance_last_description = fields.Text(
        string="Last Maintenance Description",
        copy=False,
    )

    maintenance_last_device_status = fields.Selection(
        selection=[
            ("done", "Maintenance Done"),
            ("rejected", "Maintenance Rejected"),
        ],
        string="Last Device Status",
        copy=False,
        index=True,
        help="Outcome captured on the last Maintenance -> Stock return.",
    )

    maintenance_last_return_date = fields.Datetime(
        string="Last Maintenance Return Date",
        copy=False,
        readonly=True,
    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            # If serial_no is passed on template level, template code will sync it.
            # But if someone creates variant directly with default_code set, keep it aligned.
            if vals.get("default_code") and not vals.get("serial_no"):
                # do nothing; serial_no comes from template
                pass
        return super().create(vals_list)

    def write(self, vals):
        # product.product doesn't own serial_no (related), so we only sync default_code
        # if caller writes default_code explicitly it's allowed; otherwise template sync handles it.
        return super().write(vals)

    # Many places use display_name of product.product (variants)
    @api.depends("product_tmpl_id.name", "product_tmpl_id.serial_no", "default_code")
    def _compute_display_name(self):
        for rec in self:
            name = rec.product_tmpl_id.name or ""
            serial = rec.product_tmpl_id.serial_no
            if serial:
                # Ensure it never shows [default_code] Name
                rec.display_name = f"{name} [{serial}]"
            else:
                rec.display_name = name

    def name_get(self):
        res = []
        for rec in self:
            name = rec.product_tmpl_id.name or ""
            serial = rec.product_tmpl_id.serial_no
            res.append((rec.id, f"{name} [{serial}]" if serial else name))
        return res
