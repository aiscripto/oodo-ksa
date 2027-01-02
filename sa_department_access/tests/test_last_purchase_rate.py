from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install", "sa_last_purchase_rate")
class TestLastPurchaseRate(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.vendor_a = cls.env["res.partner"].create({"name": "Test Vendor A", "supplier_rank": 1})
        cls.vendor_b = cls.env["res.partner"].create({"name": "Test Vendor B", "supplier_rank": 1})
        cls.customer = cls.env["res.partner"].create({"name": "Test Customer", "customer_rank": 1})
        cls.product = cls.env["product.product"].create({
            "name": "LPR Test Valve",
            "type": "consu",
            "is_storable": True,
            "standard_price": 4.0,
            "list_price": 20.0,
        })

    def test_01_last_purchase_rate_on_po_return_and_sales(self):
        # Older PO for Vendor A @ 10.0
        po1 = self.env["purchase.order"].create({
            "partner_id": self.vendor_a.id,
            "date_order": "2026-12-01 10:00:00",
            "order_line": [(0, 0, {"product_id": self.product.id, "product_qty": 5.0, "price_unit": 10.0})],
        })
        po1.button_confirm()
        po1.write({"date_approve": "2026-12-01 10:00:00"})

        # Newer PO for Vendor A @ 12.50
        po2 = self.env["purchase.order"].create({
            "partner_id": self.vendor_a.id,
            "date_order": "2026-12-10 10:00:00",
            "order_line": [(0, 0, {"product_id": self.product.id, "product_qty": 4.0, "price_unit": 12.5})],
        })
        po2.button_confirm()
        po2.write({"date_approve": "2026-12-10 10:00:00"})

        # Draft PO shows 12.50 last purchase rate
        po3 = self.env["purchase.order"].create({
            "partner_id": self.vendor_a.id,
            "order_line": [(0, 0, {"product_id": self.product.id, "product_qty": 2.0, "price_unit": 13.0})],
        })
        self.assertAlmostEqual(po3.order_line[0].last_purchase_rate, 12.5)

        # Standalone Purchase Return (Vendor Credit Note) auto-fills 12.50 and displays 12.50
        refund = self.env["account.move"].create({
            "move_type": "in_refund",
            "partner_id": self.vendor_a.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [(0, 0, {"product_id": self.product.id, "quantity": 1.0})],
        })
        rline = refund.invoice_line_ids[0]
        self.assertAlmostEqual(rline.last_purchase_rate, 12.5)
        self.assertAlmostEqual(rline.price_unit, 12.5)

        # Vendor B has no own PO -> falls back to overall last purchase rate 12.50
        refund_b = self.env["account.move"].create({
            "move_type": "in_refund",
            "partner_id": self.vendor_b.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [(0, 0, {"product_id": self.product.id, "quantity": 1.0})],
        })
        self.assertAlmostEqual(refund_b.invoice_line_ids[0].price_unit, 12.5)

        # Sales Order & Restricted Branch Salesman can read last_purchase_rate cleanly
        profile = self.env["sa.department.profile"].search([("company_id", "=", self.company.id), ("restrict_department_access", "=", True)], limit=1)
        role = self.env["sa.user.role"].search([("name", "=", "Department Salesman")], limit=1)
        if profile and role:
            salesman = self.env["res.users"].create({
                "name": "LPR Salesman",
                "login": "lpr_salesman_test",
                "sa_department_id": profile.id,
                "sa_role_id": role.id,
            })
            so = self.env["sale.order"].with_user(salesman).create({
                "partner_id": self.customer.id,
                "order_line": [(0, 0, {"product_id": self.product.id, "product_uom_qty": 1.0})],
            })
            self.assertAlmostEqual(so.order_line[0].last_purchase_rate, 12.5)

        # Customer Invoice posted @ 22.0 with 10% discount -> net 19.80
        inv1 = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.customer.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [(0, 0, {"product_id": self.product.id, "quantity": 1.0, "price_unit": 22.0, "discount": 10.0})],
        })
        inv1.action_post()

        inv2 = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.customer.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [(0, 0, {"product_id": self.product.id, "quantity": 1.0, "price_unit": 25.0})],
        })
        self.assertAlmostEqual(inv2.invoice_line_ids[0].last_sale_rate, 19.8)

        # Stock in Hand in dropdown name_search and line fields
        wh = self.env["stock.warehouse"].search([("company_id", "=", self.company.id)], order="id", limit=1)
        self.env["stock.quant"].with_context(inventory_mode=True).create({
            "product_id": self.product.id,
            "location_id": wh.lot_stock_id.id,
            "inventory_quantity": 17.0,
        }).action_apply_inventory()
        matches = self.env["product.product"].with_context(
            show_stock_in_hand=True, stock_warehouse_id=wh.id, stock_company_id=self.company.id
        ).name_search("LPR Test Valve")
        self.assertTrue(any("[Stock: 17" in lbl for _id, lbl in matches))
        self.assertNotIn("[Stock:", self.product.display_name)
        self.assertAlmostEqual(inv2.invoice_line_ids[0].stock_in_hand, 17.0)

        # Vendor Credit Limit enforcement (PO block, PO->Bill non-double-count, standalone Bill block)
        self.vendor_a.write({
            "use_vendor_credit_limit": True,
            "debit_limit": 300.0,
            "vendor_credit_policy": "block",
        })
        # Clear prior POs for vendor_a by picking vendor_b with fresh limit 100.0
        self.vendor_b.write({
            "use_vendor_credit_limit": True,
            "debit_limit": 100.0,
            "vendor_credit_policy": "block",
        })
        po_ok = self.env["purchase.order"].create({
            "partner_id": self.vendor_b.id,
            "order_line": [(0, 0, {"product_id": self.product.id, "product_qty": 8.0, "price_unit": 10.0, "taxes_id": [(5, 0, 0)]})],
        })
        po_ok.button_confirm()
        self.assertAlmostEqual(self.vendor_b.vendor_credit_used, 80.0)
        self.assertAlmostEqual(self.vendor_b.vendor_credit_remaining, 20.0)

        po_over = self.env["purchase.order"].create({
            "partner_id": self.vendor_b.id,
            "order_line": [(0, 0, {"product_id": self.product.id, "product_qty": 3.0, "price_unit": 10.0, "taxes_id": [(5, 0, 0)]})],
        })
        self.assertTrue(po_over.show_vendor_credit_warning)
        with self.assertRaises(ValidationError):
            po_over.button_confirm()

        bill_standalone_over = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.vendor_b.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [(0, 0, {"product_id": self.product.id, "quantity": 3.0, "price_unit": 10.0, "tax_ids": [(5, 0, 0)]})],
        })
        self.assertTrue(bill_standalone_over.show_vendor_credit_warning)
        with self.assertRaises(ValidationError):
            bill_standalone_over.action_post()

        # Customer Credit Limit enforcement (SO block, standalone Invoice block)
        cust2 = self.env["res.partner"].create({
            "name": "Credit Limited Customer",
            "customer_rank": 1,
            "use_partner_credit_limit": True,
            "credit_limit": 100.0,
            "customer_credit_policy": "block",
        })
        so_ok = self.env["sale.order"].create({
            "partner_id": cust2.id,
            "order_line": [(0, 0, {"product_id": self.product.id, "product_uom_qty": 4.0, "price_unit": 20.0, "tax_id": [(5, 0, 0)]})],
        })
        so_ok.action_confirm()
        self.assertAlmostEqual(cust2.customer_credit_used, 80.0)
        self.assertAlmostEqual(cust2.customer_credit_remaining, 20.0)

        so_over = self.env["sale.order"].create({
            "partner_id": cust2.id,
            "order_line": [(0, 0, {"product_id": self.product.id, "product_uom_qty": 2.0, "price_unit": 20.0, "tax_id": [(5, 0, 0)]})],
        })
        self.assertTrue(so_over.show_customer_credit_warning)
        with self.assertRaises(ValidationError):
            so_over.action_confirm()

        inv_over = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": cust2.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [(0, 0, {"product_id": self.product.id, "quantity": 2.0, "price_unit": 20.0, "tax_ids": [(5, 0, 0)]})],
        })
        self.assertTrue(inv_over.show_customer_credit_warning)
        with self.assertRaises(ValidationError):
            inv_over.action_post()

    def test_04_sale_location_on_delivery_not_invoice(self):
        warehouse = self.env["stock.warehouse"].search([("company_id", "=", self.company.id)], limit=1)
        store_1 = self.env["stock.location"].create({
            "name": "Store-1",
            "usage": "internal",
            "location_id": warehouse.lot_stock_id.id,
        })
        store_2 = self.env["stock.location"].create({
            "name": "Store-2",
            "usage": "internal",
            "location_id": warehouse.lot_stock_id.id,
        })
        self.env["stock.quant"]._update_available_quantity(self.product, store_1, 5.0)
        self.env["stock.quant"]._update_available_quantity(self.product, store_2, 3.0)

        # Ensure account.move does not have store_location_id
        self.assertNotIn("store_location_id", self.env["account.move"]._fields)

        # Sales Order with Store-1 selected on line updates On Hand, routes Delivery, and keeps Invoice clean
        so = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "warehouse_id": warehouse.id,
            "order_line": [(0, 0, {"product_id": self.product.id, "line_location_id": store_1.id, "product_uom_qty": 2.0, "price_unit": 20.0, "tax_id": [(5, 0, 0)]})],
        })
        self.assertAlmostEqual(so.order_line[0].stock_in_hand, 5.0)
        so.action_confirm()
        picking1 = so.picking_ids[0]
        self.assertEqual(picking1.location_id, store_1)
        self.assertEqual(picking1.move_ids[0].location_id, store_1)
        self.assertEqual(picking1.sale_location_display, "Store-1")
        picking1.move_ids[0].quantity = 2.0
        picking1.button_validate()
        self.assertFalse(picking1.note)

        html1, _ = self.env["ir.actions.report"]._render_qweb_html("stock.report_deliveryslip", picking1.ids)
        html1_str = html1.decode("utf-8")
        self.assertIn("Sale Location", html1_str)
        self.assertIn("Pick From", html1_str)
        self.assertEqual(html1_str.count("Pick From"), 1)
        self.assertIn("Store-1", html1_str)

        so_inv = so._create_invoices()
        self.assertFalse(so_inv.narration)

        # Multi-line draft SO deducts earlier line quantities from On Hand across lines
        so_draft = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "warehouse_id": warehouse.id,
            "order_line": [
                (0, 0, {"product_id": self.product.id, "line_location_id": store_1.id, "product_uom_qty": 1.0, "price_unit": 20.0, "tax_id": [(5, 0, 0)]}),
                (0, 0, {"product_id": self.product.id, "line_location_id": store_1.id, "product_uom_qty": 1.0, "price_unit": 20.0, "tax_id": [(5, 0, 0)]}),
                (0, 0, {"product_id": self.product.id, "line_location_id": store_1.id, "product_uom_qty": 1.0, "price_unit": 20.0, "tax_id": [(5, 0, 0)]}),
            ],
        })
        so_arch = self.env["sale.order"].get_view(view_type="form")["arch"]
        self.assertNotIn('name="store_location_id"', so_arch)
        # store_1 started with 5.0 and 2.0 were delivered above -> 3.0 free
        self.assertAlmostEqual(so_draft.order_line[0].stock_in_hand, 3.0)
        self.assertAlmostEqual(so_draft.order_line[1].stock_in_hand, 2.0)
        self.assertAlmostEqual(so_draft.order_line[2].stock_in_hand, 1.0)
        # Sales dropdown uses Free to Use ([Free: 3 Units])
        free_matches = self.env["product.product"].with_context(
            show_stock_in_hand=True, stock_use_free_qty=True, stock_location_id=store_1.id, stock_company_id=self.company.id
        ).name_search("LPR Test Valve")
        self.assertTrue(any("[Free: 3" in lbl for _id, lbl in free_matches))
        tmpl_free_matches = self.env["product.template"].with_context(
            show_stock_in_hand=True, stock_use_free_qty=True, stock_location_id=store_1.id, stock_company_id=self.company.id
        ).name_search("LPR Test Valve")
        self.assertTrue(any("[Free: 3" in lbl for _id, lbl in tmpl_free_matches))

        # SO whose delivery picks from Store-2 & Store-1 shows both once in Delivery Slip table, not duplicated in Note or Invoice
        so_multi = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "warehouse_id": warehouse.id,
            "order_line": [(0, 0, {"product_id": self.product.id, "product_uom_qty": 2.0, "price_unit": 20.0, "tax_id": [(5, 0, 0)]})],
        })
        so_multi.with_context(skip_auto_validate_delivery=True).action_confirm()
        picking = so_multi.picking_ids[0]
        picking.write({"note": "<p>Handle with care.</p>"})
        move = picking.move_ids[0]
        move.move_line_ids.unlink()
        self.env["stock.move.line"].create([
            {
                "move_id": move.id,
                "picking_id": picking.id,
                "product_id": self.product.id,
                "product_uom_id": self.product.uom_id.id,
                "location_id": store_2.id,
                "location_dest_id": picking.location_dest_id.id,
                "quantity": 1.0,
                "company_id": self.company.id,
            },
            {
                "move_id": move.id,
                "picking_id": picking.id,
                "product_id": self.product.id,
                "product_uom_id": self.product.uom_id.id,
                "location_id": store_1.id,
                "location_dest_id": picking.location_dest_id.id,
                "quantity": 1.0,
                "company_id": self.company.id,
            },
        ])
        picking.button_validate()
        self.assertEqual(picking.sale_location_display, "Store-2, Store-1")
        self.assertNotIn("Pick From:", picking.note or "")
        self.assertIn("Handle with care.", picking.note or "")
        multi_slip, _ = self.env["ir.actions.report"]._render_qweb_html("stock.report_deliveryslip", picking.ids)
        multi_slip_str = multi_slip.decode("utf-8")
        self.assertEqual(multi_slip_str.count("Pick From"), 1)
        self.assertEqual(multi_slip_str.count("Store-2 (1"), 1)
        self.assertEqual(multi_slip_str.count("Store-1 (1"), 1)
        multi_inv = so_multi._create_invoices()
        self.assertFalse(multi_inv.narration)

    def test_05_quotation_header_credit_summary(self):
        cust = self.env["res.partner"].create({
            "name": "Header Credit Cust",
            "customer_rank": 1,
            "use_partner_credit_limit": True,
            "credit_limit": 500.0,
        })
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": cust.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [(0, 0, {"product_id": self.product.id, "quantity": 2.0, "price_unit": 75.0, "tax_ids": [(5, 0, 0)]})],
        })
        inv.action_post()

        so = self.env["sale.order"].create({
            "partner_id": cust.id,
            "client_order_ref": "PO-CUST-99",
        })
        self.assertAlmostEqual(so.partner_credit_limit, 500.0)
        self.assertAlmostEqual(so.partner_outstanding_balance, 150.0)
        self.assertEqual(so.client_order_ref, "PO-CUST-99")
        arch = self.env["sale.order"].get_view(view_type="form")["arch"]
        self.assertIn('name="partner_invoice_id"', arch)
        self.assertIn('name="partner_shipping_id"', arch)
        self.assertIn('string="Branch"', arch)
        for expected_col in ('string="On Hand"', 'string="Unit"', 'string="LPR"', 'string="LSR"', 'string="Cost"', 'string="MR %"', 'string="Location"', 'string="Unit Price"', 'string="Taxes"'):
            self.assertIn(expected_col, arch)
        self.assertLess(arch.index('name="last_sale_rate"'), arch.index('name="line_cost"'))
        self.assertLess(arch.index('name="line_cost"'), arch.index('name="last_purchase_rate"'))

        # Verify Cost & MR % calculation on SO line
        self.product.with_company(self.company).standard_price = 10.0
        so_line_test = self.env["sale.order"].create({
            "partner_id": cust.id,
            "order_line": [(0, 0, {"product_id": self.product.id, "product_uom_qty": 2.0, "price_unit": 20.0, "tax_id": [(5, 0, 0)]})],
        })
        line = so_line_test.order_line[0]
        self.assertAlmostEqual(line.line_cost, 10.0)
        self.assertAlmostEqual(line.line_margin_percent, 0.5)

    def test_06_product_code_sequence_and_display_name(self):
        # Auto-assigned code when left blank -> [<code>] <name>
        auto_tmpl = self.env["product.template"].create({
            "name": "Auto Code Valve",
            "type": "consu",
            "is_storable": True,
        })
        self.assertTrue(auto_tmpl.default_code)
        self.assertEqual(auto_tmpl.product_variant_id.default_code, auto_tmpl.default_code)
        self.assertEqual(auto_tmpl.display_name, f"[{auto_tmpl.default_code}] Auto Code Valve")
        self.assertEqual(auto_tmpl.product_variant_id.display_name, f"[{auto_tmpl.default_code}] Auto Code Valve")

        # Manual code preserved -> [206889] Apple 25mm
        manual_tmpl = self.env["product.template"].create({
            "name": "Apple 25mm",
            "default_code": "206889",
            "type": "consu",
            "is_storable": True,
        })
        self.assertEqual(manual_tmpl.display_name, "[206889] Apple 25mm")
        matches = self.env["product.template"].with_context(
            show_stock_in_hand=True, stock_use_free_qty=True, stock_company_id=self.company.id
        ).name_search("206889")
        self.assertTrue(any(lbl.startswith("[206889] Apple 25mm") for _id, lbl in matches))

    def test_07_uniform_columns_across_modules(self):
        from lxml import etree

        def _list_columns(model_name, field_name):
            arch = self.env[model_name].get_view(view_type="form")["arch"]
            doc = etree.fromstring(arch.encode("utf-8"))
            nodes = doc.xpath(f"//field[@name='{field_name}']//list/field")
            return [
                (n.get("name"), n.get("string"), n.get("optional"), n.get("column_invisible"))
                for n in nodes
            ]

        # 1. Invoice / Bill lines (account.move)
        inv_cols = _list_columns("account.move", "invoice_line_ids")
        inv_visible = [
            (name, label)
            for name, label, _opt, col_inv in inv_cols
            if col_inv != "True" and name in (
                "product_id", "stock_in_hand", "quantity", "product_uom_id",
                "price_unit", "last_sale_rate", "line_cost", "last_purchase_rate",
                "line_margin_percent", "tax_ids",
            )
        ]
        self.assertEqual(
            [n for n, _ in inv_visible],
            [
                "product_id", "stock_in_hand", "quantity", "product_uom_id",
                "price_unit", "last_sale_rate", "line_cost", "last_purchase_rate",
                "line_margin_percent", "tax_ids",
            ],
        )
        inv_labels = dict(inv_visible)
        self.assertEqual(inv_labels["stock_in_hand"], "On Hand")
        self.assertEqual(inv_labels["quantity"], "Quantity")
        self.assertEqual(inv_labels["product_uom_id"], "Unit")
        self.assertEqual(inv_labels["price_unit"], "Unit Price")
        self.assertEqual(inv_labels["last_sale_rate"], "LSR")
        self.assertEqual(inv_labels["line_cost"], "Cost")
        self.assertEqual(inv_labels["last_purchase_rate"], "LPR")
        self.assertEqual(inv_labels["line_margin_percent"], "MR %")
        self.assertEqual(inv_labels["tax_ids"], "Taxes")

        # 2. Purchase Order lines (purchase.order)
        po_cols = _list_columns("purchase.order", "order_line")
        po_visible = [
            (name, label)
            for name, label, _opt, col_inv in po_cols
            if col_inv != "True" and name in (
                "product_id", "stock_in_hand", "product_qty", "product_uom",
                "price_unit", "last_sale_rate", "line_cost", "last_purchase_rate",
                "taxes_id", "price_total",
            )
        ]
        self.assertEqual(
            [n for n, _ in po_visible],
            [
                "product_id", "stock_in_hand", "product_qty", "product_uom",
                "price_unit", "last_sale_rate", "line_cost", "last_purchase_rate",
                "taxes_id", "price_total",
            ],
        )
        po_labels = dict(po_visible)
        self.assertEqual(po_labels["stock_in_hand"], "On Hand")
        self.assertEqual(po_labels["product_qty"], "Quantity")
        self.assertEqual(po_labels["product_uom"], "Unit")
        self.assertEqual(po_labels["price_unit"], "Unit Price")
        self.assertEqual(po_labels["last_sale_rate"], "LSR")
        self.assertEqual(po_labels["line_cost"], "Cost")
        self.assertEqual(po_labels["last_purchase_rate"], "LPR")
        self.assertEqual(po_labels["taxes_id"], "Taxes")
        self.assertEqual(po_labels["price_total"], "Amount")

        # 3. Stock Picking lines (stock.picking)
        pick_cols = _list_columns("stock.picking", "move_ids_without_package")
        pick_visible = [
            (name, label)
            for name, label, _opt, col_inv in pick_cols
            if col_inv != "True" and name in (
                "product_id", "stock_in_hand", "product_uom_qty", "quantity", "product_uom",
            )
        ]
        self.assertEqual(
            [n for n, _ in pick_visible],
            ["product_id", "stock_in_hand", "product_uom_qty", "quantity", "product_uom"],
        )
        pick_labels = dict(pick_visible)
        self.assertEqual(pick_labels["stock_in_hand"], "On Hand")
        self.assertEqual(pick_labels["product_uom_qty"], "Demand")
        self.assertEqual(pick_labels["quantity"], "Quantity")
        self.assertEqual(pick_labels["product_uom"], "Unit")

        # Verify consistent fixed widths across PO, SO, Invoice, and Picking line tables
        for model_name, field_name, qty_col in (
            ("sale.order", "order_line", "product_uom_qty"),
            ("purchase.order", "order_line", "product_qty"),
            ("account.move", "invoice_line_ids", "quantity"),
            ("stock.picking", "move_ids_without_package", "quantity"),
        ):
            arch = self.env[model_name].get_view(view_type="form")["arch"]
            doc = etree.fromstring(arch.encode("utf-8"))
            widths = {
                n.get("name"): n.get("width")
                for n in doc.xpath(f"//field[@name='{field_name}']//list/field")
                if n.get("column_invisible") != "True" and n.get("width")
            }
            self.assertEqual(widths.get("sr_no"), "38px", msg=model_name)
            self.assertEqual(widths.get("stock_in_hand"), "64px", msg=model_name)
            self.assertEqual(widths.get(qty_col), "64px", msg=model_name)
            self.assertEqual(widths.get("serial_no_display"), "125px", msg=model_name)

        # 4. Functional cost, margin, and LSR computations on invoice & PO lines
        self.product.with_company(self.company).standard_price = 12.0
        cust = self.env["res.partner"].create({"name": "Uniform Col Cust", "customer_rank": 1})
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": cust.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [(0, 0, {"product_id": self.product.id, "quantity": 2.0, "price_unit": 24.0, "tax_ids": [(5, 0, 0)]})],
        })
        inv.action_post()
        inv_line = inv.invoice_line_ids[0]
        self.assertAlmostEqual(inv_line.line_cost, 12.0)
        self.assertAlmostEqual(inv_line.line_margin_percent, 0.5)

        vendor = self.env["res.partner"].create({"name": "Uniform Col Vendor", "supplier_rank": 1})
        po = self.env["purchase.order"].create({
            "partner_id": vendor.id,
            "order_line": [(0, 0, {"product_id": self.product.id, "product_qty": 3.0, "price_unit": 11.0, "taxes_id": [(5, 0, 0)]})],
        })
        po_line = po.order_line[0]
        self.assertAlmostEqual(po_line.line_cost, 12.0)
        self.assertAlmostEqual(po_line.last_sale_rate, 24.0)

        # 5. Verify compact width attributes so Product & Location absorb table space
        so_arch = self.env["sale.order"].get_view(view_type="form")["arch"]
        so_doc = etree.fromstring(so_arch.encode("utf-8"))
        so_widths = {
            n.get("name"): n.get("width")
            for n in so_doc.xpath("//field[@name='order_line']//list/field")
            if n.get("column_invisible") != "True" and n.get("width")
        }
        self.assertEqual(so_widths.get("line_location_id"), "125px")
        self.assertEqual(so_widths.get("stock_in_hand"), "64px")
        self.assertEqual(so_widths.get("product_uom"), "52px")
        self.assertEqual(so_widths.get("last_sale_rate"), "58px")
        self.assertEqual(so_widths.get("line_cost"), "58px")
        self.assertEqual(so_widths.get("last_purchase_rate"), "58px")

        # 6. Verify remaining modules/wizards have LPR / LSR / Unit instead of Last Purchase Rate / Last Sale Rate / UoM
        self.assertEqual(self.env["stock.move"]._fields["product_uom"].string, "Unit")
        self.assertEqual(self.env["stock.return.picking.line"]._fields["last_purchase_rate"].string, "LPR")
        ret_arch = self.env["stock.return.picking"].get_view(view_type="form")["arch"]
        ret_doc = etree.fromstring(ret_arch.encode("utf-8"))
        ret_labels = {
            n.get("name"): n.get("string")
            for n in ret_doc.xpath("//field[@name='product_return_moves']//list/field")
        }
        self.assertEqual(ret_labels.get("uom_id"), "Unit")
        self.assertEqual(ret_labels.get("last_purchase_rate"), "LPR")
        opt_uom = so_doc.xpath("//field[@name='sale_order_option_ids']//list/field[@name='uom_id']")
        self.assertEqual(opt_uom[0].get("string"), "Unit")
        for model_name, view_xid, fld_name in [
            ("stock.quant", "stock.view_stock_quant_tree_inventory_editable", "product_uom_id"),
            ("stock.warehouse.orderpoint", "stock.view_warehouse_orderpoint_tree_editable", "product_uom_name"),
            ("stock.replenishment.option", "stock.replenishment_option_tree_view", "uom"),
        ]:
            vid = self.env.ref(view_xid).id
            varch = self.env[model_name].get_view(view_id=vid, view_type="list")["arch"]
            vdoc = etree.fromstring(varch.encode("utf-8"))
            self.assertEqual(vdoc.xpath(f"//field[@name='{fld_name}']")[0].get("string"), "Unit")

    def test_08_tax_invoice_report_format(self):
        wh = self.env["stock.warehouse"].search([("company_id", "=", self.company.id)], limit=1)
        store_bin = self.env["stock.location"].create({
            "name": "BIN-R7",
            "usage": "internal",
            "location_id": wh.lot_stock_id.id,
            "company_id": self.company.id,
        })
        self.env["stock.quant"].with_context(inventory_mode=True).create({
            "product_id": self.product.id,
            "location_id": store_bin.id,
            "inventory_quantity": 20.0,
        }).action_apply_inventory()

        sa_country = self.env.ref("base.sa")
        self.company.write({
            "country_id": sa_country.id,
            "vat": "314988599900003",
            "street": "Bldg 42",
            "city": "Riyadh",
            "zip": "14515",
        })
        self.company.partner_id.additional_info = "2211"

        buyer = self.env["res.partner"].create({
            "name": "Al Amal Trading Co",
            "customer_rank": 1,
            "country_id": sa_country.id,
            "street": "Bldg 88",
            "city": "Jeddah",
            "zip": "21432",
            "additional_info": "4455",
            "vat": "300000000000003",
        })

        so = self.env["sale.order"].create({
            "partner_id": buyer.id,
            "warehouse_id": wh.id,
            "client_order_ref": "PO-BUYER-777",
            "order_line": [(0, 0, {
                "product_id": self.product.id,
                "line_location_id": store_bin.id,
                "product_uom_qty": 4.0,
                "price_unit": 50.0,
                "tax_id": [(5, 0, 0)],
            })],
        })
        so.action_confirm()
        picking = so.picking_ids.filtered(lambda p: p.picking_type_code == "outgoing")[:1]
        for ml in picking.move_line_ids:
            ml.quantity = 4.0
        picking.button_validate()

        inv = so._create_invoices()
        inv.invoice_date = fields.Date.today()
        inv.action_post()

        html_bytes, _ = self.env["ir.actions.report"]._render_qweb_html("account.report_invoice", inv.ids)
        html = html_bytes.decode("utf-8")

        for expected in (
            "Tax Invoice", "فاتورة ضريبية",
            "Invoice Number", "Quotation Number", "Invoice Issue Date",
            "Delivery Order Number", "Date of Supply", "Customer Reference",
            "Seller:", "Buyer:", "Building No:", "Additional No:", "Vat Number:",
            "Item Description", "Unit", "Location", "Qty", "Rate", "Gross", "Tax", "Including Vat",
            "Total Amount:", "Total (Excluding VAT)", "Total VAT Amount", "Receiver", "Salesman", "Accountant",
            inv.name, so.name, picking.name, "PO-BUYER-777",
            self.company.name, "Al Amal Trading Co", "Bldg 42", "Bldg 88", "2211", "4455",
            "314988599900003", "300000000000003", "BIN-R7", "200.00",
        ):
            self.assertIn(expected, html)

        # Ensure sample screenshot dynamic values were NOT hardcoded
        for sample_text in ("INV/RY/2026/04380", "SO/RY/2026/05091", "310315145300003", "Head Office"):
            self.assertNotIn(sample_text, html)

        # Verify PDF renders cleanly via wkhtmltopdf
        pdf_bytes, _ = self.env["ir.actions.report"]._render_qweb_pdf("account.report_invoice", inv.ids)
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))

    def test_09_short_store_location_display_name(self):
        wh = self.env["stock.warehouse"].search([("company_id", "=", self.company.id)], limit=1)
        store_1 = self.env["stock.location"].create({
            "name": "Store-1",
            "usage": "internal",
            "location_id": wh.lot_stock_id.id,
            "company_id": self.company.id,
        })
        store_2 = self.env["stock.location"].create({
            "name": "Store-2",
            "usage": "internal",
            "location_id": wh.lot_stock_id.id,
            "company_id": self.company.id,
        })
        self.assertEqual(wh.lot_stock_id.display_name, wh.lot_stock_id.complete_name)
        self.assertEqual(store_1.display_name, "Store-1")
        self.assertEqual(store_2.display_name, "Store-2")
        matches = dict(self.env["stock.location"].name_search("Store-", args=[("id", "in", [store_1.id, store_2.id])]))
        self.assertEqual(matches.get(store_1.id), "Store-1")
        self.assertEqual(matches.get(store_2.id), "Store-2")

    def test_10_product_catalog_table_and_batch(self):
        wh = self.env["stock.warehouse"].search([("company_id", "=", self.company.id)], limit=1)
        store_bin = self.env["stock.location"].create({
            "name": "Cat-Bin-1",
            "usage": "internal",
            "location_id": wh.lot_stock_id.id,
            "company_id": self.company.id,
        })
        prod2 = self.env["product.product"].create({
            "name": "Catalog Wire 2",
            "type": "consu",
            "is_storable": True,
            "list_price": 30.0,
            "standard_price": 18.0,
        })
        self.env["stock.quant"].with_context(inventory_mode=True).create({
            "product_id": prod2.id,
            "location_id": store_bin.id,
            "inventory_quantity": 15.0,
        }).action_apply_inventory()

        # 1. action_add_from_catalog keeps Card first with Table option; action_add_multiple_products opens Table first
        so = self.env["sale.order"].create({"partner_id": self.customer.id, "warehouse_id": wh.id})
        act = so.action_add_from_catalog()
        self.assertEqual([m for _v, m in act["views"]][:2], ["kanban", "list"])
        multi_act = so.action_add_multiple_products()
        self.assertEqual([m for _v, m in multi_act["views"]][:2], ["list", "kanban"])
        self.assertEqual(multi_act["context"].get("order_id"), so.id)

        # 2. Enriched catalog info includes In Hand, Location, Sale Rate, LSR, Cost, LPR without polluting Kanban props
        so_info = so._get_product_catalog_table_info([self.product.id, prod2.id])
        self.assertAlmostEqual(so_info[prod2.id]["inHand"], 15.0)
        self.assertIn("Cat-Bin-1", so_info[prod2.id]["locationDisplay"])
        self.assertFalse(so_info[prod2.id]["isPurchase"])
        self.assertTrue(so_info[prod2.id]["showLocationSelect"])
        self.assertAlmostEqual(so_info[prod2.id]["cost"], 18.0)

        # Ensure standard Kanban endpoint payload stays clean (no unknown Owl props)
        kanban_info = so._get_product_catalog_order_line_info([prod2.id])
        self.assertNotIn("displayName", kanban_info[prod2.id])
        self.assertNotIn("inHand", kanban_info[prod2.id])

        # 3. Purchase Order catalog info + batch add multiple products in one call
        vendor = self.env["res.partner"].create({"name": "Catalog Vendor", "supplier_rank": 1})
        po = self.env["purchase.order"].create({"partner_id": vendor.id})
        po_act = po.action_add_multiple_products()
        self.assertEqual([m for _v, m in po_act["views"]][:2], ["list", "kanban"])
        po_info = po._get_product_catalog_table_info([self.product.id, prod2.id])
        self.assertTrue(po_info[prod2.id]["isPurchase"])
        po._batch_update_catalog_lines([
            {"product_id": self.product.id, "quantity": 3.0},
            {"product_id": prod2.id, "quantity": 7.0},
        ])
        self.assertEqual(len(po.order_line), 2)
        qty_map = {l.product_id.id: l.product_qty for l in po.order_line}
        self.assertAlmostEqual(qty_map[self.product.id], 3.0)
        self.assertAlmostEqual(qty_map[prod2.id], 7.0)

        # 4. Customer Invoice catalog info + batch add multiple products in one call
        inv = self.env["account.move"].create({"move_type": "out_invoice", "partner_id": self.customer.id})
        inv_act = inv.action_add_multiple_products()
        self.assertEqual([m for _v, m in inv_act["views"]][:2], ["list", "kanban"])
        inv._batch_update_catalog_lines([
            {"product_id": self.product.id, "quantity": 2.0},
            {"product_id": prod2.id, "quantity": 4.0},
        ])
        inv_qty_map = {l.product_id.id: l.quantity for l in inv.invoice_line_ids if l.display_type == "product"}
        self.assertAlmostEqual(inv_qty_map[self.product.id], 2.0)
        self.assertAlmostEqual(inv_qty_map[prod2.id], 4.0)

        # 5. Stock Picking (Transfers) button & batch add multiple products
        picking = self.env["stock.picking"].create({
            "picking_type_id": wh.out_type_id.id,
            "location_id": wh.lot_stock_id.id,
            "location_dest_id": self.env.ref("stock.stock_location_customers").id,
            "company_id": self.company.id,
        })
        pick_act = picking.action_add_multiple_products()
        self.assertEqual([m for _v, m in pick_act["views"]][:2], ["list", "kanban"])
        picking._batch_update_catalog_lines([
            {"product_id": self.product.id, "quantity": 1.0},
            {"product_id": prod2.id, "quantity": 5.0},
        ])
        pick_qty_map = {m.product_id.id: m.product_uom_qty for m in picking.move_ids_without_package}
        self.assertAlmostEqual(pick_qty_map[self.product.id], 1.0)
        self.assertAlmostEqual(pick_qty_map[prod2.id], 5.0)

        # 6. Verify "Add Multiple Products" button is present in all 4 module form views
        for model_name in ("sale.order", "account.move", "purchase.order", "stock.picking"):
            arch = self.env[model_name].get_view(view_type="form")["arch"]
            self.assertIn('name="action_add_multiple_products"', arch)

    def test_11_modern_login_page(self):
        layout_arch = self.env["ir.qweb"]._get_template("web.login_layout")[0]
        from lxml import etree
        layout_str = etree.tostring(layout_arch, encoding="unicode")
        login_arch = self.env["ir.qweb"]._get_template("web.login")[0]
        login_str = etree.tostring(login_arch, encoding="unicode")
        for expected in (
            "sa_login_page",
            "sa_login_shell",
            "sa_login_brand_pane",
            "sa_login_card",
            "/web/binary/company_logo",
        ):
            self.assertIn(expected, layout_str)
        for expected in (
            "Sign in to ERP",
            'name="login"',
            'name="password"',
            'name="csrf_token"',
            "o_login_auth",
        ):
            self.assertIn(expected, login_str)

    def test_12_phase1_barcode_support(self):
        from odoo.tests.common import Form

        wh = self.env["stock.warehouse"].search([("company_id", "=", self.company.id)], limit=1)
        # 1. Auto-barcode on product & internal location
        tmpl_auto = self.env["product.template"].create({
            "name": "Barcode Auto Valve",
            "type": "consu",
            "is_storable": True,
            "list_price": 25.0,
        })
        self.assertTrue(tmpl_auto.default_code)
        self.assertEqual(tmpl_auto.barcode, tmpl_auto.default_code)
        prod_auto = tmpl_auto.product_variant_id

        tmpl_manual = self.env["product.template"].create({
            "name": "Barcode Manual Elbow",
            "type": "consu",
            "is_storable": True,
            "barcode": "6281000123456",
            "list_price": 15.0,
        })
        self.assertEqual(tmpl_manual.barcode, "6281000123456")

        bin_loc = self.env["stock.location"].create({
            "name": "Shelf-A1",
            "usage": "internal",
            "location_id": wh.lot_stock_id.id,
            "company_id": self.company.id,
        })
        self.assertTrue(bin_loc.barcode)
        self.env["stock.quant"].with_context(inventory_mode=True).create({
            "product_id": prod_auto.id,
            "location_id": bin_loc.id,
            "inventory_quantity": 10.0,
        }).action_apply_inventory()

        # 2. Sales Order Form scan (location + product twice)
        with Form(self.env["sale.order"]) as so_form:
            so_form.partner_id = self.customer
            so_form.warehouse_id = wh
            so_form._barcode_scanned = bin_loc.barcode
            so_form._barcode_scanned = prod_auto.barcode
            so_form._barcode_scanned = prod_auto.barcode
            so = so_form.save()
        self.assertEqual(len(so.order_line), 1)
        self.assertAlmostEqual(so.order_line[0].product_uom_qty, 2.0)
        self.assertEqual(so.order_line[0].line_location_id, bin_loc)

        # 3. Customer Invoice Form scan
        with Form(self.env["account.move"].with_context(default_move_type="out_invoice")) as inv_form:
            inv_form.partner_id = self.customer
            inv_form._barcode_scanned = prod_auto.barcode
            inv_form._barcode_scanned = prod_auto.barcode
            inv = inv_form.save()
        inv_lines = inv.invoice_line_ids.filtered(lambda l: l.display_type == "product")
        self.assertEqual(len(inv_lines), 1)
        self.assertAlmostEqual(inv_lines[0].quantity, 2.0)

        # 4. Purchase Order Form scan
        vendor = self.env["res.partner"].create({"name": "BC Vendor", "supplier_rank": 1})
        with Form(self.env["purchase.order"]) as po_form:
            po_form.partner_id = vendor
            po_form._barcode_scanned = "6281000123456"
            po = po_form.save()
        self.assertEqual(len(po.order_line), 1)
        self.assertEqual(po.order_line[0].product_id, tmpl_manual.product_variant_id)
        self.assertAlmostEqual(po.order_line[0].product_qty, 1.0)

        # 5. Stock Picking scan to verify
        so.with_context(skip_auto_validate_delivery=True).action_confirm()
        picking = so.picking_ids.filtered(lambda p: p.picking_type_code == "outgoing")[:1]
        with Form(picking) as pick_form:
            pick_form._barcode_scanned = prod_auto.barcode
            pick_form.save()
        self.assertAlmostEqual(picking.move_ids_without_package[0].quantity, 1.0)

        # 6. Barcode Stock Cycle Count Wizard
        with Form(self.env["sa.barcode.inventory.wizard"]) as wiz_form:
            wiz_form._barcode_scanned = bin_loc.barcode
            wiz_form._barcode_scanned = prod_auto.barcode
            wiz_form._barcode_scanned = prod_auto.barcode
            wiz = wiz_form.save()
        self.assertEqual(wiz.location_id, bin_loc)
        self.assertAlmostEqual(wiz.line_ids[0].counted_qty, 2.0)
        wiz.action_apply_count()
        self.assertAlmostEqual(
            prod_auto.with_company(self.company).with_context(location=bin_loc.id).qty_available,
            2.0,
        )

        # 7. Thermal 50x25mm Product & Location Label PDFs render cleanly
        prod_pdf, _ = self.env["ir.actions.report"]._render_qweb_pdf(
            "sa_department_access.action_report_product_template_barcode_50x25", tmpl_auto.ids
        )
        self.assertTrue(prod_pdf.startswith(b"%PDF"))
        loc_pdf, _ = self.env["ir.actions.report"]._render_qweb_pdf(
            "sa_department_access.action_report_location_barcode_50x25", bin_loc.ids
        )
        self.assertTrue(loc_pdf.startswith(b"%PDF"))

    def test_13_app_launcher_dashboard_registered(self):
        action = self.env.ref("sa_department_access.action_app_launcher", raise_if_not_found=False)
        self.assertTrue(action)
        self.assertEqual(action._name, "ir.actions.client")
        self.assertEqual(action.tag, "sa_department_access.app_launcher")

        for xmlid in (
            "sale.action_quotations_with_onboarding",
            "account.action_move_out_invoice_type",
            "purchase.purchase_rfq",
            "stock.action_picking_tree_all",
            "sa_department_access.action_sa_barcode_inventory_wizard",
        ):
            self.assertTrue(self.env.ref(xmlid, raise_if_not_found=False), f"Missing {xmlid}")

        menus = self.env["ir.ui.menu"].load_web_menus(False)
        root_ids = menus.get("root", {}).get("children", [])
        self.assertTrue(root_ids)
        xmlids = {menus[mid].get("xmlid") for mid in root_ids if mid in menus}
        self.assertIn("sale.sale_menu_root", xmlids)
        self.assertIn("purchase.menu_purchase_root", xmlids)

    def test_14_product_duplicate_interactive_search(self):
        from odoo.exceptions import ValidationError
        from odoo.tests import Form

        tmpl = self.env["product.template"].create({
            "name": "تيب كهرباء 10 يارد التكو اسود",
            "default_code": "504999",
            "barcode": "504999",
            "type": "consu",
            "is_storable": True,
        })

        # Similar-product lookup helper remains available
        exact = self.env["product.template"].sa_search_similar_products(
            query="تيب كهرباء 10 يارد التكو اسود"
        )
        self.assertTrue(exact)
        self.assertEqual(exact[0]["id"], tmpl.id)

        # Save-time check rejects duplicate normalized name (Arabic Alef / whitespace)
        with self.assertRaises(ValidationError) as dup_name_err:
            self.env["product.template"].create({"name": "تيب كهرباء 10 يارد  التكو أسود"})
        self.assertIn("Duplicate Product!", str(dup_name_err.exception))
        self.assertIn("504999", str(dup_name_err.exception))

        # Save-time check rejects duplicate Product Code
        with self.assertRaises(ValidationError) as dup_code_err:
            self.env["product.template"].create({
                "name": "Completely Unique Description Code Test",
                "default_code": "504999",
            })
        self.assertIn("Duplicate Product!", str(dup_code_err.exception))
        self.assertIn("Same Product Code", str(dup_code_err.exception))

        # Save-time check rejects duplicate Barcode
        with self.assertRaises(ValidationError) as dup_bc_err:
            self.env["product.template"].create({
                "name": "Completely Unique Description Barcode Test",
                "barcode": "504999",
            })
        self.assertIn("Duplicate Product!", str(dup_bc_err.exception))
        self.assertIn("Same Barcode", str(dup_bc_err.exception))

        # Live duplicate-only widget is enabled on Product Form cleanly,
        # and distinct similar sizes save cleanly
        pt_arch = self.env["product.template"].get_view(view_type="form")["arch"]
        self.assertIn("sa_product_duplicate_check", pt_arch)
        self.env["product.template"].create({"name": "Unique Pe Rolls 4mtr x 25mtr#9999"})
        with Form(self.env["product.template"]) as pt_form:
            pt_form.name = "Unique Pe Roll 4 Test"
            created = pt_form.save()
        self.assertEqual(created.name, "Unique Pe Roll 4 Test")

        # Duplicating a product via Action -> Duplicate gets fresh auto-code & saves cleanly
        copied = created.copy()
        self.assertNotEqual(copied.default_code, created.default_code)
        self.assertNotEqual(copied.barcode, created.barcode)

    def test_15_product_purchase_tax_string(self):
        from odoo.tests import Form

        pur_tax = self.env["account.tax"].create({
            "name": "Test Pur 15%",
            "amount": 15.0,
            "type_tax_use": "purchase",
            "company_id": self.company.id,
        })
        with Form(self.env["product.template"]) as pt_form:
            pt_form.name = "Cost Incl Tax Test Product"
            pt_form.standard_price = 5.0
            pt_form.supplier_taxes_id.clear()
            pt_form.supplier_taxes_id.add(pur_tax)
            self.assertIn("5.75", pt_form.purchase_tax_string)
            self.assertIn("Incl. Taxes", pt_form.purchase_tax_string)
            tmpl = pt_form.save()
        self.assertIn("5.75", tmpl.purchase_tax_string)
        self.assertIn("5.75", tmpl.product_variant_id.purchase_tax_string)

    def test_16_customer_vendor_bits_and_filtering(self):
        from odoo.tests import Form

        Partner = self.env["res.partner"]
        cust = Partner.create({"name": "Role Bit Customer Only", "is_customer": True})
        vend = Partner.create({"name": "Role Bit Vendor Only", "is_vendor": True})
        both = Partner.create({"name": "Role Bit Both", "is_customer": True, "is_vendor": True})
        plain = Partner.create({"name": "Role Bit Neither"})

        self.assertTrue(cust.is_customer)
        self.assertFalse(cust.is_vendor)
        self.assertGreater(cust.customer_rank, 0)
        self.assertEqual(cust.supplier_rank, 0)

        self.assertFalse(vend.is_customer)
        self.assertTrue(vend.is_vendor)
        self.assertGreater(vend.supplier_rank, 0)

        self.assertTrue(both.is_customer)
        self.assertTrue(both.is_vendor)
        self.assertFalse(plain.is_customer)
        self.assertFalse(plain.is_vendor)

        # Toggle bit off clears rank; toggle on restores rank
        cust.is_customer = False
        self.assertEqual(cust.customer_rank, 0)
        cust.is_customer = True
        self.assertGreater(cust.customer_rank, 0)

        # View domain checks across Sales, Purchase, and Account Move
        so_view = self.env["sale.order"].get_view(view_type="form")["arch"]
        self.assertIn("commercial_partner_id.is_customer", so_view)
        self.assertEqual(
            self.env["sale.order"]._fields["partner_id"].domain,
            "[('commercial_partner_id.is_customer', '=', True)]",
        )
        po_view = self.env["purchase.order"].get_view(view_type="form")["arch"]
        self.assertIn("commercial_partner_id.is_vendor", po_view)
        self.assertEqual(
            self.env["purchase.order"]._fields["partner_id"].domain,
            "[('commercial_partner_id.is_vendor', '=', True)]",
        )
        self.assertEqual(
            self.env.ref("account.res_partner_action_customer").domain,
            "[('is_customer', '=', True)]",
        )
        self.assertEqual(
            self.env.ref("account.res_partner_action_supplier").domain,
            "[('is_vendor', '=', True)]",
        )

        # Verify Form loading works cleanly for SO, PO, Customer Invoice, and Vendor Bill
        with Form(self.env["sale.order"]) as so_form:
            so_form.partner_id = cust
            self.assertEqual(so_form.partner_id, cust)
        with Form(self.env["purchase.order"]) as po_form:
            po_form.partner_id = vend
            self.assertEqual(po_form.partner_id, vend)
        with Form(self.env["account.move"].with_context(default_move_type="out_invoice")) as inv_form:
            inv_form.partner_id = cust
            self.assertEqual(inv_form.partner_id, cust)
        with Form(self.env["account.move"].with_context(default_move_type="in_invoice")) as bill_form:
            bill_form.partner_id = vend
            self.assertEqual(bill_form.partner_id, vend)

        # Accounting/Purchase Vendors menu -> New creates an active Vendor visible in list
        import ast
        vend_action = self.env.ref("account.res_partner_action_supplier")
        vend_ctx = ast.literal_eval(vend_action.context)
        with Form(Partner.with_context(**vend_ctx)) as v_form:
            self.assertTrue(v_form.is_vendor)
            self.assertFalse(v_form.is_customer)
            v_form.name = "Created From Vendors Menu"
            saved_v = v_form.save()
        self.assertTrue(saved_v.is_vendor)
        self.assertGreater(saved_v.supplier_rank, 0)
        self.assertIn(saved_v, Partner.search(ast.literal_eval(vend_action.domain)))

        # Sales/Accounting Customers menu -> New creates an active Customer visible in list
        cust_action = self.env.ref("account.res_partner_action_customer")
        cust_ctx = ast.literal_eval(cust_action.context)
        with Form(Partner.with_context(**cust_ctx)) as c_form:
            self.assertTrue(c_form.is_customer)
            self.assertFalse(c_form.is_vendor)
            c_form.name = "Created From Customers Menu"
            saved_c = c_form.save()
        self.assertTrue(saved_c.is_customer)
        self.assertGreater(saved_c.customer_rank, 0)
        self.assertIn(saved_c, Partner.search(ast.literal_eval(cust_action.domain)))

        # Unchecking Is Vendor on Vendors menu form clears vendor rank cleanly
        with Form(Partner.with_context(**vend_ctx)) as v_uncheck:
            v_uncheck.is_vendor = False
            v_uncheck.name = "Unticked Vendor Form"
            saved_plain = v_uncheck.save()
        self.assertFalse(saved_plain.is_vendor)
        self.assertEqual(saved_plain.supplier_rank, 0)

        # Rank-based create also populates role bits
        rank_vend = Partner.create({"name": "Rank Only Vendor", "supplier_rank": 1})
        self.assertTrue(rank_vend.is_vendor)
        rank_cust = Partner.create({"name": "Rank Only Customer", "customer_rank": 1})
        self.assertTrue(rank_cust.is_customer)

        # Payments & Product Supplierinfo partner_id domains and Form checks
        from odoo.tools.safe_eval import safe_eval
        pay_dom_expr = self.env["account.payment"]._fields["partner_id"].domain
        cust_pay_partners = Partner.search(safe_eval(pay_dom_expr, {"partner_type": "customer"}))
        vend_pay_partners = Partner.search(safe_eval(pay_dom_expr, {"partner_type": "supplier"}))
        self.assertIn(cust, cust_pay_partners)
        self.assertNotIn(vend, cust_pay_partners)
        self.assertIn(vend, vend_pay_partners)
        self.assertNotIn(cust, vend_pay_partners)
        with Form(self.env["account.payment"].with_context(default_partner_type="supplier")) as pay_v:
            pay_v.partner_id = vend
            self.assertEqual(pay_v.partner_id, vend)
        with Form(self.env["account.payment"].with_context(default_partner_type="customer")) as pay_c:
            pay_c.partner_id = cust
            self.assertEqual(pay_c.partner_id, cust)

        self.assertEqual(
            self.env["product.supplierinfo"]._fields["partner_id"].domain,
            "[('commercial_partner_id.is_vendor', '=', True)]",
        )
        si_partners = Partner.search([("commercial_partner_id.is_vendor", "=", True)])
        self.assertIn(vend, si_partners)
        self.assertNotIn(cust, si_partners)
        with Form(self.env["product.supplierinfo"]) as si_form:
            si_form.partner_id = vend
            self.assertEqual(si_form.partner_id, vend)

    def test_17_row_sr_no_and_product_serial_numbers(self):
        from odoo.tests import Form

        # Enable serial tracking test product
        serial_tmpl = self.env["product.template"].create({
            "name": "Serial Tracked Pump",
            "type": "consu",
            "is_storable": True,
            "tracking": "serial",
            "list_price": 250.0,
            "standard_price": 150.0,
        })
        serial_prod = serial_tmpl.product_variant_id

        # 1. PO Purchase with pre-entered serial numbers -> Receipt -> Vendor Bill
        vendor = self.env["res.partner"].create({"name": "SN Vendor", "is_vendor": True})
        po = self.env["purchase.order"].create({
            "partner_id": vendor.id,
            "order_line": [
                (0, 0, {"display_type": "line_section", "name": "Serialized Equipment", "product_qty": 0.0, "sequence": 1}),
                (0, 0, {"product_id": serial_prod.id, "product_qty": 2.0, "price_unit": 150.0, "lot_names": "SN-PUMP-001, SN-PUMP-002", "sequence": 2}),
                (0, 0, {"product_id": self.product.id, "product_qty": 1.0, "price_unit": 10.0, "sequence": 3}),
            ],
        })
        self.assertEqual([l.sr_no for l in po.order_line], ["", "1", "2"])
        po.button_confirm()
        receipt = po.picking_ids[:1]
        self.assertEqual([m.sr_no for m in receipt.move_ids_without_package], ["1", "2"])
        self.assertEqual(receipt.move_ids_without_package[0].serial_no_display, "SN-PUMP-001, SN-PUMP-002")
        for m in receipt.move_ids_without_package:
            m.quantity = m.product_uom_qty
            m.picked = True
        receipt.button_validate()
        self.assertEqual(po.order_line[1].serial_no_display, "SN-PUMP-001, SN-PUMP-002")

        po.action_create_invoice()
        bill = po.invoice_ids[:1]
        bill_prod_lines = bill.invoice_line_ids.filtered(lambda l: l.display_type == "product")
        self.assertEqual([l.sr_no for l in bill_prod_lines], ["1", "2"])
        self.assertEqual(bill_prod_lines[0].serial_no_display, "SN-PUMP-001, SN-PUMP-002")

        # 2. Quotation / Sales Order selecting specific serial lot -> Delivery -> Invoice
        lot1 = self.env["stock.lot"].search([("name", "=", "SN-PUMP-001"), ("product_id", "=", serial_prod.id)], limit=1)
        self.assertTrue(lot1)
        cust = self.env["res.partner"].create({"name": "SN Buyer", "is_customer": True})
        so = self.env["sale.order"].create({
            "partner_id": cust.id,
            "order_line": [
                (0, 0, {"display_type": "line_note", "name": "Header Note", "sequence": 1}),
                (0, 0, {"product_id": serial_prod.id, "product_uom_qty": 1.0, "price_unit": 250.0, "lot_ids": [(6, 0, lot1.ids)], "tax_id": [(5, 0, 0)], "sequence": 2}),
                (0, 0, {"product_id": self.product.id, "product_uom_qty": 1.0, "price_unit": 20.0, "tax_id": [(5, 0, 0)], "sequence": 3}),
            ],
        })
        self.assertEqual([l.sr_no for l in so.order_line], ["", "1", "2"])
        self.assertEqual(so.order_line[1].serial_no_display, "SN-PUMP-001")

        # Verify Quotation PDF renders Sr.# and S/N
        so_html, _ = self.env["ir.actions.report"]._render_qweb_html("sale.action_report_saleorder", so.ids)
        self.assertIn(b"Sr.#", so_html)
        self.assertIn(b"SN-PUMP-001", so_html)

        # Verify PO PDF renders Sr.# and S/N
        po_html, _ = self.env["ir.actions.report"]._render_qweb_html("purchase.action_report_purchase_order", po.ids)
        self.assertIn(b"Sr.#", po_html)
        self.assertIn(b"SN-PUMP-001", po_html)

        so.action_confirm()
        delivery = so.picking_ids.filtered(lambda p: p.picking_type_code == "outgoing")[:1]
        self.assertEqual(delivery.move_ids_without_package[0].serial_no_display, "SN-PUMP-001")
        for m in delivery.move_ids_without_package:
            m.quantity = m.product_uom_qty
            m.picked = True
        delivery.button_validate()
        new_move = self.env["stock.move"].new({
            "picking_id": delivery.id,
            "product_id": self.product.id,
            "name": self.product.name,
            "product_uom": self.product.uom_id.id,
            "location_id": delivery.location_id.id,
            "location_dest_id": delivery.location_dest_id.id,
        })
        self.assertTrue(new_move.sr_no)
        deliv_html, _ = self.env["ir.actions.report"]._render_qweb_html("stock.action_report_delivery", delivery.ids)
        self.assertIn(b"Sr.#", deliv_html)
        self.assertIn(b"SN-PUMP-001", deliv_html)

        inv = so._create_invoices()
        inv.invoice_date = fields.Date.today()
        inv.action_post()
        inv_prod_lines = inv.invoice_line_ids.filtered(lambda l: l.display_type == "product")
        self.assertEqual([l.sr_no for l in inv_prod_lines], ["1", "2"])
        self.assertEqual(inv_prod_lines[0].serial_no_display, "SN-PUMP-001")
        inv_html, _ = self.env["ir.actions.report"]._render_qweb_html("account.account_invoices", inv.ids)
        self.assertIn(b"Sr.#", inv_html)
        self.assertIn(b"SN-PUMP-001", inv_html)

        # 3. 100+ items retain continuous Sr.# numbering across pages (no reset at offset 40 / 80)
        bulk_po = self.env["purchase.order"].create({
            "partner_id": vendor.id,
            "order_line": [
                (0, 0, {
                    "product_id": self.product.id,
                    "product_qty": 1.0,
                    "price_unit": 10.0,
                    "sequence": idx + 1,
                })
                for idx in range(100)
            ],
        })
        self.assertEqual([l.sr_no for l in bulk_po.order_line], [str(i) for i in range(1, 101)])
        self.assertEqual(bulk_po.order_line[40].sr_no, "41")
        self.assertEqual(bulk_po.order_line[80].sr_no, "81")
        self.assertEqual(bulk_po.order_line[99].sr_no, "100")

        # Verify moving a product row up/down via sequence automatically renumbers sr_no
        line_first = so.order_line[1]
        line_second = so.order_line[2]
        line_first.write({"sequence": 20})
        line_second.write({"sequence": 5})
        self.assertEqual(line_second.sr_no, "1")
        self.assertEqual(line_first.sr_no, "2")

        po_line_first = po.order_line[1]
        po_line_second = po.order_line[2]
        po_line_first.write({"sequence": 20})
        po_line_second.write({"sequence": 5})
        self.assertEqual(po_line_second.sr_no, "1")
        self.assertEqual(po_line_first.sr_no, "2")

        # Verify Form views compile cleanly
        with Form(self.env["sale.order"]) as so_f:
            so_f.partner_id = cust
        with Form(self.env["purchase.order"]) as po_f:
            po_f.partner_id = vendor

    def test_18_default_track_inventory(self):
        from odoo.tests import Form

        # New Goods product defaults Track Inventory (is_storable) to True
        with Form(self.env["product.template"]) as pt_form:
            pt_form.name = "Default Tracked Valve"
            self.assertTrue(pt_form.is_storable)
            tmpl_default = pt_form.save()
        self.assertEqual(tmpl_default.type, "consu")
        self.assertTrue(tmpl_default.is_storable)

        # New Variant form also defaults is_storable to True
        with Form(self.env["product.product"]) as pp_form:
            pp_form.name = "Default Tracked Variant"
            self.assertTrue(pp_form.is_storable)
            prod_default = pp_form.save()
        self.assertTrue(prod_default.is_storable)

        # User can still untick Track Inventory manually on Goods item
        with Form(self.env["product.template"]) as pt_uncheck:
            pt_uncheck.name = "Consumable Untracked Item"
            pt_uncheck.is_storable = False
            tmpl_untracked = pt_uncheck.save()
        self.assertEqual(tmpl_untracked.type, "consu")
        self.assertFalse(tmpl_untracked.is_storable)

        # Switching type to Service clears is_storable on create and in Form
        svc = self.env["product.template"].create({
            "name": "Installation Service",
            "type": "service",
        })
        self.assertFalse(svc.is_storable)
        svc_pp = self.env["product.product"].create({
            "name": "Installation Service Variant",
            "type": "service",
        })
        self.assertFalse(svc_pp.is_storable)
        with Form(self.env["product.template"]) as pt_svc:
            pt_svc.name = "UI Switched Service"
            self.assertTrue(pt_svc.is_storable)
            pt_svc.type = "service"
            saved_svc = pt_svc.save()
        self.assertFalse(saved_svc.is_storable)

    def test_19_partner_vat_kanban_filter_and_duplicate_check(self):
        from lxml import etree
        from odoo.exceptions import ValidationError

        Partner = self.env["res.partner"]
        sa_country = self.env.ref("base.sa")

        # 1. Kanban, List, and Search views expose VAT cleanly
        kanban_arch = Partner.get_view(view_type="kanban")["arch"]
        self.assertIn('name="vat"', kanban_arch)
        list_doc = etree.fromstring(Partner.get_view(view_type="list")["arch"])
        vat_col = list_doc.xpath("//field[@name='vat']")[0]
        self.assertEqual(vat_col.get("optional"), "show")
        search_arch = Partner.get_view(view_type="search")["arch"]
        self.assertIn('name="vat"', search_arch)
        self.assertIn('name="sa_has_vat"', search_arch)
        self.assertIn('name="sa_missing_vat"', search_arch)
        self.assertIn('name="group_vat"', search_arch)

        # 2. Create original company with valid Saudi VAT -> searchable by VAT
        comp = Partner.create({
            "name": "Existing VAT Holder Trading Co",
            "is_company": True,
            "is_vendor": True,
            "country_id": sa_country.id,
            "vat": "301122334400003",
        })
        self.assertIn(comp, Partner.search([("vat", "ilike", "3011223344")]))

        # 3. Sub-contact under the same parent company is allowed cleanly
        child = Partner.create({
            "name": "Branch Contact Under Same Company",
            "is_company": False,
            "parent_id": comp.id,
            "country_id": sa_country.id,
            "vat": "301122334400003",
        })
        self.assertEqual(child.commercial_partner_id, comp)

        # 4. Separate company/individual with duplicate VAT fails naming existing holder
        with self.assertRaises(ValidationError) as err_ctx:
            Partner.create({
                "name": "Duplicate VAT Stranger Co",
                "is_company": True,
                "is_customer": True,
                "country_id": sa_country.id,
                "vat": "301122334400003",
            })
        self.assertIn("Existing VAT Holder Trading Co", str(err_ctx.exception))
        self.assertIn("Vendor", str(err_ctx.exception))

        # 5. Live onchange warning also identifies existing VAT holder (even with spaces)
        probe = Partner.new({
            "name": "Onchange Duplicate Check",
            "is_company": True,
            "country_id": sa_country.id,
            "vat": "3011 2233 4400 003",
        })
        warn = probe._onchange_vat_duplicate_warning()
        self.assertTrue(warn and "warning" in warn)
        self.assertIn("Existing VAT Holder Trading Co", warn["warning"]["message"])

        # 6. Archived holder is still flagged clearly
        comp.active = False
        with self.assertRaises(ValidationError) as arch_ctx:
            Partner.create({
                "name": "Conflict Against Archived VAT",
                "is_company": False,
                "country_id": sa_country.id,
                "vat": "301122334400003",
            })
        self.assertIn("Existing VAT Holder Trading Co", str(arch_ctx.exception))
        self.assertIn("Archived", str(arch_ctx.exception))

    def test_20_whatsapp_send_wizard(self):
        from odoo.exceptions import UserError
        from odoo.tests import Form
        from odoo.addons.sa_department_access.models.whatsapp_send import _format_whatsapp_phone

        # 1. Saudi & international phone number normalization
        self.assertEqual(_format_whatsapp_phone("050 123 4567"), "966501234567")
        self.assertEqual(_format_whatsapp_phone("501234567"), "966501234567")
        self.assertEqual(_format_whatsapp_phone("+966 50-123-4567"), "966501234567")
        self.assertEqual(_format_whatsapp_phone("00966501234567"), "966501234567")
        self.assertEqual(_format_whatsapp_phone("0126484990"), "966126484990")
        self.assertEqual(_format_whatsapp_phone("+971 50 999 8888", country_code="AE"), "971509998888")
        self.assertEqual(_format_whatsapp_phone("123"), "")

        Partner = self.env["res.partner"]
        cust = Partner.create({
            "name": "WhatsApp Customer",
            "is_customer": True,
            "mobile": "0551112233",
            "country_id": self.env.ref("base.sa").id,
        })
        vend = Partner.create({
            "name": "WhatsApp Vendor",
            "is_vendor": True,
            "phone": "+966 50 777 8899",
            "country_id": self.env.ref("base.sa").id,
        })

        # 2. Quotation / Sale Order WhatsApp wizard -> URL & Chatter log & PDF download
        so = self.env["sale.order"].create({
            "partner_id": cust.id,
            "order_line": [(0, 0, {"product_id": self.product.id, "product_uom_qty": 2.0, "price_unit": 25.0, "tax_id": [(5, 0, 0)]})],
        })
        act = so.action_send_whatsapp()
        self.assertEqual(act["res_model"], "sa.whatsapp.wizard")
        ctx = act["context"]
        self.assertEqual(ctx["default_mobile"], "+966551112233")
        self.assertIn(so.name, ctx["default_message"])
        self.assertIn("access_token=", ctx["default_message"])
        self.assertTrue(ctx["default_can_download_pdf"])

        wiz = self.env["sa.whatsapp.wizard"].with_context(**ctx).create({})
        url_act = wiz.action_send_whatsapp()
        self.assertEqual(url_act["type"], "ir.actions.act_url")
        self.assertTrue(url_act["url"].startswith("https://wa.me/966551112233?text="))
        self.assertTrue(any("WhatsApp message opened" in (m.body or "") for m in so.message_ids))
        pdf_act = wiz.action_download_pdf()
        self.assertEqual(pdf_act["type"], "ir.actions.report")

        # 3. Purchase Order / Invoice / Delivery / Partner WhatsApp actions & invalid phone validation
        po = self.env["purchase.order"].create({
            "partner_id": vend.id,
            "order_line": [(0, 0, {"product_id": self.product.id, "product_qty": 1.0, "price_unit": 10.0})],
        })
        po_act = po.action_send_whatsapp()
        self.assertEqual(po_act["context"]["default_mobile"], "+966507778899")
        self.assertIn(po.name, po_act["context"]["default_message"])

        so.action_confirm()
        inv = so._create_invoices()
        inv_act = inv.action_send_whatsapp()
        self.assertIn("Tax Invoice", inv_act["context"]["default_message"])

        picking = so.picking_ids[:1]
        pick_act = picking.action_send_whatsapp()
        self.assertIn(picking.name, pick_act["context"]["default_message"])

        partner_act = cust.action_send_whatsapp()
        self.assertEqual(partner_act["context"]["default_mobile"], "+966551112233")
        self.assertFalse(partner_act["context"]["default_can_download_pdf"])

        bad_wiz = self.env["sa.whatsapp.wizard"].create({"mobile": "12", "message": "Hi"})
        with self.assertRaises(UserError):
            bad_wiz.action_send_whatsapp()

        # 4. Verify all modified forms & wizard form compile cleanly
        Form(wiz)
        Form(so)
        Form(po)
        Form(inv)
        Form(picking)
        Form(cust)

    def test_21_systray_language_selector(self):
        # Verify internal user can read active languages and switch their own lang cleanly
        u = self.env["res.users"].create({
            "name": "Lang Switch Test User",
            "login": "lang_switch_test@example.com",
            "email": "lang_switch_test@example.com",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])],
        }) if "group_ids" in self.env["res.users"]._fields else self.env["res.users"].create({
            "name": "Lang Switch Test User",
            "login": "lang_switch_test@example.com",
            "email": "lang_switch_test@example.com",
            "groups_id": [(6, 0, [self.env.ref("base.group_user").id])],
        })
        u_env = self.env(user=u)
        langs = u_env["res.lang"].search_read([("active", "=", True)], ["code", "name", "direction"])
        codes = {l["code"] for l in langs}
        self.assertIn("en_US", codes)
        if "ar_001" in codes:
            u_env["res.users"].browse(u.id).write({"lang": "ar_001"})
            self.assertEqual(u.lang, "ar_001")
        u_env["res.users"].browse(u.id).write({"lang": "en_US"})
        self.assertEqual(u.lang, "en_US")

    def test_22_line_gross_and_tax_amount(self):
        Tax = self.env["account.tax"]
        sale_tax_15 = Tax.create({
            "name": "VAT 15% Test Sale",
            "amount": 15.0,
            "amount_type": "percent",
            "type_tax_use": "sale",
            "price_include_override": "tax_excluded",
        })
        purch_tax_15 = Tax.create({
            "name": "VAT 15% Test Purchase",
            "amount": 15.0,
            "amount_type": "percent",
            "type_tax_use": "purchase",
            "price_include_override": "tax_excluded",
        })

        # 1. Quotation / Sale Order: Gross Amt + Tax Amt + Amount unchanged + reactive Form + section 0.0
        so = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "order_line": [
                (0, 0, {
                    "product_id": self.product.id,
                    "product_uom_qty": 2.0,
                    "price_unit": 100.0,
                    "tax_id": [(6, 0, [sale_tax_15.id])],
                }),
                (0, 0, {
                    "display_type": "line_section",
                    "name": "Section Header",
                }),
            ],
        })
        sol = so.order_line.filtered(lambda l: l.display_type not in ("line_section", "line_note"))
        sec_sol = so.order_line.filtered(lambda l: l.display_type == "line_section")
        self.assertAlmostEqual(sol.line_gross_amount, 200.0, places=2)
        self.assertAlmostEqual(sol.line_tax_amount, 30.0, places=2)
        self.assertAlmostEqual(sol.price_subtotal, 200.0, places=2)
        self.assertAlmostEqual(sol.price_total, 230.0, places=2)
        self.assertEqual(sec_sol.line_gross_amount, 0.0)
        self.assertEqual(sec_sol.line_tax_amount, 0.0)

        with Form(so) as so_form:
            with so_form.order_line.edit(0) as line_form:
                line_form.product_uom_qty = 4.0
                line_form.price_unit = 100.0
                self.assertAlmostEqual(line_form.line_gross_amount, 400.0, places=2)
                self.assertAlmostEqual(line_form.line_tax_amount, 60.0, places=2)

        # 2. Purchase Order / RFQ: Gross Amt + Tax Amt + reactive Form
        po = self.env["purchase.order"].create({
            "partner_id": self.vendor_a.id,
            "order_line": [
                (0, 0, {
                    "product_id": self.product.id,
                    "product_qty": 3.0,
                    "price_unit": 50.0,
                    "taxes_id": [(6, 0, [purch_tax_15.id])],
                }),
                (0, 0, {
                    "display_type": "line_note",
                    "name": "Note Line",
                    "product_qty": 0.0,
                }),
            ],
        })
        pol = po.order_line.filtered(lambda l: l.display_type not in ("line_section", "line_note"))
        note_pol = po.order_line.filtered(lambda l: l.display_type == "line_note")
        self.assertAlmostEqual(pol.line_gross_amount, 150.0, places=2)
        self.assertAlmostEqual(pol.line_tax_amount, 22.5, places=2)
        self.assertAlmostEqual(pol.price_subtotal, 150.0, places=2)
        self.assertAlmostEqual(pol.price_total, 172.5, places=2)
        self.assertEqual(note_pol.line_gross_amount, 0.0)
        self.assertEqual(note_pol.line_tax_amount, 0.0)

        with Form(po) as po_form:
            with po_form.order_line.edit(0) as line_form:
                line_form.product_qty = 2.0
                line_form.price_unit = 50.0
                self.assertAlmostEqual(line_form.line_gross_amount, 100.0, places=2)
                self.assertAlmostEqual(line_form.line_tax_amount, 15.0, places=2)

        # 3. Customer Invoice & Vendor Bill: Gross Amt + Tax Amt + reactive Form
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.customer.id,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 5.0,
                "price_unit": 40.0,
                "tax_ids": [(6, 0, [sale_tax_15.id])],
            })],
        })
        invl = inv.invoice_line_ids[:1]
        self.assertAlmostEqual(invl.line_gross_amount, 200.0, places=2)
        self.assertAlmostEqual(invl.line_tax_amount, 30.0, places=2)
        self.assertAlmostEqual(invl.price_subtotal, 200.0, places=2)
        self.assertAlmostEqual(invl.price_total, 230.0, places=2)

        with Form(inv) as inv_form:
            with inv_form.invoice_line_ids.edit(0) as line_form:
                line_form.quantity = 10.0
                self.assertAlmostEqual(line_form.line_gross_amount, 400.0, places=2)
                self.assertAlmostEqual(line_form.line_tax_amount, 60.0, places=2)

        bill = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.vendor_a.id,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 2.0,
                "price_unit": 80.0,
                "tax_ids": [(6, 0, [purch_tax_15.id])],
            })],
        })
        bill_line = bill.invoice_line_ids[:1]
        self.assertAlmostEqual(bill_line.line_gross_amount, 160.0, places=2)
        self.assertAlmostEqual(bill_line.line_tax_amount, 24.0, places=2)
        self.assertAlmostEqual(bill_line.price_total, 184.0, places=2)
        Form(bill)

        # 4. Verify Amount column displays price_total (Gross + Tax) across PO, SO, and Invoice forms
        from lxml import etree
        for model_name, field_name in (
            ("purchase.order", "order_line"),
            ("sale.order", "order_line"),
            ("account.move", "invoice_line_ids"),
        ):
            arch = self.env[model_name].get_view(view_type="form")["arch"]
            doc = etree.fromstring(arch.encode("utf-8"))
            amount_cols = [
                (n.get("name"), n.get("column_invisible"))
                for n in doc.xpath(f"//field[@name='{field_name}']//list/field[@string='Amount']")
                if n.get("optional") != "hide"
            ]
            self.assertIn(("price_total", "False"), [(n, c or "False") for n, c in amount_cols], msg=model_name)
            for n, c in amount_cols:
                if n == "price_subtotal":
                    self.assertEqual(c, "True", msg=model_name)

    def test_23_pdf_reports_show_tax_and_total_amount(self):
        Tax = self.env["account.tax"]
        sale_tax_15 = Tax.create({
            "name": "VAT 15% PDF Sale",
            "amount": 15.0,
            "amount_type": "percent",
            "type_tax_use": "sale",
            "price_include_override": "tax_excluded",
        })
        purch_tax_15 = Tax.create({
            "name": "VAT 15% PDF Purchase",
            "amount": 15.0,
            "amount_type": "percent",
            "type_tax_use": "purchase",
            "price_include_override": "tax_excluded",
        })

        so = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "order_line": [(0, 0, {
                "product_id": self.product.id,
                "product_uom_qty": 2.0,
                "price_unit": 100.0,
                "tax_id": [(6, 0, [sale_tax_15.id])],
            })],
        })
        so_html = self.env["ir.actions.report"]._render_qweb_html("sale.report_saleorder", so.ids)[0].decode("utf-8")
        self.assertIn("Gross Amt", so_html)
        self.assertIn("Tax Amt", so_html)
        self.assertIn("Amount", so_html)
        self.assertIn("30.00", so_html)
        self.assertIn("230.00", so_html)

        po = self.env["purchase.order"].create({
            "partner_id": self.vendor_a.id,
            "order_line": [(0, 0, {
                "product_id": self.product.id,
                "product_qty": 3.0,
                "price_unit": 50.0,
                "taxes_id": [(6, 0, [purch_tax_15.id])],
            })],
        })
        po_html = self.env["ir.actions.report"]._render_qweb_html("purchase.report_purchaseorder", po.ids)[0].decode("utf-8")
        self.assertIn("Gross Amt", po_html)
        self.assertIn("Tax Amt", po_html)
        self.assertIn("Amount", po_html)
        self.assertIn("22.50", po_html)
        self.assertIn("172.50", po_html)

    def test_24_list_and_analysis_report_tax_amount(self):
        Tax = self.env["account.tax"]
        sale_tax_15 = Tax.create({
            "name": "VAT 15% Report Sale",
            "amount": 15.0,
            "amount_type": "percent",
            "type_tax_use": "sale",
            "price_include_override": "tax_excluded",
        })
        purch_tax_15 = Tax.create({
            "name": "VAT 15% Report Purchase",
            "amount": 15.0,
            "amount_type": "percent",
            "type_tax_use": "purchase",
            "price_include_override": "tax_excluded",
        })

        so = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "order_line": [(0, 0, {
                "product_id": self.product.id,
                "product_uom_qty": 2.0,
                "price_unit": 100.0,
                "tax_id": [(6, 0, [sale_tax_15.id])],
            })],
        })
        so.action_confirm()
        self.env.flush_all()
        sr = self.env["sale.report"].search([("order_reference", "=", f"sale.order,{so.id}")])
        self.assertTrue(sr)
        self.assertAlmostEqual(sum(sr.mapped("tax_amount")), 30.0, places=2)

        po = self.env["purchase.order"].create({
            "partner_id": self.vendor_a.id,
            "order_line": [(0, 0, {
                "product_id": self.product.id,
                "product_qty": 4.0,
                "price_unit": 50.0,
                "taxes_id": [(6, 0, [purch_tax_15.id])],
            })],
        })
        po.button_confirm()
        self.env.flush_all()
        pr = self.env["purchase.report"].search([("order_id", "=", po.id)])
        self.assertTrue(pr)
        self.assertAlmostEqual(sum(pr.mapped("tax_amount")), 30.0, places=2)

        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.customer.id,
            "invoice_date": fields.Date.context_today(self.env.user),
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1.0,
                "price_unit": 200.0,
                "tax_ids": [(6, 0, [sale_tax_15.id])],
            })],
        })
        inv.action_post()
        self.env.flush_all()
        ir_rec = self.env["account.invoice.report"].search([("move_id", "=", inv.id)])
        self.assertTrue(ir_rec)
        self.assertAlmostEqual(sum(ir_rec.mapped("tax_amount")), 30.0, places=2)

        # Verify list & pivot views compile cleanly with Tax Amt
        for view_xid in (
            "sale.view_quotation_tree",
            "sale.view_order_tree",
            "purchase.purchase_order_kpis_tree",
            "purchase.purchase_order_view_tree",
            "account.view_out_invoice_tree",
            "account.view_in_invoice_bill_tree",
            "sale.sale_report_view_tree",
            "sale.view_order_product_pivot",
            "purchase.purchase_report_view_tree",
            "purchase.view_purchase_order_pivot",
            "account.account_invoice_report_view_tree",
            "account.view_account_invoice_report_pivot",
        ):
            arch = self.env.ref(view_xid).get_combined_arch()
            if "report" in view_xid or "pivot" in view_xid:
                self.assertIn("tax_amount", arch)
            else:
                self.assertIn("Tax Amt", arch)

    def test_25_purchase_line_and_global_discount(self):
        Tax = self.env["account.tax"]
        purch_tax_15 = Tax.create({
            "name": "VAT 15% Purchase Discount Test",
            "amount": 15.0,
            "amount_type": "percent",
            "type_tax_use": "purchase",
            "price_include_override": "tax_excluded",
        })

        # 1. Verify Purchase Order form shows line discount and Global Discount button
        po_arch = self.env.ref("purchase.purchase_order_form").get_combined_arch()
        self.assertIn('name="discount"', po_arch)
        self.assertIn('name="action_open_discount_wizard"', po_arch)
        self.assertIn('optional="show"', po_arch)

        po = self.env["purchase.order"].create({
            "partner_id": self.vendor_a.id,
            "order_line": [
                (0, 0, {
                    "product_id": self.product.id,
                    "product_qty": 2.0,
                    "price_unit": 100.0,
                    "taxes_id": [(6, 0, [purch_tax_15.id])],
                }),
                (0, 0, {
                    "display_type": "line_section",
                    "name": "Items",
                    "product_qty": 0.0,
                }),
            ],
        })
        self.assertAlmostEqual(po.amount_untaxed, 200.0, places=2)
        self.assertAlmostEqual(po.amount_tax, 30.0, places=2)
        self.assertAlmostEqual(po.amount_total, 230.0, places=2)

        # 2. On All Order Lines (10%)
        act = po.action_open_discount_wizard()
        self.assertEqual(act["res_model"], "sa.purchase.order.discount")
        wiz_lines = self.env["sa.purchase.order.discount"].with_context(**act["context"]).create({
            "discount_type": "pol_discount",
            "discount_percentage": 0.10,
        })
        wiz_lines.action_apply_discount()
        self.assertAlmostEqual(po.order_line[0].discount, 10.0, places=2)
        self.assertAlmostEqual(po.amount_untaxed, 180.0, places=2)
        self.assertAlmostEqual(po.amount_tax, 27.0, places=2)
        self.assertAlmostEqual(po.amount_total, 207.0, places=2)

        # Reset line discount and test Global Discount (10%)
        po.order_line[0].discount = 0.0
        wiz_global = self.env["sa.purchase.order.discount"].with_context(**act["context"]).create({
            "discount_type": "po_discount",
            "discount_percentage": 0.10,
        })
        wiz_global.action_apply_discount()
        disc_lines = po.order_line.filtered(
            lambda l: l.product_id == self.env.company.purchase_discount_product_id
        )
        self.assertEqual(len(disc_lines), 1)
        self.assertEqual(disc_lines.product_id.type, "service")
        self.assertAlmostEqual(disc_lines.price_subtotal, -20.0, places=2)
        self.assertAlmostEqual(disc_lines.line_tax_amount, -3.0, places=2)
        self.assertAlmostEqual(po.amount_untaxed, 180.0, places=2)
        self.assertAlmostEqual(po.amount_tax, 27.0, places=2)
        self.assertAlmostEqual(po.amount_total, 207.0, places=2)

        # 3. Confirm PO & verify Vendor Bill carries global discount cleanly and no extra stock move created
        po.button_confirm()
        picking = po.picking_ids[:1]
        self.assertEqual(len(picking.move_ids.filtered(lambda m: m.product_id == disc_lines.product_id)), 0)
        picking.move_ids.write({"quantity": 2.0, "picked": True})
        picking.button_validate()
        bill_act = po.action_create_invoice()
        bill = self.env["account.move"].browse(bill_act["res_id"])
        self.assertEqual(bill.move_type, "in_invoice")
        self.assertAlmostEqual(bill.amount_total, 207.0, places=2)

        # 4. Fixed Amount discount on a fresh RFQ + ValidationError checks + Form checks
        po2 = self.env["purchase.order"].create({
            "partner_id": self.vendor_a.id,
            "order_line": [(0, 0, {
                "product_id": self.product.id,
                "product_qty": 2.0,
                "price_unit": 100.0,
                "taxes_id": [(6, 0, [purch_tax_15.id])],
            })],
        })
        wiz_fixed = self.env["sa.purchase.order.discount"].create({
            "purchase_order_id": po2.id,
            "discount_type": "amount",
            "discount_amount": 23.0,
        })
        wiz_fixed.action_apply_discount()
        self.assertAlmostEqual(po2.amount_untaxed, 180.0, places=2)
        self.assertAlmostEqual(po2.amount_tax, 27.0, places=2)
        self.assertAlmostEqual(po2.amount_total, 207.0, places=2)

        with self.assertRaises(ValidationError):
            self.env["sa.purchase.order.discount"].create({
                "purchase_order_id": po2.id,
                "discount_type": "po_discount",
                "discount_percentage": 1.5,
            })
        with self.assertRaises(ValidationError):
            self.env["sa.purchase.order.discount"].create({
                "purchase_order_id": po2.id,
                "discount_type": "amount",
                "discount_amount": -5.0,
            })

        Form(po2)
        Form(wiz_fixed)

    def test_26_account_move_line_and_global_discount(self):
        Tax = self.env["account.tax"]
        purch_tax_15 = Tax.create({
            "name": "VAT 15% Bill Discount Test",
            "amount": 15.0,
            "amount_type": "percent",
            "type_tax_use": "purchase",
            "price_include_override": "tax_excluded",
        })

        move_arch = self.env.ref("account.view_move_form").get_combined_arch()
        self.assertIn('name="action_open_discount_wizard"', move_arch)
        self.assertIn('name="am_button_below_invoice_lines"', move_arch)

        bill = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.vendor_a.id,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 2.0,
                "price_unit": 100.0,
                "tax_ids": [(6, 0, [purch_tax_15.id])],
            })],
        })
        act = bill.action_open_discount_wizard()
        self.assertEqual(act["res_model"], "sa.account.move.discount")
        wiz = self.env["sa.account.move.discount"].with_context(**act["context"]).create({
            "discount_type": "am_discount",
            "discount_percentage": 0.10,
        })
        wiz.action_apply_discount()
        self.assertAlmostEqual(bill.amount_untaxed, 180.0, places=2)
        self.assertAlmostEqual(bill.amount_tax, 27.0, places=2)
        self.assertAlmostEqual(bill.amount_total, 207.0, places=2)
        Form(bill)
        Form(wiz)

    def test_27_product_auto_translate(self):
        from unittest.mock import MagicMock, patch

        # Ensure Arabic and English are active in test env
        ar_lang = self.env["res.lang"].with_context(active_test=False).search([("code", "like", "ar%")], limit=1)
        if ar_lang and not ar_lang.active:
            ar_lang.write({"active": True})
        en_lang = self.env["res.lang"].with_context(active_test=False).search([("code", "like", "en%")], limit=1)
        if en_lang and not en_lang.active:
            en_lang.write({"active": True})

        def _fake_get(url, params=None, **kwargs):
            resp = MagicMock()
            resp.status_code = 200
            q = (params or {}).get("q", "")
            lp = (params or {}).get("langpair", "")
            mapping = {
                ("Copper Pipe 1/2 Inch", "en|ar"): "ماسورة نحاس 1/2 بوصة",
                ("شريط كهربائي 48 مم", "ar|en"): "Electrical Tape 48 MM",
                ("Brass Valve 3/4", "en|ar"): "صمام نحاس 3/4",
                ("Legacy Old Item", "en|ar"): "صنف قديم",
                ("Screw PCS", "en|ar"): "عدد اللوالب",
                ("Tape YRD", "en|ar"): "شريط",
                ("Bolt 20 PCS", "en|ar"): "برغي 20 قطعة",
                ("تلوينة 014 ASA", "ar|en"): "Coloring 014",
            }
            if (q, lp) in mapping:
                resp.json.return_value = {
                    "responseStatus": 200,
                    "quotaFinished": False,
                    "responseData": {"translatedText": mapping[(q, lp)]},
                }
            else:
                resp.status_code = 500
                resp.json.return_value = {}
            return resp

        with patch("odoo.addons.sa_department_access.models.product_auto_translate.requests.get", side_effect=_fake_get):
            # 1. Create in English -> automatically translated to Arabic
            t1 = self.env["product.template"].with_context(lang="en_US").create({
                "name": "Copper Pipe 1/2 Inch",
                "type": "consu",
            })
            self.assertEqual(t1.with_context(lang="en_US").name, "Copper Pipe 1/2 Inch")
            self.assertEqual(t1.with_context(lang="ar_001").name, "ماسورة نحاس 1/2 بوصة")

            # 2. Create in Arabic while UI is English -> keeps Arabic in AR and puts English in EN
            t2 = self.env["product.template"].with_context(lang="en_US").create({
                "name": "شريط كهربائي 48 مم",
                "type": "consu",
            })
            self.assertEqual(t2.with_context(lang="ar_001").name, "شريط كهربائي 48 مم")
            self.assertEqual(t2.with_context(lang="en_US").name, "Electrical Tape 48 MM")

            # 3. Create via product.product variant model & rename via write()
            p3 = self.env["product.product"].with_context(lang="ar_001").create({
                "name": "Brass Valve 3/4",
                "type": "consu",
            })
            self.assertEqual(p3.with_context(lang="en_US").name, "Brass Valve 3/4")
            self.assertEqual(p3.with_context(lang="ar_001").name, "صمام نحاس 3/4")

            # Editing translation via globe modal or editing price must NOT overwrite custom translations
            t1.update_field_translations("name", {"ar_001": "ماسورة نحاس مخصصة"})
            t1.write({"list_price": 55.0})
            self.assertEqual(t1.with_context(lang="ar_001").name, "ماسورة نحاس مخصصة")

            # 4. Existing untranslated product + Bulk server action (Action -> Auto-Translate EN <-> AR)
            t4 = self.env["product.template"].with_context(sa_skip_auto_translate=True).create({
                "name": "Legacy Old Item",
                "type": "consu",
            })
            act = (t1 | t4).action_auto_translate_names()
            self.assertEqual(act["tag"], "display_notification")
            self.assertEqual(t4.with_context(lang="ar_001").name, "صنف قديم")
            # Manual custom Arabic on t1 must stay intact when running bulk action
            self.assertEqual(t1.with_context(lang="ar_001").name, "ماسورة نحاس مخصصة")

            # 5. Graceful fallback when translation service errors/times out -> keeps original text in both languages
            t5 = self.env["product.template"].with_context(lang="ar_001").create({
                "name": "Untranslated Fallback Item",
                "type": "consu",
            })
            self.assertEqual(t5.with_context(lang="en_US").name, "Untranslated Fallback Item")
            self.assertEqual(t5.with_context(lang="ar_001").name, "Untranslated Fallback Item")

            # 6. Dropped abbreviations/codes (PCS, YRD, ASA) stay preserved in English, while translated units don't duplicate
            t_pcs = self.env["product.template"].with_context(lang="en_US").create({
                "name": "Screw PCS",
                "type": "consu",
            })
            self.assertEqual(t_pcs.with_context(lang="ar_001").name, "عدد اللوالب PCS")

            t_yrd = self.env["product.template"].with_context(lang="en_US").create({
                "name": "Tape YRD",
                "type": "consu",
            })
            self.assertEqual(t_yrd.with_context(lang="ar_001").name, "شريط YRD")

            t_pcs_ok = self.env["product.template"].with_context(lang="en_US").create({
                "name": "Bolt 20 PCS",
                "type": "consu",
            })
            self.assertEqual(t_pcs_ok.with_context(lang="ar_001").name, "برغي 20 قطعة")

            t_ar_code = self.env["product.template"].with_context(lang="ar_001").create({
                "name": "تلوينة 014 ASA",
                "type": "consu",
            })
            self.assertEqual(t_ar_code.with_context(lang="en_US").name, "Coloring 014 ASA")

        # Verify server actions exist
        self.assertTrue(self.env.ref("sa_department_access.action_product_template_auto_translate"))
        self.assertTrue(self.env.ref("sa_department_access.action_product_product_auto_translate"))

    def test_28_deliver_to_select_no_delete(self):
        # 1. Invoice Form exposes "Deliver To" (partner_shipping_id) as mandatory selection + auto-updates to Customer Name
        move_arch = self.env.ref("account.view_move_form").get_combined_arch()
        self.assertIn('string="Deliver To"', move_arch)
        self.assertIn('widget="selection"', move_arch)
        self.assertIn("'no_clear': True", move_arch)

        other_customer = self.env["res.partner"].create({
            "name": "Second Customer Delivery",
            "is_customer": True,
            "customer_rank": 1,
        })
        deliv_child = self.env["res.partner"].create({
            "name": "Customer Delivery Branch",
            "parent_id": self.customer.id,
            "type": "delivery",
        })
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.customer.id,
        })
        self.assertEqual(inv.partner_shipping_id, self.customer)

        # Combo box domain offers all customers & delivery contacts (not locked to 1 value)
        inv_shipping_domain = [
            "|", ("commercial_partner_id.is_customer", "=", True),
            "|", ("type", "=", "delivery"),
            "|", ("id", "=", inv.partner_id.id), ("id", "=", inv.partner_shipping_id.id),
        ]
        selectable_ids = [r[0] for r in self.env["res.partner"].name_search("", inv_shipping_domain)]
        self.assertIn(self.customer.id, selectable_ids)
        self.assertIn(other_customer.id, selectable_ids)
        self.assertIn(deliv_child.id, selectable_ids)

        # User can select a different delivery contact from the list
        inv.write({"partner_shipping_id": deliv_child.id})
        self.assertEqual(inv.partner_shipping_id, deliv_child)

        # User cannot delete/clear partner_shipping_id manually
        inv.write({"partner_shipping_id": False})
        self.assertEqual(inv.partner_shipping_id, deliv_child)
        with Form(inv) as inv_form:
            inv_form.partner_shipping_id = self.env["res.partner"]
            self.assertEqual(inv_form.partner_shipping_id, deliv_child)

        # 2. Purchase Order "Deliver To" (picking_type_id) uses mandatory selection and cannot be deleted
        po_arch = self.env.ref("purchase.purchase_order_form").get_combined_arch()
        self.assertIn('widget="selection"', po_arch)
        self.assertIn("'no_clear': True", po_arch)
        po = self.env["purchase.order"].create({"partner_id": self.vendor_a.id})
        orig_pt = po.picking_type_id
        self.assertTrue(orig_pt)
        po.write({"picking_type_id": False})
        self.assertEqual(po.picking_type_id, orig_pt)
        with Form(po) as po_form:
            po_form.picking_type_id = self.env["stock.picking.type"]
            self.assertEqual(po_form.picking_type_id, orig_pt)

        # 3. Sales Order Delivery Address (partner_shipping_id) uses selection combo box and cannot be deleted
        so_arch = self.env.ref("sale.view_order_form").get_combined_arch()
        self.assertIn('widget="selection"', so_arch)
        self.assertIn("'no_clear': True", so_arch)
        so = self.env["sale.order"].create({"partner_id": self.customer.id})
        self.assertTrue(so.partner_shipping_id)
        so.write({"partner_shipping_id": other_customer.id})
        self.assertEqual(so.partner_shipping_id, other_customer)
        so.write({"partner_shipping_id": deliv_child.id})
        self.assertEqual(so.partner_shipping_id, deliv_child)
        so.write({"partner_shipping_id": False})
        self.assertEqual(so.partner_shipping_id, deliv_child)
        with Form(so) as so_form:
            so_form.partner_shipping_id = self.env["res.partner"]
            self.assertEqual(so_form.partner_shipping_id, deliv_child)

    def test_29_print_report_selected_language(self):
        ar_lang = self.env["res.lang"].with_context(active_test=False).search([("code", "like", "ar%")], limit=1)
        if ar_lang and not ar_lang.active:
            self.env["res.lang"]._activate_lang(ar_lang.code)
        ar_code = ar_lang.code if ar_lang else "ar_001"

        # Partners stay in English (en_US) while user selects Arabic when printing
        self.customer.lang = "en_US"
        self.vendor_a.lang = "en_US"

        prod = self.env["product.product"].with_context(sa_skip_auto_translate=True, lang="en_US").create({
            "name": "English Valve Item",
            "default_code": "998877",
            "type": "consu",
            "is_storable": True,
            "list_price": 50.0,
            "standard_price": 30.0,
        })
        prod.product_tmpl_id.with_context(sa_skip_auto_translate=True, lang=ar_code).write({
            "name": "صمام عربي للاختبار",
        })

        # Create Sale Order, Purchase Order, and Invoice in English (so line.name holds English snapshot)
        so = self.env["sale.order"].with_context(lang="en_US").create({
            "partner_id": self.customer.id,
            "order_line": [(0, 0, {
                "product_id": prod.id,
                "name": "[998877] English Valve Item",
                "product_uom_qty": 2.0,
                "price_unit": 50.0,
            })],
        })
        po = self.env["purchase.order"].with_context(lang="en_US").create({
            "partner_id": self.vendor_a.id,
            "order_line": [(0, 0, {
                "product_id": prod.id,
                "name": "[998877] English Valve Item",
                "product_qty": 3.0,
                "price_unit": 30.0,
            })],
        })
        inv = self.env["account.move"].with_context(lang="en_US").create({
            "move_type": "out_invoice",
            "partner_id": self.customer.id,
            "invoice_date": fields.Date.context_today(self.env.user),
            "invoice_line_ids": [(0, 0, {
                "product_id": prod.id,
                "name": "[998877] English Valve Item",
                "quantity": 2.0,
                "price_unit": 50.0,
            })],
        })

        Report = self.env["ir.actions.report"].with_context(lang=ar_code)
        for rep_name, doc_ids in (
            ("sale.report_saleorder", so.ids),
            ("purchase.report_purchaseorder", po.ids),
            ("purchase.report_purchasequotation", po.ids),
            ("account.report_invoice", inv.ids),
        ):
            html = Report._render_qweb_html(rep_name, doc_ids)[0].decode("utf-8")
            self.assertIn("صمام عربي للاختبار", html, msg=rep_name)
            self.assertNotIn("English Valve Item", html, msg=rep_name)

        # Switching back to English prints items in English
        ReportEn = self.env["ir.actions.report"].with_context(lang="en_US")
        for rep_name, doc_ids in (
            ("sale.report_saleorder", so.ids),
            ("purchase.report_purchaseorder", po.ids),
            ("purchase.report_purchasequotation", po.ids),
            ("account.report_invoice", inv.ids),
        ):
            html = ReportEn._render_qweb_html(rep_name, doc_ids)[0].decode("utf-8")
            self.assertIn("English Valve Item", html, msg=rep_name)
            self.assertNotIn("صمام عربي للاختبار", html, msg=rep_name)

        # Discount lines & custom multi-line notes remain intact
        inv_note_line = self.env["account.move.line"].new({
            "product_id": prod.id,
            "name": "[998877] English Valve Item\nCustom Warranty Note",
        })
        self.assertEqual(
            inv.with_context(lang=ar_code)._get_print_line_description(inv_note_line),
            "[998877] صمام عربي للاختبار\nCustom Warranty Note",
        )

        # Customer Portal / Preview templates render items in active selected language
        from odoo.tools import is_html_empty

        so_portal_ar = self.env["ir.qweb"]._render(
            "sale.sale_order_portal_content",
            {"sale_order": so.with_context(lang=ar_code), "is_html_empty": is_html_empty},
        )
        self.assertIn("صمام عربي للاختبار", so_portal_ar)
        self.assertNotIn("English Valve Item", so_portal_ar)

        so_portal_en = self.env["ir.qweb"]._render(
            "sale.sale_order_portal_content",
            {"sale_order": so.with_context(lang="en_US"), "is_html_empty": is_html_empty},
        )
        self.assertIn("English Valve Item", so_portal_en)
        self.assertNotIn("صمام عربي للاختبار", so_portal_en)

        po_portal_ar = self.env["ir.qweb"]._render(
            "purchase.purchase_order_portal_content",
            {"order": po.with_context(lang=ar_code), "is_html_empty": is_html_empty},
        )
        self.assertIn("صمام عربي للاختبار", po_portal_ar)
        self.assertNotIn("English Valve Item", po_portal_ar)

        # Item code always renders separately in a right-aligned cell (after product name in LTR inner table)
        for rendered in (so_portal_ar, so_portal_en, po_portal_ar):
            self.assertIn("sa_print_line_table", rendered)
            self.assertIn("[998877]", rendered)
            name_idx = rendered.find("صمام عربي للاختبار") if "صمام عربي للاختبار" in rendered else rendered.find("English Valve Item")
            code_idx = rendered.find("[998877]")
            self.assertTrue(0 <= name_idx < code_idx)

        # Item names preserve natural reading direction: Arabic -> RTL, English -> LTR
        from odoo.addons.sa_department_access.models.report_lang import detect_text_direction

        self.assertEqual(detect_text_direction("صمام عربي للاختبار"), "rtl")
        self.assertEqual(detect_text_direction("English Valve Item"), "ltr")
        self.assertEqual(detect_text_direction("Dr. Fixt PU Sealant فاصل تمدد"), "ltr")
        self.assertEqual(detect_text_direction("120 صنفرة قماش"), "rtl")

        self.assertIn('dir="rtl"', so_portal_ar)
        self.assertIn("direction: rtl", so_portal_ar)
        self.assertIn("text-align: right", so_portal_ar)
        self.assertIn('dir="ltr"', so_portal_en)
        self.assertIn("direction: ltr", so_portal_en)
        self.assertIn("text-align: left", so_portal_en)

        pt_form_arch = self.env["product.template"].get_view(view_type="form")["arch"]
        pt_list_arch = self.env["product.template"].get_view(view_type="list")["arch"]
        self.assertIn("sa_product_name_bidi", pt_form_arch)
        self.assertIn("sa_product_name_bidi", pt_list_arch)

    def test_30_payment_terms_forms_and_prints(self):
        from lxml import etree

        pt = self.env["account.payment.term"].create({"name": "Net 45 Custom Test"})

        # 1. Verify Payment Terms field is visible in top header on SO/Quotation, PO/RFQ, and Invoice/Bill forms
        po_arch = self.env["purchase.order"].get_view(view_type="form")["arch"]
        po_doc = etree.fromstring(po_arch.encode("utf-8"))
        pt_nodes = po_doc.xpath("//sheet/group[1]//field[@name='payment_term_id']")
        self.assertTrue(pt_nodes, "payment_term_id should be in Purchase Order header")
        self.assertFalse(po_doc.xpath("//page[@name='purchase_delivery_invoice']//field[@name='payment_term_id']"))

        so_arch = self.env["sale.order"].get_view(view_type="form")["arch"]
        self.assertIn('name="payment_term_id"', so_arch)
        inv_arch = self.env["account.move"].get_view(view_type="form")["arch"]
        self.assertIn('name="invoice_payment_term_id"', inv_arch)

        # 2. Verify Quotation/SO, PO/RFQ, and Invoice/Bill PDFs render Payment Terms
        so = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "payment_term_id": pt.id,
            "order_line": [(0, 0, {"product_id": self.product.id, "product_uom_qty": 1.0, "price_unit": 50.0})],
        })
        po = self.env["purchase.order"].create({
            "partner_id": self.vendor_a.id,
            "payment_term_id": pt.id,
            "order_line": [(0, 0, {"product_id": self.product.id, "product_qty": 1.0, "price_unit": 30.0})],
        })
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.customer.id,
            "invoice_date": fields.Date.context_today(self.env.user),
            "invoice_payment_term_id": pt.id,
            "invoice_line_ids": [(0, 0, {"product_id": self.product.id, "quantity": 1.0, "price_unit": 50.0})],
        })
        bill = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.vendor_a.id,
            "invoice_date": fields.Date.context_today(self.env.user),
            "invoice_payment_term_id": pt.id,
            "invoice_line_ids": [(0, 0, {"product_id": self.product.id, "quantity": 1.0, "price_unit": 30.0})],
        })

        Report = self.env["ir.actions.report"].with_context(lang="en_US")
        for rep_name, doc_ids in (
            ("sale.report_saleorder", so.ids),
            ("purchase.report_purchaseorder", po.ids),
            ("purchase.report_purchasequotation", po.ids),
            ("account.report_invoice", inv.ids),
            ("account.report_invoice", bill.ids),
        ):
            html = Report._render_qweb_html(rep_name, doc_ids)[0].decode("utf-8")
            self.assertIn("Payment Terms", html, msg=rep_name)
            self.assertIn("Net 45 Custom Test", html, msg=rep_name)

    def test_31_negative_stock_sale_zero_stock(self):
        wh = self.env["stock.warehouse"].search([("company_id", "=", self.company.id)], limit=1)
        loc = wh.lot_stock_id
        zero_prod = self.env["product.product"].create({
            "name": "Zero Stock Neg Test Item",
            "is_storable": True,
            "tracking": "none",
            "list_price": 25.0,
        })
        self.assertAlmostEqual(zero_prod.qty_available, 0.0)

        # 1. Sale of 1 unit at 0 stock auto-validates delivery -> On Hand becomes -1 (0 - 1 = -1)
        so_zero = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "warehouse_id": wh.id,
            "order_line": [(0, 0, {
                "product_id": zero_prod.id,
                "product_uom_qty": 1.0,
                "price_unit": 25.0,
                "tax_id": [(5, 0, 0)],
            })],
        })
        so_zero.action_confirm()
        self.assertTrue(so_zero.picking_ids)
        self.assertEqual(so_zero.picking_ids[0].state, "done")
        zero_prod.invalidate_recordset()
        self.assertAlmostEqual(zero_prod.with_context(location=loc.id).qty_available, -1.0)

        inv_zero = so_zero._create_invoices()
        inv_zero.invoice_date = fields.Date.today()
        inv_zero.action_post()
        self.assertEqual(inv_zero.state, "posted")

        # 2. Partial stock (2.0 on hand) selling 5.0 -> On Hand becomes -3.0 (2 - 5 = -3)
        partial_prod = self.env["product.product"].create({
            "name": "Partial Stock Neg Test Item",
            "is_storable": True,
            "tracking": "none",
            "list_price": 40.0,
        })
        self.env["stock.quant"]._update_available_quantity(partial_prod, loc, 2.0)
        partial_prod.invalidate_recordset()
        self.assertAlmostEqual(partial_prod.with_context(location=loc.id).qty_available, 2.0)

        so_partial = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "warehouse_id": wh.id,
            "order_line": [(0, 0, {
                "product_id": partial_prod.id,
                "product_uom_qty": 5.0,
                "price_unit": 40.0,
                "tax_id": [(5, 0, 0)],
            })],
        })
        so_partial.action_confirm()
        self.assertEqual(so_partial.picking_ids[0].state, "done")
        partial_prod.invalidate_recordset()
        self.assertAlmostEqual(partial_prod.with_context(location=loc.id).qty_available, -3.0)

        # 3. Manual Validate on unvalidated 0-stock Delivery Order auto-fills qty without blocking
        manual_prod = self.env["product.product"].create({
            "name": "Manual Validate Zero Stock Item",
            "is_storable": True,
            "tracking": "none",
            "list_price": 15.0,
        })
        so_manual = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "warehouse_id": wh.id,
            "order_line": [(0, 0, {
                "product_id": manual_prod.id,
                "product_uom_qty": 1.0,
                "price_unit": 15.0,
                "tax_id": [(5, 0, 0)],
            })],
        })
        so_manual.with_context(skip_auto_validate_delivery=True).action_confirm()
        deliv = so_manual.picking_ids[0]
        self.assertEqual(deliv.state, "confirmed")
        self.assertAlmostEqual(deliv.move_ids[0].quantity, 0.0)
        deliv.button_validate()
        self.assertEqual(deliv.state, "done")
        manual_prod.invalidate_recordset()
        self.assertAlmostEqual(manual_prod.with_context(location=loc.id).qty_available, -1.0)

    def test_32_one_step_sale_validate(self):
        from datetime import datetime, timedelta
        from lxml import etree

        so_arch = self.env["sale.order"].get_view(view_type="form")["arch"]
        doc = etree.fromstring(so_arch.encode("utf-8"))
        val_btns = doc.xpath("//header/button[@name='action_validate_sale']")
        self.assertTrue(val_btns)
        self.assertEqual(val_btns[0].get("string"), "Validate")
        date_fields = doc.xpath("//group[@name='order_details']//field[@name='date_order']")
        self.assertTrue(date_fields)
        # Ensure at least the quotation/order date field is visible without base.group_no_one
        self.assertTrue(any(not df.get("groups") for df in date_fields))
        self.assertIn("posted_invoice_id", so_arch)
        self.assertIn("action_print_sale_invoice", so_arch)
        self.assertIn("direct_sale_stage", so_arch)
        self.assertIn("is_direct_sale", so_arch)

        menu_sales = self.env.ref("sale.menu_sale_order")
        menu_quotes = self.env.ref("sale.menu_sale_quotations")
        self.assertLess(menu_sales.sequence, menu_quotes.sequence)
        act_orders = self.env.ref("sale.action_orders")
        self.assertIn("default_is_direct_sale", act_orders.context or "")
        self.assertIn("is_direct_sale", act_orders.domain or "")

        wh = self.env["stock.warehouse"].search([("company_id", "=", self.company.id)], limit=1)
        loc = wh.lot_stock_id
        cust = self.env["res.partner"].create({
            "name": "One Step Sale Customer",
            "customer_rank": 1,
            "is_customer": True,
        })
        pt = self.env["account.payment.term"].create({
            "name": "One Step Net 30",
            "line_ids": [(0, 0, {"value": "percent", "value_amount": 100.0, "nb_days": 30})],
        })
        sale_tax_15 = self.env["account.tax"].search(
            [("company_id", "=", self.company.id), ("type_tax_use", "=", "sale"), ("amount", "=", 15.0)],
            limit=1,
        )
        prod = self.env["product.product"].create({
            "name": "One Step Sale Product",
            "is_storable": True,
            "tracking": "none",
            "list_price": 100.0,
        })
        prev_credit = cust.with_company(self.company).credit
        target_dt = datetime.now().replace(microsecond=0) - timedelta(days=2)
        expected_inv_date = fields.Date.context_today(self.env.user, timestamp=target_dt)

        so = self.env["sale.order"].create({
            "partner_id": cust.id,
            "warehouse_id": wh.id,
            "date_order": target_dt,
            "payment_term_id": pt.id,
            "order_line": [(0, 0, {
                "product_id": prod.id,
                "product_uom_qty": 2.0,
                "price_unit": 100.0,
                "tax_id": [(6, 0, sale_tax_15.ids)] if sale_tax_15 else [(5, 0, 0)],
            })],
        })
        so.action_validate_sale()

        self.assertEqual(so.state, "sale")
        self.assertEqual(so.picking_ids[0].state, "done")
        prod.invalidate_recordset()
        self.assertAlmostEqual(prod.with_context(location=loc.id).qty_available, -2.0)

        inv = so.posted_invoice_id
        self.assertTrue(inv)
        self.assertEqual(inv.state, "posted")
        self.assertEqual(inv.invoice_date, expected_inv_date)
        self.assertEqual(inv.invoice_payment_term_id, pt)
        self.assertEqual(so.invoice_status, "invoiced")
        expected_total = 230.0 if sale_tax_15 else 200.0
        self.assertAlmostEqual(inv.amount_total, expected_total, places=2)
        # Verify accounting receivable ledger updated immediately
        cust.invalidate_recordset()
        self.assertAlmostEqual(cust.with_company(self.company).credit - prev_credit, expected_total, places=2)
        receivable_lines = inv.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")
        self.assertAlmostEqual(sum(receivable_lines.mapped("debit")), expected_total, places=2)

        print_act = so.action_print_sale_invoice()
        self.assertEqual(print_act.get("report_name"), "account.report_invoice_with_payments")

    def test_33_bilingual_product_search(self):
        ar_lang = self.env["res.lang"].with_context(active_test=False).search([("code", "like", "ar%")], limit=1)
        if ar_lang and not ar_lang.active:
            self.env["res.lang"]._activate_lang(ar_lang.code)
        ar_code = ar_lang.code if ar_lang else "ar_001"

        tmpl = self.env["product.template"].with_context(sa_skip_auto_translate=True).create({
            "name": "Bilingual Search Test Brush",
            "default_code": "889911",
            "barcode": "889911",
            "type": "consu",
            "is_storable": True,
        })
        tmpl.with_context(sa_skip_auto_translate=True).update_field_translations(
            "name",
            {"en_US": "Bilingual Search Test Brush", ar_code: "فرشة فحص ثنائية اللغة"},
        )
        prod = tmpl.product_variant_id

        # In English UI, search Arabic (including normalized ة -> ه spelling)
        en_pt_hits = self.env["product.template"].with_context(lang="en_US").name_search("فرشه فحص")
        self.assertTrue(any(r[0] == tmpl.id and "Bilingual Search Test Brush" in r[1] for r in en_pt_hits))
        en_pp_hits = self.env["product.product"].with_context(lang="en_US").name_search("فرشه فحص")
        self.assertTrue(any(r[0] == prod.id and "Bilingual Search Test Brush" in r[1] for r in en_pp_hits))

        # In Arabic UI, search English (case-insensitive)
        ar_pt_hits = self.env["product.template"].with_context(lang=ar_code).name_search("bilingual search")
        self.assertTrue(any(r[0] == tmpl.id and "فرشة فحص ثنائية اللغة" in r[1] for r in ar_pt_hits))
        ar_pp_hits = self.env["product.product"].with_context(lang=ar_code).name_search("bilingual search")
        self.assertTrue(any(r[0] == prod.id and "فرشة فحص ثنائية اللغة" in r[1] for r in ar_pp_hits))

        # Search bar domain search across display_name / name works in both languages
        self.assertIn(tmpl, self.env["product.template"].with_context(lang="en_US").search([("display_name", "ilike", "ثنائية")]))
        self.assertIn(prod, self.env["product.product"].with_context(lang=ar_code).search([("name", "ilike", "Test Brush")]))

        # Cross-language search still appends [On Hand: ...] stock tag when requested
        with_stock = self.env["product.product"].with_context(
            lang="en_US", show_stock_in_hand=True, stock_company_id=self.company.id
        ).name_search("فرشة فحص")
        self.assertTrue(any(r[0] == prod.id and "[On Hand:" in r[1] for r in with_stock))
