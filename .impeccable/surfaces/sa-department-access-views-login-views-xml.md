---
version: 1
slug: "sa-department-access-views-login-views-xml"
primary_target: "sa_department_access/views/login_views.xml"
related_targets: ["sa_department_access/static/src/scss/login_theme.scss"]
---

# Surface Brief: Modern Login Page

- **Target:** `sa_department_access/views/login_views.xml`
- **Related:** `sa_department_access/static/src/scss/login_theme.scss`
- **Mode:** Operate
- **Scope:** `/web/login` (`web.login_layout`, `web.login`) for desktop and counter workstations (`FayyadERP` and `FayyadERP-STG`).

## Direction contract

- **THESIS:** A split-panel commercial auth portal pairing a deep mineral-teal company anchor on the left with a crisp warm-alabaster login surface on the right, eliminating Odoo's generic gray card while keeping auth speed instantaneous at busy counters.
- **OWN-WORLD:** Deep mineral-teal `#0d2b2e` left panel tinted with `#99f6e4`/`#a7f3d0` secondary ink and `#164e52` hairline rules; warm-alabaster `#f8faf9` form canvas with `#ffffff` card (`1px solid #dbe4e2`), `#0f766e` primary button, and palette-matched selection, caret, and focus rings.
- **STORY:** Counter staff immediately see their verified company portal (`Fayyad Mushtaq Alarabiya Company`), branch environment, and VAT identity, then sign in through a single clear vertical column with zero clutter.
- **FIRST VIEWPORT:** 1440x900 desktop split (`44%` mineral-teal left brand pane with logo crest, company title, ERP summary, and branch footer; `56%` right alabaster workspace centering a `430px` bordered auth card with Sign In heading, Email, Password, optional DB selector, primary `#0f766e` Log in button, and environment footer); collapses cleanly to a stacked header + card below `992px`.
- **FORM:** Candidate 4 (`Modern Gulf Trade Portal`) from grounded list, `seed:d81128013291f84e`, raised with hairline grid rules (`ikeda-datamatics`) and tight single-column vertical row rhythm (`vernacular-ephemera-cassette-j-card`).
- **FINISH:** unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance.
