# Dashboard structure (task 4.2.1, agreed 22 Nov 2026, amended 1 Dec 2026)

What the dashboard is for, the questions it answers, and the pages that follow. This is the brief for the design system (4.2.2) and for Claude Design (4.2.3). Technology: Streamlit (see `decisions.md`, "Dashboard, step 4.2").

**Amendment, 6 Dec 2026.** The public deploy removed view 5, Opportunities (Notion lists the listings better, and a public page should not republish ParuVendu listings): four views remain. See `decisions.md`, "Public dashboard hosting".

**Amendment, 1 Dec 2026.** Louis's brainstorming notes added five use cases and so two more views (4. Check a price, 5. Opportunities). The first three pages are unchanged. The AI score is left for later (Phase 5). The "negotiation margin" is not measured: the dashboard shows the gap between typical asking and typical sold prices, labelled "asking above sold". All five views are designed together in 4.2.3; they are built in stages (see "Build order").

## Who it serves
- **A home buyer** (Louis): is this price fair, and how much can I negotiate?
- **An investor** (Louis again, and the portfolio audience): where is the market going, where is it cheap, and how far can I trust a figure?

## Questions and the views that answer them

| Question | Page |
|---|---|
| What do homes like this sell for in this commune (apartments and houses apart)? | 1. Sold prices |
| Is the market rising, flat or falling, and since when? | 1. Sold prices |
| Which communes are cheaper per m2 than their neighbours? | 1. Sold prices (commune comparison) |
| What are sellers asking now, and how many listings are there? | 2. Asking prices |
| Are sellers cutting their prices? | 2. Asking prices (empty until real price changes exist) |
| Is a listing price fair compared with recent sales? How much do sellers ask above what sells? | 3. Asking versus sold |
| Can I trust this figure, or is it based on a few sales? | the low-sample warning, on every page |
| What are the best opportunities on the market right now? | 5. Opportunities |
| I found an apartment (maybe not on ParuVendu): is it a good deal compared with sold prices and listings? | 4. Check a price |
| I own an apartment: what range can I expect in the current market? | 4. Check a price |
| What is the usual gap between asking and sold prices in Toulon? | 3. Asking versus sold (the gap, not a true negotiation margin) |

## The three pages

**1. Sold prices** (DVF; functions `price_trend` and `comparable_stats`)
- The user picks a commune and a property type (apartment or house).
- Yearly trend of the median price per m2, with the sale count per year.
- Latest 12 months: median, the quarter-range (25th to 75th percentile) and the number of sales.
- A comparison of the twelve communes for one property type.
- The low-sample warning appears on every figure and chart point it applies to.

**2. Asking prices** (ParuVendu; function `listing_stats`)
- For each commune and property type: live listings, median asking price per m2, quarter-range, listings with a price drop and number of drops.
- Also shown: how many live listings are left out of the statistics (other types, unmatched) and when the data was last refreshed.
- The "live is not certain to be for sale" warning is always visible, together with the low-sample warning.

**3. Asking versus sold** (both sets of functions)
- For each commune and property type: median asking price per m2 next to the median sold price per m2, and the gap in percent.
- Only where both exist; otherwise "no data", never a blank guess.
- Both warnings apply: a gap is flagged if either side is low-sample.
- First impression today (not a conclusion): Toulon apartments about 3,102 asked against 2,692 sold, about 15 percent above.
- Expected to be the most valuable page.

**4. Check a price** (added 1 Dec 2026; sold and asking statistics, plus a small new function)
- A form: commune, property type, surface and price (to buy, or the price hoped for when selling).
- Returns the price per m2 and where it falls against the sold prices of the last 12 months (below the lower quarter, inside the typical range, above the upper quarter) and against the live listings of the same commune and type.
- Selling mode gives a range ("what can I expect?"), never a single valuation: there is no address, floor, condition or view in the data.
- Both warnings apply. Works for a property that is not on ParuVendu, since the user types the figures.

**5. Opportunities** (added 1 Dec 2026; a list of individual listings, needs new functions)
- A table of the live listings, like a listings site, with filters: property type, commune and size (surface band).
- Each row carries a plain, rule-based marker: how far its price per m2 is below or above the sold median for its commune and type. No AI score for now (Phase 5); the AI score can be added as a column later.
- Sorted by that gap, so the best-looking deals come first, with the "live is not certain to be for sale" banner always visible.
- Needs a new function that returns individual listings paired with the sold comparables, and a size filter (the sold-price functions do not filter by size today).

## The two warnings (always visible)
1. **Low sample:** fewer than 30 sales or listings with a surface; the figure is shown, never hidden, but marked.
2. **Live is not certain to be for sale:** only about 140 Toulon results are reachable and the list shifts between runs, so a listing can disappear from our view without being sold, and "live" only means "not marked gone".

## Limits known before design
- **Asking prices are almost all Toulon** (138 of 143 listings, plus 1 in Le Revest). Pages 2 and 3 are really about Toulon today; other communes show "no data". More communes need more scraping (a separate task).
- **Sold data ends on 31 Dec 2025**, and the "latest 12 months" window is anchored there, not on today. The page must say which dates it covers.
- **The gap is not a negotiation margin.** A true margin needs one property's asking price and its sale price, and the two data sets cannot be matched (sold data has no address, listings have no "sold" status, and "gone" is not "sold"). The dashboard shows the gap between typical asking and typical sold prices, which also contains about a year of price movement (sold data ends in Dec 2025, listings are from Nov 2026) and a different mix of properties. It is always labelled "asking above sold", never "negotiation margin".
- **Opportunities rest on a sample.** About 140 Toulon listings are reachable, filters go down to the commune (no neighbourhood), and nothing is known about condition: price per m2 only.
- **No AI score yet.** Judging a listing with AI is Phase 5 and the Notion workflow (Phase 6); the opportunities view uses a plain rule until then.
- **No price drops recorded yet**, so that part shows zero until real changes exist.
- **New-build is not covered** (no usable surface since 2019). A yearly count of new-build sales is a possible extra, not part of V1.
- **Only two property types** (apartment, house); buildings, parking and other types are counted but not priced.

## Build order
Design all five views together (4.2.3), then build pages 1 to 3 (4.2.5), then "Check a price" (4.2.7), then "Opportunities" (4.2.8). Each of the last two includes its own tested function in the analysis package, never a query written inside the dashboard.

## Out of scope for V1
The AI score (Phase 5), a map, new-build prices, building-level analysis (4.1.4), scheduling, and any writing to the database. The dashboard only reads.
