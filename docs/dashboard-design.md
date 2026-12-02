# Dashboard design (task 4.2.3, agreed 2 Dec 2026)

The design of the five dashboard views, made with Claude Design and approved by Louis after two rounds of comments (20 comments in all). It is the reference for the build (4.2.4 to 4.2.8). The mockups live in Louis's private Claude Design canvas "Toulon Market Dashboard" (the link is in Notion and in `CLAUDE.local.md`, not here, since this repo is public). The structure is in `dashboard-structure.md`, the look in `design-system.md`.

## How the mockups were made
- Five desktop screens, one per view, built only from what Streamlit offers: a left sidebar with the page navigation and the filters, a main area with figure cards, charts and tables in plain columns, and standard controls (dropdowns, switches, tick boxes).
- Figures are the real ones measured earlier (Toulon apartments, 2025, and the 20 Nov 2026 listings). Anything not measured is marked "illustrative" or shown as a placeholder: the other eleven communes' bars, the range band before 2025, the monthly sold line, the sold medians for houses, and the listing rows.
- Layout ideas (sidebar of filters, row of key figures, listing table with a "vs median" tag) were taken from Louis's earlier sketch "Streamlit Var apartment price dashboard" (20 Nov); its map, forecast, time-to-sell and fictional figures were left out.

## Shared layout (every page)
- **Sidebar:** app name with a house icon, the five pages with small line icons (current page as a white pill), then the page's filters, then a footer with the data dates ("Sold prices: DVF, resales only, data up to 31 Dec 2025. Listings: ParuVendu, as of 20 Nov 2026").
- **Main area:** title naming the commune, a one-line subtitle saying what the figures cover and which dates, a row of four figure cards, then panels (white, rounded cards) with charts and tables.
- **Warnings:** the amber "Live does not mean still for sale" banner sits under the title on every page that uses listings; the amber "Low sample" tag sits next to any figure below 30 sales or listings.

## The five views

**1. Sold prices.** Filters: commune, property type, from year / to year, trend by year or quarter, the window of the key figures. Cards: median per m², typical range (25th to 75th percentile), number of sales, change on the previous year (and since the first year). A navy line chart of the yearly median with the typical range as a light band, a "sales per year" table beside it, and a bar chart comparing the twelve communes (selected commune in navy, the others in grey).

**2. Asking prices.** Filters: commune, property type, rooms (T1 to T5+), energy rating (DPE, A to G), and "area within Toulon" shown greyed out as "not available yet". One card per property type with the median asking price per m² in terracotta, a range bar and three small figures (with a surface, with a price drop, sample size). Two monthly charts, "live listings" and "median asking price", marked "collecting since 20 Nov 2026": they show one point at launch and fill as the scraper runs. Small panels on price drops (none yet) and on what is not counted.

**3. Asking versus sold.** Filters: commune, property type, sold-price window. Cards: asking above sold (+15.2 % for Toulon apartments), the two medians, and the time between the two data sets (about 11 months). A row per type with a percentage column, then the sold median (navy circle) and the asking median (terracotta square) on one scale. A monthly chart: sold months through Dec 2025, a shaded "no sold data yet for 2026" zone, and the asking months from Nov 2026; the monthly gap appears only for months with both. A panel explains why the gap is not a negotiation margin.

**4. Check a price.** A form (commune, type, surface, price) with an "I am buying / I am selling" switch.
- *Buying:* cards "advertised at", "the market prices it at" (sold range for that surface, typical sale), "advertised vs typical sale". A two-bar chart (sold and asking ranges, with the price marked) and a "Total price / Per m²" switch, total by default. A panel "A range from our data to anchor your offer", worded as data, not advice.
- *Selling:* cards "you can expect roughly" (sold range for that surface), "most likely around" (typical sale), "your hoped-for price". The same two-bar chart, the asking side labelled "your competition", and a "Why this range" list that names the sales behind the figures and what the data cannot know (floor, condition, view, exact location).

**5. Opportunities.** Filters: type, commune, surface from / to, order. A listings table ordered by how far each price per m² is below the sold median for its commune and type, the gap in a neutral grey tag (no red or green), with the number of listings ranked and of listings without a surface. No AI column yet; it is planned as an extra column later.

## Decisions taken while designing
- **Warmer look, same design system** (Louis: "warmer and more user friendly", not a new system). Navy, terracotta, amber and Inter are unchanged; only the neutrals moved to warm tones, with rounder cards and page icons (`design-system.md`, "Warm neutrals").
- **Totals as well as per m²** on "Check a price": totals are the per-m² figures multiplied by the surface, so they add no new statistics.
- **A data range, never a recommendation:** the offer and selling ranges are the middle half of comparable sales; the wording always says it is a range from data, not advice.
- **Monthly listing charts are designed now** although only one month of data exists: they fill as the scraper runs (Louis: "good things take time").
- **The monthly asking-versus-sold gap shows only months with both figures:** today none, because sold data ends in Dec 2025 and listings start in Nov 2026.
- **Each screen's height fits its content,** so short pages do not look empty.

## Left for later (see `parking-lot.md`)
- A French/English switch (a later task, 4.2.9).
- Fresher sold data: checking for the October 2026 DVF release (4.2.10).
- The area within Toulon, on both sides (research).
- DPE applies to listings only: sold data has no energy rating.
