# -*- coding: utf-8 -*-
import base64
import io
import re

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class StockImportUnitsWizard(models.TransientModel):
    _name = "stock.import.units.wizard"
    _description = "Import Unique Units from Excel"

    # Ensure access rights exist on BOTH install and upgrade.
    # (post_init_hook runs only on install, not on module upgrade)
    def init(self):
        super().init()
        try:
            env = self.env
            model = env['ir.model'].sudo().search([('model', '=', self._name)], limit=1)
            if not model:
                return

            access_obj = env['ir.model.access'].sudo()
            # Grant access to stock users and system admins (so menu/action is visible).
            for group_xmlid in ('stock.group_stock_user', 'base.group_system'):
                group = env.ref(group_xmlid, raise_if_not_found=False)
                if not group:
                    continue
                exists = access_obj.search([
                    ('model_id', '=', model.id),
                    ('group_id', '=', group.id),
                ], limit=1)
                if exists:
                    continue
                access_obj.create({
                    'name': 'access_%s_%s' % (self._name.replace('.', '_'), group_xmlid.split('.')[-1]),
                    'model_id': model.id,
                    'group_id': group.id,
                    'perm_read': True,
                    'perm_write': True,
                    'perm_create': True,
                    'perm_unlink': True,
                })
        except Exception:
            # Never block module loading due to access bootstrapping.
            return

    import_type = fields.Selection(
        selection=[
            ("warehouse_to_staff", "Stock → Staff"),
            ("staff_to_merchant", "Staff → Merchant"),
        ],
        string="Import Type",
        required=True,
        default="warehouse_to_staff",
    )

    file_data = fields.Binary(string="Excel File (.xlsx)", required=True)
    file_name = fields.Char(string="Filename")

    auto_validate = fields.Boolean(
        string="Auto Validate Transfers",
        default=True,
        help="If enabled, the wizard will confirm/assign/validate created pickings.",
    )

    def _read_workbook_rows(self):
        """Return (headers, rows) from first sheet.

        We intentionally keep this minimal to remain compatible across Odoo 18/19.
        """
        try:
            import openpyxl  # noqa
        except Exception as e:
            raise UserError(_("openpyxl is required to import Excel files: %s") % e)

        if not self.file_data:
            raise UserError(_("Please upload an Excel file."))

        content = base64.b64decode(self.file_data)
        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
        ws = wb.active

        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            raise UserError(_("The uploaded Excel file is empty."))

        headers = [str(h).strip() if h is not None else "" for h in rows[0]]
        if not any(headers):
            raise UserError(_("The first row must contain column headers."))

        data_rows = []
        for r in rows[1:]:
            if r is None:
                continue
            # Skip completely empty lines
            if all(v in (None, False, "") for v in r):
                continue
            data_rows.append(list(r))

        return headers, data_rows

    def _colmap(self, headers):
        """Case-insensitive column map."""
        m = {}
        for idx, h in enumerate(headers):
            key = (h or "").strip().lower()
            if key:
                m[key] = idx
        return m

    def _get_cell(self, row, cmap, key, default=None):
        idx = cmap.get(key)
        if idx is None or idx >= len(row):
            return default
        v = row[idx]
        if isinstance(v, str):
            v = v.strip()
        return v if v not in (None, "") else default

    # -------------------------
    # Lookups
    # -------------------------
    def _find_category(self, value):
        if not value:
            return False
        if isinstance(value, (int, float)):
            cid = int(value)
            cat = self.env["product.category"].browse(cid).exists()
            return cat
        name = str(value).strip()
        cat = self.env["product.category"].search([("name", "=ilike", name)], limit=1)
        return cat

    def _find_staff_location(self, value):
        if not value:
            return False
        Location = self.env["stock.location"]
        if isinstance(value, (int, float)):
            loc = Location.browse(int(value)).exists()
            return loc
        name = str(value).strip()
        loc = Location.search([
            ("is_salesman_location", "=", True),
            "|", ("complete_name", "=ilike", name), ("name", "=ilike", name),
        ], limit=1)
        return loc

    def _get_or_create_staff_location(self, value):
        """Return a staff location by name/id; create it if missing.

        In this module, *staff* is represented purely as a `stock.location` flagged
        with `is_salesman_location=True`.
        """
        loc = self._find_staff_location(value)
        if loc:
            return loc

        if not value:
            return False

        # Only auto-create for text values (for numeric we already tried browse(id)).
        staff_name = str(value).strip()
        if not staff_name:
            return False

        Location = self.env["stock.location"].sudo()

        # Ensure a stable parent container location for staff locations.
        wh_stock = self._warehouse_stock_location()
        parent = Location.search([
            ("usage", "=", "internal"),
            ("name", "=", "Staff"),
            ("location_id", "=", wh_stock.id if wh_stock else False),
        ], limit=1)
        if not parent:
            parent = Location.create({
                "name": "Staff",
                "usage": "internal",
                "location_id": wh_stock.id if wh_stock else False,
            })

        # Create the staff location.
        loc = Location.create({
            "name": staff_name,
            "usage": "internal",
            "location_id": parent.id,
            "is_salesman_location": True,
        })
        return loc

    def _find_merchant(self, code_or_name):
        if not code_or_name:
            return False
        Merchant = self.env["stock.merchant"]
        # Accept code as int/float/str digits
        if isinstance(code_or_name, (int, float)):
            code = int(code_or_name)
            return Merchant.search([("merchant_code", "=", code)], limit=1)

        s = str(code_or_name).strip()
        if not s:
            return False
        digits = s.replace(" ", "").replace(",", "")
        if digits.isdigit():
            return Merchant.search([("merchant_code", "=", int(digits))], limit=1)

        # Fallback by name
        return Merchant.search([("name", "=ilike", s)], limit=1)

    def _get_or_create_merchant(self, code_val, name_val, rownum=None):
        """Find merchant by code/name, and create it if missing.

        Creation rules:
        - If merchant_code is provided: create merchant if missing.
          (Name is required, so we use provided merchant name if available,
          otherwise default to 'Merchant <code>').
        - If merchant_code is NOT provided: search by name only; if not found -> error.
        """
        Merchant = self.env["stock.merchant"].sudo()

        def _extract_code_and_clean_name(raw):
           
            s = (str(raw).strip() if raw not in (None, False, "") else "")
            if not s:
                return False, ""

            # Find first digits group (ignore thousands separators if any)
            m = re.search(r"(\d[\d, ]*)", s)
            if not m:
                return False, s

            digits = m.group(1).replace(",", "").replace(" ", "")
            if not digits.isdigit():
                return False, s
            code = int(digits)

            # Clean name: remove the extracted code token + common separators
            clean = s
            # remove leading code patterns (e.g., "1000 - ")
            clean = re.sub(r"^\s*%s\s*([\-:/|]+\s*)?" % re.escape(m.group(1).strip()), "", clean)
            # remove trailing "(code)" patterns
            clean = re.sub(r"\(\s*%s\s*\)" % re.escape(m.group(1).strip()), "", clean)
            clean = clean.strip(" -:/|\t")
            clean = clean.strip()
            return code, clean

        # 1) By code (preferred)
        if code_val not in (None, False, ""):
            code = Merchant._parse_merchant_code(code_val)
            if code:
                m = Merchant.search([("merchant_code", "=", code)], limit=1)
                if m:
                    return m

                nm = (str(name_val).strip() if name_val not in (None, False, "") else "")
                if not nm:
                    nm = f"Merchant {code}"
                return Merchant.create({"merchant_code": code, "name": nm})

        # 1b) No explicit merchant_code column: try extracting code from the merchant text column
        extracted_code, extracted_name = _extract_code_and_clean_name(name_val)
        if extracted_code:
            m = Merchant.search([("merchant_code", "=", extracted_code)], limit=1)
            if m:
                return m
            nm = extracted_name or f"Merchant {extracted_code}"
            return Merchant.create({"merchant_code": extracted_code, "name": nm})

        # 2) By name only (no auto-create without code)
        nm = (str(name_val).strip() if name_val not in (None, False, "") else "")
        if nm:
            m = Merchant.search([("name", "=ilike", nm)], limit=1)
            if m:
                return m

        prefix = f"Row {rownum}: " if rownum else ""
        raise ValidationError(_(
            "%sMerchant not found, and cannot be created without merchant_code. "
            "Please provide merchant_code (digits) to auto-create the merchant."
        ) % prefix)

    def _find_product_template(self, product_name, category):
        """Return a base template to copy basic attributes from (optional)."""
        if not product_name:
            return False
        domain = [("name", "=ilike", str(product_name).strip())]
        if category:
            domain.append(("categ_id", "=", category.id))
        return self.env["product.template"].search(domain, limit=1)

    # -------------------------
    # Picking helpers
    # -------------------------
    def _merchants_root_location(self):
        return self.env.ref("unitized_product_ids.location_merchants_customers", raise_if_not_found=False)

    def _warehouse_stock_location(self):
        wh = self.env["stock.warehouse"].search([("company_id", "=", self.env.company.id)], limit=1)
        if wh and wh.lot_stock_id:
            return wh.lot_stock_id
        loc = self.env["stock.location"].search([("usage", "=", "internal")], limit=1)
        return loc

    def _is_child_of(self, loc, parent):
        if not (loc and parent):
            return False
        # parent_of is available in Odoo domains but we keep it simple
        cur = loc
        while cur:
            if cur.id == parent.id:
                return True
            cur = cur.location_id
        return False

    def _infer_picking_type(self, src_loc, dst_loc):
        root = self._merchants_root_location()
        PickingType = self.env["stock.picking.type"].sudo()

        src_is_merchant = self._is_child_of(src_loc, root)
        dst_is_merchant = self._is_child_of(dst_loc, root)

        if dst_is_merchant and not src_is_merchant:
            return PickingType.search([("code", "=", "outgoing")], limit=1)
        if src_is_merchant and not dst_is_merchant:
            return PickingType.search([("code", "=", "incoming")], limit=1)

        # Default internal
        return PickingType.search([("code", "=", "internal")], limit=1)

    def _set_done_qty(self, move_line, qty=1.0):
        # Odoo 18/19 differences
        for fname in ("qty_done", "quantity", "quantity_done"):
            if fname in move_line._fields:
                move_line[fname] = qty

    def _ensure_done_quantities(self, picking):
        """Ensure the transfer is not validated with zero done qty.

        Some Odoo builds/customizations do not create move lines on
        `action_assign()` (or create them with 0 done qty). To avoid the
        "Validating a zero quantity transfer" error, we ensure a done
        quantity exists on move lines (or create a move line if missing).
        """

        # Prefer canonical move collections when available
        moves = getattr(picking, "move_ids_without_package", False) or getattr(picking, "move_ids", False) or self.env["stock.move"].browse()

        MoveLine = self.env["stock.move.line"]

        # Determine which qty-done field exists on move lines
        qty_field = None
        for f in ("qty_done", "quantity_done", "quantity"):
            if f in MoveLine._fields:
                qty_field = f
                break

        for move in moves:
            qty = float(getattr(move, "product_uom_qty", 1.0) or 1.0)

            # If move has a direct done field, set it too (harmless when present)
            for mf in ("quantity_done", "qty_done"):
                if mf in move._fields:
                    move[mf] = qty

            if getattr(move, "move_line_ids", False):
                for ml in move.move_line_ids:
                    self._set_done_qty(ml, qty)
                continue

            # Create a move line if none exists
            ml_vals = {
                "move_id": move.id,
                "picking_id": picking.id,
                "product_id": move.product_id.id,
            }

            # UoM field naming differs across versions/customizations
            if "product_uom_id" in MoveLine._fields:
                uom = getattr(move, "product_uom", False) or getattr(move, "product_uom_id", False)
                ml_vals["product_uom_id"] = uom.id if uom else move.product_id.uom_id.id
            elif "product_uom" in MoveLine._fields:
                uom = getattr(move, "product_uom", False) or getattr(move, "product_uom_id", False)
                ml_vals["product_uom"] = uom.id if uom else move.product_id.uom_id.id

            # Locations
            if "location_id" in MoveLine._fields:
                ml_vals["location_id"] = move.location_id.id
            if "location_dest_id" in MoveLine._fields:
                ml_vals["location_dest_id"] = move.location_dest_id.id

            if qty_field:
                ml_vals[qty_field] = qty

            MoveLine.create(ml_vals)

    # -------------------------
    # Main
    # -------------------------
    def action_import(self):
        self.ensure_one()

        headers, rows = self._read_workbook_rows()
        cmap = self._colmap(headers)

        # Required columns (common)
        required_common = ["product_name", "category", "serial_no", "imei1", "imei2"]
        missing = [c for c in required_common if c not in cmap]
        if missing:
            raise UserError(_(
                "Missing required columns: %s\n\nExpected headers include: %s"
            ) % (", ".join(missing), ", ".join(required_common)))

        # Type-specific required columns
        if self.import_type == "warehouse_to_staff":
            if "staff_location" not in cmap:
                raise UserError(_("Missing required column: staff_location"))
            if "status" not in cmap:
                raise UserError(_("Missing required column: status"))
        elif self.import_type == "warehouse_to_merchant":
            if "merchant_code" not in cmap and "merchant" not in cmap:
                raise UserError(_("Missing required column: merchant_code (or merchant)"))
        else:  # staff_to_merchant
            if "staff_location" not in cmap:
                raise UserError(_("Missing required column: staff_location"))
            if "merchant_code" not in cmap and "merchant" not in cmap:
                raise UserError(_("Missing required column: merchant_code (or merchant)"))

        created_products = self.env["product.template"]
        created_pickings = self.env["stock.picking"]

        wh_src_loc = self._warehouse_stock_location()
        if self.import_type in ("warehouse_to_staff", "warehouse_to_merchant") and not wh_src_loc:
            raise UserError(_("No internal warehouse stock location found."))

        # Group by batch_key to minimize pickings
        groups = {}
        for idx, r in enumerate(rows, start=2):
            product_name = self._get_cell(r, cmap, "product_name")
            category_val = self._get_cell(r, cmap, "category")
            serial_no = self._get_cell(r, cmap, "serial_no")
            imei1 = self._get_cell(r, cmap, "imei1")
            imei2 = self._get_cell(r, cmap, "imei2")
            condition = self._get_cell(r, cmap, "product_condition")

            if not product_name:
                raise UserError(_("Row %s: product_name is required.") % idx)
            if not serial_no:
                raise UserError(_("Row %s: serial_no is required.") % idx)

            cat = self._find_category(category_val)
            if not cat:
                raise UserError(_("Row %s: category not found (%s).") % (idx, category_val))

            batch_key = self._get_cell(r, cmap, "batch", default="")
            scheduled = self._get_cell(r, cmap, "scheduled_date")

            # Determine source/destination per row (staff→merchant uses staff as source)
            if self.import_type == "warehouse_to_staff":
                staff_loc_val = self._get_cell(r, cmap, "staff_location")
                # Auto-create staff (employee + location) if it doesn't exist.
                dst_loc = self._get_or_create_staff_location(staff_loc_val)
                if not dst_loc:
                    raise UserError(_("Row %s: staff_location not found (%s).") % (idx, staff_loc_val))
                status = (self._get_cell(r, cmap, "status") or "").strip().lower()
                if status not in ("cash", "installments", "free", "insurance", "rent","ta2menat","replace"):
                    raise UserError(_(
                        "Row %s: invalid status '%s'. Allowed: cash, installments, free, insurance, rent,ta2menat,replace."
                    ) % (idx, status))
                merchant = False
                extra_key = (dst_loc.id, status)
                src_loc = wh_src_loc
            elif self.import_type == "warehouse_to_merchant":
                merchant_code_val = self._get_cell(r, cmap, "merchant_code")
                merchant_name_val = self._get_cell(r, cmap, "merchant")
                merchant = self._get_or_create_merchant(merchant_code_val, merchant_name_val, rownum=idx)
                dst_loc = self._merchants_root_location()
                if not dst_loc:
                    raise UserError(_("Merchants root location is not configured."))
                status = (self._get_cell(r, cmap, "status") or "").strip().lower() or False
                extra_key = (merchant.id, status)
                src_loc = wh_src_loc
            else:  # staff_to_merchant
                staff_loc_val = self._get_cell(r, cmap, "staff_location")
                # Auto-create staff (employee + location) if it doesn't exist.
                src_loc = self._get_or_create_staff_location(staff_loc_val)
                if not src_loc:
                    raise UserError(_("Row %s: staff_location not found (%s).") % (idx, staff_loc_val))
                merchant_code_val = self._get_cell(r, cmap, "merchant_code")
                merchant_name_val = self._get_cell(r, cmap, "merchant")
                merchant = self._get_or_create_merchant(merchant_code_val, merchant_name_val, rownum=idx)
                dst_loc = self._merchants_root_location()
                if not dst_loc:
                    raise UserError(_("Merchants root location is not configured."))
                status = (self._get_cell(r, cmap, "status") or "").strip().lower() or False
                extra_key = (merchant.id, status)

            group_key = (batch_key or "", src_loc.id, dst_loc.id) + tuple(extra_key)
            groups.setdefault(group_key, []).append({
                "rownum": idx,
                "product_name": product_name,
                "category": cat,
                "serial_no": serial_no,
                "imei1": imei1,
                "imei2": imei2,
                "condition": condition,
                "merchant": merchant,
                "status": status,
                "scheduled": scheduled,
            })

        # Create pickings and lines
        for key, lines in groups.items():
            batch_key, src_id, dst_id, *rest = key
            src_loc = self.env["stock.location"].browse(src_id)
            dst_loc = self.env["stock.location"].browse(dst_id)
            picking_type = self._infer_picking_type(src_loc, dst_loc)
            if not picking_type:
                raise UserError(_("No picking type found to create transfers."))

            merchant = lines[0].get("merchant")
            status = lines[0].get("status")
            scheduled = lines[0].get("scheduled")

            picking_vals = {
                "picking_type_id": picking_type.id,
                "location_id": src_loc.id,
                "location_dest_id": dst_loc.id,
            }
            if batch_key:
                picking_vals["origin"] = str(batch_key)
            if scheduled and "scheduled_date" in self.env["stock.picking"]._fields:
                picking_vals["scheduled_date"] = scheduled
            if merchant:
                picking_vals["merchant_id"] = merchant.id
            if status and "transfer_status" in self.env["stock.picking"]._fields:
                picking_vals["transfer_status"] = status

            picking = self.env["stock.picking"].create(picking_vals)
            created_pickings |= picking

            for ln in lines:
                # If the unit already exists (serial/IMEI unique constraints), do NOT recreate it.
                # Instead, just transfer the existing unit product.
                serial = str(ln["serial_no"]).strip()
                imei1 = str(ln["imei1"]).strip() if ln.get("imei1") else False
                imei2 = str(ln["imei2"]).strip() if ln.get("imei2") else False

                tmpl = self.env["product.template"].search([("serial_no", "=", serial)], limit=1)
                if not tmpl and imei1:
                    tmpl = self.env["product.template"].search([("imei1", "=", imei1)], limit=1)
                if not tmpl and imei2:
                    tmpl = self.env["product.template"].search([("imei2", "=", imei2)], limit=1)

                if not tmpl:
                    # Create the unit as its own product template
                    base_tmpl = self._find_product_template(ln["product_name"], ln["category"])
                    tmpl_vals = {
                        "name": ln["product_name"],
                        "categ_id": ln["category"].id,
                        "serial_no": serial,
                        "imei1": imei1 or False,
                        "imei2": imei2 or False,
                    }
                
                    # Ensure the created unit is STOCKABLE/STORABLE by cloning the type from an existing base template.
                    # Your database has a customized product type selection (e.g. consu/service/combo), so guessing a
                    # "stockable" key is unreliable. We therefore REQUIRE a base product template to exist and copy its
                    # type/detailed_type to the created unit.
                    pt_fields = self.env['product.template']._fields
                    if not base_tmpl:
                        raise ValidationError(_(
                            "Base product template not found for Product Name '%s' (Category: '%s'). "
                            "Create the base product first (as stockable/storable), then import units for it."
                        ) % (ln['product_name'], ln['category'].display_name))

                    # Copy the product kind/type from the base template (works across Odoo versions/custom DBs).
                    for f in ('detailed_type', 'type'):
                        if f in pt_fields and f in base_tmpl._fields and base_tmpl[f]:
                            tmpl_vals[f] = base_tmpl[f]

                    # Explicitly avoid combo products if the database has that feature.
                    if 'is_combo' in pt_fields:
                        tmpl_vals['is_combo'] = False

                    # Guard: do not allow creating combo-type units (would require combo choices)
                    if 'type' in tmpl_vals and str(tmpl_vals.get('type') or '').lower() == 'combo':
                        raise ValidationError(_(
                            "Base product '%s' is a Combo product. Please choose a non-combo stockable base product."
                        ) % (base_tmpl.display_name))
                    if 'detailed_type' in tmpl_vals and 'combo' in str(tmpl_vals.get('detailed_type') or '').lower():
                        raise ValidationError(_(
                            "Base product '%s' is a Combo product. Please choose a non-combo stockable base product."
                        ) % (base_tmpl.display_name))

                    if ln.get('condition'):
                        tmpl_vals['product_condition'] = str(ln['condition']).strip().lower()

                    # If there is a base template with additional attributes, copy safe fields.
                    # We keep it conservative to avoid unexpected failures.
                    if base_tmpl and base_tmpl.id:
                        for f in ("uom_id", "uom_po_id", "taxes_id", "supplier_taxes_id"):
                            if f in base_tmpl._fields and f in self.env["product.template"]._fields:
                                if base_tmpl._fields[f].type == "many2many":
                                    tmpl_vals[f] = [(6, 0, base_tmpl[f].ids)]
                                else:
                                    tmpl_vals[f] = base_tmpl[f].id

                    tmpl = self.env["product.template"].create(tmpl_vals)
                    created_products |= tmpl

                # Optional: basic sanity check when existing unit is used
                if tmpl and tmpl.serial_no and tmpl.serial_no != serial:
                    # Found by IMEI but serial differs; keep transfer but show consistent message
                    raise ValidationError(_(
                        "Row identifiers mismatch: found existing unit with Serial '%s' using IMEI search, but Excel row has Serial '%s'."
                    ) % (tmpl.serial_no, serial))

                product = tmpl.product_variant_id

                move_vals = {
                    "picking_id": picking.id,
                    "product_id": product.id,
                    "product_uom": product.uom_id.id,
                    "product_uom_qty": 1.0,
                    "location_id": src_loc.id,
                    "location_dest_id": dst_loc.id,
                }

                # Odoo field naming differs by version/customization; avoid hard-failing on "name".
                move_desc = product.display_name
                move_model = self.env["stock.move"]
                if "name" in move_model._fields:
                    move_vals["name"] = move_desc
                elif "description_picking" in move_model._fields:
                    move_vals["description_picking"] = move_desc
                elif "reference" in move_model._fields:
                    move_vals["reference"] = move_desc

                move = move_model.create(move_vals)

                # Confirm and assign later in batch, but we can prepare move lines
                # (Odoo will reconcile on validate)

            if self.auto_validate:
                picking.action_confirm()
                # Reservation is optional for internal transfers; however
                # some setups don't create move lines on assign.
                if hasattr(picking, "action_assign"):
                    picking.action_assign()

                # Ensure done quantities exist before validate
                self._ensure_done_quantities(picking)

                # Validate
                if hasattr(picking, "button_validate"):
                    picking.button_validate()

        # Odoo 18+ JS client expects list view type "list" (older versions used "tree").
        # Returning "tree" can break with: "View types not defined tree found in act_window".
        action = {
            "type": "ir.actions.act_window",
            "name": _("Imported Transfers"),
            "res_model": "stock.picking",
            "view_mode": "list,form",
            "views": [(False, "list"), (False, "form")],
            "domain": [("id", "in", created_pickings.ids)],
            "target": "current",
        }
        return action
