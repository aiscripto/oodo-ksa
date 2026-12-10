from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "sa_department_access")
class TestSaDepartmentAccess(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sa = cls.env["res.company"].browse(4)
        cls.jeddah_dept = cls.env["sa.department.profile"].search([("name", "=", "Jeddah Dept")], limit=1)
        cls.salesman_role = cls.env["sa.user.role"].search([("name", "=", "Department Salesman")], limit=1)
        cls.partner = cls.env["res.partner"].search([("customer_rank", ">", 0)], limit=1)
        cls.heater = cls.env["product.product"].search([("default_code", "=", "HTR-001")], limit=1)

    def test_01_create_user_with_dept_and_role_sets_company_and_defaults(self):
        user = self.env["res.users"].create({
            "name": "Audit Test User",
            "login": "audit.test.jeddah@example.com",
            "sa_department_id": self.jeddah_dept.id,
            "sa_role_id": self.salesman_role.id,
        })
        self.assertEqual(user.company_id, self.sa)
        self.assertIn(self.sa, user.company_ids)
        self.assertTrue(user.restrict_department_access)
        self.assertEqual(user.with_company(self.sa).property_warehouse_id.id, 12)
        self.assertEqual(user.allowed_warehouse_ids.ids, [12])
        self.assertEqual(user.department_fiscal_position_id.id, 4)
        self.assertEqual(user.department_analytic_account_id.id, 25)

        u_env = self.env(user=user.id)
        self.assertEqual(u_env["stock.warehouse"].search([]).ids, [12])
        self.assertEqual(
            u_env["stock.quant"].search_count([("location_id.warehouse_id", "not in", [12])]),
            0,
        )

    def test_02_so_and_invoice_defaults_and_invoice_date(self):
        user = self.env["res.users"].create({
            "name": "Audit Flow User",
            "login": "audit.flow.jeddah@example.com",
            "sa_department_id": self.jeddah_dept.id,
            "sa_role_id": self.salesman_role.id,
        })
        u_env = self.env(user=user.id)
        so = u_env["sale.order"].with_company(self.sa).create({
            "partner_id": self.partner.id,
            "order_line": [(0, 0, {"product_id": self.heater.id, "product_uom_qty": 1, "price_unit": 100.0})],
        })
        self.assertEqual(so.warehouse_id.id, 12)
        self.assertEqual(so.fiscal_position_id.id, 4)
        self.assertTrue(so.order_line[0].analytic_distribution)

        so.action_confirm()
        inv = so._create_invoices()
        self.assertEqual(inv.invoice_date, fields.Date.context_today(inv))
        self.assertEqual(inv.fiscal_position_id.id, 4)
        self.assertEqual(inv.invoice_line_ids[0].account_id.with_company(self.sa).code, "500097")
        self.assertEqual(inv.invoice_line_ids[0].analytic_distribution, {"25": 100.0})

    def test_03_admin_warehouse_switch_sets_fiscal_position(self):
        admin_env = self.env(user=2)
        so = admin_env["sale.order"].with_company(self.sa).create({
            "partner_id": self.partner.id,
            "warehouse_id": 14,
            "order_line": [(0, 0, {"product_id": self.heater.id, "product_uom_qty": 1, "price_unit": 100.0})],
        })
        self.assertEqual(so.fiscal_position_id.id, 6)
