# Sales-platform readiness — what the code can take today

**Date:** 2026-11-12 · **Status:** assessment only, no code changed; findings carried into [D-29 to D-31, D-33, D-34](../roadmap/decisions.md), [U5.2 and U5.7](../roadmap/phase-5-analytics.md) and the [U1.4a design §13](../roadmap/units/u1.4a-design.md) on 2026-11-12 · **For:** Owner
**Asked as:** "U1.4" in the request. That number is already the roadmap's *Events & live counts* unit, so this file is named by topic.
**Scope (Owner, 2026-11-12):** all boundaries; no payment, shipping or ERP choice is decided; every platform is a black box; an in-house storefront is as likely as Shopify.
**Builds on:** [shopify-research.md](shopify-research.md), [shopify-decisions.md](shopify-decisions.md), [shopify-roadmap-plan.md](shopify-roadmap-plan.md), [decisions.md](../roadmap/decisions.md). Those say what *should* be built. This file says what the code *is*.

## Answer in short

**Cucumber is a good stock ledger and a poor sales back end, today.** Its inventory side is sound for a connector: stock comes only from events, every write goes through a service, the database refuses bad data, and every change is audited. Everything a sales channel touches on top of that does not exist: no availability number, no `sale` event, no reservations, no orders, no machine login, no inbound endpoint, no outbound job. That is mostly deliberate (principles 2 and 6, D-04) and the gaps are already on the roadmap as D-20, D-28, D-29, D-30, D-31 and U5.2/U5.7. Nothing built so far *blocks* a connector or a storefront; four things built so far will need care (section 5).

Nothing is platform-specific. No Shopify, Stripe or other vendor name appears in `cucumber/`. The only external system the code knows is Zoho Books, and only as a stored reference.

## 1. Verdicts

| # | Boundary | Verdict | One-line reason |
|---|---|---|---|
| B1 | Catalog (what exists to sell) | **Partially ready** | Stable plant and SKU identity; no sellable product, selling unit or external ID |
| B2 | Pricing | **Not ready** (by design) | No price anywhere; no owner decided |
| B3 | Inventory and availability | **Partially ready** | Stock ledger is strong; availability, reservations and `sale` do not exist |
| B4 | Orders | **Not ready** | No order record; the `sale` event is specified, not built; order hub open |
| B5 | Customers | **Not ready** (by design) | D-04 keeps customers out; a storefront would need a decision |
| B6 | Payments | **Not ready** (nothing exists) | No code, no boundary; principle 2 keeps money out |
| B7 | Fulfillment | **Not ready** | No pick, pack, ship or tracking; the pick-a-batch step is unbuilt |
| B8 | Accounting (Zoho Books) | **Partially ready** | Reference fields and a read-only mirror pattern; no sync code |
| X1 | Inbound entry points | **Not ready** | No webhook or API route; every route needs login, CSRF and a role |
| X2 | Outbound sync | **Not ready** | No job runner, outbox, HTTP client or change hook |
| X3 | Machine identity | **Partially ready** | System actor exists in the audit layer; services need a human `User` |
| X4 | Reuse by an in-house storefront | **Partially ready** | Services are clean and HTTP-free; they assume staff users and no read model exists |

"Ready" appears nowhere. The closest is the write side of B3.

## 2. Boundary by boundary

### B1 Catalog — Partially ready

**Where it is defined**
- `Plant` ([plants/models.py:64-152](../../cucumber/plants/models.py#L64-L152)): `full_name`, `genus`, `status`, a nullable `sku`, `min_saleable_qty` ([:86](../../cucumber/plants/models.py#L86)).
- `Sku` ([plants/models.py:155-190](../../cucumber/plants/models.py#L155-L190)): insert-only register, so an SKU is never issued twice. Issued by `issue_next_sku` ([ids/issuing.py:31](../../cucumber/ids/issuing.py#L31)); a Portfolio plant must have one (`plant_portfolio_needs_sku`, [plants/models.py:112-118](../../cucumber/plants/models.py#L112-L118)).
- Services: `register_plant` ([plants/services.py:255](../../cucumber/plants/services.py#L255)), `correct_plant` ([:335](../../cucumber/plants/services.py#L335)). Read helpers: [plants/search.py](../../cucumber/plants/search.py), `former_skus` ([plants/services.py:371](../../cucumber/plants/services.py#L371)).

**Coupling.** None to a vendor. Identity is clean: the SKU is a stable, never-reused key that a connector can map to. Principle 3 (a plant is not an SKU) is enforced by constraint, so "what is sellable" is already separate from "what we hold".

**Gaps**
- G1. No sellable-product entity. A plant is a botanical record. "A bag of 5", "a flask", "1 g packet" (D-23, [decisions.md:46](../roadmap/decisions.md)) is decided but not modelled. The only trace is `min_saleable_qty` on the plant.
- G2. No storefront fields: no title, description, image, category, or published flag. Not needed by Cucumber's own pages.
- G3. No place for an external ID (channel + listing ID → plant, pack size). Shopify-S2 in [shopify-roadmap-plan.md](shopify-roadmap-plan.md).
- G4. No read-only catalog service. Listing code lives in page helpers ([plants/pages.py](../../cucumber/plants/pages.py), [plants/search.py](../../cucumber/plants/search.py)), not in a function a connector can call.

### B2 Pricing — Not ready (by design)

- No price field in any model (searched `cucumber/` for price, currency, cost: only the refusal text for `min_saleable_qty`).
- Principle 2, "no money in the app", is in [roadmap/README.md:28-37](../roadmap/README.md#L28-L37) and kept by the schema.
- Gap G5: no decision on who owns the selling price (platform, Zoho, or Cucumber). Shopify-S10 lists it as open. A storefront would force the same decision. Principle 2 is the part that would have to change if Cucumber owned price.

### B3 Inventory and availability — Partially ready

**Strong: the write side**
- `Batch.live_count` ([batches/models.py:71](../../cucumber/batches/models.py#L71)) and `count_unit` ([:61](../../cucumber/batches/models.py#L61)) are a projection of events, never typed. The calculation is `project()` ([events/projection.py:75](../../cucumber/events/projection.py#L75)); `check_projections` compares stored and recalculated.
- One entry point for writes: `save_operation` ([events/services.py:132-150](../../cucumber/events/services.py#L132-L150)), with batch locking (`lock_batches`, [events/writing.py:34](../../cucumber/events/writing.py#L34)), a never-below-zero rule ([events/services.py:250-272](../../cucumber/events/services.py#L250-L272)) and a database check as backstop (`event_qty_not_negative`, [events/models.py:132-135](../../cucumber/events/models.py#L132-L135)).
- Two systems writing at once is already handled: locks and the resend guard. This is what an oversell defence needs.
- Corrections go through `void` ([events/services.py:479](../../cucumber/events/services.py#L479)) and `correct` ([:587](../../cucumber/events/services.py#L587)); nothing is edited.

**Missing: everything a channel reads**
- G6. **No availability calculation.** Searched `cucumber/` for available, sellable, reserved, stock: no hit outside `min_saleable_qty`. This is U5.2, not started ([phase-5-analytics.md:22-36](../roadmap/phase-5-analytics.md#L22-L36)). A connector has no number to push.
- G7. **No `sale` action.** `Action` has 14 values and none is `sale` ([references/fixed.py:14-30](../../cucumber/references/fixed.py#L14-L30)); `ACTION_ROWS` has no row for it ([events/permissions.py:24-37](../../cucumber/events/permissions.py#L24-L37)). It is specified (D-28; [u1.4-spec.md AC8-AC9](../roadmap/units/u1.4-spec.md)) and is the roadmap's own U1.4a/b. Until then a sale can only be `out`, which cannot be told from a gift or a discard.
- G8. **No reservations.** D-20 is decided on paper; U5.7 is the unit ([phase-5-analytics.md:72-85](../roadmap/phase-5-analytics.md#L72-L85)). A pre-order today can only be a batch split.
- G9. **Grain mismatch.** Stock is per batch, in `plant`, `vessel`, `mg` or `seed` units ([references/fixed.py:33-40](../../cucumber/references/fixed.py#L33-L40)). A channel wants one number per sellable item. Somebody must define the conversion and which stages and locations count (the open U5.2 G0 question, and D-23).
- G10. No channel or order-reference column on `events` ([events/models.py:233-290](../../cucumber/events/models.py#L233-L290)); U1.4a adds them for `sale` only.

### B4 Orders — Not ready

- No order model, no order service, no order screen anywhere in `cucumber/`.
- D-04: "No customers in Cucumber" ([decisions.md:17](../roadmap/decisions.md)). D-29, which system is the order hub, is Open ([decisions.md:59](../roadmap/decisions.md)).
- Useful piece already there: `Operation.id`, a client-supplied UUID that makes a resent save a no-op ([events/models.py:43-59](../../cucumber/events/models.py#L43-L59), [events/services.py:153-169](../../cucumber/events/services.py#L153-L169)). That is the idempotency a webhook retry needs, with one catch: a resend is answered only to the account that first saved it ([events/permissions.py:106-115](../../cucumber/events/permissions.py#L106-L115)), so a connector must always act as the same account.
- G11. "The same external order cannot be recorded twice" has no home. The only uniqueness is the form's own UUID; nothing keys on (channel, order ID). Needed for both options.
- G12. Cancel, edit and refund have no model. Cucumber can void an event, but nothing links a void to an order change.

### B5 Customers — Not ready (by design)

- None stored. `Vendor` is a seller list copied from Zoho ([references/models.py:196-208](../../cucumber/references/models.py#L196-L208)).
- `accounts` holds staff, not shoppers; roles are the four staff roles ([accounts/permissions.py:25-32](../../cucumber/accounts/permissions.py#L25-L32)). A PDPA deactivate path exists for staff only (`PDPA_REQUEST`, [core/audit.py:66](../../cucumber/core/audit.py#L66)).
- G13. A Shopify connector can keep D-04 intact by not copying customers. An in-house storefront cannot: it needs accounts, addresses and consent somewhere. That is a new decision, and a PDPA one.

### B6 Payments — Not ready (nothing exists)

- No payment code, provider name or webhook handler anywhere in `cucumber/`.
- Not a problem for Shopify (the platform takes payment) or for Cucumber (principle 2). It is the biggest piece of an in-house storefront and lives wholly outside Cucumber's current code.
- G14. If Cucumber stays money-free, a self-built shop needs its own payment-and-order service; Cucumber would only receive "sale of N units of SKU" from it.

### B7 Fulfillment — Not ready

- No pick list, pack step, shipment or tracking. The roadmap puts "packing picks the batch, writes the `sale` event, releases the reservation" in U5.7 ([phase-5-analytics.md:72-80](../roadmap/phase-5-analytics.md#L72-L80)); not built.
- Labels exist for batches ([plants/lifecycle.py](../../cucumber/plants/lifecycle.py), [ids/formats.py](../../cucumber/ids/formats.py)) but nothing for orders.
- G15. Which batch an order draws from (oldest first? by location?) has no rule. It matters for lot traceability, which is the reason for batch tracking.

### B8 Accounting (Zoho Books) — Partially ready

- `Plant.zoho_ref` ([plants/models.py:85](../../cucumber/plants/models.py#L85)), `Vendor.zoho_contact_id` ([references/models.py:196-208](../../cucumber/references/models.py#L196-L208)), and a "Zoho link missing" list ([plants/services.py:48](../../cucumber/plants/services.py#L48)).
- The sync that fills `vendors` is U3.2 and does not exist. There is no HTTP client in the dependencies ([pyproject.toml](../../pyproject.toml): Django, waffle, gunicorn, psycopg) and no call to any outside service in `cucumber/`.
- Why it counts as a start: the pattern is the template for any connector. A one-way mirror table with `synced_at`, audited like the rest (`vendors` in `AUDITED`, [core/audit.py:207-221](../../cucumber/core/audit.py#L207-L221)), and staff cannot edit it.
- G16. How online sales reach Zoho (Shopify-S10) is undecided, and an in-house shop would have to produce invoices itself.

## 3. Cross-cutting

### X1 Inbound entry points — Not ready

- [urls.py:20-96](../../cucumber/urls.py#L20-L96) lists only human pages plus `/health/`. No `/api/`, no webhook route. ADR 0001 says "API: None for now" ([adr/0001-stack-selection.md:21](../roadmap/adr/0001-stack-selection.md#L21)) and plans one later on the services layer (:139-144).
- Every route is guarded for people: login ([accounts/middleware.py:91-111](../../cucumber/accounts/middleware.py#L91-L111)), CSRF ([settings.py:123](../../cucumber/settings.py#L123)), a matrix role, and a view with no role is refused ([accounts/middleware.py:140-168](../../cucumber/accounts/middleware.py#L140-L168)). Good default; a webhook needs a deliberate exemption.
- Searched for `csrf_exempt`, `hmac`, signature checks: none.
- Not platform-specific, because there is nothing.
- G17. Needed for either option: a signed-request check, a route outside the login and CSRF layers, an actor, and a replay guard.

### X2 Outbound sync — Not ready

- No job runner (D-30 Open, [decisions.md:60](../roadmap/decisions.md)); `compose.yaml` runs the database, the app and the tunnel only.
- No hook on event writes: no `post_save`, no signal, no outbox (searched). The one place all stock changes pass is `refresh` ([events/writing.py:114-135](../../cucumber/events/writing.py#L114-L135)), which is where a "stock changed" mark would go, in the same transaction.
- G18. No HTTP client, retry, rate-limit or credential store for a third party. Secrets are environment values ([deploy/secrets.env.example](../../deploy/secrets.env.example)); there is no rotation story.

### X3 Machine identity — Partially ready

- `SystemActor` and the System account exist ([core/audit.py:70-82](../../cucumber/core/audit.py#L70-L82)); `audited()` accepts it ([:141](../../cucumber/core/audit.py#L141)).
- But `save_operation` takes a `User` ([events/services.py:132-137](../../cucumber/events/services.py#L132-L137)), and `check_actions` / `require` check a staff role ([events/permissions.py:43-50](../../cucumber/events/permissions.py#L43-L50), [accounts/permissions.py:270-277](../../cucumber/accounts/permissions.py#L270-L277)).
- `entered_via` allows only `form` and `assistant` ([events/models.py:62-65](../../cucumber/events/models.py#L62-L65), check at :128-131).
- G19. D-31 Open: a connector or a storefront needs a named actor, an `entered_via` value, and a rule on whether its writes join the review queue. Per-platform accounts would give a clearer audit trail than one shared System account.

### X4 Reuse by a self-built storefront — Partially ready

**Strengths**
- Views are thin and call services ([batches/views.py:1-8](../../cucumber/batches/views.py#L1-L8); layering in [adr/0001:112-118](../roadmap/adr/0001-stack-selection.md)). Services return values or raise `Refused` with a rule name ([core/refusals.py:285-330](../../cucumber/core/refusals.py#L285-L330)); they do not touch HTTP. A second front end could call them.
- The rules live in the database as well (check constraints and triggers: [events/models.py:100-137](../../cucumber/events/models.py#L100-L137), [core/db_rules.py](../../cucumber/core/db_rules.py)). A second writer cannot break stock even if it forgets a check.
- Audit is a database trigger ([core/audit.py:1-8](../../cucumber/core/audit.py#L1-L8)), so every writer is recorded.

**Gaps**
- G20. No read services. Stock and plant lookups sit in page and search helpers, and no function says "what can be sold of this SKU".
- G21. Services assume a staff `User` with a role (see X3). A shopper is not one.
- G22. No API layer. ADR 0001 defers it ([adr/0001:350](../roadmap/adr/0001-stack-selection.md)); Django Ninja is the named choice.
- G23. Hosting: production is one Mac behind a Cloudflare tunnel ([deploy/compose.server.yaml:124](../../deploy/compose.server.yaml#L124)); the ADR sizes it as tight ([adr/0001:254](../roadmap/adr/0001-stack-selection.md)). Public shop traffic on the same box as the lab ledger is a risk; [shopify-decisions.md §10](shopify-decisions.md) already flags it.
- Duplication risk: low, *if* new sales code calls `save_operation` and the future availability service. High if the storefront computes its own availability.

## 4. What blocks each path

### (a) A Shopify connector, or any hosted platform

Blocking, in build order:
1. G6 availability calculation (U5.2), with G9 (what counts as sellable, per D-23).
2. G7 the `sale` action (roadmap U1.4a/b) and G10 channel and order reference.
3. G8 reservations (U5.7) and the decision on who owns orders, D-29.
4. G19 machine actor and `entered_via` value (D-31).
5. G17 inbound route with signature check and replay guard; G11 uniqueness on (channel, order ID).
6. G18 outbound job: runner (D-30), HTTP client, credential handling, retry.
7. G3 listing map (channel, external ID → plant, pack size) and the mismatch check.
8. G5 / G16 price owner and how online sales reach Zoho.

Not blocking: B5 customers (stay out, D-04), B6 payments (platform's job), G2 storefront fields.

### (b) An in-house storefront

Blocking, in addition to items 1-4 above:
1. G20 read services and G22 an API (or the storefront imports the services directly, which couples it to this app's deployment).
2. G21 a non-staff caller identity.
3. G1 / G2 a sellable-product record with storefront fields, which means revisiting principle 3's separation.
4. G13 customers, addresses, consent (a reversal of D-04 or a separate system), and G14 payments.
5. G15 batch-picking rule and G7 fulfilment screens.
6. G23 hosting separate from the lab ledger.
7. G5 price: someone owns it.

Items 1-4 of path (a) are shared. Both options need the same sale, availability and reservation core, so building that first is the choice that does not depend on the platform decision.

## 5. Built-so-far items to watch (not blockers)

- **W1. Actions list is fixed in code.** Adding `sale` changes a database check and needs a migration with its own G0 ([references/fixed.py:1-10](../../cucumber/references/fixed.py#L1-L10)). Already planned in U1.4a.
- **W2. Entry window.** Events may be dated at most 7 Bangkok days back ([core/dates.py:14](../../cucumber/core/dates.py#L14)). A platform that delivers an order late (outage, retry) will be refused. Decide whether integration writes use a different rule, with D-31.
- **W3. Resend guard is per account** ([events/permissions.py:106-115](../../cucumber/events/permissions.py#L106-L115)). Fine for one connector account, wrong if several workers share a retry key.
- **W4. Orders as batch splits.** Phase 1 allows "split a batch per pre-order" (D-20 background). Any pre-order handled that way before U5.7 will need converting.

## 6. What to decide now

These are cheap to settle now and costly after sales data exists. None needs code first.

1. **Sellable unit and what counts as stock (D-23 → U5.2 G0).** Decides the conversion from batch units to sellable counts. Both paths need it.
2. **The sale event's fields (U1.4a, in progress).** Keep channel and order reference platform-neutral (a list value and free text, as AC8 already says), so no platform name is baked in. Include the uniqueness rule on (channel, order ID).
3. **Who owns orders (D-29).** It decides whether Cucumber ever stores order or customer data (D-04) and how many sources feed reservations.
4. **Who owns price (new).** Not yet a decision row.
5. **Machine actor (D-31).** Preferably one account per integration; set `entered_via` with it.
6. **Background jobs (D-30).** A Postgres-backed queue adds no service to the Mac.
7. **A read-service rule (new).** From now on, any "what can be sold" question is answered by one service function, not by a page helper. Cheaper to start before U5.2 than to extract later.
8. **Storefront hosting (shopify-decisions §10).** Separate from the lab ledger if the shop is self-built.

## 7. How this was checked

Graph query for sales, orders, customers, payments, webhooks, Zoho; then reads of the files cited, with line numbers taken from the working tree on 2026-11-12. Absences ("none", "no hit") are from searches of `cucumber/` excluding tests and migrations for: shopify, webhook, stripe, payment, price, customer, csrf_exempt, hmac, httpx/requests, post_save, Signal, available, sellable, reserved. Not read: test files, migrations beyond constraint names, the Zoho research docs in detail, deploy scripts past the compose files.
