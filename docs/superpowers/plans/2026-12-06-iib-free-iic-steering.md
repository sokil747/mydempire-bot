# IIB Free-IIC Steering Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Automatically join the MydEmpire Industrial Investment Board every week, invest the free 1,000 IIC grant in the best-scored industry, watch the market with signal decomposition at the 2h cadence, and report position/settlement — never spending HIVE on IIC.

**Architecture:** Thin IIB REST wrappers on the existing `MydEmpireClient` (same base URL, token auth). New `iib.py` holds all IIB logic: market history cache (CSV), deterministic-edge scoring, weekly enroll+invest cycle, position/settlement reporting, and burn ordering. `main.py` only wires it into the existing scheduler loop / daily tasks / Telegram commands / stats row. Pure logic is separated from I/O so tests run without network.

**Tech Stack:** Python 3.11+, aiohttp, aiogram 3, pytest (new dev-only dependency), no new runtime dependencies.

**Spec:** `docs/superpowers/specs/2026-12-06-iib-free-iic-steering-design.md`

## Global Constraints

- Never buy IIC with HIVE; no `/trade`, no purchase endpoints are called anywhere (spec non-goal).
- Only the free weekly grant is invested; no purchased-IIC logic (spec non-goal).
- All IIB code degrades to no-op with a logged warning when the market is inactive or endpoints fail; the bot's existing loops must never die because of IIB.
- Tolerate missing `signals` on older `/history` rows and string-only `priceMicro` values (non-digit strings → treated as missing).
- Follow the repo's existing style: module-level config in `config.py`, timing constants in `intervals.py`, thin stateless wrappers in `mde_api.py`, feature logic in its own module (like `diwali.py`, `ticket_mint.py`), Telegram text assembled with `=== Title ===` sections.
- `IIB_BASE = "/api/iib/v2"`; auth endpoints reuse the client's Bearer token; actor-context header `x-mde-actor` follows sibling methods.

## Review Focus

1. Market inactive / off-week (no `week` object or `active:false`): `weekly_cycle` returns `None` and does not enroll or invest. Covered by `test_weekly_cycle_inactive`.
2. Free grant not yet allocated right after Monday 00:00 (dashboard shows raw grant, `free-investment` 400s): bot retries at interval up to a cap, then warns once. Covered by `test_weekly_cycle_grant_pending` and the retry gate wiring.
3. Duplicate invest on restart: dashboard is truth (`freePosition` exists or grant absent) before investing; state is only an accelerator. Covered by `test_weekly_cycle_already_invested`.
4. History CSV corruption / duplicate rows: `append_rows_csv` is idempotent on `(industry, interval_index)` keyed append and skips malformed lines. Covered by `test_csv_append_idempotent`, `test_csv_load_skips_bad_lines`.
5. Missing/odd `signals` shapes: `parse_history` yields `None` bps; `score_industries` ranks with whatever is present; never raises. Covered by `test_parse_history_missing_signals`.

---

### Task 1: Dependency + config knobs + intervals

**Files:**
- Modify: `requirements.txt`
- Modify: `config.py:113` (append after Diwali section)
- Modify: `intervals.py:111` (append after REDEEM constant)
- Test: `tests/test_iib_config.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `config.IIB_ENABLED: bool` (default True), `config.IIB_TARGET_INDUSTRY: str` (default "auto", lowercase; validated later in `iib.resolve_target`), `config.IIB_SCORE_UPDATES: int` (default 36), `config.IIB_HISTORY_CSV: str` (default "" → `logs/iib_history.csv`); `intervals.IIB_CHECK_MIN_SECONDS` (2h + 60s), `intervals.IIB_TICK_GAP_SECONDS` (900), `intervals.IIB_GRANT_MAX_ATTEMPTS` (8), `intervals.IIB_SETTLE_CHECK_SECONDS` (3600).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_iib_config.py
import pytest

def test_iib_defaults():
    import config
    assert config.IIB_ENABLED is True
    assert config.IIB_TARGET_INDUSTRY == "auto"
    assert config.IIB_SCORE_UPDATES == 36
    assert intervals.IIB_CHECK_MIN_SECONDS == 2 * 3600 + 60
```
(with `import intervals` alongside)

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_iib_config.py -v`
Expected: FAIL (`AttributeError` on `IIB_ENABLED`); if there is no `.venv` pytest, install: `.venv/bin/pip install pytest` and add `pytest>=8.1` to `requirements.txt` under a new `# ---- dev/test ----` comment line.

- [ ] **Step 3: Implement the knobs**

Config constants follow the existing style (`os.getenv` with documented defaults in comments mirroring the spec's scoring-window note). Intervals constants mirror the existing comment style.

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_iib_config.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add requirements.txt config.py intervals.py tests/test_iib_config.py
git commit -m "feat(iib): config knobs, intervals, pytest infra"
```

---

### Task 2: IIB client wrappers in mde_api.py

**Files:**
- Modify: `mde_api.py` (add methods near `imperial_mint_*` wrappers, before `close`)
- Test: `tests/test_iib_client.py`

**Interfaces:**
- Produces (all `async`, all returning the parsed `dict` response):

```python
IIB_BASE = "/api/iib/v2"  # module-level constant in mde_api.py

async def iib_market(self) -> dict                       # GET  IIB_BASE + "/market"
async def iib_history(self) -> dict                      # GET  IIB_BASE + "/history"
async def iib_leaderboard(self) -> dict                  # GET  IIB_BASE + "/leaderboard"
async def iib_investments(self) -> dict                  # GET  IIB_BASE + "/investments"
async def iib_eligibility(self, username: str) -> dict   # GET  IIB_BASE + "/eligibility", header x-mde-actor
async def iib_dashboard(self, username: str) -> dict     # GET  IIB_BASE + "/dashboard", header x-mde-actor
async def iib_enroll(self, username: str) -> dict        # POST IIB_BASE + "/enroll", json {}
async def iib_free_invest(self, username: str, industry: str) -> dict  # POST .../free-investment, {"industry": industry}
```

No `/trade` wrapper — the spec forbids purchased trades.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_iib_client.py
import asyncio
from unittest.mock import AsyncMock
import mde_api

def _client():
    c = mde_api.MydEmpireClient.__new__(mde_api.MydEmpireClient)
    return c

def test_paths_and_payloads():
    c = _client()
    c.get_json = AsyncMock(return_value={})
    c.post_json = AsyncMock(return_value={})
    c.headers_ = {"x-mde-actor": "user"}  # not used; see below
    # wrappers must call with exact paths; authed ones pass x-mde-actor header
    asyncio.run(c.iib_market())
    c.get_json.assert_called_with("/api/iib/v2/market")
    asyncio.run(c.iib_dashboard("bob"))
    args, kwargs = c.get_json.call_args
    assert args[0] == "/api/iib/v2/dashboard"
    assert kwargs["headers"]["x-mde-actor"] == "bob"
    asyncio.run(c.iib_enroll("bob"))
    c.post_json.assert_called_with("/api/iib/v2/enroll", {"username": "bob"})
    asyncio.run(c.iib_free_invest("bob", "pharma"))
    c.post_json.assert_called_with(
        "/api/iib/v2/free-investment", {"username": "bob", "industry": "pharma"}
    )
```

Note: free-invest and enroll POST bodies include `"username"` (the backend's game endpoints all take the username in the body; keep consistent).

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_iib_client.py -v`
Expected: FAIL (`AttributeError: ... has no attribute 'iib_market'`)

- [ ] **Step 3: Implement the wrappers**

All are one-line delegating calls to `self.get_json` / `self.post_json`, mirroring `imperial_bank` / `diwali_submit_basket` patterns (authed ones carry the `x-mde-actor` header on GETs; POST bodies carry `username`).

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_iib_client.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add mde_api.py tests/test_iib_client.py
git commit -m "feat(iib): REST client wrappers for /api/iib/v2"
```

---

### Task 3: iib.py — history rows + CSV cache

**Files:**
- Create: `iib.py`
- Test: `tests/test_iib_history.py`

**Interfaces:**
- Produces:

```python
INDUSTRIES = ("food", "textile", "pharma", "chemical", "supermarket")

@dataclass
class Row:
    industry: str; interval_index: int; published_at: str
    price_micro: int | None
    factory_bps: int | None; production_bps: int | None
    demand_bps: int | None; random_bps: int | None

def parse_history(data: dict) -> list[Row]
    # data = /history response; drops rows with unknown industry, non-digits
    # priceMicro or non-int intervalIndex; bps read from row["signals"] or None.

def append_rows_csv(path: "Path | str", rows: list[Row]) -> int
    # header: industry,interval_index,published_at,price_micro, factory,production,demand,random_bps
    # creates file + header on first write; skips rows already present
    # (key = industry,interval_index); returns count appended.

def load_recent(path: "Path | str") -> list[Row]
    # reads CSV, skips malformed lines; returns all rows sorted by published_at.
```

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_iib_history.py
# sample /history-style payload with: one good row with full signals,
# one row with missing "signals", one bad-price row (priceMicro "abc"),
# one unknown-industry row, one non-int intervalIndex row.
SAMPLE = {
    "success": True, "week": {"id": 3, "startsAt": "2026-12-07T00:00:00.000Z",
                              "endsAt": "2026-12-14T00:00:00.000Z"},
    "active": True,
    "history": [
        {"industry": "pharma", "intervalIndex": 84, "publishedAt": "2026-12-07T02:00:30.000Z",
         "priceMicro": "99000000",
         "signals": {"factoryBps": 1, "productionBps": 5, "demandBps": -24, "randomBps": 46}},
        {"industry": "pharma", "intervalIndex": 85, "publishedAt": "2026-12-07T04:00:30.000Z",
         "priceMicro": "99100000"},
        {"industry": "pharma", "intervalIndex": 86, "publishedAt": "2026-12-07T06:00:30.000Z",
         "priceMicro": "abc"},
        {"industry": "casino", "intervalIndex": 87, "publishedAt": "2026-12-07T08:00:30.000Z",
         "priceMicro": "99000000"},
        {"industry": "food", "intervalIndex": "x", "publishedAt": "2026-12-07T10:00:30.000Z",
         "priceMicro": "99000000"},
    ],
}

def test_parse_history_keeps_valid_only_signals_optional():
    rows = iib.parse_history(SAMPLE)
    assert len(rows) == 2
    full, no_sig = rows
    assert full.price_micro == 99000000 and full.demand_bps == -24
    assert no_sig.demand_bps is None

def test_csv_append_idempotent(tmp_path):
    rows = iib.parse_history(SAMPLE)
    p = tmp_path / "h.csv"
    assert iib.append_rows_csv(p, rows) == 2
    assert iib.append_rows_csv(p, rows) == 0
    iib.append_rows_csv(p, iib.parse_history(SAMPLE2))  # SAMPLE2: interval 90 food
    assert iib.append_rows_csv(p, rows) == 0
    loaded = iib.load_recent(p)
    assert len(loaded) == 3 and loaded[0].published_at <= loaded[-1].published_at

def test_load_skips_bad_lines(tmp_path):
    p = tmp_path / "h.csv"
    p.write_text("garbage,line\nindustry,interval_index,published_at,price_micro,factory_bps,production_bps,demand_bps,random_bps\npharma,1,2026-12-07T02:00:30Z,99000000,1,5,-24,46\n")
    rows = iib.load_recent(p)
    assert len(rows) == 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_iib_history.py -v`
Expected: FAIL (`ModuleNotFoundError: iib`)

- [ ] **Step 3: Implement** `INDUSTRIES`, `Row`, `parse_history`, `append_rows_csv`, `load_recent` in `iib.py`

Module docstring summarising the spec's intent. `price_micro` parse: accept `str` or `int`, digits only, else `None` (this is also the "bad price" filter). `intervalIndex` must be `isinstance(int)`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_iib_history.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add iib.py tests/test_iib_history.py
git commit -m "feat(iib): history row parsing + idempotent CSV cache"
```

---

### Task 4: iib.py — scoring, target pick, weekly decision

**Files:**
- Modify: `iib.py` (append)
- Test: `tests/test_iib_pick.py`

**Interfaces:**
- Consumes: `Row`, `config.IIB_SCORE_UPDATES`, `config.IIB_TARGET_INDUSTRY`.
- Produces:

```python
def scores(industries: dict, window: int = 36) -> dict[str, float]
    # industries: {industry: list[Row]} (rows for current week, oldest→newest).
    # score = sum of (factory_bps + production_bps + demand_bps) over the last
    # `window` rows that have any non-None bps; bps-None rows are skipped.
    # Rows with no signals at all contribute nothing. Missing industries get 0.0.

def pick_target(industries: dict, week_change_pct: dict[str, float] | None = None,
                override: str = "auto", window: int = 36) -> tuple[str, str]
    # returns (industry, reason). override != "auto" and in INDUSTRIES
    # → (override, "config override"). Else highest score wins; tie broken by
    # lower std-dev of (factory+production+demand) bps. With no signal rows at
    # all for any industry and week_change_pct given → least-negative change.
    # Returns human-readable reason for the Telegram line.

def week_of(now_utc: datetime) -> str
    # ISO id of the UTC week starting Monday 00:00: str(now_utc.date() - weekday days).

def needs_weekly_action(market_week_id: str, invested_week_ids: set[str]) -> bool
    # True when market_week_id not in invested_week_ids.
```

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_iib_pick.py
# build industries dict from synthetic Rows: pharma 12 rows of
# (factory +1, production +5, demand -24) → sum -18/update; food rows with
# demand +10 → food wins.

def test_scores_prefers_positive_deterministic_edge(): ...
def test_scores_ignores_random_and_missing_signals(): ...
def test_pick_override():      # override="food" → ("food", "config override")
def test_pick_fallback_week_change():
    # no signals, week_change_pct {"food": -4.76, "pharma": -1.30} → pharma
def test_needs_weekly_action(): ...
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_iib_pick.py -v`
Expected: FAIL (`AttributeError: iib.scores`)

- [ ] **Step 3: Implement** the four functions

`math.fsum` for scores; std-dev via `statistics.pstdev` (guard: < 2 points → +inf tie-break). `week_of` uses `now_utc - timedelta(days=now_utc.weekday())` date ISO format.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_iib_pick.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add iib.py tests/test_iib_pick.py
git commit -m "feat(iib): deterministic-edge scoring and weekly target pick"
```

---

### Task 5: iib.py — burn ordering + per-industry PV measurement

**Files:**
- Modify: `iib.py` (append)
- Test: `tests/test_iib_burn.py`

**Interfaces:**
- Consumes: inventory item dicts (`id`, `industry`, `final_value` — same shapes `ticket_mint.py` already reads).
- Produces:

```python
def order_by_industry(items: list[dict], target: str | None) -> list[dict]
    # None target → items unchanged. Target-industry goods first, both groups
    # sorted by final_value descending. Pure: returns new list, same items.

def pv_by_industry(items: list[dict]) -> dict[str, float]
    # {normalized industry: sum(final_value)}, industries lowercased.

def burn_summary(items: list[dict], target: str | None) -> str
    # one line: "Burned PV: food 1200 · pharma 3400 · target=pharma" (round 1dp).
```

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_iib_burn.py
ITEMS = [
    {"id": 1, "industry": "FOOD", "final_value": 100.0},
    {"id": 2, "industry": "PHARMA", "final_value": 300.0},
    {"id": 3, "industry": "PHARMA", "final_value": 50.0},
]

def test_order_target_first_by_pv_desc(): ...      # order_by_industry(ITEMS, "pharma") → [2, 3, 1]
def test_order_none_is_identity(): ...             # same order as input
def test_pv_by_industry(): ...                     # {"food": 100.0, "pharma": 350.0}
def test_burn_summary(): ...
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_iib_burn.py -v`
Expected: FAIL

- [ ] **Step 3: Implement** the three functions

Reuse `ticket_mint._norm`-style uppercasing inline (do not import from ticket_mint — different module responsibility; a local `_norm` is fine).

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_iib_burn.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add iib.py tests/test_iib_burn.py
git commit -m "feat(iib): target-first burn ordering + PV measurement"
```

---

### Task 6: iib.py — async orchestration (weekly cycle, position text, settlement)

**Files:**
- Modify: `iib.py` (append)
- Test: `tests/test_iib_cycle.py`

**Interfaces:**
- Consumes: client methods from Task 2, decision helpers from Task 4, CSV cache from Task 3, `config.IIB_HISTORY_CSV`, `config.HIVE_USERNAME` passed as arg (keep module import-light: functions take `client` explicitly).
- Produces:

```python
class GrantPendingError(Exception): ...   # free-investment rejected: grant not allocated yet

MICRO_GRANT = 1_000_000_000               # 1,000 IIC in unitsMicro

async def snapshot_history(client) -> tuple[str | None, str, dict[str, list[Row]]]
    # fetches /history; returns (week_id, ends_at_iso, {industry: [Row]}).
    # week_id None when market inactive.

async def weekly_cycle(client, username: str) -> tuple[str | None, dict]
    # Full Monday cycle (idempotent; dashboard is the truth):
    # 1. market inactive → (None, {}).
    # 2. eligibility: GET /eligibility; eligible!=true → warning text
    #    ("=== IIB ===\nNot eligible: >=1,000 EP/day required.") with meta
    #    {"warning": "eligibility"}; caller throttles pushes.
    # 3. dashboard: if freePosition exists (industry set) → (None, {}).
    # 4. no account / raw grant present → enroll (if needed) then decide
    #    target (override / scores from CSV cache + market week-change
    #    fallback) → POST free-investment → returns
    #    ("=== IIB weekly ===\nInvested 1,000 free IIC in Pharma. <reason>\n3 AP secured.",
    #     {"industry": "pharma"})
    # Raises GrantPendingError when the grant is not allocated yet
    # (account exists, freeGrantMicro == MICRO_GRANT, no freePosition,
    # endpoint 400s mentioning the grant) so the caller can retry.

async def position_text(client, username: str) -> str
    # dashboard + market →
    # "=== IIB ===\nPosition: Pharma 1,006.3 IIC (+0.63%)\nEstimated EMP reward: 6.3\nWeek ends 2026-12-14 00:00 UTC (d 7h)"
    # graceful "IIB: market unavailable." on API errors (never raises).

async def settlement_text(client, username: str) -> str | None
    # /leaderboard → previous-week row for username:
    # "=== IIB settlement ===\nWeek of 2026-11-30: Pharma, profit 12.4 IIC → 12.4 EMP"
    # returns None when the username is not on the previous board or no
    # previous week settled yet. Caller persists (week_id, industry, profit,
    # emp) afterwards.
```

- [ ] **Step 1: Write the failing tests** with a hand-built `FakeClient` (plain object with `AsyncMock` fields and canned JSON payloads mirroring the real shapes from the live API: `market` with `prices` list of `{industry, priceMicro}` and `week.endsAt`; `dashboard` with `dashboard.freePosition`, `dashboard.account.freeGrantMicro`; `leaderboard` with `previous.players[{username, industry…}]`)

```python
# tests/test_iib_cycle.py — FakeClient with canned payload attributes:
def test_weekly_cycle_already_invested(): ...   # freePosition set → None
def test_weekly_cycle_inactive_market(): ...    # active False → None
def test_weekly_cycle_invests_best(): ...       # enroll called only when no account;
                                                # free-invest called with picked industry; text contains industry
def test_weekly_cycle_grant_pending(): ...      # free-invest raising IIBError("grant not yet allocated")
                                                # → GrantPendingError propagated
def test_weekly_cycle_not_eligible(): ...       # returns warning text, no invest call
def test_position_text_shapes_weekly_pct(): ...
def test_settlement_text_row(): ...             # previous board row → formatted text
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_iib_cycle.py -v`
Expected: FAIL

- [ ] **Step 3: Implement** the four callables + `GrantPendingError`

Micro-value formatting helper `_micro(value: str | int) -> str` (BigInt-style 3-dp trim, mirroring the board's own `micro()` function for display). Price → weekly pct: `(int(priceMicro) / 1e8 - 1) * 100`. Never raise from `position_text`/`settlement_text`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_iib_cycle.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add iib.py tests/test_iib_cycle.py
git commit -m "feat(iib): weekly enroll+invest cycle, position and settlement reporting"
```

---

### Task 7: main.py wiring — scheduler loop, daily tasks, Telegram command

**Files:**
- Modify: `main.py` (scheduler loop ~2590, daily tasks ~2203, new command near `cmd_diwali`, handler registration follows the same `@dp.message(Command(...))` decorator pattern already used globally)
- Modify: `scheduler.py` (append `get_data(key: str) -> dict | None`, `set_data(key: str, data: dict) -> None` — same file lock/`_TS_FMT` discipline, raw JSON values instead of datetimes)
- Modify: `intervals.py` (`IIB_TICK_GAP_SECONDS` already exists from Task 1)
- Test: `tests/test_iib_wiring.py`

**Interfaces:**
- Consumes: `iib.weekly_cycle`, `iib.position_text`, `iib.snapshot_history`, `iib.burn_summary`/`order_by_industry`, config + intervals knobs.
- Produces:

```python
async def _check_iib_auto() -> None
    # Called from _scheduler_loop every GOODS_SCHEDULER_REFRESH_SECONDS (5 min).
    # Gated (state.json only, no API call when a gate says no):
    #   a) watcher: at most once per IIB_CHECK_MIN_SECONDS (key
    #      "iib_last_history") → snapshot_history + append_rows_csv,
    #      logger.info only — no Telegram push per update (would spam).
    #   b) weekly attempt gate: state data "iib_last_week_attempt" dict
    #      {"weekId": "..."} missing or != fetchable market week id, AND
    #      attempts ("iib_grant_attempts") < IIB_GRANT_MAX_ATTEMPTS → call
    #      iib.weekly_cycle and handle:
    #        meta {"industry": X} → push text, set
    #          "iib_current_target" {"industry": X}, save "iib_last_week_attempt"
    #          {"weekId"}, clear attempts.
    #        meta {"warning": "eligibility"} → Telegram push throttled to once
    #          per UTC day (state "iib_warn_date"); ALSO save
    #          "iib_last_week_attempt" so the week is skipped after warning.
    #        GrantPendingError → bump "iib_grant_attempts"; when the cap is
    #          reached push one warning and save "iib_last_week_attempt".
    #        any other exception → log once, count as an attempt.
    #   c) settlement: at most hourly (key "iib_settle_last_check") — when
    #      /market week id differs from state data "iib_last_settlement"
    #      → iib.settlement_text; on text, log_action(...) + persist
    #      {"weekId", "industry", "profitIic", "emp"} to
    #      scheduler.set_data("iib_settlement") for the stats task and reset
    #      "iib_current_target" to {}.
    #   e) Sunday pre-check: UTC Sunday from 20:00 and "iib_warn_date" != today
    #      → eligibility GET; not eligible → Telegram warning (same throttle).
    #      Note: this needs the market week id too — reuse one /market fetch
    #      per tick at most ("iib_market_last_check" ≥ TICK_GAP seconds,
    #      cached dict in state not required — compute gates from the fetch).
```

New command handler:

```python
@dp.message(Command("iib"))
async def cmd_iib(message: Message) -> None:
    # replies iib.position_text(api, config.HIVE_USERNAME) (HTML-escaped text)
```

- [ ] **Step 1: Write the failing test**

```python
# tests/test_iib_wiring.py
def test_scheduler_has_iib_check():
    import main
    assert callable(main._check_iib_auto)

def test_get_set_data_roundtrip(tmp_path, monkeypatch):
    # point scheduler._STATE_FILE at tmp file: monkeypatch
    # scheduler._STATE_FILE to a Path inside a fresh temp dir.
    import scheduler
    monkeypatch.setattr(scheduler, "_STATE_FILE", tmp_path / "state.json")
    scheduler.set_data("x", {"a": 1})
    assert scheduler.get_data("x") == {"a": 1}
    assert scheduler.get_planned("x") is None  # separate namespaces

def test_iib_command_registered():
    import main
    assert any(getattr(h, "cmd", None) == "iib" or "cmd_iib" in str(h.callback)
               for h in main.dp.message.handlers)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_iib_wiring.py -v`
Expected: FAIL (`_check_iib_auto` missing)

- [ ] **Step 3: Implement**

- `scheduler.get_data` / `set_data` following the existing lock/save pattern.
- `_check_iib_auto` body per the interface above; every branch wrapped in its own try/except that `logger.warning("iib ... failed: %s", exc)` and returns (mirrors `_check_redeem_auto`).
- Insert into `_scheduler_loop` after the `_check_redeem_auto` block:
  `try: await _check_iib_auto() except Exception as exc: logger.warning("iib auto check failed: %s", exc)`.
- `_auto_redeem_goods`: after `available` ids are built and before the burn POST — if `scheduler.get_data("iib_current_target")` yields an industry, reorder `available` via `iib.order_by_industry` (targets-first) and append `iib.burn_summary(...)` line to the result text (pure reorder: same ids, same call shape; the burn call only receives `[i.get("id") for i in ordered]`).
  Also write the persisted target: set when weekly_cycle succeeds — main's `_check_iib_auto` stores `scheduler.set_data("iib_current_target", {"industry": chosen})` from the cycle's returned meta; clear on settlement.
  (Signature note for `weekly_cycle` from Task 6: return type is `tuple[str | None, dict]` — adjust test in Task 6 accordingly; meta dict carries `{"industry": str}`.)
- `_run_daily_tasks_text`: append one guarded part:
  `parts.append(await iib.position_text(api, config.HIVE_USERNAME))` in try/except → `"IIB failed: {exc}"`.
- `cmd_iib` + `cmd_help` static text gains an `IIB status: /iib` line (read `cmd_help` first; keep its format).

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_iib_wiring.py -v && .venv/bin/python -c "import main"`
Expected: PASS both

- [ ] **Step 5: Commit**

```bash
git add main.py scheduler.py tests/test_iib_wiring.py
git commit -m "feat(iib): scheduler loop wiring, /iib command, daily report section"
```

---

### Task 8: stats columns + settlement persistence

**Files:**
- Modify: `stats.py` (`columns` list + `row` list in `write_daily_row`, `gather_stats` keys)
- Modify: `main.py:2283` (`_run_stats_to_sheet` caller — merges settlement data into gathered stats)
- Test: `tests/test_iib_stats.py`

**Interfaces:**
- Consumes: `scheduler.get_data("iib_settlement")` → `{"weekId", "industry", "profitIic", "emp"}` or None.
- Produces: three new trailing spreadsheet columns after "Inactive factories": `IIB target industry`, `IIB week profit (IIC)`, `IIB EMP earned` (empty strings when no settlement recorded).

- [ ] **Step 1: Write the failing test** (`gather_stats` is network-bound; test only the pure merge + column mapping by calling the merge helper):

Add to `main.py` a pure helper and test it:

```python
def _stats_with_iib(stats: dict, settlement: dict | None) -> dict:
    stats["iibTargetIndustry"] = (settlement or {}).get("industry", "")
    stats["iibWeekProfitIic"] = (settlement or {}).get("profitIic", "")
    stats["iibEmpEarned"] = (settlement or {}).get("emp", "")
    return stats

# test: with settlement → values; with None → "" for all three.
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_iib_stats.py -v`
Expected: FAIL (`_stats_with_iib` missing)

- [ ] **Step 3: Implement** helper + wire `_run_stats_to_sheet` (`stats = _stats_with_iib(await gather_stats(api), scheduler.get_data("iib_settlement"))`) + extend `write_daily_row` columns/row with the three new keys.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_iib_stats.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add stats.py main.py tests/test_iib_stats.py
git commit -m "feat(iib): settlement columns in daily Google Sheets row"
```

---

### Task 9: Live smoke (read-only) + handover note

**Files:**
- No code. Runbook steps only.

- [ ] **Step 1: Live read-only probe** (safe: GET-only, reuses the bot's own auth):

```bash
cd /home/stranger27/projects/mydempire && .venv/bin/python - <<'PY'
import asyncio
from mde_api import MydEmpireClient
import config

async def go():
    c = MydEmpireClient()
    market = await c.iib_market()
    print("market week:", (market or {}).get("week"))
    lb = await c.iib_leaderboard()
    prev = (lb or {}).get("previous") or {}
    print("prev week players:", len(prev.get("players") or []))
    print("eligibility:", await c.iib_eligibility(config.HIVE_USERNAME))
    print("dashboard:", await c.iib_dashboard(config.HIVE_USERNAME))
    await c.close()

asyncio.run(go())
PY
```

Expected: week info prints; eligibility/dashboard either succeed (bot token accepted) or return 401/body-shape surprises → fix wrapper header/body shapes before proceeding. Any 400 "not enrolled" on dashboard is expected pre-Monday and acceptable.

- [ ] **Step 2: Full suite + import check**

Run: `.venv/bin/python -m pytest -v && .venv/bin/python -c "import main"`
Expected: all PASS.

- [ ] **Step 3: Commit any wrapper fixes**

```bash
git add -A mde_api.py iib.py
git commit -m "fix(iib): wrapper header/body corrections from live smoke"
```

(Commit only if changes were needed.)

- [ ] **Step 4: Handover note** in the final reply: bot must be restarted to pick up the new module; first weekly action runs automatically at the first tick after Monday 00:00 UTC; `IIB_TARGET_INDUSTRY` override available in `.env`.
