# IIB: Free-IIC extraction + activity steering — design

Date: 2026-12-06
Status: pending approval

## Intent

Earn as much EMP as possible from the Industrial Investment Board
(https://www.mydempire.com/industrial-investment-board.html) **without ever
spending HIVE on IIC**. The user's primary goal in MydEmpire is to earn HIVE;
IIB contributes by converting free weekly game mechanics into EMP income.
No purchased IIC ever exists, so the only capital is the weekly free
1,000 IIC grant. The lever that remains is quality of the industry choice and
steering the game-wide market drivers with the account's own activity.

## Background (verified against the live API, 2026-12-06)

- Board API: `mydempire-backend-1.onrender.com/api/iib/v2` — public
  `/market`, `/history`, `/leaderboard`, `/investments`; authed
  `/dashboard`, `/eligibility`, `/wallet-hive`, `/enroll`,
  `/free-investment`, `/trade`. Auth mirrors the existing bot token flow.
- Weeks run Mon 00:00 UTC → Mon 00:00 UTC. Every eligible player
  (>= 1,000 EP/day) gets 1,000 free IIC; invest it once, locked until reset,
  expires regardless; positive weekly industry result pays 1 IIC profit = 1 EMP
  (losses in other industries don't offset). The free investment itself counts
  as the trade required for the weekly 3 AP.
- Each 2h update moves each industry by up to ±2.5%: three game-activity
  factors (±0.30pp each, capped) + random (±1.60pp, zero-mean). The update is
  the industry's: active factories, goods claimed (24h) and redeemed PV (24h)
  each compared with the game-wide trailing 7-day average, per-account caps
  10 factories / 100 goods / 20,000 PV per industry per 24h.
- `/history` rows carry the full signal decomposition
  (`factoryBps/productionBps/demandBps/randomBps` plus raw Now/Prior/Pressure
  values). Older rows omit it; the bot must tolerate missing signals.
- Live observation: all five industries currently drift down because
  game-wide redeemed PV lags its trailing average by a wide margin (e.g.
  Pharma 710 PV/day vs ~3,500 prior average → demand factor pinned at
  −0.30pp per update ≈ −25%/week from that factor alone). A player burning
  extra PV into one industry above that trailing average flips the factor
  positive. This makes the deterministic drift partially *player-made*, and
  partially predictable, versus the zero-mean random term.

## Approaches considered

1. **Report-only watcher** — parse signals, suggest an industry, user trades
   manually. Lowest effort, but leaves the Monday free-IIC timing and the
   burn routing unautomated, which is where the edge is.
2. **Phased automation: watcher + Monday auto-invest of the free grant +
   redemption steering (chosen)** — no HIVE risk, captures both the market
   signal edge and the own-activity pressure edge, and generates a week of
   real data. A purchased-IIC layer can be added later only if the user ever
   changes the "never buy" rule.
3. **Full auto-including HIVE purchases** — rejected: user rule.

## Design

### New module `iib.py` + client methods in `mde_api.py`

- `MydEmpireClient` gains small wrappers: `iib_market`, `iib_history`,
  `iib_leaderboard`, `iib_investments`, `iib_eligibility`, `iib_dashboard`,
  `iib_enroll`, `iib_free_invest`, `iib_trade` (thin GET/POST passthroughs
  on the same base URL / token auth).
- `iib.py` owns the logic; `main.py` wires scheduler + Telegram only.

### Watcher loop (2h cadence)

- After each 2h update (offset +10 min), GET `/market` + `/history`, append
  new rows to a local CSV under `logs/iib_history.csv`
  (industry, intervalIndex, publishedAt, priceMicro, the four bps signals).
  Idempotent: keyed on (industry, intervalIndex).
- Keep the trailing 84 rows (1 week) per industry in memory for scoring.

### Weekly cycle (Mon 00:05 UTC)

- Check `/eligibility` and EP/day (from existing dashboard/stats); if below
  1,000 EP/day → Telegram warning (daily until fixed). Also a pre-check
  Sunday 20:00 UTC so there is time to recover.
- Enroll if no account yet for the week (`/enroll` idempotent).
- Pick target industry:
  score = sum over last 36 published updates (≈3 days) of
  `factoryBps + productionBps + demandBps` (deterministic drift, excluding
  random), with a low-volatility tie-break. This intentionally favours
  industries with systematic upward pressure — today that is "least negative"
  plus wherever the account's own burn surplus lands.
  Config override: `IIB_TARGET_INDUSTRY=auto|food|textile|pharma|chemical|supermarket`.
- Invest the free 1,000 grant in the target via `/free-investment`
  (retries until success within Monday; warns if the grant never appears).
- Telegram: chosen industry + reason (its 3-day deterministic bps).
  The earlier the investment, the more updates it compounds over, so no
  waiting-for-momentum delay.

### Redemption steering (the pressure lever)

Correction after studying the flow: with continuous full burn (the bot's
existing hourly behaviour), the per-industry redeemed PV per 24h window
equals the per-industry production rate — reordering what is burned inside
one request changes nothing. The real lever is *timing*: holding goods or
unclaimed factory goods, then releasing a concentrated burst into the
target industry early in a week, exceeding the trailing 7-day average for
those windows. A burst source exists only as inventory/unclaimed stock, so
its size must be measured first.

Phase 1 therefore ships:

- `_auto_redeem_goods` gains a target-industry *ordering* preference
  (target-industry goods first by PV desc) plus a measurement line in its
  Telegram output: redeemed PV grouped by industry. Ordering is a no-op
  under full burn but prepares partial-burn modes.
- Measurement only. The hold-and-burst mode (hold non-target goods/unclaimed
  goods, release into the target industry within the 20,000 PV and 100
  goods/24h caps) is deferred to phase 2 and needs real stock data.

### Settlement + reporting

- Tuesday 00:10 UTC: fetch previous week leaderboard + own dashboard to
  record the settled EMP reward from the free position; append to the
  Telegram daily report and the Google Sheets daily stats row
  (new columns: iib_week_profit_iic, iib_emp_earned, iib_target_industry).
- Estimated-EMP readout each evening report while a position is open.

### Non-goals

- Never purchase IIC with HIVE (user rule, hard).
- No purchased-IIC logic beyond carrying whatever balance exists.
- No withdrawal/invest churn: no purchased capital exists; fees pointless.
- No multi-account or test-account tricks (excluded by the game anyway).

### Constraints / failure handling

- All IIB calls tolerate absence of the market being open (off-season);
  loop no-ops with a debug log.
- Auth reuse: same token flow as the rest of the API; on 401 refresh.
- Free-invest endpoint may 400 while the grant is not yet allocated — retry
  at +15 min, max ~6 attempts, then warn.
- Rate limiting: watcher is 2 requests / 2h + 1 authed dashboard daily —
  negligible.

### Open decisions left to the builder

- CSV vs sqlite for the history cache (CSV chosen unless growth says
  otherwise).
- Exact scoring window (36 updates) as a config constant.

## Risks

- All industries can still be net-negative (today's regime); the free grant
  then expires worthless — acceptable, it cost nothing. Expected value is
  maximised by always playing the best-scored industry.
- The 20,000 PV/day cap is per industry; burning everything everywhere else
  dilutes nothing, since other industries' factors are independent.
- Signal fields may change shape; watcher stores raw bps defensively.
