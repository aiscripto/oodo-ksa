{
    "name": "SA Modern UI (Gulf Trade Portal)",
    "version": "18.0.1.1.0",
    "category": "Themes/Backend",
    "summary": "Multi-theme backend switcher (Gulf Teal, Executive Navy, Saudi Emerald, Sand & Graphite, Odoo Classic, Midnight Dark), staging pill, collapsible chatter, and bilingual polish",
    "depends": ["web", "mail", "sale", "purchase", "stock", "account", "sa_department_access"],
    "data": [],
    "assets": {
        "web._assets_primary_variables": [
            ("prepend", "sa_modern_ui/static/src/scss/primary_variables.scss"),
        ],
        "web.assets_backend": [
            "sa_modern_ui/static/src/scss/backend_theme.scss",
            "sa_modern_ui/static/src/js/modern_ui_systray.js",
            "sa_modern_ui/static/src/xml/modern_ui_systray.xml",
        ],
    },
    "installable": True,
    "license": "LGPL-3",
}
