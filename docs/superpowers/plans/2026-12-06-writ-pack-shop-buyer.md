# Writ Pack Shop Buyer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Hourly watchdog that buys Limited Writ Packs (500 EMP + 3 SMP + 1 Fragment each) when resources cover the recipe, opens every sealed pack, and reports drops to Telegram — no HIVE ever spent.

**Architecture:** New `shop.py` module holds all pack logic (status parsing, affordability, purchase + open orchestration, drop summarising) with pure helpers separated for tests; `mde_api.py` gets five thin wrappers; `main.py` wires `_check_pack_auto()` into the existing scheduler loop plus a `/packs` command. Same style as the `iib.py` feature.

**Tech Stack:** Python 3.11+, aiohttp, pytest (existing dev dep), no new runtime dependencies.

**Spec:** `docs/superpowers/specs/2026-12-06-writ-pack-shop-buyer-design.md`

## Global Constraints

- Never spend or touch HIVE paths: no `/create-order`, `/confirm-payment`, `/wallet-purchase`, `/create-emp-order`, `/confirm-emp-payment` calls anywhere in new code (spec non-goal).
- Writ cooldowns and the 30-day player cap are honoured via `status.purchasable`, never computed/bypassed locally.
- One purchase request per tick max (`POST /emp-writ-pack/purchase` with a single `quantity`).
- Max 6 `POST /open-pack` calls per tick.
- Every step fails independently; pack failures never break the bot's other loops (mirrors `_check_redeem_auto` style).
- Config in `config.py`, timing in `intervals.py`, module logic in `shop.py`, wiring in `main.py` — repo style.

## Review Focus

1. Backend rejects the purchase for insufficient EMP (foundry `empBalance` may not be the burner's pool) — the tick must log the backend error once and retry next hour without notifying spam or counting as permanent failure. Pinned by `test_run_pack_check_insufficient_funds_retry`.
2. Open-loop response shapes are unknown until the first real open (drop item may be a list, a dict, nested "contents") — every drop summariser input must degrade to a generic one-liner, never raise. Pinned by `test_summarize_open_response_unknown_shape`.
3. Purchasable but resource-starved (today's real state: 0 fragments) — must make zero POSTs and silently idle. Pinned by `test_run_pack_check_affordability_gate`.
4. Double purchase across restarts mid-tick — gates are state-file timers; a crash between purchase POST and notify may re-attempt next hour: acceptable per spec (backend cooldown enforces integrity); tests assert at most ONE purchase POST per `run_pack_check` invocation. Pinned by `test_purchase_called_once_per_tick`.
5. `unopened_packs` returning 0 while a purchase is still processing — no open POSTs that tick. Pinned by `test_open_skips_when_none_sealed`.

---

### Task 1: Client wrappers (mde_api.py)

**Files:**
- Modify: `mde_api.py` (append before `close`, after the iib block)
- Test: `tests/test_shop_client.py`

**Interfaces:**
- Produces (all async, all return parsed dict):

```python
async def writ_pack_status(self, username) -> dict    # GET  /player/{u}/emp-writ-pack/status, x-mde-actor
async def writ_pack_purchase(self, username, quantity: int) -> dict  # POST /emp-writ-pack/purchase {"username": u, "quantity": q}
async def unopened_packs(self, username) -> dict      # GET  /player/{u}/unopened-packs, x-mde-actor
async def open_pack(self, username) -> dict           # POST /open-pack {"username": u}
async def foundry_balances(self, username) -> dict    # GET  /player/{u}/foundry-balances, x-mde-actor
```

- [ ] **Step 1: Write the failing test** (AsyncMock on get_json/post_json, assert exact paths + bodies + act headers — mirror `tests/test_iib_client.py`)

- [ ] **Step 2: Run to verify FAIL** — `.venv/bin/python -m pytest tests/test_shop_client.py` → AttributeError

- [ ] **Step 3: Implement** the five one-line wrappers

- [ ] **Step 4: Run to verify PASS** — same command, all green

- [ ] **Step 5: Commit** — `feat(shop): writ-pack client wrappers`

### Task 2: shop.py — status/affordability pure helpers

**Files:**
- Create: `shop.py`
- Test: `tests/test_shop_logic.py`

**Interfaces:**
- Consumes: nothing from runtime beyond config.
- Produces:

```python
@dataclass
class PackStatus:
    enabled: bool
    purchasable: int
    emp_cost: int; smp_cost: int; fragment_cost: int
    batch_remaining: int
    raw: dict

def parse_pack_status(data: dict) -> PackStatus      # malformed → enabled=False, purchasable=0
def parse_balances(data: dict) -> tuple[float, float, float]  # (emp, smp, fragments) from foundry-balances
def affordable_quantity(status: PackStatus, emp: float, smp: float,
                       fragments: float, max_packages: int) -> int
    # n = min(purchasable, batch_remaining, max_packages) if each resource >= cost*n for
    # that n, else scaled down; 0 when none affordable or costs are zero.
```

- [ ] **Step 1: Write failing tests** with the live status/balances payload shapes (from live capture in spec): purchasable 2, costs 500/3/1; balances exactly-2× recipe → 2; one pack short → 1; zero fragments → 0; disabled → 0; malformed json → 0.

- [ ] **Step 2: FAIL** → **Step 3: implement** → **Step 4: PASS** → **Step 5: Commit** — `feat(shop): pack status parsing + affordability`

### Task 3: shop.py — open-loop + drop summaries

**Files:**
- Modify: `shop.py` (append)
- Test: `tests/test_shop_open.py`

**Interfaces:**
- Consumes: Task 1 wrappers (passed as a client-like object).
- Produces:

```python
def summarize_open_response(data: dict) -> str
    # one human line per open call; accepts list or dict or nested "contents"/"rewards"
    # keys; counts lands (land_tier L1/L2/L3), blueprints (blueprint_tier), EMP amounts,
    # relics/other keys; unknown shapes → "Pack opened." + json-ish short tail.

def land_ids(overview: dict) -> set[int]
    # set of int land_id from empire-overview lands (safe on empty/malformed).

def diff_lands(before: set[int], after: set[int]) -> set[int]

async def open_sealed(client, username: str, max_opens: int = 6) -> list[str]
    # while GET unopened_packs → totalUnopenedPacks > 0 and opens < max_opens:
    #   POST open_pack → collect summarize_open_response(data)
    # re-reads the count each loop; returns per-open summary lines.
```

- [ ] **Step 1: failing tests**: `test_land_summary` / `test_blueprint_emp_summary` / `test_summarize_open_response_unknown_shape` (garbage → generic line, no raise) / `test_open_loop_bounded_by_max_opens` (fake client reports 5 sealed forever, never decrements → exactly 6 opens) / `test_open_skips_when_none_sealed` (0 sealed → 0 open POSTs); land_ids/diff on malformed payload.

- [ ] **Step 2: FAIL** → **Step 3: implement** → **Step 4: PASS** → **Step 5: Commit** — `feat(shop): pack opening + drop summaries`

### Task 4: shop.py — run_pack_check orchestration

**Files:**
- Modify: `shop.py` (append)
- Test: `tests/test_shop_run.py`

**Interfaces:**
- Consumes: Tasks 2-3 + client wrappers + `config.PACK_MAX_PER_TICK`.
- Produces:

```python
async def run_pack_check(client, username: str) -> str | None
    # 1. writ_pack_status: disabled or purchasable<=0 → None (one status GET total).
    # 2. foundry_balances → affordable_quantity; 0 → None.
    # 3. land_ids(overview) BEFORE purchase (best-effort; error → empty set).
    # 4. ONE writ_pack_purchase(username, n) call; on exception → return
    #    f"=== Writ pack ===\nPurchase failed: {exc}" (caller logs; no retry spam).
    # 5. open_sealed(...) with fresh land diff: for each new land add a
    #    "New land: L2 land_id 1234 — factories flow into normal automation" line
    #    (one extra empire_overview fetch AFTER opening, best-effort).
    # 6. Return combined Telegram text ("=== Writ pack ===" section).
```

- [ ] **Step 1: failing tests** with a FakePackClient (canned JSON mirroring live payloads for the five endpoints + counters), named exactly: `test_purchase_called_once_per_tick` (one purchase POST per run), `test_run_pack_check_affordability_gate` (zero POSTs beyond the status+balances GETs when balances are short), `test_run_pack_check_insufficient_funds_retry` (purchase 4xx → returned text, no exception raised, no retry this tick), `test_status_disabled_zero_calls` (disabled → only the status GET). Include 0-sealed no-open coverage here or trust Task 3's loop test.

- [ ] **Step 2: FAIL** → **Step 3: implement** → **Step 4: PASS** → **Step 5: Commit** — `feat(shop): run_pack_check orchestration`

### Task 5: config + intervals + main wiring + /packs command

**Files:**
- Modify: `config.py` (append after IIB block), `intervals.py` (append), `main.py`
- Test: `tests/test_shop_wiring.py`

**Interfaces:**
- Consumes: `shop.run_pack_check`.
- Produces:

```python
# config.py
PACK_BUY_AUTO = _opt_bool("PACK_BUY_AUTO", True)
# packs per single purchase request (status purchasable still caps it)
PACK_MAX_PER_TICK = int(os.getenv("PACK_MAX_PER_TICK", "3"))

# intervals.py
PACK_CHECK_INTERVAL_SECONDS = 60 * 60

# main.py
async def _check_pack_auto() -> None
    # hourly gate via scheduler "pack_last_check"; guard PACK_BUY_AUTO;
    # text = await shop.run_pack_check(api, config.HIVE_USERNAME);
    # text non-None → await _notify(text); "Purchase failed" texts logged as warning.
@dp.message(Command("packs"))
async def cmd_packs(message: Message) -> None
    # status + balances + affordability preview: reuse a small shop.status_text(client, username)
```

- Step 3 implementation notes: `shop.status_text(client, username) -> str` added in Task 5's shop.py edit (never raises, "=== Writ pack ===" header, shows purchasable / costs / batch stock / balances / would-buy-n). `_check_pack_auto` mirrors `_check_iib_auto`'s independent-try/except style. Insert both the loop call and `cmd_packs` per existing patterns; help line `/packs - Writ pack batch status + auto-buy info`.
- [ ] **Step 1: failing tests** (`tests/test_shop_wiring.py`): `_check_pack_auto` callable; `/packs` handler filter contains "packs"; cmd_diwali/iib handlers not shadowed (reuse `_command_filters` pattern from tests/test_iib_wiring.py); config defaults.
- [ ] **Step 2: FAIL** → **Step 3: implement** → **Step 4: PASS** (`python -c "import main"` too) → **Step 5: Commit** — `feat(shop): hourly writ-pack buyer wiring + /packs command`

### Task 6: Live read-only smoke

**Files:** none (runbook).

- [ ] **Step 1:** On the laptop checkout (read-only GETs only): `writ_pack_status` + `foundry_balances` + `cmd_packs`'s `status_text` → verify fields/format against live data; expect the currently-unaffordable state to print cleanly.

- [ ] **Step 2:** Full suite + import check: `.venv/bin/python -m pytest -q && .venv/bin/python -c "import main"` → all green.

- [ ] **Step 3:** Commit if fixes were needed; hand over deployment note (VPS pull + restart — same flow as the IIB deploy).
