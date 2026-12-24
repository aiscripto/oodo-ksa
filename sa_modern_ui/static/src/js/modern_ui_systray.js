/** @odoo-module **/

import { Component, onMounted, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";
import { session } from "@web/session";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";

const CHATTER_STORAGE_KEY = "sa_modern_ui_chatter_collapsed";

export class SaModernUiSystray extends Component {
    static template = "sa_modern_ui.SystrayControls";
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.state = useState({
            isStaging: false,
            branchLabel: "",
            chatterCollapsed: browser.localStorage.getItem(CHATTER_STORAGE_KEY) === "1",
        });

        onWillStart(async () => {
            const dbName = (session.db || "").toLowerCase();
            const host = (window.location.hostname || "").toLowerCase();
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
            if (ev.altKey && ev.key && ev.key.toLowerCase() === "c") {
                ev.preventDefault();
                this.toggleChatter();
            }
        };

        onMounted(() => {
            this._applyChatterState();
            window.addEventListener("keydown", handleShortcut);
        });

        onWillUnmount(() => {
            window.removeEventListener("keydown", handleShortcut);
            document.body.classList.remove("sa-chatter-collapsed");
        });
    }

    _applyChatterState() {
        document.body.classList.toggle("sa-chatter-collapsed", Boolean(this.state.chatterCollapsed));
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
