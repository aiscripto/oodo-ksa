from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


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

        # Sales Order with Store-1 selected updates Stock in Hand, routes Delivery, and keeps Invoice clean
        so = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "warehouse_id": warehouse.id,
            "store_location_id": store_1.id,
            "order_line": [(0, 0, {"product_id": self.product.id, "product_uom_qty": 2.0, "price_unit": 20.0, "tax_id": [(5, 0, 0)]})],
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

        # Multi-line draft SO deducts earlier line quantities from Free to Use across lines
        so_draft = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "warehouse_id": warehouse.id,
            "store_location_id": store_1.id,
            "order_line": [
                (0, 0, {"product_id": self.product.id, "product_uom_qty": 1.0, "price_unit": 20.0, "tax_id": [(5, 0, 0)]}),
                (0, 0, {"product_id": self.product.id, "product_uom_qty": 1.0, "price_unit": 20.0, "tax_id": [(5, 0, 0)]}),
                (0, 0, {"product_id": self.product.id, "product_uom_qty": 1.0, "price_unit": 20.0, "tax_id": [(5, 0, 0)]}),
            ],
        })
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
        so_multi.action_confirm()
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

    def test_05_copy_sale_and_purchase_invoices(self):
        old_date = fields.Date.from_string("2026-12-01")
        today = fields.Date.context_today(self.env.user)

        # Posted Sale Invoice
        inv = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.customer.id,
            "invoice_date": old_date,
            "invoice_line_ids": [
                (0, 0, {"product_id": self.product.id, "quantity": 3.0, "price_unit": 25.0, "tax_ids": [(5, 0, 0)]}),
            ],
        })
        inv.action_post()

        action = inv.action_copy_invoice()
        copied_inv = self.env["account.move"].browse(action["res_id"])
        self.assertEqual(copied_inv.state, "draft")
        self.assertEqual(copied_inv.move_type, "out_invoice")
        self.assertEqual(copied_inv.partner_id, self.customer)
        self.assertEqual(copied_inv.invoice_date, today)
        self.assertEqual(copied_inv.invoice_line_ids[0].product_id, self.product)
        self.assertAlmostEqual(copied_inv.invoice_line_ids[0].quantity, 3.0)
        self.assertAlmostEqual(copied_inv.invoice_line_ids[0].price_unit, 25.0)
        copied_inv.action_post()
        self.assertEqual(copied_inv.state, "posted")
        self.assertNotEqual(copied_inv.name, inv.name)

        # Posted Purchase Bill
        bill = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.vendor_a.id,
            "invoice_date": old_date,
            "invoice_line_ids": [
                (0, 0, {"product_id": self.product.id, "quantity": 4.0, "price_unit": 15.0, "tax_ids": [(5, 0, 0)]}),
            ],
        })
        bill.action_post()

        bill_action = bill.action_copy_invoice()
        copied_bill = self.env["account.move"].browse(bill_action["res_id"])
        self.assertEqual(copied_bill.state, "draft")
        self.assertEqual(copied_bill.move_type, "in_invoice")
        self.assertEqual(copied_bill.partner_id, self.vendor_a)
        self.assertEqual(copied_bill.invoice_date, today)
        self.assertAlmostEqual(copied_bill.invoice_line_ids[0].quantity, 4.0)
        self.assertAlmostEqual(copied_bill.invoice_line_ids[0].price_unit, 15.0)
        copied_bill.action_post()
        self.assertEqual(copied_bill.state, "posted")
        self.assertNotEqual(copied_bill.name, bill.name)
