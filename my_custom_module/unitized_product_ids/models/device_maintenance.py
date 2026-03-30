# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class StockDeviceMaintenance(models.Model):
    """Maintenance cycle at *unit* level (one unique-device product = one unit).

    This module intentionally does NOT use lots/serials; the unit identity is stored on
    product.template (serial_no / imei1 / imei2).

    This maintenance workflow supports starting maintenance from either:
    - Internal locations (warehouse, salespersons), or
    - Customer locations (Merchants / Customers)

    For moves involving customer locations, the picking type is selected automatically:
    - customer -> internal  : incoming (return-like)
    - internal -> customer  : outgoing
    - internal -> internal  : internal
    """

    _name = "stock.device.maintenance"
    _description = "Device Maintenance"
    _order = "id desc"

    name = fields.Char(string="Maintenance Reference", required=True, copy=False, default="New")

    product_id = fields.Many2one(
        "product.product",
        string="Device (Product)",
        required=True,
        ondelete="restrict",
        domain=[("product_tmpl_id.is_unique_device", "=", True)],
    )

    product_tmpl_id = fields.Many2one(
        related="product_id.product_tmpl_id",
        string="Product Template",
        store=True,
        readonly=True,
    )

    serial_no = fields.Char(related="product_tmpl_id.serial_no", string="Serial Number", store=True, readonly=True)
    imei1 = fields.Char(related="product_tmpl_id.imei1", string="IMEI 1", store=True, readonly=True)
    imei2 = fields.Char(related="product_tmpl_id.imei2", string="IMEI 2", store=True, readonly=True)

    merchant_id = fields.Many2one(
        "stock.merchant",
        string="Merchant",
        ondelete="restrict",
    )

    is_merchant_context = fields.Boolean(
        compute="_compute_is_merchant_context",
        store=False,
    )

    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("in_progress", "In Maintenance"),
            ("done", "Completed"),
            ("cancel", "Cancelled"),
        ],
        string="Status",
        default="draft",
        required=True,
        index=True,
    )

    # Allow selecting internal locations and customer locations (Merchants/Customers).
    source_location_id = fields.Many2one(
        "stock.location",
        string="Current Location (Before Maintenance)",
        ondelete="restrict",
        domain=[("usage", "in", ("internal", "customer"))],
    )

    maintenance_location_id = fields.Many2one(
        "stock.location",
        string="Maintenance Location",
        required=True,
        ondelete="restrict",
        domain=[("usage", "=", "internal"), ("is_maintenance_location", "=", True)],
    )

    return_location_id = fields.Many2one(
        "stock.location",
        string="Return Location (After Maintenance)",
        ondelete="restrict",
        domain=[("usage", "in", ("internal", "customer"))],
        help="If empty, the device will return to the original source location.",
    )

    requested_by = fields.Many2one("res.users", string="Requested By", default=lambda self: self.env.user, readonly=True)
    requested_date = fields.Datetime(string="Requested On", default=fields.Datetime.now, readonly=True)

    started_by = fields.Many2one("res.users", string="Started By", readonly=True)
    start_date = fields.Datetime(string="Started On", readonly=True)
    completed_by = fields.Many2one("res.users", string="Completed By", readonly=True)
    end_date = fields.Datetime(string="Completed On", readonly=True)

    notes = fields.Text(string="Notes")

    picking_to_maintenance_id = fields.Many2one(
        "stock.picking",
        string="Transfer To Maintenance",
        readonly=True,
        ondelete="restrict",
    )
    picking_return_id = fields.Many2one(
        "stock.picking",
        string="Return Transfer",
        readonly=True,
        ondelete="restrict",
    )

    # -------------------------
    # Defaults / Helpers
    # -------------------------
    @api.model
    def _default_maintenance_location(self):
        loc = self.env["stock.location"].search(
            [("usage", "=", "internal"), ("is_maintenance_location", "=", True)], limit=1
        )
        if loc:
            return loc.id
        loc = self.env.ref("unitized_product_ids.location_device_maintenance", raise_if_not_found=False)
        return loc.id if loc else False

@api.model
def _get_merchants_root_location(self):
    """Configured root location for Merchants (customer usage)."""
    return self.env.ref(
        "unitized_product_ids.location_merchants_customers",
        raise_if_not_found=False,
    )

@staticmethod
def _is_location_in_tree(location, ancestor):
    """True if `location` is `ancestor` or a child of it (based on parent_path)."""
    if not location or not ancestor:
        return False
    if location.id == ancestor.id:
        return True
    parent_path = location.parent_path or ""
    return f"/{ancestor.id}/" in parent_path

@api.depends("source_location_id", "return_location_id")
def _compute_is_merchant_context(self):
    root = self._get_merchants_root_location()
    for rec in self:
        rec.is_merchant_context = bool(
            root
            and (
                self._is_location_in_tree(rec.source_location_id, root)
                or self._is_location_in_tree(rec.return_location_id, root)
            )
        )

    @api.model
    def _get_qty_done_field(self):
        MoveLine = self.env["stock.move.line"]
        for fname in ("qty_done", "quantity", "quantity_done"):
            if fname in MoveLine._fields:
                return fname
        return None

    @api.model
    def _get_picking_type(self, code):
        """Return a picking type by code (incoming/outgoing/internal) for the current company."""
        PickingType = self.env["stock.picking.type"].sudo()
        return PickingType.search(
            [
                ("code", "=", code),
                "|",
                ("company_id", "=", self.env.company.id),
                ("company_id", "=", False),
            ],
            order="company_id desc, warehouse_id desc, id desc",
            limit=1,
        )

    @api.model
    def _picking_code_for_locations(self, src, dst):
        """Select picking type code based on source/destination usages."""
        src_usage = src.usage
        dst_usage = dst.usage

        if src_usage == "customer" and dst_usage == "internal":
            return "incoming"
        if src_usage == "internal" and dst_usage == "customer":
            return "outgoing"
        return "internal"

    @api.model
    def _get_current_location(self, product):
        """Return the single location where the unit exists (qty>0), internal or customer."""
        Quant = self.env["stock.quant"].sudo()
        quants = Quant.search(
            [
                ("product_id", "=", product.id),
                ("location_id.usage", "in", ("internal", "customer")),
                ("quantity", ">", 0),
            ]
        )
        if not quants:
            return False
        locs = quants.mapped("location_id")
        if len(locs) > 1:
            raise ValidationError(
                _(
                    "This unit exists in multiple locations (internal/customer). "
                    "Please correct stock first before starting maintenance."
                )
            )
        return locs[0]

    @api.model
    def _ensure_product_in_location(self, product, location):
        """Ensure product has qty>0 in the given location (or its children)."""
        Quant = self.env["stock.quant"].sudo()
        q = Quant.search(
            [
                ("product_id", "=", product.id),
                ("location_id", "child_of", location.id),
                ("quantity", ">", 0),
            ],
            limit=1,
        )
        if not q:
            raise ValidationError(
                _(
                    "This device is not available in the selected source location. "
                    "Please select the correct current location."
                )
            )

    def _create_and_validate_transfer(self, product, src, dst, origin, merchant=None):
        code = self._picking_code_for_locations(src, dst)
        picking_type = self._get_picking_type(code)
        if not picking_type:
            raise ValidationError(_("%s picking type not found.") % code)

        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": picking_type.id,
                "location_id": src.id,
                "location_dest_id": dst.id,
                "origin": origin,
                    "merchant_id": merchant.id if merchant else False,
            }
        )

        move = self.env["stock.move"].create(
            {
                "name": product.display_name,
                "product_id": product.id,
                "product_uom_qty": 1.0,
                "product_uom": product.uom_id.id,
                "location_id": src.id,
                "location_dest_id": dst.id,
                "picking_id": picking.id,
            }
        )

        picking.action_confirm()
        picking.action_assign()

        qty_done_field = self._get_qty_done_field()
        if not qty_done_field:
            raise ValidationError(_("Unable to determine the Done Quantity field on move lines."))

        mls = move.move_line_ids
        if not mls:
            vals = {
                "move_id": move.id,
                "picking_id": picking.id,
                "product_id": product.id,
                "product_uom_id": product.uom_id.id,
                "location_id": src.id,
                "location_dest_id": dst.id,
                qty_done_field: 1.0,
            }
            self.env["stock.move.line"].create(vals)
        else:
            for ml in mls:
                setattr(ml, qty_done_field, 1.0)

        picking.with_context(skip_backorder=True).button_validate()
        return picking

    # -------------------------
    # ORM
    # -------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = self.env["ir.sequence"].next_by_code("stock.device.maintenance") or "New"
            if not vals.get("maintenance_location_id"):
                vals["maintenance_location_id"] = self._default_maintenance_location()

        recs = super().create(vals_list)

        for rec in recs:
            if rec.product_id and not rec.source_location_id:
                loc = rec._get_current_location(rec.product_id)
                rec.source_location_id = loc.id if loc else False
            if not rec.return_location_id and rec.source_location_id:
                rec.return_location_id = rec.source_location_id.id

        return recs

    @api.onchange("product_id")
    def _onchange_product_id_set_locations(self):
        for rec in self:
            if not rec.product_id:
                rec.source_location_id = False
                return
            loc = rec._get_current_location(rec.product_id)
            rec.source_location_id = loc.id if loc else False
            if not rec.return_location_id:
                rec.return_location_id = rec.source_location_id

    @api.constrains("product_id")
    def _check_product_is_unique_device(self):
        for rec in self:
            if rec.product_id and not rec.product_id.product_tmpl_id.is_unique_device:
                raise ValidationError(_("Maintenance is allowed only for unique device products."))

    # -------------------------
    # Actions
    # -------------------------
    def action_start_maintenance(self):
        for rec in self:
            if rec.state != "draft":
                continue
            if not rec.product_id:
                raise ValidationError(_("Please select a device (product)."))
            if not rec.maintenance_location_id:
                raise ValidationError(_("Please select a maintenance location."))

            src = rec.source_location_id or rec._get_current_location(rec.product_id)
            if not src:
                raise ValidationError(_("This unit is not available in any internal/customer location."))

            # Merchant requirement (server-side): required when source or destination is under Merchants root.
            merchants_root = rec._get_merchants_root_location()
            involves_merchant_start = bool(merchants_root and rec._is_location_in_tree(src, merchants_root))
            if involves_merchant_start and not rec.merchant_id:
                raise ValidationError(_("Merchant is required when the transfer is from or to a Merchant location."))

            rec._ensure_product_in_location(rec.product_id, src)

            if src.id == rec.maintenance_location_id.id:
                raise ValidationError(_("The unit is already in the maintenance location."))

            picking = rec._create_and_validate_transfer(rec.product_id, src, rec.maintenance_location_id, rec.name, merchant=rec.merchant_id if involves_merchant_start else None)

            rec.picking_to_maintenance_id = picking.id
            rec.started_by = self.env.user.id
            rec.start_date = fields.Datetime.now()
            rec.state = "in_progress"

    def action_complete_maintenance(self):
        for rec in self:
            if rec.state != "in_progress":
                continue

            if not rec.return_location_id:
                rec.return_location_id = rec.source_location_id

            if not rec.return_location_id:
                raise ValidationError(_("Return location is required to complete maintenance."))

            merchants_root = rec._get_merchants_root_location()
            involves_merchant_complete = bool(merchants_root and rec._is_location_in_tree(rec.return_location_id, merchants_root))
            if involves_merchant_complete and not rec.merchant_id:
                raise ValidationError(_("Merchant is required when the transfer is from or to a Merchant location."))


            picking = rec._create_and_validate_transfer(
                rec.product_id, rec.maintenance_location_id, rec.return_location_id, rec.name, merchant=rec.merchant_id if involves_merchant_complete else None
            )

            rec.picking_return_id = picking.id
            rec.completed_by = self.env.user.id
            rec.end_date = fields.Datetime.now()
            rec.state = "done"

    def action_cancel(self):
        for rec in self:
            if rec.state in ("done",):
                raise ValidationError(_("You cannot cancel a completed maintenance."))
            rec.state = "cancel"

    def action_reset_to_draft(self):
        for rec in self:
            if rec.state != "cancel":
                continue
            rec.state = "draft"