from odoo import _, api, fields, models

from .stock_in_hand import _resolve_stock_context
from .store_location_note import _format_sale_location_label


class ProductCatalogMixin(models.AbstractModel):
    _inherit = "product.catalog.mixin"

    def action_add_from_catalog(self):
        action = super().action_add_from_catalog()
        list_view = self.env.ref("sa_department_access.product_view_list_catalog", raise_if_not_found=False)
        if list_view:
            kanban_view_id = self.env.ref("product.product_view_kanban_catalog").id
            action["views"] = [(kanban_view_id, "kanban"), (list_view.id, "list"), (False, "form")]
        return action

    def action_add_multiple_products(self):
        """Open the multi-select batch Product Table for adding multiple lines in one click."""
        self.ensure_one()
        action = self.action_add_from_catalog()
        list_view = self.env.ref("sa_department_access.product_view_list_catalog", raise_if_not_found=False)
        kanban_view_id = self.env.ref("product.product_view_kanban_catalog").id
        if list_view:
            action["views"] = [(list_view.id, "list"), (kanban_view_id, "kanban"), (False, "form")]
        ctx = dict(action.get("context") or {})
        ctx["order_id"] = self.id
        action["context"] = ctx
        return action

    def _get_catalog_context_meta(self):
        """Resolve company, partner, date, currency, warehouse, and purchase/sale mode for catalog rows."""
        self.ensure_one()
        company = self.company_id or self.env.company
        is_purchase = bool(
            self._name == "purchase.order"
            or (self._name == "account.move" and self.is_purchase_document(include_receipts=True))
        )
        partner = getattr(self, "partner_id", False) or False
        target_currency = getattr(self, "currency_id", False) or company.currency_id
        rate_date = fields.Date.context_today(self)
        if self._name == "account.move":
            rate_date = self.invoice_date or self.date or rate_date
        elif getattr(self, "date_order", False):
            rate_date = self.date_order.date()

        warehouse = getattr(self, "warehouse_id", False) or False
        picking_type = getattr(self, "picking_type_id", False) or False
        if not warehouse and picking_type and picking_type.warehouse_id:
            warehouse = picking_type.warehouse_id
        if not warehouse:
            warehouse = self.env["stock.warehouse"].search([("company_id", "=", company.id)], limit=1)

        return {
            "company": company,
            "is_purchase": is_purchase,
            "partner": partner,
            "currency": target_currency,
            "rate_date": rate_date,
            "warehouse": warehouse,
            "picking_type": picking_type,
            "fiscal_position": getattr(self, "fiscal_position_id", False) or False,
        }

    def _get_product_catalog_table_info(self, product_ids, child_field=False, **kwargs):
        """Return enriched catalog row data for the Table view without polluting Kanban props."""
        info = self._get_product_catalog_order_line_info(list(product_ids), child_field=child_field, **kwargs)
        if not info or not self:
            return info

        meta = self._get_catalog_context_meta()
        company = meta["company"]
        is_purchase = meta["is_purchase"]
        partner = meta["partner"]
        currency = meta["currency"]
        rate_date = meta["rate_date"]
        warehouse = meta["warehouse"]
        use_free_qty = (
            self._name == "sale.order"
            or (self._name == "account.move" and self.move_type == "out_invoice")
        )

        # Resolve warehouse internal locations for stock breakdown & optional selection
        if warehouse and warehouse.lot_stock_id:
            wh_locs = self.env["stock.location"].search(
                [
                    ("id", "child_of", warehouse.lot_stock_id.id),
                    ("usage", "=", "internal"),
                ],
                order="complete_name, id",
            )
        else:
            wh_locs = self.env["stock.location"].search(
                [
                    ("usage", "=", "internal"),
                    ("company_id", "in", [False, company.id]),
                ],
                order="complete_name, id",
            )

        # Precompute existing line location for sale.order products
        so_line_locs = {}
        default_loc_id = False
        if self._name == "sale.order":
            default_loc_id = (
                (self.store_location_id.id if self.store_location_id else False)
                or (warehouse.lot_stock_id.id if warehouse and warehouse.lot_stock_id else False)
            )
            for sol in self.order_line:
                if sol.product_id and not sol.display_type and sol.product_id.id not in so_line_locs:
                    so_line_locs[sol.product_id.id] = sol.line_location_id.id if sol.line_location_id else default_loc_id

        # Bulk read quants for displayed products across wh_locs
        all_pids = list(info.keys())
        quants = self.env["stock.quant"].sudo().search([
            ("product_id", "in", all_pids),
            ("location_id", "in", wh_locs.ids),
            ("company_id", "=", company.id),
        ]) if wh_locs and all_pids else self.env["stock.quant"]
        quant_map = {}
        for q in quants:
            p_map = quant_map.setdefault(q.product_id.id, {})
            qty_val = (q.quantity - q.reserved_quantity) if use_free_qty else q.quantity
            p_map[q.location_id.id] = p_map.get(q.location_id.id, 0.0) + qty_val

        stock_ctx = _resolve_stock_context(
            self.env,
            company,
            warehouse_id=warehouse.id if warehouse else False,
            picking_type_id=meta["picking_type"].id if meta["picking_type"] else False,
            fiscal_position_id=meta["fiscal_position"].id if meta["fiscal_position"] else False,
        )

        products = self.env["product.product"].sudo().with_company(company).browse(all_pids)
        for prod in products:
            entry = info.get(prod.id)
            if entry is None:
                continue
            target_uom = prod.uom_po_id if is_purchase else prod.uom_id
            prod_stock = prod.with_context(**stock_ctx)
            if not prod.is_storable:
                in_hand = 0.0
            elif use_free_qty:
                in_hand = prod_stock.free_qty
            else:
                in_hand = prod_stock.qty_available

            p_loc_qtys = quant_map.get(prod.id, {})
            loc_options = []
            loc_parts = []
            for loc in wh_locs:
                label = _format_sale_location_label(loc)
                qty = p_loc_qtys.get(loc.id, 0.0)
                loc_options.append({"id": loc.id, "label": label, "qty": round(qty, 2)})
                if qty:
                    loc_parts.append(f"{label} ({qty:g})")
            if not loc_parts and default_loc_id:
                def_loc = wh_locs.filtered(lambda l: l.id == default_loc_id)[:1]
                if def_loc:
                    loc_parts.append(_format_sale_location_label(def_loc))

            sale_rate = entry.get("price", 0.0)
            if is_purchase:
                list_price = prod.lst_price or 0.0
                if prod.uom_id and target_uom and prod.uom_id != target_uom and prod.uom_id.category_id == target_uom.category_id:
                    list_price = prod.uom_id._compute_price(list_price, target_uom)
                if company.currency_id and currency and company.currency_id != currency:
                    list_price = company.currency_id._convert(list_price, currency, company, rate_date)
                sale_rate = list_price

            lsr = prod._get_last_sale_rate(
                partner=partner if not is_purchase else False,
                target_uom=target_uom,
                target_currency=currency,
                company=company,
                rate_date=rate_date,
                exclude_so_id=self.id if self._name == "sale.order" else False,
                exclude_move_id=self.id if self._name == "account.move" else False,
            )
            lpr = prod._get_last_purchase_rate(
                partner=partner if is_purchase else False,
                target_uom=target_uom,
                target_currency=currency,
                company=company,
                rate_date=rate_date,
                exclude_po_id=self.id if self._name == "purchase.order" else False,
                exclude_move_id=self.id if self._name == "account.move" else False,
            )
            cost = prod._get_converted_standard_price(
                company=company,
                target_uom=target_uom,
                target_currency=currency,
                rate_date=rate_date,
            )

            entry.update({
                "displayName": prod.display_name or prod.name,
                "defaultCode": prod.default_code or "",
                "barcode": prod.barcode or "",
                "uomName": (target_uom.name if target_uom else "") or "",
                "isPurchase": is_purchase,
                "showLocationSelect": self._name == "sale.order",
                "inHand": round(in_hand, 2),
                "locationDisplay": ", ".join(loc_parts) if loc_parts else (_format_sale_location_label(wh_locs[:1]) if wh_locs else ""),
                "locationOptions": loc_options,
                "selectedLocationId": so_line_locs.get(prod.id, default_loc_id) if self._name == "sale.order" else False,
                "saleRate": round(sale_rate, 2),
                "purchaseRate": round(entry.get("price", 0.0), 2),
                "lsr": round(lsr, 2),
                "cost": round(cost, 2),
                "lpr": round(lpr, 2),
                "currencySymbol": currency.symbol or "",
                "currencyPosition": currency.position or "after",
            })
        return info

    def _batch_update_catalog_lines(self, items, **kwargs):
        """Create, update, or remove lines on the parent order/invoice from batch catalog selections."""
        self.ensure_one()
        updated_count = 0
        for item in items or []:
            product_id = int(item.get("product_id") or 0)
            if not product_id:
                continue
            quantity = float(item.get("quantity") or 0.0)
            self._update_order_line_info(product_id, quantity, **kwargs)
            if self._name == "sale.order" and quantity > 0 and item.get("location_id"):
                loc_id = int(item["location_id"])
                sol = self.order_line.filtered(lambda l: l.product_id.id == product_id and not l.display_type)
                if sol:
                    sol.line_location_id = loc_id
            elif self._name == "stock.picking" and quantity > 0 and item.get("location_id"):
                loc_id = int(item["location_id"])
                mv = self.move_ids_without_package.filtered(lambda m: m.product_id.id == product_id and m.state != "cancel")
                if mv:
                    mv.location_id = loc_id
            updated_count += 1
        return {"updated": updated_count}


class StockPicking(models.Model):
    _name = "stock.picking"
    _inherit = ["stock.picking", "product.catalog.mixin"]

    def _get_product_catalog_domain(self):
        return super()._get_product_catalog_domain() + [("is_storable", "=", True)]

    def _is_readonly(self):
        self.ensure_one()
        return self.state in ("done", "cancel") or self.is_locked

    def _get_action_add_from_catalog_extra_context(self):
        return {
            **super()._get_action_add_from_catalog_extra_context(),
            "product_catalog_currency_id": self.company_id.currency_id.id,
            "product_catalog_digits": self.env["decimal.precision"].precision_get("Product Price"),
            "search_default_is_storable": 1,
        }

    def _get_product_catalog_record_lines(self, product_ids, child_field=False, **kwargs):
        grouped = {}
        for move in self.move_ids_without_package:
            if move.state != "cancel" and move.product_id.id in product_ids:
                if move.product_id in grouped:
                    grouped[move.product_id] |= move
                else:
                    grouped[move.product_id] = move
        return grouped

    def _get_product_catalog_order_data(self, products, **kwargs):
        return {
            prod.id: {
                "productType": prod.type,
                "price": prod.standard_price or 0.0,
            }
            for prod in products
        }

    def _update_order_line_info(self, product_id, quantity, **kwargs):
        self.ensure_one()
        move = self.move_ids_without_package.filtered(
            lambda m: m.product_id.id == product_id and m.state != "cancel"
        )[:1]
        if move:
            if quantity > 0:
                move.product_uom_qty = quantity
            elif self.state == "draft":
                price = move.product_id.standard_price or 0.0
                move.unlink()
                return price
            else:
                move.product_uom_qty = 0.0
            return move.product_id.standard_price or 0.0
        if quantity > 0:
            prod = self.env["product.product"].browse(product_id)
            self.env["stock.move"].create({
                "name": prod.display_name or prod.name,
                "picking_id": self.id,
                "product_id": prod.id,
                "product_uom_qty": quantity,
                "product_uom": prod.uom_id.id,
                "location_id": self.location_id.id,
                "location_dest_id": self.location_dest_id.id,
                "company_id": self.company_id.id,
            })
            return prod.standard_price or 0.0
        return 0.0


class StockMove(models.Model):
    _inherit = "stock.move"

    def _get_product_catalog_lines_data(self, parent_record=False, **kwargs):
        qty = sum(self.mapped("product_uom_qty"))
        prod = self[0].product_id
        return {
            "quantity": qty,
            "price": prod.standard_price or 0.0,
            "readOnly": parent_record._is_readonly() if parent_record else False,
        }
