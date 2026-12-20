# Design System — Modern Gulf Trade Portal

## Visual World
- **Direction:** `Modern Gulf Trade Portal` (`seed:d81128013291f84e`)
- **Mode:** `Operate` (Commercial KSA ERP — high-speed desktop & counter workstations)

## Palette & Surface Roles
- **Primary Brand Anchor Ground:** `#0d2b2e` (Deep mineral teal — left split panel & focus anchors)
- **Tinted Ink on Dark Anchor:** `#ecfdf5` (Primary display text), `#a7f3d0` (Body/tagline), `#99f6e4` (Branches & VAT accents), `#164e52` / `#1b4d52` (Hairline borders & dividers)
- **Work Surface Ground:** `#f8faf9` (Warm alabaster background)
- **Card Surface:** `#ffffff` with `1px solid #dbe4e2` border and `0 12px 32px rgba(13, 43, 46, 0.06)` elevation
- **Primary Action Accent:** `#0f766e` (`#0b5b55` hover), `#ffffff` label ink, focus halo `rgba(15, 118, 110, 0.18)`
- **Ink Hierarchy (Light Surface):** `#0f172a` (Headings & input values), `#1e293b` (Form labels), `#475569` (Subheadings & footer links)
- **Semantic Status:** Error `#fef2f2` / `#fecaca` / `#991b1b`; Success `#ecfdf5` / `#a7f3d0` / `#065f46`

## Typography & Rhythm
- **Font Stack:** `-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif` (clean cross-platform Latin + Arabic support)
- **Tabular Numerics:** `font-variant-numeric: tabular-nums` on VAT identifiers, database tags, and numeric tables
- **Spacing & Geometry:** `12px` card radius, `8px` input & button radius, `42px` input height, `44px` primary button height

## Layout & Responsive Rules
- **Desktop (`>= 992px`):** `44%` mineral-teal left brand pane holding company logo crest, dynamic company name, ZATCA/ERP tagline, warehouse/branch list, and VAT; `56%` right alabaster workspace holding centered `430px` auth card (`680px` when rendering database management tables).
- **Tablet & Mobile (`< 992px`):** Collapses left brand pane into a compact logo + company name header strip inside the auth card.
- **Browser Surfaces & Motion:** Palette-matched `::selection`, `caret-color`, `:focus-visible`, custom scrollbars, `180ms–240ms` exponential easing (`cubic-bezier(0.16, 1, 0.3, 1)`), and full `prefers-reduced-motion: reduce` support.
