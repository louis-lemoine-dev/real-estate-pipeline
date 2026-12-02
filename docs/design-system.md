# Dashboard design system (task 4.2.2, agreed 22 Nov 2026)

A light design system for the Streamlit dashboard: a few tokens, four components and five rules, so every page looks consistent. It is the brief for Claude Design (4.2.3) and the source for the Streamlit theme file created at install time (4.2.4). The pages it applies to are in `dashboard-structure.md`.

## What a design system is (for later reference)
Three layers: **tokens** (raw decisions: colours, fonts, shapes), **components** (reusable pieces built from tokens) and **rules** (when to use what). Ours is deliberately light.

## What Streamlit allows (checked in the official docs, 22 Nov 2026)
- **Settable in `.streamlit/config.toml`:** accent, background and text colours, a palette of named colours, fonts (Google Fonts or own font files), corner radius, borders, heading sizes, and the **colour sequences of charts** (`chartCategoricalColors` and two others). Light and dark themes can be defined separately.
- **Not settable:** the page layout (sidebar, columns, containers), the look of the widgets themselves, and, as far as the pages read show, chart axes, grid lines and backgrounds (styled in the chart code). Anything finer needs injected CSS, which is fragile and kept to a minimum.
- **Verified by running it (4.2.4, 2 Dec 2026):** every option used in `.streamlit/config.toml` exists in Streamlit 1.67 (`streamlit config show`), the app starts with no warning, and Louis confirmed the look in his browser. The sidebar gets its own colours in `[theme.sidebar]`.
- coss ui and shadcn are React libraries and cannot be used in Streamlit; only their restrained, neutral look is borrowed.

## Tokens (light theme only in V1)

| Role | Value | Notes |
|---|---|---|
| Sold prices (DVF) | **Navy `#1F3B77`** | Louis's choice. Contrast 10.8 on white. Used for data and sold-price labels, never for body text (it is close to the body text colour) |
| Asking prices (listings) | **Terracotta `#C8452F`** | Contrast 4.8 on white; use it on white, not on grey cards (4.5 there is borderline) |
| Warnings | Amber `#9A6700` on pale amber `#FFF4D6`, text `#3D2E00` | Only for warnings; text contrast 12:1 |
| Text / muted text | `#1F1B16` / `#625B53` (warm, since 2 Dec 2026; were `#1A1D23` / `#5B6270`) | Contrast on the page 16.2 and 6.3 |
| Page / sidebar / cards / borders | `#FBF8F3` / `#F3EEE6` / `#FFFFFF` / `#E6DED2` (warm, since 2 Dec 2026; were white / `#F4F6F8` / `#DDE1E6`) | Warm neutral base; data always sits on white cards |
| Grey for "other" bars | `#948A7F` | Contrast 3.4 on white, enough for a shape |
| Font | Inter (Google Fonts), tabular numbers | Free, widely used; Google sees the visitor's address, fine for a local app |
| Shape | Rounded cards (14 px), inputs (10 px) and pill-shaped switches and tags, thin borders, a very soft shadow on cards | Warmer and friendlier (2 Dec 2026; was 8 px and no shadow) |

Measured on 22 Nov 2026 (WCAG contrast; colour-blindness simulation for protanopia, deuteranopia and tritanopia): navy against terracotta differs clearly for all three (colour difference 68 to 97, where above 30 is clearly different), and their lightness differs by about 22 points, so they also stay apart in greyscale. Pure red failed the 4.5 text contrast (4.0), which is why a muted terracotta was chosen over red.

## Warm neutrals (2 Dec 2026)
During the design (4.2.3) Louis found the first screens "too white, hospital vibe" and asked for a warmer, friendlier interface without changing the design system. Navy, terracotta, amber and Inter stayed; the greys became warm tones (table above), cards became rounder with a soft shadow, and the page navigation gained small line icons. Measured on 2 Dec 2026: every text colour stays above 4.5 on its background. Terracotta is the borderline colour: 4.83 on white cards, 4.56 on the page background (just above the minimum) and 4.18 on the sidebar (below it), so terracotta text is used only on white cards.

## Components
1. **Figure card:** (Streamlit `st.metric`, figures at 1.75rem instead of the 2.25rem default so a range fits in a quarter-width card; sibling cards stretch to the same height; a range is written with one euro sign, "2,123 – 3,415 €") a small label, a large number (for example "2,692 EUR/m2"), and beneath it the typical range (25th to 75th percentile) and the number of sales or listings.
2. **Low-sample chip:** a small amber tag "Low sample (27)" next to any figure based on fewer than 30 sales or listings.
3. **"Live is not still for sale" banner:** a pale amber band with an icon at the top of the asking-price page and the asking-versus-sold page. Always visible, cannot be closed.
4. **Chart style:** two data colours only; the typical range as a lightly tinted band of the line's colour; horizontal grid lines only; direct labels instead of a legend where possible; **low-sample points drawn hollow with a dashed line**; sold prices with round markers and asking prices with square markers (a second signal besides colour); in the twelve-commune comparison, the selected commune in navy and the others in light grey.

## Rules
1. Navy is always sold prices, terracotta is always asking prices, on every page.
2. Amber is only for warnings.
3. A warning always has an icon and words, never colour alone.
4. The gap between asking and sold ("+15 % above sold") is neutral text, with no red or green judgement: it is information, not a verdict.
5. Every figure shows the number of sales or listings behind it and the dates it covers.

## Open for later
- A dark theme is not part of V1.
- The chart axis styling is settled in the chart code (4.2.5). Streamlit's blue `st.info` box is not in the palette: the placeholders that use it disappear in 4.2.5.
