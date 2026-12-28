---
name: routines
mode: operate
colors:
  bg-canvas: { light: "#f5f5f6", dark: "#141414" }
  bg-sidebar: { light: "#efeff1", dark: "#141414" }
  bg-surface: { light: "#ffffff", dark: "#1a1a1a" }
  bg-recessed: { light: "#f1f1f3", dark: "#181818" }
  bg-control: { light: "rgba(20,20,20,0.06)", dark: "rgba(255,255,255,0.07)" }
  border-hairline: { light: "rgba(20,20,20,0.075)", dark: "rgba(255,255,255,0.065)" }
  border-strong: { light: "rgba(20,20,20,0.13)", dark: "rgba(255,255,255,0.11)" }
  text-primary: { light: "#1c1c1e", dark: "#f2f2f2" }
  text-secondary: { light: "#5f5f64", dark: "#a3a3a7" }
  text-faint: { light: "#6c6c71", dark: "#8c8c91" }
  action-primary: { light: "#1a1a1a", dark: "#f0f0f0" }
  action-primary-ink: { light: "#ffffff", dark: "#141414" }
  accent: { light: "#0066cc", dark: "#54a2ff" }
  ok: { light: "#177a40", dark: "#4cc38a" }
  warn: { light: "#9c4f04", dark: "#e8a13d" }
  danger: { light: "#c22a23", dark: "#ff6b63" }
typography:
  body: "InterVar, -apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Segoe UI', system-ui, sans-serif"
  mono: "ui-monospace, 'SF Mono', Menlo, monospace"
  weights: [400, 500, 600]
  scale: "title 26/600, section 15/600, body 14/400, row title 14/500, meta 12/400-500"
spacing: [4, 8, 10, 12, 14, 16, 20, 24, 32]
radii:
  control: "8px"
  card: "14px"
  modal: "16px"
  chip: "6px"
icons: "inline Lucide-style SVG · 1.6px stroke · 14/16px · currentColor"
---

# Design System: routines

## North Star
A calm workbench for one person's scheduled tasks: neutral chrome, dense scannable rows, and colour only where a real
state lives (draft status, run result, approve or reject).

## Chrome vs Moments
- **Chrome (95 %)**: one neutral ramp per theme (light canvas `#f5f5f6`, surface `#ffffff`; dark canvas `#141414`,
  surface `#1a1a1a`), borders 6.5–13 % opacity, zero shadows on cards in dark, primary action solid neutral
  (light: black/white, dark: light/black). No coloured background washes, no left stripes on cards.
- **Moment signature**: the review cards themselves (conversation bubbles, real media thumbnails, editable draft)
  and the run result rendered as Markdown; status dots keep their role colour.

## Token Intent (when to use / never)
- `action-primary`: one solid neutral action per view (Review, New task, Run now, Create). Secondary and ghost stay quiet.
- `accent`: links, focus ring, active bottom tab, selected filter border; never a background wash on cards or rows.
- `ok` / `warn` / `danger`: real state only (draft to review, run failed, overdue limit) as dot, text or quiet tinted chip.
- `mono`: paths, task file names, commands, logs and URLs; never on labels or titles.

## Controls & Components
- Buttons: 32 px (44 touch), radius 8, weight 500. Pickers: one theme-matched `.pick` + popover menu (`.menu`) replacing
  every native select (arrows, Home/End, Enter, Escape, Tab, aria-expanded); date/time inputs stay native.
- Rows: flat list items inside one surface (`.rows`) separated by hairlines; no nested cards, no coloured stripes.
  Status is a quiet pill with a dot; metadata is 12 px muted text with titles instead of silent ellipsis.
- Chips: radius 6, neutral; active filters use accent border and text, not a filled colour block.

## References Measured (2026-12-28)
- `emoubarak/agentdesk` `DESIGN.md` + commits `7697eff`, `b7d948b`, `a22c8db`: neutral ramp, `.pick` popover, Lucide-style
  1.6 px icons, 44 px touch targets, V3 contrast values (`#5f5f64` / `#6c6c71` light, `#a3a3a7` / `#8c8c91` dark).
- `openbot-hub/openbot` `packages/brand/src/tokens.css`: dark canvas `#141414`, surface `#1a1a1a`, borders 3.5–4.5 %,
  action `#f0f0f0` on `#141414`.

## Non-negotiable Don'ts
- Zero raw colour or font-family outside token blocks (`:root`, `[data-theme]`, dark media block).
- Zero Unicode glyph or emoji as a UI icon; zero native `<select>` or visible file input.
- Zero uppercase + tracked eyebrows, zero weight 800/900, zero em dash in UI copy, no middot chains in rows.
- Zero card-in-card, zero coloured left stripe, zero shadow on dark cards; nothing below 12 px.
- Muted and faint text stay at least 4.5:1 on canvas and surface in both themes.
