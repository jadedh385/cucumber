# SmartLife lab temperature — how to read it, and what to decide first

**Date:** 2026-12-06 · **Status:** research only, no code changed · **For:** Owner
**Asked as:** "Integrate this app with my SmartLife account so it reads the current temperature from my lab devices."
**Sources:** Tuya's public developer documentation as I know it (not re-fetched this session; check the links in section 7 before building). Repo facts come from `pyproject.toml`, `.env.example`, `cucumber/env.py`.

## Answer in short

**Yes, the Tuya Cloud API is the supported route.** SmartLife is a Tuya-white-label app, and Tuya's own developer platform (the "Tuya IoT Platform") lets a *cloud project* read the devices of a SmartLife account once the account is linked to it. Nothing in the repo talks to Tuya today.

**Real time here means polling.** The Cloud API is request/response. Push (Tuya's "Message Service") exists but needs a separately enabled service and a public endpoint or a long-lived connection. For a lab temperature that changes slowly, polling every 30–60 s is plenty.

**Nothing blocks building it, but the setup is done by you, in Tuya's website, before any code can run.** That part cannot be done from this repo.

## 1. Setup you must do (one time, on Tuya's side)

1. Create a free developer account at the Tuya IoT Platform and a **Cloud Development** project. Choose the **data center** that matches your SmartLife account's region (for Thailand this is normally *Singapore* / Western or Central Asia; the wrong one returns "permission deny" or an empty device list).
2. In the project, subscribe to the API services it needs: **Authorization Token Management**, **Device Status Notification** (if push is wanted later), and **Smart Home Basic Service** (this is what lists devices and their status).
3. Open **Devices → Link Tuya App Account → Add App Account**, and scan the QR code from SmartLife (*Me → ⚙ top-right scan icon*). Pick the access level that includes reading devices.
4. Copy the project's **Access ID** and **Access Secret**, plus the data-center endpoint (for example `https://openapi.tuyaus.com`, `.tuyaeu.com`, `.tuyacn.com`, `.tuyain.com`).
5. Note each lab device's **device ID** (shown under the project's device list).

Known catches:
- Free **trial subscriptions expire** (historically about 1 month, renewable by hand). When one lapses, every call fails with a "no permission" style error. This is the most likely cause of a future outage and the app should say so plainly.
- The free tier has **call quotas**. With N devices polled every 30 s the cost is roughly N × 2,880 calls a day if you call per device; fetching several devices in one call keeps this down (section 3).

## 2. What credentials the API needs

| Value | Purpose |
|---|---|
| Access ID (client ID) | Identifies the cloud project |
| Access Secret | Signs every request (HMAC-SHA256); never sent as-is |
| Endpoint (data-center URL) | Which regional server to call |
| Device IDs | Which devices to read |

Flow: sign a request to `GET /v1.0/token?grant_type=1` → receive an **access token that lives about 2 hours** (`expire_time` in the reply) → send it, again signed, on every later call. A new token is needed when it expires or when the API answers with a token-invalid error (`code 1010`). The signing rules are fiddly; Tuya publishes an official Python SDK (**`tuya-connector-python`**, import name `tuya_connector`) that does signing, token fetch and refresh. Hand-rolling it with `requests` is possible but is the part most likely to go wrong.

## 3. Reading the temperature

- Call `GET /v1.0/devices/{device_id}/status` (or `/v1.0/iot-03/devices/{id}/status`). It returns a list of "data points", for example `[{"code": "va_temperature", "value": 231}]`.
- **The value is usually an integer scaled ×10** (231 means 23.1 °C). The scale is device-specific and is given by the device's **specification** (`GET /v1.0/devices/{id}/specifications`). Hard-coding ÷10 is a bug waiting for the first different sensor.
- The data-point **code varies by product**: `va_temperature`, `temp_current`, `temp_value`, `temperature`. Fahrenheit-reporting devices also exist (a `temp_unit_convert` point).
- Devices have an **`online` flag**. An offline device returns its *last* value with no error, so the app must show "offline" or the time of the reading, not a stale number as if current. Battery-powered Wi-Fi/Zigbee sensors also report only on change or every few minutes, so a 30 s poll can legitimately return a value that is minutes old.
- A bulk call, `GET /v1.0/devices?device_ids=a,b,c` (up to a documented limit per call), returns status for many devices at once. Use it if there are more than a few devices.

## 4. How it would fit this repo (for when you choose to build)

- **Stack:** Django 5.2, Python, Postgres; dependencies are only django, django-waffle, gunicorn, psycopg, whitenoise. There is **no HTTP client** yet. Adding `tuya-connector-python` brings `requests`; that is a real dependency decision, stated here so it is not a surprise.
- **Env vars:** every variable goes through `env()` in `cucumber/env.py`, and a test checks that `.env.example` names each one (the existing names are `DJANGO_*` and `DB_*`). Following that, the new ones would be `TUYA_ACCESS_ID`, `TUYA_ACCESS_SECRET`, `TUYA_ENDPOINT`, `TUYA_DEVICE_IDS` (comma list; `comma_list` already exists in `cucumber/env.py`). Real values go only in the untracked `.env`.
- **Where it shows:** Cucumber is a server-rendered Django app with HTMX (`htmx_config`, `is_htmx` exist in `cucumber/core`). A page that refreshes one block every N seconds with an HTMX `hx-trigger="every 30s"` fits the existing pattern; no JavaScript framework is needed.
- **Do not poll from each browser.** Several users on the page would multiply Tuya calls. Fetch once on the server, hold the latest reading in memory for the interval (a short-lived cache), and let every page read that. This also keeps the Access Secret server-side.
- **Failure handling** (your item 6): treat three failures separately: *token expired* (fetch a new token once and retry once), *network error or timeout* (set a short timeout, log, show "unavailable" with the last good value and its age), *Tuya error such as a lapsed subscription* (log the Tuya `code` and `msg`, show a clear message). None of them may raise out of the page. Never log the secret or the token.
- **Read-only:** use only the status calls. The same credentials can switch devices on and off, so the integration should not contain any command call.
- **Storage:** showing a *current* value needs no database table. Keeping history for charts or audit would be a separate decision, and this app's database rules (append-only audit, protections) mean any new table needs the same care as the others. Not recommended for a first version.

## 5. Questions I could not ask you (answer these, then it can be built)

You interrupted the session before I could ask, so these are open, each with the default I would take:

| # | Question | Default if you say "your call" |
|---|---|---|
| Q1 | Do you already have a Tuya IoT Platform cloud project with your SmartLife account linked? | Assume **no**; section 1 is the setup checklist |
| Q2 | Language and framework? | Already known from the repo: **Python / Django 5.2 + HTMX** |
| Q3 | Env var names? | `TUYA_ACCESS_ID`, `TUYA_ACCESS_SECRET`, `TUYA_ENDPOINT`, `TUYA_DEVICE_IDS`, named in `.env.example` like the others |
| Q4 | Where should readings appear? | A small **"Lab temperatures" page** (staff only, like the other pages) with one row per device: name, °C, time of reading, online/offline. Logs for failures |
| Q5 | Refresh interval, or must it be push? | **Poll every 60 s**, one server-side fetch shared by all viewers. Push only if you need alerts within seconds |
| Q6 | Which role may see it? | Same roles that see Metrics today, unless you say otherwise |
| Q7 | Do any readings need to be kept (history, alarms when too hot)? | **No**, current value only |

## 6. Risks and unknowns

- **I have not verified this against your account.** Endpoint region, which data-point code your sensors use, and the scale factor are only knowable by calling the API with your project. A first step that needs no app code: run Tuya's own **API Explorer** (in the platform website) on `/v1.0/devices/{id}/status` and `/specifications`, and paste me the two replies.
- **Trial expiry** (section 1) will recur unless you pay or renew.
- **Cloud dependency:** if the internet or Tuya is down the lab page shows nothing new, but nothing else in the app is affected, provided item 6 of your request is done as above.
- **Production Mac:** the app runs on the production Mac, which must be able to reach Tuya's endpoint, and the secrets must be put in its `.env` by you. I cannot reach that machine from here.
- **Terms and quotas** of the free tier may change; check them when you sign up.

## 7. Links to check before building

- Tuya IoT Platform: https://iot.tuya.com (Cloud → Development → your project)
- Tuya Cloud API reference and "Get Device Status" / "Get Device Specifications" pages in the developer docs
- Python SDK: `tuya-connector-python` on PyPI and its GitHub repository
- Data-center list and endpoints: in the developer docs under "Call API → Endpoints"

## Not done

No code, no migration, no `.env.example` change, and **`graphify update .` was not run** because no code was modified. The graph query at the start found no existing device, sensor or Tuya code.
