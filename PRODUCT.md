# Product

<!-- impeccable:product-schema 1 -->

## Platform
web

## Users
- **Primary users:** Desktop and counter staff (Salespersons, Cashiers, Warehouse Staff, Accountants, and Branch/Company Admins) at **Fayyad Mushtaq Alarabiya Company** in Saudi Arabia.
- **Usage environment:** Office desktops and counter/POS workstations running Odoo 18 Community Edition (`FayyadERP` and `FayyadERP-STG`) in English and Arabic (RTL/LTR).

## Product Purpose
An internal Saudi KSA Trading & Hardware ERP powering ZATCA-compliant Tax Invoicing, multi-warehouse/multi-store inventory tracking (`Main Warehouse`, `Store-1`, `Store-2`, `Branch#1`, `Branch#2`), quotations/orders, purchasing, credit controls, and branch reporting.

## Operating Context
- Daily high-frequency counter and back-office transactions across Sales, Purchase, Inventory, and Accounting.
- Strict Odoo 18 auth & routing requirements on `/web/login`: CSRF token, optional DB selector (`list_db`), `web.user_switch`, password login form, debug superuser login, OAuth/passkey `.o_login_auth` hook, and redirect handling.

## Capabilities and Constraints
- Built on Odoo 18 Community Edition (`sa_department_access` + `sa_branch_reports`).
- Must preserve all functional Odoo login form controls, hidden inputs, and error/status alerts without breaking SSO, database selection, or staging/production routing (`erp.207-180-230-192.sslip.io` and `stg.207-180-230-192.sslip.io`).
- Desktop and counter screens prioritized; responsive support for standard browser viewports.

## Brand Commitments
- **Company Name:** Fayyad Mushtaq Alarabiya Company
- **Existing Brand Asset:** Company logo served natively via `/web/binary/company_logo` (`has_logo: True`).

## Product Principles
1. **Clarity & Trust at Login:** Users at busy counters immediately recognize their company portal (`Fayyad Mushtaq Alarabiya Company`) and sign in with zero visual clutter.
2. **Preserve Core Odoo Auth Integrity:** Every standard Odoo login control (`user_switch`, DB selector, error banners, `o_login_auth`) continues to work cleanly across upgrades.
3. **Bilingual & Environment Safe:** Clean typography and spacing that work seamlessly across English and Arabic (`dir="rtl"` / `dir="ltr"`) and both Production and Staging instances.
