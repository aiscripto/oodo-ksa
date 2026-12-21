/** @odoo-module **/

import { Component, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useBus, useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

export function playScanSound(isError = false) {
    try {
        if (isError) {
            const audio = new Audio("/barcodes/static/src/audio/error.mp3");
            audio.volume = 0.6;
            audio.play().catch(() => {});
            return;
        }
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) {
            return;
        }
        const ctx = new AudioCtx();
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(1046.5, ctx.currentTime);
        osc.frequency.setValueAtTime(1318.5, ctx.currentTime + 0.06);
        gain.gain.setValueAtTime(0.08, ctx.currentTime);
        gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.14);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start();
        osc.stop(ctx.currentTime + 0.15);
    } catch {
        // Ignore browser audio autoplay restrictions
    }
}

export class SaBarcodeScanBox extends Component {
    static template = "sa_department_access.SaBarcodeScanBox";
    static props = {
        ...standardFieldProps,
    };

    setup() {
        this.barcode = useService("barcode");
        this.inputRef = useRef("scanInput");
        this.state = useState({
            value: "",
            busy: false,
        });
        useBus(this.barcode.bus, "barcode_scanned", this.onHardwareBarcodeScanned);
    }

    get lastMessage() {
        return this.props.record.data.last_scan_message || "";
    }

    get isErrorOrWarn() {
        return this.lastMessage.startsWith("ERR:") || this.lastMessage.startsWith("WARN:");
    }

    async onHardwareBarcodeScanned(event) {
        const code = (event.detail?.barcode || "").trim();
        if (!code || this.props.readonly) {
            return;
        }
        await this._submitScan(code);
    }

    onInput(ev) {
        this.state.value = ev.target.value;
    }

    async onKeyDown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            ev.stopPropagation();
            await this.onClickScan();
        }
    }

    async onClickScan() {
        const code = (this.state.value || "").trim();
        if (!code || this.props.readonly || this.state.busy) {
            return;
        }
        this.state.value = "";
        await this._submitScan(code);
        if (this.inputRef.el) {
            this.inputRef.el.focus();
        }
    }

    async _submitScan(code) {
        this.state.busy = true;
        try {
            await this.props.record.update({ [this.props.name]: code });
            playScanSound(this.isErrorOrWarn);
        } finally {
            this.state.busy = false;
        }
    }
}

export const saBarcodeScanBox = {
    component: SaBarcodeScanBox,
};

registry.category("fields").add("sa_barcode_scan_box", saBarcodeScanBox);
