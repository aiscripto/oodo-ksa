/** @odoo-module **/

import { Component, onMounted, onWillStart, onWillUnmount, useRef, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";
import { session } from "@web/session";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";

const CHATTER_STORAGE_KEY = "sa_modern_ui_chatter_collapsed";
const THEME_STORAGE_KEY = "sa_modern_ui_theme";
const DEFAULT_THEME_ID = "gulf-teal";

export const SA_UI_THEMES = [
    {
        id: "gulf-teal",
        name: "Gulf Teal",
        desc: "Deep mineral teal & alabaster",
        nav: "#0d2b2e",
        accent: "#0f766e",
        canvas: "#f8faf9",
    },
    {
        id: "executive-navy",
        name: "Executive Navy",
        desc: "Slate navy & cobalt blue",
        nav: "#0f172a",
        accent: "#1d4ed8",
        canvas: "#f8fafc",
    },
    {
        id: "saudi-emerald",
        name: "Saudi Emerald",
        desc: "Forest green & clean white",
        nav: "#052e16",
        accent: "#15803d",
        canvas: "#f7faf8",
    },
    {
        id: "sand-graphite",
        name: "Sand & Graphite",
        desc: "Obsidian bar & warm amber",
        nav: "#1c1917",
        accent: "#b45309",
        canvas: "#fafaf9",
    },
    {
        id: "odoo-classic",
        name: "Odoo Classic",
        desc: "Original purple & light gray",
        nav: "#714b67",
        accent: "#71639e",
        canvas: "#f9f9fb",
    },
    {
        id: "midnight-dark",
        name: "Midnight Dark",
        desc: "Low-glare dark workspace",
        nav: "#0b1120",
        accent: "#14b8a6",
        canvas: "#1e293b",
    },
];

function resolveInitialTheme() {
    const saved = browser.localStorage.getItem(THEME_STORAGE_KEY);
    if (saved && SA_UI_THEMES.some((t) => t.id === saved)) {
        return saved;
    }
    return DEFAULT_THEME_ID;
}

if (typeof document !== "undefined" && document.body) {
    document.body.setAttribute("data-sa-theme", resolveInitialTheme());
}

export class SaModernUiSystray extends Component {
    static template = "sa_modern_ui.SystrayControls";
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.rootRef = useRef("systrayRoot");
        const initialDb = session.db || "";
        const initialHost = typeof window !== "undefined" ? (window.location.hostname || "").toLowerCase() : "";
        const initialStaging = initialDb.toLowerCase().includes("stg") || initialHost.startsWith("stg.");

        this.state = useState({
            isStaging: initialStaging,
            dbLabel: initialDb,
            branchLabel: "",
            chatterCollapsed: browser.localStorage.getItem(CHATTER_STORAGE_KEY) === "1",
            themeId: resolveInitialTheme(),
            themeMenuOpen: false,
        });

        onWillStart(async () => {
            const rawDb = session.db || "";
            const dbName = rawDb.toLowerCase();
            const host = (window.location.hostname || "").toLowerCase();
            this.state.dbLabel = rawDb;
            this.state.isStaging = dbName.includes("stg") || host.startsWith("stg.");

            if (user.userId) {
                try {
                    const [u] = await this.orm.read(
                        "res.users",
                        [user.userId],
                        ["property_warehouse_id", "sa_department_id"]
                    );
                    if (u?.sa_department_id?.[1]) {
                        this.state.branchLabel = u.sa_department_id[1];
                    } else if (u?.property_warehouse_id?.[1]) {
                        this.state.branchLabel = u.property_warehouse_id[1];
                    }
                } catch {
                    // Non-fatal if user lacks read access on optional field
                }
            }
        });

        const handleShortcut = (ev) => {
            if (ev.key === "Escape" && this.state.themeMenuOpen) {
                this.state.themeMenuOpen = false;
                return;
            }
            if (ev.altKey && ev.key && ev.key.toLowerCase() === "c") {
                ev.preventDefault();
                this.toggleChatter();
            }
        };

        const handleOutsideClick = (ev) => {
            if (
                this.state.themeMenuOpen &&
                this.rootRef.el &&
                !this.rootRef.el.contains(ev.target)
            ) {
                this.state.themeMenuOpen = false;
            }
        };

        onMounted(() => {
            this._applyTheme(this.state.themeId);
            this._applyChatterState();
            window.addEventListener("keydown", handleShortcut);
            document.addEventListener("click", handleOutsideClick, true);
        });

        onWillUnmount(() => {
            window.removeEventListener("keydown", handleShortcut);
            document.removeEventListener("click", handleOutsideClick, true);
            document.body.classList.remove("sa-chatter-collapsed");
            document.body.removeAttribute("data-sa-theme");
        });
    }

    get themes() {
        return SA_UI_THEMES;
    }

    get activeTheme() {
        return SA_UI_THEMES.find((t) => t.id === this.state.themeId) || SA_UI_THEMES[0];
    }

    _applyTheme(themeId) {
        document.body.setAttribute("data-sa-theme", themeId);
    }

    _applyChatterState() {
        document.body.classList.toggle("sa-chatter-collapsed", Boolean(this.state.chatterCollapsed));
    }

    toggleThemeMenu() {
        this.state.themeMenuOpen = !this.state.themeMenuOpen;
    }

    selectTheme(themeId) {
        this.state.themeId = themeId;
        browser.localStorage.setItem(THEME_STORAGE_KEY, themeId);
        this._applyTheme(themeId);
        this.state.themeMenuOpen = false;
    }

    toggleChatter() {
        this.state.chatterCollapsed = !this.state.chatterCollapsed;
        browser.localStorage.setItem(CHATTER_STORAGE_KEY, this.state.chatterCollapsed ? "1" : "0");
        this._applyChatterState();
    }
}

registry.category("systray").add(
    "sa_modern_ui.controls",
    { Component: SaModernUiSystray },
    { sequence: 95 }
);
