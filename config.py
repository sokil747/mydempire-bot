import os

from dotenv import load_dotenv

load_dotenv()


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(
            f"Missing required environment variable: {name}. "
            f"Fill it in the .env file."
        )
    return value


def _opt_int(name: str) -> int | None:
    value = os.getenv(name, "").strip()
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _opt_bool(name: str, default: bool) -> bool:
    value = os.getenv(name, "").strip().lower()
    if not value:
        return default
    return value in ("1", "true", "yes", "on")


TELEGRAM_BOT_TOKEN = _required("TELEGRAM_BOT_TOKEN")
HIVE_USERNAME = _required("HIVE_USERNAME").replace("@", "").strip().lower()
HIVE_POSTING_KEY = _required("HIVE_POSTING_KEY")
MDE_API_BASE = os.getenv("MDE_API_BASE", "https://mydempire-backend-1.onrender.com").rstrip("/")

# ---- daily cron ----
# Daily time (HH:MM, VPS local time) for the scheduled daily tasks.
GOODS_CLAIM_CRON_TIME = os.getenv("GOODS_CLAIM_CRON_TIME", "02:00")

# Telegram chat id to receive the daily report and background notifications.
# Set to a numeric chat id in .env (e.g. GOODS_CLAIM_NOTIFY_CHAT_ID=123456789).
GOODS_CLAIM_NOTIFY_CHAT_ID = _opt_int("GOODS_CLAIM_NOTIFY_CHAT_ID")

# Telegram chat id for the full daily report specifically.
DAILY_REPORT_CHAT_ID = _opt_int("DAILY_REPORT_CHAT_ID")

# ---- empire operations automation ----
# Operation type to run each day (LOCAL_SUPPLY / REGIONAL_TRADE / IMPERIAL_EXPANSION).
OPS_TYPE = os.getenv("OPS_TYPE", "LOCAL_SUPPLY")
# EMP budget to commit per operation. Default 75: the backend rejects smaller
# budgets since ~Nov 2026 ("Invalid operational budget" for 10/25).
OPS_BUDGET = int(os.getenv("OPS_BUDGET", "75"))
# How many operations to start per day.
OPS_PER_DAY = int(os.getenv("OPS_PER_DAY", "3"))

# ---- factory fulfillment automation ----
# Fulfillment type to start after claiming (STANDARD_BATCH / BULK_SHIPMENT / GRAND_CONSIGNMENT).
FULFILLMENT_TYPE = os.getenv("FULFILLMENT_TYPE", "GRAND_CONSIGNMENT")
# Buffer seconds added after estimated completion before claiming.
FULFILLMENT_CLAIM_BUFFER_SECONDS = int(os.getenv("FULFILLMENT_CLAIM_BUFFER_SECONDS", "2"))

# ---- goods auto-redemption ----
# When enabled (on by default), after goods are claimed the bot bulk-redeems
# available goods on the inventory tab via the redemption burn endpoint.
# MODE controls which goods are submitted:
#   ALL         — submit every available good (default; goods have no use
#                 outside redemption, so burning maximizes EMP income)
#   EXCEPT_TICKET_MINT — skip goods needed for Imperial Ticket Mint
#   NONE        — do not auto-redeem (same as AUTO_REDEMPTION=false)
AUTO_REDEMPTION_MODE = os.getenv("AUTO_REDEMPTION_MODE", "ALL").strip().upper()
if AUTO_REDEMPTION_MODE not in ("ALL", "EXCEPT_TICKET_MINT", "NONE"):
    raise RuntimeError(
        f"Invalid AUTO_REDEMPTION_MODE: {AUTO_REDEMPTION_MODE}. "
        "Must be ALL, EXCEPT_TICKET_MINT, or NONE."
    )
AUTO_REDEMPTION = _opt_bool("AUTO_REDEMPTION", True)

# ---- daily statistics to Google Sheets ----
# When enabled (on by default), the 02:00 daily run gathers game statistics
# and appends a row (one per day, dd/mm/yyyy) to a Google Spreadsheet.
STATS_ENABLED = _opt_bool("STATS_ENABLED", True)

# ID of the spreadsheet to write daily statistics into (from its URL).
# STATS_SPREADSHEET_ID=""
STATS_SPREADSHEET_ID = os.getenv("STATS_SPREADSHEET_ID", "").strip()

# Local path to the Google service-account JSON key with edit access to the
# spreadsheet. STATS_SPREADSHEET_ID:
# STATS_SERVICE_ACCOUNT_FILE=""
STATS_SERVICE_ACCOUNT_FILE = os.getenv("STATS_SERVICE_ACCOUNT_FILE", "").strip()

# ---- crate claiming ----
# Maximum number of Imperial Supply Crates that can be opened per day.
# Default: 4 (set to 1 for original "1 free crate per day" behavior).
CRATE_MAX_CLAIMS_PER_DAY = int(os.getenv("CRATE_MAX_CLAIMS_PER_DAY", "4"))

# ---- evening activity report ----
# Time (HH:MM, VPS local time) when the compiled daily activity report
# (actions log + EMP ledger + asset changes + leaderboards) is sent.
DAILY_LOG_TIME = os.getenv("DAILY_LOG_TIME", "23:58")

# ---- Diwali Festival automation ----
# Daily basket: at least DIWALI_MIN_GOODS goods totaling DIWALI_MIN_PV PV.
# Live game default: 3 goods / 500 PV (https://www.mydempire.com/diwali-festival.html).
# While the event is LIVE, goods auto-redemption is fully suspended.
# After each claim, the basket is submitted DIWALI_AFTER_CLAIM_DELAY_SECONDS later.
DIWALI_MIN_GOODS = int(os.getenv("DIWALI_MIN_GOODS", "3"))
DIWALI_MIN_PV = float(os.getenv("DIWALI_MIN_PV", "500"))
DIWALI_AFTER_CLAIM_DELAY_SECONDS = int(os.getenv("DIWALI_AFTER_CLAIM_DELAY_SECONDS", "10"))

# ---- Industrial Investment Board (IIB) ----
# Weekly free-IIC automation (spec: docs/superpowers/specs/2026-12-06-iib-free-iic-steering-design.md).
# HIVE is never spent on IIC; only the free weekly grant is invested.
IIB_ENABLED = _opt_bool("IIB_ENABLED", True)
# Industry choice for the free 1,000 IIC: "auto" picks the industry with the
# strongest deterministic (non-random) market drift over the last
# IIB_SCORE_UPDATES published updates; or pin one of
# food / textile / pharma / chemical / supermarket.
IIB_TARGET_INDUSTRY = os.getenv("IIB_TARGET_INDUSTRY", "auto").strip().lower()
# How many recent 2h updates feed the deterministic-drift score (36 ≈ 3 days).
IIB_SCORE_UPDATES = int(os.getenv("IIB_SCORE_UPDATES", "36"))
# Local CSV mirror of /history rows ("" → logs/iib_history.csv).
IIB_HISTORY_CSV = os.getenv("IIB_HISTORY_CSV", "").strip()

# ---- Shop: Limited Writ Pack batch ----
# Auto-buy packs for 500 EMP + 3 SMP + 1 Fragment when affordable (no HIVE),
# then open them and report drops. Purchase caps: status.purchasable and
# PACK_MAX_PER_TICK per request; batch stock from the backend.
PACK_BUY_AUTO = _opt_bool("PACK_BUY_AUTO", True)
PACK_MAX_PER_TICK = int(os.getenv("PACK_MAX_PER_TICK", "3"))