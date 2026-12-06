"""All timing and interval parameters in one place.

Tune these values without touching the bot code.
"""

# ---- API client ----
# Request timeout for each HTTP call.
API_TIMEOUT_SECONDS = 30

# Retries (and backoff seconds between them) when a request times out or the
# connection fails — the backend (Render free tier) occasionally hangs.
API_RETRIES = 2
API_RETRY_BACKOFF_SECONDS = 8

# Circuit breaker: after this many consecutive failures, skip new requests
# for this many seconds so commands respond fast while the backend is down.
API_BREAKER_THRESHOLD = 3
API_BREAKER_COOLDOWN_SECONDS = 180

# ---- maintenance payments ----
# Random delay range (seconds) between each maintenance payment request.
# A random value between MIN and MAX is used to avoid 429 rate limits.
PAY_MAINT_DELAY_MIN = 2.0
PAY_MAINT_DELAY_MAX = 5.0

# Max retries when the backend returns HTTP 429 (rate limited).
PAY_MAINT_RETRIES = 3

# Backoff between retry attempts, multiplied each retry.
PAY_MAINT_RETRY_BASE_SECONDS = 5.0

# ---- Telegram polling ----
# Timeout for long-polling updates from Telegram.
TG_POLLING_TIMEOUT_SECONDS = 30

# ---- scheduled goods claim ----
# Buffer seconds added after the cooldown expires before claiming.
GOODS_CLAIM_BUFFER_SECONDS = 3

# Max attempts to check claim readiness at cron time before giving up.
GOODS_CLAIM_MAX_CHECK_ATTEMPTS = 3

# Delay between readiness re-checks (seconds).
GOODS_CLAIM_RECHECK_DELAY_SECONDS = 10.0

# Timeout for the scheduled claim action (seconds).
GOODS_CLAIM_ACTION_TIMEOUT_SECONDS = 30

# How often the scheduler re-reads state.json to recover planned tasks.
# This is a cheap local file read (no API polling) and acts as a restart
# safety net; the precise action fires at its persisted planned time via an
# asyncio task, not from repeated API checks.
GOODS_SCHEDULER_REFRESH_SECONDS = 300

# Maximum how far ahead the scheduler may run a task (safety cap).
GOODS_SCHEDULE_MAX_AHEAD_SECONDS = 30 * 24 * 60 * 60

# ---- activity wheel ----
# How often to check for available wheel spins outside the daily 02:00 run.
# A spin earned mid-day sits unused until the next daily run otherwise.
WHEEL_RECHECK_INTERVAL_SECONDS = 30 * 60

# How often to check while the wheel has no spins available (slower).
WHEEL_RECHECK_EMPTY_INTERVAL_SECONDS = 6 * 60 * 60

# ---- imperial supply crate ----
# Cooldown between crate openings (seconds).
CRATE_COOLDOWN_SECONDS = 3 * 60 * 60

# Maximum crates that can be opened per day.
CRATE_MAX_PER_DAY = 4

# How often the scheduler loop checks for an available crate (seconds).
# Crates unlock one every 3h; hourly checks open them with modest delay.
CRATE_CHECK_INTERVAL_SECONDS = 60 * 60

# ---- factory fulfillment restart ----
# Delay (seconds) between claiming a completed fulfillment and starting a
# new one.
FULFILLMENT_RESTART_DELAY_SECONDS = 10

# ---- empire operations automation ----
# How often to poll for operation readiness while waiting (seconds).
OPS_POLL_INTERVAL_SECONDS = 60

# Max attempts to collect an operation before giving up.
OPS_COLLECT_ATTEMPTS = 5

# Backoff between collect retries (seconds).
OPS_COLLECT_RETRY_SECONDS = 30

# How often the scheduler loop verifies ops automation is running (seconds).
OPS_AUTO_CHECK_INTERVAL_SECONDS = 30 * 60

# Minimum gap between "Ops auto-restarted" Telegram notifications (seconds).
OPS_NOTIFY_INTERVAL_SECONDS = 2 * 60 * 60

# How often the scheduler loop does a goods-claim safety check (seconds).
GOODS_AUTO_CHECK_INTERVAL_SECONDS = 15 * 60

# How often to retry the Hive Daily Empire Report publish if unclaimed (seconds).
HIVE_PUBLISH_CHECK_INTERVAL_SECONDS = 60 * 60

# How often the scheduler loop retries the Imperial Bank treasury draw (seconds).
BANK_DRAW_CHECK_INTERVAL_SECONDS = 60 * 60

# How often the scheduler loop checks/starts the Diwali daily basket (seconds).
DIWALI_CHECK_INTERVAL_SECONDS = 60 * 60

# How often the scheduler loop burns available goods into the redemption cycle.
REDEEM_CHECK_INTERVAL_SECONDS = 60 * 60

# ---- Industrial Investment Board (IIB) ----
# Market updates land every ~2h; fetch history a bit after to not race them.
IIB_CHECK_MIN_SECONDS = 2 * 3600 + 60
# Min gap between API-touching IIB actions within one week attempt cycle.
IIB_TICK_GAP_SECONDS = 15 * 60
# Give the free grant this many attempts to appear after Monday 00:00 UTC.
IIB_GRANT_MAX_ATTEMPTS = 8
# How often the scheduler loop checks for an IIB weekly settlement.
IIB_SETTLE_CHECK_SECONDS = 60 * 60

# ---- Shop: Limited Writ Pack batch ----
# Hourly: afford-check → buy (one POST) → open sealed packs → report drops.
PACK_CHECK_INTERVAL_SECONDS = 60 * 60
