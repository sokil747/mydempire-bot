# Writ Pack shop buyer — design (small change)

Date: 2026-12-06
Status: pending approval

## Intent

Automate the Limited Writ Pack Batch (shop): whenever the empire has enough
materials (500 EMP + 3 SMP + 1 Fragment per pack, live API values) and a Writ
is eligible, buy the pack(s), open them, and report contents. New lands (and
any factories on them) are picked up automatically by the bot's existing
maintenance/claim/fulfillment loops.

## Verified API (live, 2026-12-06)

- `GET /player/{u}/emp-writ-pack/status` — enabled, purchasable, playerLimit 3/30d,
  eligibleWritCount, cooldowns, config {empCost 500, smpCost 3, fragmentCost 1,
  batchRemaining 39/50}. Live now: purchasable=2 (3 writs held, 1 cooling).
- `GET /player/{u}/foundry-balances` — empBalance, smpBalance, imperialFragments (live: 0.65 / 3 / 0 → nothing affordable yet).
- `POST /emp-writ-pack/purchase {username, quantity≤3}` — burns the recipe backend-side; backend revalidates funds (error surfaces if insufficient).
- `GET /player/{u}/unopened-packs` — totalUnopenedPacks.
- `POST /open-pack {username}` — opens sealed packs (confirmed live: "No sealed packs found.").
- Genesis/HIVE paths are NOT touched (user rule: never spend HIVE).

## Behaviour

Hourly scheduler tick (`PACK_CHECK_INTERVAL_SECONDS = 1h`), each step fails independently:

1. Guard: `PACK_BUY_AUTO` (default on) + status.enabled + purchasable > 0.
2. Affordability: foundry-balances ≥ recipe × n where
   n = min(purchasable, batchRemaining, PACK_MAX_PER_TICK default 3, affordable).
3. `POST /emp-writ-pack/purchase {username, quantity: n}` → Telegram notify
   (recipe charged). Backend "insufficient funds" → warn once that hour, retry next tick.
4. `GET /player/{u}/unopened-packs`: while > 0 (max 6 opens per tick): `POST /open-pack`.
5. Notify a one-line contents summary per open (land / blueprint / EMP / relic /
   unknown shapes degrade to a generic line). Land drops: diff empire_overview
   land_ids before/after → "new land Lx land_id". Blueprints: report only
   (user decision — bot never constructs). If the pack response already lists
   drops, that wins over a second overview fetch.

## Non-goals

- No HIVE spending of any kind (Genesis packs, EMP exchange, Wallet HIVE).
- No blueprint construction / minting / overhauls; no marketplace actions.
- Writ cooldowns and the 30-day player cap: honoured via status.purchasable, never bypassed.

## Components

- `mde_api.py`: `writ_pack_status`, `writ_pack_purchase`, `unopened_packs`, `open_pack`, `foundry_balances` (thin wrappers).
- New `shop.py`: status parsing, affordability math, purchase + open orchestration
  (`run_pack_check(client, username) -> str | None`), pure helpers for tests.
- `main.py`: `_check_pack_auto()` in `_scheduler_loop` (hourly gate like redeem),
  `/packs` Telegram command, help line.
- `config.py`: `PACK_BUY_AUTO` (on), `PACK_MAX_PER_TICK` (3).
- `intervals.py`: `PACK_CHECK_INTERVAL_SECONDS` (3600).

## Risks

- foundry `empBalance` may not be the burner's EMP pool (0.65 live vs the 255
  in the daily snapshot) — the backend revalidates on purchase, so a wrong
  pre-check degrades to a harmless 4xx retry next hour; noted for first live buy.
- Pack drops arrive as unknown JSON shapes — reporting degrades gracefully.
- Double purchase protection: purchasesLast30Days + backend cooldowns; one
  purchase series per hourly tick max.
