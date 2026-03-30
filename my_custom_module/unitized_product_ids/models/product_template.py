# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.tools.float_utils import float_compare


def _norm(v):
    v = (v or "").strip()
    return v.lower() if v else False


class ProductTemplate(models.Model):
    _inherit = "product.template"

    serial_no = fields.Char(string="Serial Number", index=True)
    imei1 = fields.Char(string="IMEI 1", index=True)
    imei2 = fields.Char(string="IMEI 2", index=True)

    product_condition = fields.Selection(
        selection=[
            ("new", "New"),
            ("used", "Used"),
        ],
        string="Product Condition",
        index=True,
        help="Condition/status of the unit. Can be extended by other modules using selection_add.",
    )

    is_unique_device = fields.Boolean(
        string="Unique Device",
        compute="_compute_is_unique_device",
        store=True,
    )

    @api.depends("serial_no", "imei1", "imei2")
    def _compute_is_unique_device(self):
        for rec in self:
            rec.is_unique_device = bool(rec.serial_no or rec.imei1 or rec.imei2)

    @api.depends("name", "serial_no", "default_code")
    def _compute_display_name(self):
        for rec in self:
            if rec.serial_no:
                rec.display_name = f"{rec.name} [{rec.serial_no}]"
            else:
                rec.display_name = rec.name or ""

    @api.constrains("categ_id", "serial_no", "imei1", "imei2")
    def _check_required_and_unique(self):
        """Server-side uniqueness + completeness enforcement.

        If a record is treated as a unique unit (any identifier entered), then:
        - Category must be set
        - serial_no, imei1, imei2 must all be set
        - serial_no must be globally unique (case-insensitive)
        - imei1 / imei2 must be globally unique across both fields (case-insensitive)
        """
        for rec in self:
            if not rec.is_unique_device:
                continue

            if not rec.categ_id:
                raise ValidationError(_("Product Category is required."))

            if not rec.serial_no :
                raise ValidationError(_("Serial Number is  required."))

            s = _norm(rec.serial_no)
            i1 = _norm(rec.imei1)
            i2 = _norm(rec.imei2)

            if i1 and i2 and i1 == i2:
                raise ValidationError(_("IMEI 1 and IMEI 2 cannot be the same."))

            # Serial uniqueness
            if s:
                dup = self.search_count([
                    ("id", "!=", rec.id),
                    ("serial_no", "=ilike", rec.serial_no.strip()),
                ])
                if dup:
                    raise ValidationError(_("Serial Number must be unique."))

            # IMEI1 uniqueness across both fields
            if i1:
                dup = self.search_count([
                    ("id", "!=", rec.id),
                    "|", ("imei1", "=ilike", rec.imei1.strip()), ("imei2", "=ilike", rec.imei1.strip()),
                ])
                if dup:
                    raise ValidationError(_("IMEI 1 is already used on another product."))

            # IMEI2 uniqueness across both fields
            if i2:
                dup = self.search_count([
                    ("id", "!=", rec.id),
                    "|", ("imei1", "=ilike", rec.imei2.strip()), ("imei2", "=ilike", rec.imei2.strip()),
                ])
                if dup:
                    raise ValidationError(_("IMEI 2 is already used on another product."))

    # -------------------------
    # Auto set initial on-hand = 1 for unique products
    # -------------------------
    def _get_default_stock_location_for_unique(self):
        """Pick a safe default internal location to hold the initial qty=1."""
        Warehouse = self.env["stock.warehouse"].sudo()
        wh = Warehouse.search([("company_id", "=", self.env.company.id)], limit=1)
        if wh and wh.lot_stock_id:
            return wh.lot_stock_id

        Location = self.env["stock.location"].sudo()
        loc = Location.search([("usage", "=", "internal")], limit=1)
        return loc

    def _ensure_unique_initial_onhand_one(self):
        Quant = self.env["stock.quant"].sudo()

        location = self._get_default_stock_location_for_unique()
        if not location:
            return

        for tmpl in self:
            if not tmpl.is_unique_device:
                continue

            product = tmpl.product_variant_id
            if not product:
                continue

            # If already has internal qty > 0, do nothing
            if float_compare(product.qty_available or 0.0, 0.0, precision_rounding=product.uom_id.rounding) > 0:
                continue

            # Set internal quantity to 1 (server-side)
            Quant.with_context(allow_unique_inventory_adjustment=True)._update_available_quantity(
                product, location, 1.0
            )

            # Enforce <= 1 globally
            Quant._check_total_internal_qty_le_one(product)

    # -------------------------
    # Create / Write
    # -------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            for k in ("serial_no", "imei1", "imei2"):
                if k in vals and vals[k]:
                    vals[k] = vals[k].strip()

            # Keep default_code aligned with serial_no (your display rule)
            if vals.get("serial_no"):
                vals["default_code"] = vals["serial_no"]

        records = super().create(vals_list)

        records._ensure_unique_initial_onhand_one()

        return records

    def write(self, vals):
        for k in ("serial_no", "imei1", "imei2"):
            if k in vals and vals[k]:
                vals[k] = vals[k].strip()

        if vals.get("serial_no"):
            vals["default_code"] = vals["serial_no"]

        res = super().write(vals)

        if any(k in vals for k in ("serial_no", "imei1", "imei2")):
            self._ensure_unique_initial_onhand_one()

        return res

    def name_get(self):
        res = []
        for rec in self:
            if rec.serial_no:
                res.append((rec.id, f"{rec.name} [{rec.serial_no}]"))
            else:
                res.append((rec.id, rec.name))
        return res
