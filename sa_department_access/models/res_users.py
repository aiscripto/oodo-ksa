import contextvars
from contextlib import contextmanager
from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

_INTERNAL_SYNC_CTX = contextvars.ContextVar("sa_dept_internal_sync", default=False)


@contextmanager
def _internal_sync():
    token = _INTERNAL_SYNC_CTX.set(True)
    try:
        yield
    finally:
        _INTERNAL_SYNC_CTX.reset(token)


class ResUsers(models.Model):
    _inherit = "res.users"

    sa_department_id = fields.Many2one(
        "sa.department.profile",
        string="Department",
        help="Selecting a Department automatically fills Company, Warehouse, Fiscal Position, and Analytic Account defaults.",
    )
    sa_role_id = fields.Many2one(
        "sa.user.role",
        string="User Role",
        help="Selecting a Role automatically assigns that role's Access Rights and department restriction.",
    )
    restrict_department_access = fields.Boolean(
        string="Restrict to Department Only",
        help="When enabled, restricts inventory, transfers, sales orders, and customer invoices to the configured department.",
    )
    allowed_warehouse_ids = fields.Many2many(
        "stock.warehouse",
        "sa_dept_user_warehouse_rel",
        "user_id",
        "warehouse_id",
        string="Allowed Warehouses",
        help="Warehouses this user is allowed to see and operate on when Department Restriction is enabled.",
    )
    department_fiscal_position_id = fields.Many2one(
        "account.fiscal.position",
        string="Default Fiscal Position",
        help="Automatically applied on Sales Orders and Customer Invoices created by this user.",
    )
    department_analytic_account_id = fields.Many2one(
        "account.analytic.account",
        string="Default Analytic Account",
        help="Fallback analytic account applied on Sales Order and Customer Invoice lines when no distribution rule matches.",
    )
    department_sale_journal_id = fields.Many2one(
        "account.journal",
        string="Default Sales Journal",
        domain="[('type', '=', 'sale')]",
        help="Optional default Customer Invoices journal for this user.",
    )

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + [
            "sa_department_id",
            "sa_role_id",
            "restrict_department_access",
            "allowed_warehouse_ids",
            "department_fiscal_position_id",
            "department_analytic_account_id",
            "department_sale_journal_id",
        ]

    def _get_department_analytic_distribution(self, company, warehouse=None):
        """Return 100% analytic distribution dict from user or warehouse department default."""
        self.ensure_one()
        user_sudo = self.sudo()
        aa = user_sudo.department_analytic_account_id
        if not aa and warehouse:
            aa = warehouse.sudo().department_analytic_account_id
        if aa and (not aa.company_id or aa.company_id == company):
            return {str(aa.id): 100.0}
        return False

    def _is_superadmin_caller(self):
        return self.env.is_superuser() or self.env.user.has_group("base.group_system")

    def _is_privileged_target(self):
        priv_groups = (
            self.env.ref("base.group_system")
            | self.env.ref("base.group_erp_manager")
            | self.env.ref("sa_department_access.group_department_admin")
        )
        for user in self.sudo():
            if user.id == SUPERUSER_ID or (user.groups_id & priv_groups):
                return True
        return False

    def _validate_dept_admin_vals(self, vals, is_create=False):
        if _INTERNAL_SYNC_CTX.get() or self._is_superadmin_caller():
            return
        caller = self.env.user
        if not is_create and self == caller:
            return
        if not caller.has_group("sa_department_access.group_department_admin"):
            return

        forbidden_keys = {
            "groups_id",
            "restrict_department_access",
            "allowed_warehouse_ids",
            "department_fiscal_position_id",
            "department_analytic_account_id",
            "department_sale_journal_id",
            "property_warehouse_id",
            "company_id",
            "company_ids",
        }
        bad = [k for k in vals if k in forbidden_keys or k.startswith(("sel_groups_", "in_group_"))]
        if bad:
            raise AccessError(_("Only Super-Admin can modify low-level permissions or overrides (%s).", ", ".join(bad)))

        if is_create:
            if not vals.get("sa_department_id") or not vals.get("sa_role_id"):
                raise ValidationError(_("You must assign both a Department and a User Role when creating a user."))

        if vals.get("sa_department_id"):
            dept = self.env["sa.department.profile"].sudo().browse(vals["sa_department_id"])
            if not dept.exists() or dept.company_id != caller.company_id:
                raise AccessError(_("You can only assign Departments belonging to %s.", caller.company_id.name))

        if vals.get("sa_role_id"):
            role = self.env["sa.user.role"].sudo().browse(vals["sa_role_id"])
            if not role.exists() or not role.allow_admin_assign:
                raise AccessError(_("You cannot assign a Super-Admin or Admin role."))

        if not is_create and self._is_privileged_target():
            raise AccessError(_("Only Super-Admin can modify Super-Admin or Company Admin users."))

    @api.onchange("sa_department_id")
    def _onchange_sa_department_id(self):
        for user in self:
            dept = user.sa_department_id
            if dept:
                warehouses = dept.allowed_warehouse_ids or dept.warehouse_id
                if dept.company_id:
                    user.company_id = dept.company_id
                    if dept.company_id not in user.company_ids:
                        user.company_ids = [(4, dept.company_id.id)]
                user.property_warehouse_id = dept.warehouse_id
                user.allowed_warehouse_ids = [(6, 0, warehouses.ids)]
                user.department_fiscal_position_id = dept.fiscal_position_id
                user.department_analytic_account_id = dept.analytic_account_id
                user.department_sale_journal_id = dept.sale_journal_id
                if not user.sa_role_id:
                    user.restrict_department_access = dept.restrict_department_access

    @api.onchange("sa_role_id")
    def _onchange_sa_role_id(self):
        for user in self:
            if user.sa_role_id:
                user.restrict_department_access = user.sa_role_id.restrict_department_access

    def _sync_department_and_role(self, apply_dept=False, apply_role=False):
        base_user = self.env.ref("base.group_user")
        for user in self:
            user_sudo = user.sudo()
            updates = {}
            target_company = user_sudo.sa_department_id.company_id if user_sudo.sa_department_id else user_sudo.company_id
            if apply_dept and user_sudo.sa_department_id:
                dept = user_sudo.sa_department_id
                warehouses = dept.allowed_warehouse_ids or dept.warehouse_id
                if dept.company_id:
                    updates["company_ids"] = [(6, 0, [dept.company_id.id])] if not self._is_superadmin_caller() else [(4, dept.company_id.id)]
                    updates["company_id"] = dept.company_id.id
                updates.update({
                    "allowed_warehouse_ids": [(6, 0, warehouses.ids)],
                    "department_fiscal_position_id": dept.fiscal_position_id.id if dept.fiscal_position_id else False,
                    "department_analytic_account_id": dept.analytic_account_id.id if dept.analytic_account_id else False,
                    "department_sale_journal_id": dept.sale_journal_id.id if dept.sale_journal_id else False,
                })
                if not apply_role:
                    updates["restrict_department_access"] = dept.restrict_department_access
            if apply_role and user_sudo.sa_role_id:
                role = user_sudo.sa_role_id
                target_groups = base_user | role.group_ids
                updates["groups_id"] = [(6, 0, target_groups.ids)]
                updates["restrict_department_access"] = role.restrict_department_access
            if updates:
                with _internal_sync():
                    user_sudo.write(updates)
            if apply_dept and user_sudo.sa_department_id:
                with _internal_sync():
                    user_sudo.with_company(target_company).write({
                        "property_warehouse_id": user_sudo.sa_department_id.warehouse_id.id,
                    })

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._validate_dept_admin_vals(vals, is_create=True)
        with _internal_sync():
            users = super().create(vals_list)
        if not _INTERNAL_SYNC_CTX.get():
            for user, vals in zip(users, vals_list):
                user._sync_department_and_role(
                    apply_dept=bool(vals.get("sa_department_id")),
                    apply_role=bool(vals.get("sa_role_id")),
                )
        return users

    def write(self, vals):
        self._validate_dept_admin_vals(vals, is_create=False)
        res = super().write(vals)
        if not _INTERNAL_SYNC_CTX.get():
            apply_dept = bool(vals.get("sa_department_id"))
            apply_role = bool(vals.get("sa_role_id"))
            if apply_dept or apply_role:
                self._sync_department_and_role(apply_dept=apply_dept, apply_role=apply_role)
        return res


class ChangePasswordUser(models.TransientModel):
    _inherit = "change.password.user"

    def change_password_button(self):
        if not (self.env.is_superuser() or self.env.user.has_group("base.group_system")):
            for line in self:
                if line.user_id != self.env.user and line.user_id._is_privileged_target():
                    raise AccessError(_("Only Super-Admin can change the password of a Super-Admin or Company Admin user."))
        return super().change_password_button()
