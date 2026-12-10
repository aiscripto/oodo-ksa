from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class SaDepartmentProfile(models.Model):
    _name = "sa.department.profile"
    _description = "Department Access Profile"
    _order = "name"

    name = fields.Char(required=True)
    code = fields.Char()
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company",
        string="Company",
        required=True,
        default=lambda self: self.env.company,
    )
    warehouse_id = fields.Many2one(
        "stock.warehouse",
        string="Default Warehouse",
        required=True,
        domain="[('company_id', '=', company_id)]",
    )
    allowed_warehouse_ids = fields.Many2many(
        "stock.warehouse",
        "sa_dept_profile_warehouse_rel",
        "profile_id",
        "warehouse_id",
        string="Allowed Warehouses",
        domain="[('company_id', '=', company_id)]",
    )
    fiscal_position_id = fields.Many2one(
        "account.fiscal.position",
        string="Fiscal Position",
        domain="[('company_id', '=', company_id)]",
    )
    analytic_account_id = fields.Many2one(
        "account.analytic.account",
        string="Analytic Account",
        domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]",
    )
    sale_journal_id = fields.Many2one(
        "account.journal",
        string="Sales Journal (Optional)",
        domain="[('type', '=', 'sale'), ('company_id', '=', company_id)]",
    )
    restrict_department_access = fields.Boolean(
        string="Restrict Inventory & Sales to Department",
        default=True,
    )


class SaUserRole(models.Model):
    _name = "sa.user.role"
    _description = "User Access Role"
    _order = "name"

    name = fields.Char(required=True)
    description = fields.Text()
    active = fields.Boolean(default=True)
    allow_admin_assign = fields.Boolean(
        string="Assignable by Company Admin",
        default=True,
        help="Allow Company Admins (non-Super-Admin) to assign this role when creating department users.",
    )
    restrict_department_access = fields.Boolean(
        string="Restrict to Department Only",
        default=True,
        help="When enabled, users assigned this role are restricted to their Department warehouse, sales, and invoices.",
    )
    group_ids = fields.Many2many(
        "res.groups",
        "sa_user_role_groups_rel",
        "role_id",
        "group_id",
        string="Access Groups",
    )
    user_ids = fields.One2many("res.users", "sa_role_id", string="Assigned Users")

    @api.constrains("allow_admin_assign", "group_ids")
    def _check_admin_assignable_groups(self):
        forbidden = (
            self.env.ref("base.group_system")
            | self.env.ref("base.group_erp_manager")
            | self.env.ref("sa_department_access.group_department_admin")
        )
        for role in self:
            if role.allow_admin_assign and (role.group_ids & forbidden):
                raise ValidationError(
                    _("A role assignable by Company Admin cannot include Super-Admin, Access Rights, or Company Admin groups.")
                )

    def action_apply_to_users(self):
        base_user = self.env.ref("base.group_user")
        for role in self:
            if not role.user_ids:
                continue
            target_groups = base_user | role.group_ids
            role.user_ids.with_context(_skip_role_sync=True).write({
                "groups_id": [(6, 0, target_groups.ids)],
                "restrict_department_access": role.restrict_department_access,
            })
