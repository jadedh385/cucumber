# Web shop and live-stock landing page: what the code supports

**Date:** 2026-12-25 · **Status:** exploration only. No code, tracker or plan changed. · **For:** Owner, as input to [U5.7](../roadmap/units/u5.7-spec.md) Q1 and Q2 (D-29 order hub, D-33 price)
**Asked as:** a customer-facing shop and a public landing page with live stock; customers browse, reserve, buy and pay; our team ships.
**Builds on:** [sales-integration-readiness.md](sales-integration-readiness.md) (2026-11-12), [shopify-research.md](shopify-research.md), [shopify-decisions.md](shopify-decisions.md), [sales-platform-compatibility.md](sales-platform-compatibility.md). This note adds what has been built since the readiness assessment and a recommendation.

## Answer in short

Cucumber can supply the **stock** part of a shop today. It cannot supply the **money, customer and public-website** parts, and that is by design: principle 2 (no money in the app), D-04 (no customers in Cucumber) and ADR 0001 (no public address, no API).

Since the readiness assessment, `sale` events (U1.4a) and the availability calculation (U5.2) are built. Reservations (U5.7) are at G0, waiting on Owner answers Q1–Q12.

**Recommendation:** use Shopify for browsing, checkout, payment and order emails. Keep Cucumber as the only place stock is counted. Do not build a shop inside Cucumber.

## Owner questions from the request

| Question | Answer | Source |
|---|---|---|
| Payment provider | **Open.** Nothing contracted, no payment code. Considered: PayPal, bank transfer, Wise, Revolut. Shopify Payments is not offered to a Thai entity. | [shopify-research.md §0, §3](shopify-research.md) |
| Scale | **Partly.** About 300 plants, about 1,000 open batches, about 10 staff. Orders: up to 100 a month at first, 250–300 a month within about 24 months. **Open:** sellable SKU count and shoppers at once. | [shopify-research.md §0](shopify-research.md) |
| Stock by location or single count | **By location.** Each batch has one location (Lab or Nursery) and one stage. But `sellable()` adds up all locations; a location filter is planned (item I2). | [availability.py:129-136](../../cucumber/batches/availability.py#L129-L136), [shopify-roadmap-plan.md I2](shopify-roadmap-plan.md) |
| Reservation window | **Open, and new.** U5.7 reservations last until packed or cancelled. A time limit on a shopper's hold has not been discussed. | [u5.7-spec.md](../roadmap/units/u5.7-spec.md) |

## 1. Inventory

**Exists**
- Stock comes only from the `events` table ([events/models.py:263](../../cucumber/events/models.py#L263)). `live_count` is worked out from events ([events/projection.py:75](../../cucumber/events/projection.py#L75)), never typed.
- Every write goes through `save_operation` ([events/services.py:132](../../cucumber/events/services.py#L132)): batch locks ([events/writing.py:34](../../cucumber/events/writing.py#L34)), never below zero, and a database check as backstop. This is the protection against selling the same plant twice.
- "What can be sold" is answered in one place, [batches/availability.py](../../cucumber/batches/availability.py) (D-34). `sellable()` needs no login and returns only plant, selling unit and units available. `sellable_detail()` is the staff version. Nothing is stored, so the answer reflects the last event.
- `sale` is its own event with a channel (`SALE_CHANNELS`) and an order ID, no price ([references/fixed.py:32](../../cucumber/references/fixed.py#L32)).

**Gaps**
- Only one selling unit exists (a single plant). Bags, flasks and cuttings are decided (D-23) but not built.
- Nothing stops the same sale being recorded twice. U5.7 AC11 adds the guard.
- No location filter on `sellable()`.
- No shop fields (title, description, image, published flag).

**Option:** Cucumber stays the only counter; every channel reads `sellable()`. Trade-off: one rule, but every channel depends on Cucumber being up.

## 2. Browsing and landing page

**Exists:** no public page. Login is required everywhere except the login page and `/health/` ([accounts/middleware.py:95](../../cucumber/accounts/middleware.py#L95)). Cloudflare Access bypasses only `/health/` ([cloudflare-access.md:59](../runbooks/cloudflare-access.md#L59)). Production is one Mac behind a tunnel ([deploy/compose.server.yaml:124](../../deploy/compose.server.yaml#L124)).

| Option | How | Trade-off |
|---|---|---|
| A. Published snapshot | A scheduled job calls `sellable()` and publishes a static page or file to a CDN. | Mac stays off the public internet. Numbers a few minutes old. Needs a job runner (D-30, open). |
| B. Narrow public read route | One cached read-only endpoint through a new Access bypass. | Truly live, but public traffic lands on the Mac holding the lab records, which the ADR calls tight. Needs rate limiting. |
| C. Platform storefront | Shopify (or similar) shows the stock Cucumber sends. | No public surface on Cucumber. Product content lives in the platform. |

## 3. Reservation

**Exists:** the U5.7 spec (G0): an append-only reservation ledger keyed by (channel, order ID, plant); available = max(0, sellable − open reservations), computed only inside `availability.py` (AC5, AC8); packing a `sale` releases the reservation by itself (AC3); a plant lock stops two people taking the last plants; no customer data, no price.

**A web shop adds an end time on each hold.** *Assumption:* expiry can be decided when stock is read (a hold past its end time counts as zero). That fits the "nothing stored" design, so the number is right even if no job runs. A job could write release rows later for tidiness.

| Option | Trade-off |
|---|---|
| Hold at checkout start, short window (for example 15 minutes) | Few dead holds, simple rule. A shopper can lose an item while browsing. |
| Hold when added to cart, longer window | Kinder to shoppers; people who never buy lock up scarce stock. |
| No hold; recheck stock when payment arrives | Simplest. Two buyers of the last plant means one refund. |

With Shopify, the platform takes stock off sale when an order is placed and Cucumber holds it as a reservation until packing, so a timed hold may not be needed. *Assumption:* Shopify standard plans have no cart hold of their own.

## 4. Checkout and payment

**Exists:** nothing. No payment code, provider or webhook in `cucumber/`; no HTTP client in [pyproject.toml](../../pyproject.toml).

Payment logic should not sit in Cucumber (principle 2; it would also need the public webhook route ADR 0001 avoids). It belongs in the shop or on the platform.

| Option | Trade-off |
|---|---|
| Shopify checkout with a Thai third-party provider, plus manual PromptPay or bank transfer | Least to build. Shopify adds 0.6–2% on outside providers; manual methods have no Shopify fee but staff check each payment. |
| Provider-hosted payment page from our own shop (Opn, 2C2P, PayPal; Stripe in Thailand is an **assumption, not checked**) | Own checkout; card data never reaches us. Must build signed webhooks and repeat-call protection. |
| Card entry in our own pages | Not worth it: full card-security duties at 100–300 orders a month. |

## 5. Order and shipping data

**Exists:** no order record. The `sale` event's channel and order ID are the only link. Readiness gaps: duplicate sales (G11), cancel and refund (G12), customers (G13), batch-picking rule (G15).

| Data | Belongs to |
|---|---|
| Order: ID, channel, status (awaiting payment, paid, packed, shipped, cancelled, refunded) | Shop or platform |
| Order lines: plant ID + selling unit, quantity, price at order time | Shop or platform (link by plant ID + selling unit, not SKU text, D-23) |
| Customer, address, consent (Thai PDPA) | Shop or platform (D-04) |
| Payment: provider reference, amount, currency, status | Shop or platform |
| Shipment: carrier, tracking number, ship date | Shop or platform |
| Which batch each line came from | **Cucumber**, as `sale` events (lot traceability) |
| The hold | **Cucumber**, the reservation record |

**Option:** keep only (channel, order ID) plus `sale` events in Cucumber. Trade-off: small privacy scope, but staff use two screens per order unless the shop's packing screen calls Cucumber.

## 6. Build versus buy

| Path | Trade-off |
|---|---|
| 1. Hosted platform (Shopify), Cucumber supplies stock | The existing plan. Least to build; platform fees. |
| 2. Separate shop service calling Cucumber | Own checkout and look; Cucumber stays free of money and customers. A second app to host and secure, and not for the Mac ([shopify-decisions §10](shopify-decisions.md)). |
| 3. Inside Cucumber | One codebase, but reverses principle 2, D-04 and ADR 0001, and puts public traffic on the lab Mac. Hard to remove. |

**Seams that keep the shop replaceable** (paths 1 and 2 use the same contract, so swapping the caller leaves Cucumber unchanged):

1. **Read stock:** `sellable(plant_ids, unit)` ([availability.py:177](../../cucumber/batches/availability.py#L177)). Exists.
2. **Hold and release:** U5.7 reservation calls keyed by (channel, order ID); channel is a list entry, no platform named (AC15). Specified.
3. **Packing:** a `sale` event through `save_operation`, with the duplicate guard (AC11). Event exists; guard specified.
4. **Catalogue identity:** plant ID + selling unit (D-23) plus a map from (channel, external ID) to plant and unit (gap G3). Not built.
5. **Caller identity:** one service account per integration and its own `entered_via` value (D-31, open). Today services expect a staff user ([events/services.py:132](../../cucumber/events/services.py#L132)).
6. **How calls arrive:** an API layer (ADR 0001 names Django Ninja) or a polling job (D-30). Not built.
7. **Money and customers** (orders, payments, customers, prices, tracking) stay behind the shop or platform, so dropping a shop leaves no Cucumber data to move.

## Recommendation

Shopify for the shop, Cucumber as the only stock counter.

1. Finish U5.7 as specified. Answer Q1 with **a** (Zoho holds orders; Cucumber keeps only channel and order ID). Include AC11.
2. Decide background jobs (D-30); a Postgres-backed queue adds no service.
3. Decide integration identity (D-31): one service account for Shopify.
4. Build the Shopify connection by **polling**: Cucumber asks Shopify for new orders every few minutes and sends stock out. Nothing calls into Cucumber. Each push applies only if Shopify's number is unchanged since it was read (`changeFromQuantity`), so an order placed in between cannot be oversold.
5. Before go-live, decide whether the Mac is reliable enough once orders depend on it ([shopify-decisions §10](shopify-decisions.md)).
6. Payments: Shopify checkout with one Thai provider for cards and PromptPay, plus manual PromptPay or bank transfer. Confirm the providers on the store's Payments page and get rates in writing.

Reconsider building our own only if Shopify's monthly cost outgrows running our own, or we need a checkout Shopify cannot offer.

## Open questions

1. Payment provider, and whether the business has an entity in a Shopify Payments country (research Q5).
2. Sellable SKU count and shoppers at once.
3. Hold window for web shoppers, and whether it starts at cart or checkout.
4. Shopify, own shop service, or inside Cucumber? This changes U5.7 Q1 (D-29); the current recommendation assumes no web shop.
5. Price owner (D-33, U5.7 Q2).
6. Should online stock count only the Nursery (research assumption A3)?
7. Keep the shop on the Mac or move it to a server?
8. Customer data stays out of Cucumber only if the shop or platform holds it (D-04).

## How this was checked

Graph queries (`graphify query`, `explain`) for stock, availability, sales and public access, then reads of the files cited, with line numbers from the working tree on 2026-12-25. Not checked: payment provider fees, Stripe availability in Thailand, whether Shopify Shipping works in Thailand, and Shopify plan prices (taken from shopify-research.md, dated 2026-10-22).
