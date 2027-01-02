/** @odoo-module **/

const ARABIC_CHAR_RE = /[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]/;
const LATIN_CHAR_RE = /[A-Za-z]/;

const ITEM_TARGET_SELECTOR = [
    '[name="product_id"]',
    '[name="product_template_id"]',
    '[name="description_picking"]',
    '.sa_product_name_bidi',
    '.sa_prod_dup_name',
    '.o_kanban_record [name="name"]',
    '.o_kanban_record .o_kanban_record_title',
    '[name="product_id"] .o-autocomplete--dropdown-item a',
    '[name="product_template_id"] .o-autocomplete--dropdown-item a',
].join(",");

function detectTextDir(text) {
    const raw = (text || "").trim();
    if (!raw) {
        return null;
    }
    for (const ch of raw) {
        if (ARABIC_CHAR_RE.test(ch)) {
            return "rtl";
        }
        if (LATIN_CHAR_RE.test(ch)) {
            return "ltr";
        }
    }
    return "ltr";
}

function getElementText(el) {
    if (el.tagName === "INPUT" || el.tagName === "TEXTAREA") {
        return el.value || el.getAttribute("value") || "";
    }
    const innerInput = el.querySelector(":scope input, :scope textarea");
    if (innerInput && innerInput.value) {
        return innerInput.value;
    }
    return el.textContent || "";
}

function applyDirToElement(el) {
    if (!el || el.nodeType !== 1) {
        return;
    }
    const dir = detectTextDir(getElementText(el));
    if (!dir) {
        return;
    }
    if (!el.classList.contains("sa_bidi_item")) {
        el.classList.add("sa_bidi_item");
    }
    if (el.getAttribute("dir") !== dir) {
        el.setAttribute("dir", dir);
    }
    if (el.getAttribute("data-sa-bidi") !== dir) {
        el.setAttribute("data-sa-bidi", dir);
    }
    const children = el.querySelectorAll("input, textarea, a.o_form_uri, .o_field_many2one_selection span");
    for (const child of children) {
        const childDir = detectTextDir(getElementText(child)) || dir;
        if (!child.classList.contains("sa_bidi_item")) {
            child.classList.add("sa_bidi_item");
        }
        if (child.getAttribute("dir") !== childDir) {
            child.setAttribute("dir", childDir);
        }
        if (child.getAttribute("data-sa-bidi") !== childDir) {
            child.setAttribute("data-sa-bidi", childDir);
        }
    }
}

function scanBidiItemNames(root) {
    if (!root || !root.querySelectorAll) {
        return;
    }
    for (const el of root.querySelectorAll(ITEM_TARGET_SELECTOR)) {
        if (
            (el.matches('.o_kanban_record [name="name"]') || el.matches(".o_kanban_record .o_kanban_record_title")) &&
            !el.closest(".o_kanban_renderer")?.textContent
        ) {
            continue;
        }
        // Only apply to kanban title/name when it belongs to a product kanban view
        if (el.matches(".o_kanban_record .o_kanban_record_title") || el.matches('.o_kanban_record [name="name"]')) {
            const kanban = el.closest(".o_kanban_view");
            if (!kanban || !kanban.querySelector('[name="lst_price"], [name="list_price"], .o_kanban_image img[src*="product."]')) {
                continue;
            }
        }
        applyDirToElement(el);
    }

    // Apply to line description cells (name) only on rows that represent a product line
    for (const desc of root.querySelectorAll('.o_field_x2many_list td[name="name"], .o_field_x2many_list [name="name"]')) {
        const row = desc.closest("tr");
        if (row && (row.querySelector('[name="product_id"]') || row.querySelector('[name="product_template_id"]'))) {
            applyDirToElement(desc);
        }
    }
}

let scheduled = false;
function scheduleScan() {
    if (scheduled) {
        return;
    }
    scheduled = true;
    requestAnimationFrame(() => {
        scheduled = false;
        scanBidiItemNames(document.body);
    });
}

function startBidiObserver() {
    if (!document.body) {
        return;
    }
    scanBidiItemNames(document.body);

    const observer = new MutationObserver(() => {
        scheduleScan();
    });
    observer.observe(document.body, {
        childList: true,
        subtree: true,
        characterData: true,
    });

    document.addEventListener(
        "input",
        (ev) => {
            const target = ev.target;
            if (!target || target.nodeType !== 1) {
                return;
            }
            const itemWrap = target.closest(
                '[name="product_id"], [name="product_template_id"], [name="description_picking"], .sa_product_name_bidi, .o_field_x2many_list [name="name"]'
            );
            if (itemWrap) {
                applyDirToElement(target);
                applyDirToElement(itemWrap);
            }
        },
        true
    );
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", startBidiObserver);
} else {
    startBidiObserver();
}
