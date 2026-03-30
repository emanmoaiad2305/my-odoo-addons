# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class StockPicking(models.Model):
    _inherit = "stock.picking"

    # -------------------------
    # Maintenance return outcome (Maintenance -> Stock)
    # -------------------------
    # We define these fields directly on stock.picking (instead of a separate
    # python file) to ensure they always exist when the picking form view is
    # validated during module upgrades.
    maintenance_device_status = fields.Selection(
        selection=[
            ("done", "Maintenance Done"),
            ("rejected", "Maintenance Rejected"),
        ],
        string="Device Status",
        tracking=True,
        help="Outcome of the maintenance work for the returned device.",
    )

    maintenance_payment_status = fields.Selection(
        selection=[
            ("done", "Done"),
            ("pending", "Pending"),
            ("free", "Free"),
        ],
        string="Maintenance Payment Status",
        tracking=True,
    )

    maintenance_description = fields.Text(
        string="Maintenance Description",
        tracking=True,
    )

    # -------------------------
    # Stock -> Maintenance assignment
    # -------------------------
    maintenance_company = fields.Selection(
        selection=[
            ("see", "SEE"),
            ("geidea", "Geidea"),
            ("gama", "Gama"),
            ("gadara", "Gadara"),
        ],
        string="Maintenance Company",
        tracking=True,
        help="Required when transferring a unit from WH/Stock to the Maintenance location.",
    )

    # -------------------------
    # Merchant (shown/required only when transfer involves Merchant locations)
    # -------------------------
    merchant_id = fields.Many2one(
        "stock.merchant",
        string="Merchant",
        ondelete="restrict",
    )

    # Keep integer stored for DB logic/sorting if needed
    merchant_code = fields.Integer(
        related="merchant_id.merchant_code",
        string="Merchant ID (Int)",
        store=True,
        readonly=True,
    )

    # Display-safe (no thousands separators)
    merchant_code_text = fields.Char(
        related="merchant_id.merchant_code_text",
        string="Merchant ID",
        store=True,
        readonly=True,
    )

    merchant_name = fields.Char(
        related="merchant_id.name",
        string="Merchant Name",
        store=True,
        readonly=True,
    )

    # -------------------------
    # Warehouse -> Salesperson status
    # -------------------------
    # IMPORTANT: Keep the full commercial status list below.
    # This field is required server-side for Warehouse -> Salesperson (and Salesperson -> Merchant).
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
        help="Shown only for Warehouse -> Staff transfers.",
    )

    maintenance_cost = fields.Float(
        string="Maintenance Cost",
        help=(
            "Required when returning a unit from Maintenance to Stock. "
            "The value will be added to the unit's cost (standard price) on validation."
        ),
    )

    # -------------------------
    # Maintenance cycle (Merchant -> Stock intake, then Maintenance -> Salesperson -> Merchant)
    # -------------------------
    maintenance_transfer = fields.Boolean(
        string="Maintenance",
        help=(
            "Check this only when the transfer is Merchant -> Stock as a maintenance intake."
        ),
    )

    malfunction = fields.Text(
        string="Malfunction",
        help="Describe the malfunction when returning a unit from Merchant to Stock for maintenance.",
        tracking=True,
    )

    maintenance_return = fields.Boolean(
        string="Returned From Maintenance",
        help="Check this when returning a unit from Maintenance to Stock.",
        tracking=True,
    )

    # -------------------------
    # Computed flags for UI
    # -------------------------
    is_merchant_transfer = fields.Boolean(
        compute="_compute_transfer_flags",
        store=False,
    )

    is_warehouse_to_salesman_transfer = fields.Boolean(
        compute="_compute_transfer_flags",
        store=False,
    )

    # Salesperson -> Merchant (used to restrict selectable products)
    is_salesman_to_merchant_transfer = fields.Boolean(
        compute="_compute_transfer_flags",
        store=False,
    )

    # Merchant -> Stock (used to show the maintenance checkbox)
    is_merchant_to_stock_transfer = fields.Boolean(
        compute="_compute_transfer_flags",
        store=False,
    )

    # Stock -> Maintenance (used to show maintenance company)
    is_stock_to_maintenance_transfer = fields.Boolean(
        compute="_compute_transfer_flags",
        store=False,
    )

    # Stock -> Salesperson, where at least one moved unit is currently in maintenance
    is_return_from_maintenance_transfer = fields.Boolean(
        compute="_compute_transfer_flags",
        store=False,
    )

    # -------------------------------------------------
    # From Maintenance flag (user-controlled)
    # -------------------------------------------------
    # The business requires a manual checkbox that the user can tick to explicitly
    # mark that the units in this transfer are coming from maintenance.
    #
    # We still compute a *suggested* value (from_maintenance_auto) based on the unit
    # flags, but the stored checkbox below is editable in Draft only.
    from_maintenance = fields.Boolean(
        string="From Maintenance",
        tracking=True,
        copy=False,
        help="Tick to mark that the transferred units are coming from maintenance.",
    )

    from_maintenance_auto = fields.Boolean(
        compute="_compute_from_maintenance_auto",
        store=False,
        help="System suggestion based on unit maintenance flags.",
    )

    # Allowed products for Salesperson -> Merchant transfers.
    # (Computed from quants in the salesperson source location.)
    allowed_product_ids = fields.Many2many(
        "product.product",
        compute="_compute_allowed_product_ids",
        store=False,
        string="Allowed Products",
    )

    # -------------------------
    # Helpers
    # -------------------------
    def _get_merchants_root_location(self):
        """Configured root location for Merchants."""
        return self.env.ref(
            "unitized_product_ids.location_merchants_customers",
            raise_if_not_found=False,
        )

    def _find_warehouse_for_picking(self):
        """Best-effort warehouse resolution for this picking.

        We prefer the picking type warehouse, then attempt to infer from locations.
        """
        self.ensure_one()
        wh = getattr(self.picking_type_id, "warehouse_id", False)
        if wh:
            return wh

        Warehouse = self.env["stock.warehouse"]
        warehouses = Warehouse.search([("company_id", "=", (self.company_id or self.env.company).id)])
        if not warehouses:
            return False

        # Try to infer from either source or destination being under a warehouse stock location.
        for candidate in warehouses:
            stock_loc = candidate.lot_stock_id
            if stock_loc and (
                self._is_location_in_tree(self.location_id, stock_loc)
                or self._is_location_in_tree(self.location_dest_id, stock_loc)
            ):
                return candidate

        return warehouses[:1]

    def _get_maintenance_location(self, create=False):
        """Return the internal Maintenance location for the picking's warehouse.

        Preferred structure (as agreed): WH/Stock/Maintenance (child of warehouse.lot_stock_id).

        Important: some databases may already contain a manually created "WH/Maintenance" location
        under the warehouse view. To avoid false classification (treating maintenance returns as
        normal Stock -> Salesperson transfers), we:
          1) First look for Maintenance directly under WH/Stock
          2) If not found, look for any internal "Maintenance" location within the warehouse view tree
          3) If create=True, create it under WH/Stock when possible (otherwise under the view location)
        """
        self.ensure_one()
        wh = self._find_warehouse_for_picking()
        if not wh:
            return False

        Location = self.env["stock.location"].sudo()
        base_domain = [("usage", "=", "internal"), ("name", "=", "Maintenance")]

        # 1) Preferred: WH/Stock/Maintenance
        loc = False
        if wh.lot_stock_id:
            loc = Location.search(base_domain + [("location_id", "=", wh.lot_stock_id.id)], limit=1)

        # 2) Fallback: any internal "Maintenance" inside this warehouse view tree
        if not loc and wh.view_location_id and "parent_path" in Location._fields:
            loc = Location.search(
                base_domain + [("parent_path", "like", f"%/{wh.view_location_id.id}/%")],
                limit=1,
            )

        if loc or not create:
            return loc

        # 3) Create: under WH/Stock when possible, else under warehouse view
        parent_loc = wh.lot_stock_id or wh.view_location_id
        if not parent_loc:
            return False

        return Location.create({"name": "Maintenance", "usage": "internal", "location_id": parent_loc.id})

    @staticmethod
    def _is_location_in_tree(location, ancestor):
        """True if `location` is `ancestor` or a child of it (based on parent_path)."""
        if not location or not ancestor:
            return False
        if location.id == ancestor.id:
            return True
        parent_path = location.parent_path or ""
        return f"/{ancestor.id}/" in parent_path

    @staticmethod
    def _is_salesperson_location(location):
        """Best-effort detection of 'Salesperson' internal locations.

        Primary signal is the explicit boolean `is_salesman_location` (kept for backward
        compatibility). However, in some deployments salesperson locations are managed
        purely by naming convention (e.g. WH/Salespersons/SP-Ali). To keep the UI and
        server-side rules consistent, we treat a location as salesperson when:
          - is_salesman_location is True, OR
          - complete_name contains 'salesperson(s)', OR
          - name starts with 'SP-'.
        """
        if not location:
            return False

        if getattr(location, "is_salesman_location", False):
            return True

        name = (location.name or "").strip().lower()
        complete = (getattr(location, "complete_name", "") or "").strip().lower()

        if name.startswith("sp-"):
            return True

        return ("salesperson" in complete) or ("salespersons" in complete)

    @api.depends("location_id", "location_dest_id", "move_line_ids.product_id")
    def _compute_transfer_flags(self):
        merchants_root = self._get_merchants_root_location()

        for picking in self:
            # Merchant transfer: from OR to merchant root (or any of its children)
            picking.is_merchant_transfer = bool(
                merchants_root
                and (
                    self._is_location_in_tree(picking.location_id, merchants_root)
                    or self._is_location_in_tree(picking.location_dest_id, merchants_root)
                )
            )

            maintenance_loc = picking._get_maintenance_location(create=False)
            wh = picking._find_warehouse_for_picking()
            stock_loc = wh.lot_stock_id if wh else False

            # Warehouse -> Salesperson transfer (NORMAL assignment only):
            # - both internal
            # - destination is a "salesman location"
            # - source is NOT the Maintenance location
            # Note: we use getattr() so it won't crash if the field isn't installed yet.
            src = picking.location_id
            dst = picking.location_dest_id
            src_is_sp = self._is_salesperson_location(src)
            dst_is_sp = self._is_salesperson_location(dst)
            picking.is_warehouse_to_salesman_transfer = bool(
                src
                and dst
                and src.usage == "internal"
                and (not maintenance_loc or src.id != maintenance_loc.id)
                and not src_is_sp
                and dst_is_sp
            )

            # Salesperson -> Merchant transfer:
            # - source is an internal salesperson location
            # - destination is under the Merchants root location
            picking.is_salesman_to_merchant_transfer = bool(
                merchants_root
                and src
                and dst
                and src.usage == "internal"
                and src_is_sp
                and self._is_location_in_tree(dst, merchants_root)
            )

            # Merchant -> Stock transfer:
            picking.is_merchant_to_stock_transfer = bool(
                merchants_root
                and src
                and dst
                and self._is_location_in_tree(src, merchants_root)
                and not self._is_location_in_tree(dst, merchants_root)
            )

            # Stock -> Maintenance transfer (Step 2 in the maintenance cycle)
            picking.is_stock_to_maintenance_transfer = bool(
                maintenance_loc
                and stock_loc
                and src
                and dst
                and src.usage == "internal"
                and dst.usage == "internal"
                and self._is_location_in_tree(src, stock_loc)
                and dst.id == maintenance_loc.id
            )

            # Return from maintenance (Maintenance -> Salesperson + at least one unit in maintenance)
            picking.is_return_from_maintenance_transfer = bool(
                src
                and dst
                and src.usage == "internal"
                and maintenance_loc
                and src.id == maintenance_loc.id
                and dst_is_sp
                and any(
                    p.maintenance_active
                    for p in (
                        picking.move_line_ids.mapped("product_id")
                        or getattr(picking, "move_ids", self.env["stock.move"]).mapped("product_id")
                    )
                    if p
                )
            )

            # Note: enforcement of where maintenance_transfer is allowed/required is done
            # via server-side constraints and button_validate checks.

    def _get_allowed_products_salesman_to_merchant(self):
        """Return product.product records that are available in the salesperson source location."""
        self.ensure_one()
        if not self.is_salesman_to_merchant_transfer or not self.location_id:
            return self.env["product.product"]

        Quant = self.env["stock.quant"]
        quants = Quant.search([
            ("location_id", "=", self.location_id.id),
            ("quantity", ">", 0),
            ("product_id.active", "=", True),
        ])
        return quants.mapped("product_id")

    @api.depends("location_id", "location_dest_id")
    def _compute_allowed_product_ids(self):
        for picking in self:
            picking.allowed_product_ids = picking._get_allowed_products_salesman_to_merchant()

    @api.depends("location_id", "location_dest_id", "move_line_ids", "move_ids")
    def _compute_from_maintenance_auto(self):
        """Compute the *suggested* From Maintenance indicator.

        This is used only to help users by auto-ticking the stored checkbox when
        we can infer the transfer contains units that returned from maintenance.
        """
        StockMove = self.env["stock.move"]
        for picking in self:
            flag = bool(getattr(picking, "is_return_from_maintenance_transfer", False))

            if not flag and (
                getattr(picking, "is_warehouse_to_salesman_transfer", False)
                or getattr(picking, "is_salesman_to_merchant_transfer", False)
            ):
                products = picking.move_line_ids.mapped("product_id")
                if not products:
                    products = getattr(picking, "move_ids", StockMove).mapped("product_id")

                flag = any(
                    getattr(p, "maintenance_return_pending_assignment", False)
                    for p in products
                    if p
                )

            picking.from_maintenance_auto = flag

    @api.onchange("location_id", "location_dest_id", "move_line_ids", "move_ids")
    def _onchange_default_from_maintenance(self):
        """If the system infers 'from maintenance', tick the stored checkbox by default."""
        for picking in self:
            if picking.state and picking.state != "draft":
                continue
            if picking.from_maintenance_auto and not picking.from_maintenance:
                picking.from_maintenance = True

    # -------------------------
    # Server-side validation
    # -------------------------
    @api.constrains("location_id", "location_dest_id", "merchant_id")
    def _check_merchant_required_on_merchant_transfers(self):
        merchants_root = self._get_merchants_root_location()

        for picking in self:
            involves_merchant = bool(
                merchants_root
                and (
                    self._is_location_in_tree(picking.location_id, merchants_root)
                    or self._is_location_in_tree(picking.location_dest_id, merchants_root)
                )
            )

            if involves_merchant and not picking.merchant_id:
                raise ValidationError(
                    _("Merchant is required when the transfer is from or to a Merchant location.")
                )

    

    # -------------------------
    # Maintenance return helpers
    # -------------------------
    def _is_maintenance_to_sales_transfer(self):
        """True when this picking is Maintenance -> Salesperson."""
        self.ensure_one()
        maintenance_loc = self._get_maintenance_location(create=False)
        return bool(
            maintenance_loc
            and self.location_id
            and self.location_dest_id
            and self.location_id.id == maintenance_loc.id
            and getattr(self.location_dest_id, "is_salesman_location", False)
        )

    def _is_stock_to_maintenance_transfer(self):
        """True when this picking is WH/Stock -> Maintenance (step 2)."""
        self.ensure_one()
        maintenance_loc = self._get_maintenance_location(create=False)
        wh = self._find_warehouse_for_picking()
        stock_loc = wh.lot_stock_id if wh else False
        return bool(
            maintenance_loc
            and stock_loc
            and self.location_id
            and self.location_dest_id
            and self.location_id.usage == "internal"
            and self.location_dest_id.usage == "internal"
            and self._is_location_in_tree(self.location_id, stock_loc)
            and self.location_dest_id.id == maintenance_loc.id
        )

    def _get_required_status_for_maintenance_return(self, products):
        """Return the single required status stored on products for maintenance return."""
        statuses = [s for s in products.mapped('maintenance_old_transfer_status') if s]
        # If any product is missing the status, we treat that as a data integrity problem.
        if len(statuses) != len(products):
            return False
        return statuses[0] if len(set(statuses)) == 1 else None

    @api.onchange('location_id', 'location_dest_id', 'move_line_ids')
    def _onchange_set_status_for_maintenance_return(self):
        """Auto-fill Status on Maintenance -> Salesperson (default from old status), but keep it editable."""
        for picking in self:
            if not picking._is_maintenance_to_sales_transfer():
                continue
            products = picking._unique_device_products_in_picking()
            if not products:
                continue
            required = picking._get_required_status_for_maintenance_return(products)
            # Only set a default if the user has not chosen a status yet.
            if required and not picking.transfer_status:
                picking.transfer_status = required

    @api.onchange("location_id", "location_dest_id")
    def _onchange_clear_maintenance_when_not_merchant_to_stock(self):
        # UI convenience only; server-side constraint below is the real guardrail.
        for picking in self:
            if picking.maintenance_transfer and not getattr(picking, "is_merchant_to_stock_transfer", False):
                picking.maintenance_transfer = False

    @api.constrains("location_id", "location_dest_id", "maintenance_transfer")
    def _check_maintenance_flag_scope(self):
        merchants_root = self._get_merchants_root_location()
        for picking in self:
            if not picking.maintenance_transfer:
                continue
            src = picking.location_id
            dst = picking.location_dest_id
            is_merchant_to_stock = bool(
                merchants_root
                and src
                and dst
                and self._is_location_in_tree(src, merchants_root)
                and not self._is_location_in_tree(dst, merchants_root)
            )
            if not is_merchant_to_stock:
                raise ValidationError(_(
                    "Maintenance can only be checked for Merchant -> Stock transfers."
                ))

    @api.constrains("location_id", "location_dest_id", "transfer_status")
    def _check_status_required_on_warehouse_to_salesman_transfers(self):
        for picking in self:
            if (
                (picking.is_warehouse_to_salesman_transfer or picking.is_salesman_to_merchant_transfer)
                and not picking.transfer_status
            ):
                raise ValidationError(_(
                    "Status is required for Warehouse -> Staff and Staff -> Merchant transfers."
                ))

    # -------------------------------------------------
    # Maintenance / custody server-side enforcement
    # -------------------------------------------------
    def _unique_device_products_in_picking(self):
        """Return product.product recordset for unique-device lines in this picking."""
        self.ensure_one()
        products = (self.move_line_ids.mapped("product_id") or getattr(self, "move_ids", self.env["stock.move"]).mapped("product_id"))
        return products.filtered(lambda p: p and p.product_tmpl_id.is_unique_device)

    def _apply_maintenance_cost_to_product(self, product, add_cost):
        """Increase cost of a single unit product after maintenance.

        Because each physical unit is represented by its own product in this module, increasing
        standard_price affects only that unit.
        """
        if not add_cost or add_cost <= 0.0:
            return

        company = self.company_id or self.env.company
        tmpl = product.product_tmpl_id.with_company(company)
        new_price = (tmpl.standard_price or 0.0) + add_cost

        # Prefer Odoo's accounting-aware method when available.
        # (Method names can vary depending on installed apps.)
        try:
            if hasattr(tmpl, "_change_standard_price"):
                tmpl._change_standard_price(new_price)
            else:
                tmpl.standard_price = new_price
        except Exception:
            tmpl.standard_price = new_price

        product.write({
            "maintenance_last_cost": add_cost,
            "maintenance_last_cost_date": fields.Datetime.now(),
        })

    
def _post_validate_update_custody_and_maintenance(self):
    """Update custody fields on unique-device products after a picking is validated.

    Maintenance cycle (as per agreed business flow):
      1) Merchant -> WH/Stock (maintenance intake)  : maintenance_transfer=True + malfunction => set unit to Waiting for Maintenance
      2) WH/Stock -> Maintenance                    : allowed only for units Waiting for Maintenance => mark In Maintenance
      3) Maintenance -> WH/Stock                    : maintenance_return=True + cost/payment/description => close maintenance, flag "from maintenance"
      4) WH/Stock -> Salesperson                    : normal assignment, but if unit is flagged "from maintenance" it must remain traceable
      5) Salesperson -> Merchant                    : final delivery; clears "from maintenance" flag

    All enforcement is server-side via this post-validate hook + button_validate guardrails.
    """
    self.ensure_one()

    products = self._unique_device_products_in_picking()
    if not products:
        return

    merchants_root = self._get_merchants_root_location()
    maintenance_loc = self._get_maintenance_location(create=True)
    wh = self._find_warehouse_for_picking()
    stock_loc = wh.lot_stock_id if wh else False

    src = self.location_id
    dst = self.location_dest_id

    # Helper: safe tree check
    def _in_tree(loc, ancestor):
        return bool(loc and ancestor and self._is_location_in_tree(loc, ancestor))

    # Classify transfer
    is_wh_to_sales = bool(
        src and dst
        and src.usage == "internal" and dst.usage == "internal"
        and (not maintenance_loc or src.id != maintenance_loc.id)
        and not getattr(src, "is_salesman_location", False)
        and getattr(dst, "is_salesman_location", False)
    )

    is_sales_to_merchant = bool(
        merchants_root and src and dst
        and src.usage == "internal"
        and getattr(src, "is_salesman_location", False)
        and _in_tree(dst, merchants_root)
    )

    is_merchant_to_stock = bool(
        merchants_root and src and dst
        and _in_tree(src, merchants_root)
        and not _in_tree(dst, merchants_root)
    )

    is_stock_to_maintenance = bool(
        maintenance_loc and stock_loc and src and dst
        and src.usage == "internal" and dst.usage == "internal"
        and _in_tree(src, stock_loc)
        and dst.id == maintenance_loc.id
    )

    is_maintenance_to_stock = bool(
        maintenance_loc and stock_loc and src and dst
        and src.usage == "internal" and dst.usage == "internal"
        and src.id == maintenance_loc.id
        and _in_tree(dst, stock_loc)
    )

    is_maintenance_to_sales = bool(
        maintenance_loc and src and dst
        and src.usage == "internal" and dst.usage == "internal"
        and src.id == maintenance_loc.id
        and getattr(dst, "is_salesman_location", False)
    )

    # -------------------------------------------------
    # 1) Merchant -> Stock (maintenance intake)
    # -------------------------------------------------
    if is_merchant_to_stock and self.maintenance_transfer:
        if not self.merchant_id:
            raise ValidationError(_("Merchant is required for maintenance intake."))

        # Require malfunction description for maintenance intake
        if not (self.malfunction or "").strip():
            raise ValidationError(_("Malfunction is required for maintenance intake (Merchant -> Stock)."))

        # Enforce: destination cannot be the Maintenance location directly
        if maintenance_loc and dst.id == maintenance_loc.id:
            raise ValidationError(_(
                "For maintenance intake, the destination must be WH/Stock first (not the Maintenance location)."
            ))

        for p in products:
            if getattr(p, "maintenance_active", False):
                raise ValidationError(_(
                    "Product %(prod)s is already in maintenance."
                ) % {"prod": p.display_name})

            if p.assigned_merchant_id != self.merchant_id:
                raise ValidationError(_(
                    "Maintenance intake requires the product to currently be assigned to the same Merchant.\n"
                    "Product: %(prod)s\nExpected Merchant: %(exp)s\nPicking Merchant: %(pick)s"
                ) % {
                    "prod": p.display_name,
                    "exp": (p.assigned_merchant_id.display_name or "-"),
                    "pick": (self.merchant_id.display_name or "-"),
                })

            if not p.assigned_salesman_location_id:
                raise ValidationError(_(
                    "Maintenance intake requires the product to have a previous Staff assignment.\n"
                    "Product: %(prod)s"
                ) % {"prod": p.display_name})

            p.write({
                "maintenance_active": True,
                "maintenance_status": "waiting",
                "maintenance_old_salesman_location_id": p.assigned_salesman_location_id.id,
                "maintenance_old_merchant_id": p.assigned_merchant_id.id,
                "maintenance_old_transfer_status": p.assigned_transfer_status,
                "assigned_salesman_location_id": False,
                "assigned_merchant_id": False,
                "assigned_transfer_status": False,
            })

        # No auto move: step (2) must be an explicit Stock -> Maintenance transfer.
        return

    # -------------------------------------------------
    # 2) Stock -> Maintenance
    # -------------------------------------------------
    if is_stock_to_maintenance:
        non_waiting = products.filtered(lambda p: not p.maintenance_active or p.maintenance_status != "waiting")
        if non_waiting:
            raise ValidationError(_(
                "Stock -> Maintenance is allowed only for units in 'Waiting for Maintenance'."
            ))

        if not self.maintenance_company:
            raise ValidationError(_("Maintenance Company is required for Stock -> Maintenance transfers."))

        products.write({
            "maintenance_status": "in_maintenance",
            "maintenance_company": self.maintenance_company,
        })
        return

    # -------------------------------------------------
    # Block: Maintenance -> Salesperson (not allowed in this flow)
    # -------------------------------------------------
    if is_maintenance_to_sales:
        raise ValidationError(_(
            "Maintenance return must go to WH/Stock first (Maintenance -> Stock), then Stock -> Staff."
        ))

    # -------------------------------------------------
    # 3) Maintenance -> Stock (return from maintenance)
    # -------------------------------------------------
    if is_maintenance_to_stock:
        # User acknowledgement checkbox (required server-side)
        if not self.maintenance_return:
            raise ValidationError(_("Please check 'Returned From Maintenance' before validating this transfer."))

        # Require payment status
        if not getattr(self, "maintenance_payment_status", False):
            raise ValidationError(_("Maintenance Payment Status is required for Maintenance -> Stock transfers."))

        # Require device status (maintenance outcome)
        if not getattr(self, "maintenance_device_status", False):
            raise ValidationError(_("Device Status is required for Maintenance -> Stock transfers."))

        # Cost rules: allow 0 only when payment status is Free
        if getattr(self, "maintenance_payment_status", False) == "free":
            if self.maintenance_cost and self.maintenance_cost < 0.0:
                raise ValidationError(_("Maintenance Cost cannot be negative."))
        else:
            if not self.maintenance_cost or self.maintenance_cost <= 0.0:
                raise ValidationError(_("Maintenance Cost is required for Maintenance -> Stock transfers."))

        # Must contain only units that are in maintenance and physically in maintenance
        non_maint = products.filtered(lambda p: not p.maintenance_active or p.maintenance_status != "in_maintenance")
        if non_maint:
            raise ValidationError(_(
                "Maintenance -> Stock must contain only units currently 'In Maintenance'."
            ))

        # Apply cost (per unit) and store maintenance bookkeeping
        for p in products:
            self._apply_maintenance_cost_to_product(p, self.maintenance_cost or 0.0)

        now = fields.Datetime.now()
        products.write({
            "maintenance_active": False,
            "maintenance_status": "none",
            "maintenance_return_pending_assignment": True,
            "maintenance_last_payment_status": getattr(self, "maintenance_payment_status", False),
            "maintenance_last_description": getattr(self, "maintenance_description", False),
            "maintenance_last_device_status": getattr(self, "maintenance_device_status", False),
            "maintenance_last_return_date": now,
        })
        return

    # -------------------------------------------------
    # 4) Stock -> Salesperson (normal assignment; may be "from maintenance")
    # -------------------------------------------------
    if is_wh_to_sales:
        # Block assignment of units still in maintenance (waiting or in progress)
        in_maint = products.filtered(lambda p: getattr(p, "maintenance_active", False))
        if in_maint:
            raise ValidationError(_(
                "You cannot assign units that are still in maintenance using Stock -> Staff. "
                "Return them from Maintenance to Stock first."
            ))

        products.write({
            "assigned_salesman_location_id": dst.id,
            "assigned_merchant_id": False,
            "assigned_transfer_status": self.transfer_status,
        })
        # If the user explicitly marks this transfer as 'From Maintenance',
        # ensure the unit-level flag is set so that step (5) can enforce/clear it.
        if self.from_maintenance:
            products.write({"maintenance_return_pending_assignment": True})

        # Keep maintenance_return_pending_assignment to support step (5) reporting and flagging.
        return

    # -------------------------------------------------
    # 5) Salesperson -> Merchant
    # -------------------------------------------------
    if is_sales_to_merchant:
        if not self.merchant_id:
            raise ValidationError(_("Merchant is required for Staff -> Merchant transfers."))

        if not self.transfer_status:
            raise ValidationError(_("Status is required for Staff -> Merchant transfers."))

        # Treat the whole picking as a "from maintenance" delivery if the user checked the box.
        from_maint = products if self.from_maintenance else products.filtered(
            lambda p: getattr(p, "maintenance_return_pending_assignment", False)
        )
        if from_maint and len(from_maint) != len(products):
            raise ValidationError(_(
                "You cannot mix 'from maintenance' units with normal units in the same Staff -> Merchant transfer."
            ))

        # Persist custody
        products.write({
            "assigned_salesman_location_id": src.id,
            "assigned_merchant_id": self.merchant_id.id,
            "assigned_transfer_status": self.transfer_status,
        })

        # If this delivery is after maintenance, close the flagging and clear old snapshots
        if from_maint:
            products.write({
                "maintenance_return_pending_assignment": False,
                "maintenance_old_salesman_location_id": False,
                "maintenance_old_merchant_id": False,
                "maintenance_old_transfer_status": False,
            })
        return

    # Other transfers: no special custody/maintenance actions.
    return


    # -------------------------------------------------
    # Internal: auto-move units from Stock to Maintenance
    # (kept for backward compatibility, but not used in the revised flow)
    # -------------------------------------------------
    def _auto_move_units_to_maintenance(self, products, from_location, maintenance_location):
        """Create and validate an internal picking Stock -> Maintenance for the given unit-products."""
        self.ensure_one()
        if not products or not from_location or not maintenance_location:
            return

        # Use the same internal picking type if possible.
        picking_type = self.picking_type_id
        if picking_type and picking_type.code != "internal":
            picking_type = self.env["stock.picking.type"].search(
                [
                    ("code", "=", "internal"),
                    ("warehouse_id", "=", getattr(self.picking_type_id, "warehouse_id", False).id or False),
                ],
                limit=1,
            ) or self.env["stock.picking.type"].search([( "code", "=", "internal")], limit=1)

        new_picking = self.env["stock.picking"].sudo().create(
            {
                "picking_type_id": picking_type.id if picking_type else False,
                "location_id": from_location.id,
                "location_dest_id": maintenance_location.id,
                "company_id": (self.company_id or self.env.company).id,
                "origin": (self.name or "") + " - Maintenance Intake",
            }
        )

        # Build moves and move lines (qty_done=1 for each unit)
        Move = self.env["stock.move"].sudo()
        MoveLine = self.env["stock.move.line"].sudo()
        qty_field = "qty_done" if "qty_done" in MoveLine._fields else ("quantity" if "quantity" in MoveLine._fields else "qty_done")

        for product in products:
            move_vals = {
                "product_id": product.id,
                "product_uom_qty": 1.0,
                # Odoo 18 compatibility: stock.move uses 'product_uom' (not 'product_uom_id')
                "product_uom": product.uom_id.id,
                "location_id": from_location.id,
                "location_dest_id": maintenance_location.id,
                "picking_id": new_picking.id,
            }
            # Odoo version compatibility: some versions have 'name', others rely on description fields.
            if "name" in Move._fields:
                move_vals["name"] = product.display_name
            elif "description_picking" in Move._fields:
                move_vals["description_picking"] = product.display_name

            move = Move.create(move_vals)
            # Find the lot/serial from the original intake picking move line
            lot = self.move_line_ids.filtered(lambda l: l.product_id == product and l.lot_id)[:1].lot_id
            ml_vals = {
                "move_id": move.id,
                "picking_id": new_picking.id,
                "product_id": product.id,
                "product_uom_id": product.uom_id.id,
                "location_id": from_location.id,
                "location_dest_id": maintenance_location.id,
            }
            if lot:
                ml_vals["lot_id"] = lot.id
            ml_vals[qty_field] = 1.0
            MoveLine.create(ml_vals)

        # Validate automatically
        new_picking.action_confirm()
        if hasattr(new_picking, "action_assign"):
            new_picking.action_assign()
        new_picking.button_validate()

    def button_validate(self):
        # Pre-validate: enforce status auto-fill & lock for Maintenance -> Salesperson
        for picking in self:
            # Stock -> Maintenance requires selecting the maintenance company.
            if picking._is_stock_to_maintenance_transfer() and not picking.maintenance_company:
                raise ValidationError(_("Maintenance Company is required for Stock -> Maintenance transfers."))

            if picking._is_maintenance_to_sales_transfer():
                products = picking._unique_device_products_in_picking()
                if products and any(p.maintenance_active for p in products):
                    required_status = picking._get_required_status_for_maintenance_return(products)
                    if required_status is None:
                        raise ValidationError(_("Maintenance return must contain units with the same previous Status."))
                    if not required_status:
                        raise ValidationError(_("Previous Status is missing for one or more units. Please check the initial Stock -> Staff assignment."))
                    # Default to the old status, but allow the user to change it.
                    if not picking.transfer_status:
                        picking.transfer_status = required_status

            # If the transfer contains units flagged as returned from maintenance,
            # the user must explicitly confirm by ticking 'From Maintenance'.
            if (
                (picking.is_warehouse_to_salesman_transfer or picking.is_salesman_to_merchant_transfer)
                and picking.from_maintenance_auto
                and not picking.from_maintenance
            ):
                raise ValidationError(_("Please check 'From Maintenance' to confirm these units are coming from maintenance."))

        res = super().button_validate()

        # Post-validate updates: only for pickings that are effectively done.
        for picking in self:
            if picking.state == "done":
                picking._post_validate_update_custody_and_maintenance()

        return res
