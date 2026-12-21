/** @odoo-module **/

import { Component, onMounted, onWillUnmount, useEffect, useRef, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { useBus, useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { NavBar } from "@web/webclient/navbar/navbar";
import { WebClient } from "@web/webclient/webclient";

const APP_META = {
    "sale.sale_menu_root": {
        subtitle: "Quotations, Orders & Customers",
        icon: "fa-shopping-bag",
        gradient: "linear-gradient(135deg, #0f766e 0%, #14b8a6 100%)",
    },
    "purchase.menu_purchase_root": {
        subtitle: "RFQs, Purchase Orders & Vendors",
        icon: "fa-truck",
        gradient: "linear-gradient(135deg, #0369a1 0%, #0ea5e9 100%)",
    },
    "stock.menu_stock_root": {
        subtitle: "Stock, Bins, Transfers & Counts",
        icon: "fa-cubes",
        gradient: "linear-gradient(135deg, #b45309 0%, #f59e0b 100%)",
    },
    "account.menu_finance": {
        subtitle: "Invoices, Bills, ZATCA & Payments",
        icon: "fa-calculator",
        gradient: "linear-gradient(135deg, #4338ca 0%, #6366f1 100%)",
    },
    "contacts.menu_contacts": {
        subtitle: "Customers, Suppliers & Credit",
        icon: "fa-address-book",
        gradient: "linear-gradient(135deg, #0f766e 0%, #0d9488 100%)",
    },
    "spreadsheet_dashboard.spreadsheet_dashboard_menu_root": {
        subtitle: "KPIs, Revenue & Operations",
        icon: "fa-pie-chart",
        gradient: "linear-gradient(135deg, #7c3aed 0%, #a855f7 100%)",
    },
    "sa_department_access.menu_sa_dept_admin_root": {
        subtitle: "User Roles, Branches & Policies",
        icon: "fa-users",
        gradient: "linear-gradient(135deg, #0d2b2e 0%, #0f766e 100%)",
    },
    "sa_branch_reports.menu_sa_branch_reports_root": {
        subtitle: "Branch Sales, Stock & Margins",
        icon: "fa-bar-chart",
        gradient: "linear-gradient(135deg, #115e59 0%, #2dd4bf 100%)",
    },
    "mail.menu_root_discuss": {
        subtitle: "Team Chat, Notes & Channels",
        icon: "fa-comments",
        gradient: "linear-gradient(135deg, #be123c 0%, #f43f5e 100%)",
    },
    "utm.menu_link_tracker_root": {
        subtitle: "Campaigns & Tracking URLs",
        icon: "fa-link",
        gradient: "linear-gradient(135deg, #0e7490 0%, #06b6d4 100%)",
    },
    "base.menu_management": {
        subtitle: "Installed Modules & Updates",
        icon: "fa-th-large",
        gradient: "linear-gradient(135deg, #334155 0%, #64748b 100%)",
    },
    "base.menu_administration": {
        subtitle: "Companies, Users & System",
        icon: "fa-cog",
        gradient: "linear-gradient(135deg, #1e293b 0%, #475569 100%)",
    },
};

const QUICK_SHORTCUTS = [
    {
        id: "new_quotation",
        label: "New Quotation",
        icon: "fa-plus-circle",
        requireAppXmlid: "sale.sale_menu_root",
        action: {
            type: "ir.actions.act_window",
            res_model: "sale.order",
            views: [[false, "form"]],
            target: "current",
        },
        menuXmlid: "sale.sale_menu_root",
    },
    {
        id: "new_invoice",
        label: "New Invoice",
        icon: "fa-file-text-o",
        requireAppXmlid: "account.menu_finance",
        action: {
            type: "ir.actions.act_window",
            res_model: "account.move",
            views: [[false, "form"]],
            context: { default_move_type: "out_invoice" },
            target: "current",
        },
        menuXmlid: "account.menu_finance",
    },
    {
        id: "new_purchase",
        label: "New Purchase Order",
        icon: "fa-shopping-cart",
        requireAppXmlid: "purchase.menu_purchase_root",
        action: {
            type: "ir.actions.act_window",
            res_model: "purchase.order",
            views: [[false, "form"]],
            target: "current",
        },
        menuXmlid: "purchase.menu_purchase_root",
    },
    {
        id: "stock_transfers",
        label: "Stock Transfers",
        icon: "fa-exchange",
        requireAppXmlid: "stock.menu_stock_root",
        actionXmlid: "stock.action_picking_tree_all",
        menuXmlid: "stock.menu_stock_root",
    },
    {
        id: "barcode_count",
        label: "Barcode Stock Count",
        icon: "fa-barcode",
        requireAppXmlid: "stock.menu_stock_root",
        actionXmlid: "sa_department_access.action_sa_barcode_inventory_wizard",
        menuXmlid: "stock.menu_stock_root",
    },
];

function getTimeGreeting() {
    const hour = new Date().getHours();
    if (hour < 12) {
        return "Good morning";
    }
    if (hour < 17) {
        return "Good afternoon";
    }
    return "Good evening";
}

export class SaAppDashboard extends Component {
    static template = "sa_department_access.SaAppDashboard";
    static props = {
        isOverlay: { type: Boolean, optional: true },
        onClose: { type: Function, optional: true },
    };

    setup() {
        this.menuService = useService("menu");
        this.actionService = useService("action");
        this.companyService = useService("company");
        this.searchRef = useRef("searchInput");

        this.state = useState({
            query: "",
            activeIndex: 0,
        });

        onMounted(() => {
            if (this.searchRef.el) {
                this.searchRef.el.focus();
            }
        });

        const handleGlobalKeydown = (ev) => {
            if (ev.key === "Escape" && this.props.isOverlay) {
                ev.preventDefault();
                ev.stopPropagation();
                this.props.onClose?.();
                return;
            }
            if (
                ev.key === "/" &&
                document.activeElement !== this.searchRef.el &&
                !["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName)
            ) {
                ev.preventDefault();
                this.searchRef.el?.focus();
            }
        };

        window.addEventListener("keydown", handleGlobalKeydown, true);
        onWillUnmount(() => {
            window.removeEventListener("keydown", handleGlobalKeydown, true);
        });

        useEffect(
            () => {
                const count = this.filteredApps.length;
                if (count === 0) {
                    this.state.activeIndex = -1;
                } else if (this.state.activeIndex >= count || this.state.activeIndex < 0) {
                    this.state.activeIndex = 0;
                }
            },
            () => [this.state.query, this.allApps.length]
        );
    }

    get greeting() {
        return `${getTimeGreeting()}, ${user.name || "User"}`;
    }

    get companyName() {
        return this.companyService.currentCompany?.name || "";
    }

    get currentAppId() {
        return this.menuService.getCurrentApp()?.id || null;
    }

    get allApps() {
        return (this.menuService.getApps() || []).map((app) => {
            const meta = APP_META[app.xmlid] || {};
            return {
                ...app,
                subtitle: meta.subtitle || "Open module",
                fallbackIcon: meta.icon || "fa-th-large",
                fallbackGradient:
                    meta.gradient || "linear-gradient(135deg, #0d2b2e 0%, #0f766e 100%)",
                href: `/odoo/${app.actionPath || "action-" + app.actionID}`,
            };
        });
    }

    get filteredApps() {
        const q = (this.state.query || "").trim().toLowerCase();
        if (!q) {
            return this.allApps;
        }
        return this.allApps.filter(
            (app) =>
                (app.name || "").toLowerCase().includes(q) ||
                (app.subtitle || "").toLowerCase().includes(q) ||
                (app.xmlid || "").toLowerCase().includes(q)
        );
    }

    get visibleShortcuts() {
        const visibleXmlids = new Set(this.allApps.map((a) => a.xmlid));
        return QUICK_SHORTCUTS.filter((s) => visibleXmlids.has(s.requireAppXmlid));
    }

    onSearchInput(ev) {
        this.state.query = ev.target.value;
        this.state.activeIndex = 0;
    }

    clearSearch() {
        this.state.query = "";
        this.state.activeIndex = 0;
        this.searchRef.el?.focus();
    }

    onSearchKeydown(ev) {
        const apps = this.filteredApps;
        if (!apps.length) {
            return;
        }
        const cols = window.innerWidth >= 992 ? 4 : window.innerWidth >= 576 ? 3 : 2;
        if (ev.key === "ArrowRight") {
            ev.preventDefault();
            this.state.activeIndex = (this.state.activeIndex + 1) % apps.length;
        } else if (ev.key === "ArrowLeft") {
            ev.preventDefault();
            this.state.activeIndex = (this.state.activeIndex - 1 + apps.length) % apps.length;
        } else if (ev.key === "ArrowDown") {
            ev.preventDefault();
            this.state.activeIndex = Math.min(this.state.activeIndex + cols, apps.length - 1);
        } else if (ev.key === "ArrowUp") {
            ev.preventDefault();
            this.state.activeIndex = Math.max(this.state.activeIndex - cols, 0);
        } else if (ev.key === "Enter") {
            ev.preventDefault();
            const target = apps[Math.max(0, this.state.activeIndex)] || apps[0];
            if (target) {
                this.openApp(target);
            }
        }
    }

    onBackdropClick(ev) {
        if (this.props.isOverlay && ev.target === ev.currentTarget) {
            this.props.onClose?.();
        }
    }

    async openApp(app, ev) {
        if (ev && (ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.button === 1)) {
            return;
        }
        if (ev) {
            ev.preventDefault();
        }
        this.props.onClose?.();
        await this.menuService.selectMenu(app);
    }

    async openQuickShortcut(shortcut) {
        const targetMenu = this.allApps.find((a) => a.xmlid === shortcut.menuXmlid);
        this.props.onClose?.();
        if (targetMenu) {
            this.menuService.setCurrentMenu(targetMenu);
            browser.sessionStorage.setItem("menu_id", targetMenu.id);
        }
        if (shortcut.actionXmlid) {
            await this.actionService.doAction(shortcut.actionXmlid, { clearBreadcrumbs: true });
        } else if (shortcut.action) {
            await this.actionService.doAction(shortcut.action, { clearBreadcrumbs: true });
        }
    }
}

export class SaAppLauncherAction extends Component {
    static template = "sa_department_access.SaAppLauncherAction";
    static components = { SaAppDashboard };
    static props = {
        action: { type: Object, optional: true },
        actionId: { type: [Number, Boolean], optional: true },
        className: { type: String, optional: true },
        globalState: { type: Object, optional: true },
        updateActionState: { type: Function, optional: true },
    };
}

registry.category("actions").add("sa_department_access.app_launcher", SaAppLauncherAction);

Object.assign(NavBar.components, { SaAppDashboard });

patch(NavBar.prototype, {
    setup() {
        super.setup(...arguments);
        this.state.isAppDashboardOpened = false;

        useBus(this.env.bus, "ACTION_MANAGER:UI-UPDATED", () => {
            this.state.isAppDashboardOpened = false;
        });
        useBus(this.env.bus, "MENUS:APP-CHANGED", () => {
            this.state.isAppDashboardOpened = false;
        });
    },

    toggleAppDashboard() {
        const currentTag = this.actionService.currentController?.action?.tag;
        if (currentTag === "sa_department_access.app_launcher") {
            const input = document.querySelector(".sa_app_dash_search_input");
            if (input) {
                input.focus();
                return;
            }
        }
        this.state.isAppDashboardOpened = !this.state.isAppDashboardOpened;
    },

    closeAppDashboard() {
        this.state.isAppDashboardOpened = false;
    },

    onAllAppsBtnClick() {
        this._closeAppMenuSidebar();
        this.state.isAppDashboardOpened = true;
    },
});

const originalLoadDefaultApp = WebClient.prototype._loadDefaultApp;
patch(WebClient.prototype, {
    async _loadDefaultApp() {
        if (user.homeActionId) {
            return originalLoadDefaultApp.call(this, ...arguments);
        }
        try {
            return await this.actionService.doAction("sa_department_access.action_app_launcher", {
                clearBreadcrumbs: true,
            });
        } catch {
            return originalLoadDefaultApp.call(this, ...arguments);
        }
    },
});
