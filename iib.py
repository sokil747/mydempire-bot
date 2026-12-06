"""Industrial Investment Board (IIB) automation.

The board (https://www.mydempire.com/industrial-investment-board.html) gives
every eligible player (>= 1,000 EP/day) 1,000 free IIC each week. The grant
must be invested once per week (Monday 00:00 UTC → Monday 00:00 UTC) in one
of five industries and is locked until the weekly reset; a positive weekly
industry result is paid out 1:1 as EMP.

This module keeps the board logic in one place:
  - parse the public /history feed into rows and keep a local CSV mirror
  - score industries on their deterministic (non-random) market drift
  - pick the weekly target industry
  - pure helpers for target-first burn ordering + PV bookkeeping
  - the weekly enroll + free-invest cycle, position and settlement reporting

HIVE is never spent on IIC: there is deliberately no purchase/trade code path
(spec: docs/superpowers/specs/2026-12-06-iib-free-iic-steering-design.md).
"""

from dataclasses import dataclass
import csv
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import config

INDUSTRIES = ("food", "textile", "pharma", "chemical", "supermarket")

MICRO_GRANT = 1_000_000_000  # the free weekly grant: 1,000 IIC in micro units

_CSV_HEADER = [
    "industry", "interval_index", "published_at", "price_micro",
    "factory_bps", "production_bps", "demand_bps", "random_bps",
]


@dataclass
class Row:
    industry: str
    interval_index: int
    published_at: str
    price_micro: int | None
    factory_bps: int | None
    production_bps: int | None
    demand_bps: int | None
    random_bps: int | None

    def csv_line(self) -> list:
        return [
            self.industry,
            self.interval_index,
            self.published_at,
            "" if self.price_micro is None else self.price_micro,
            "" if self.factory_bps is None else self.factory_bps,
            "" if self.production_bps is None else self.production_bps,
            "" if self.demand_bps is None else self.demand_bps,
            "" if self.random_bps is None else self.random_bps,
        ]


def _norm(v) -> str:
    return str(v or "").strip().lower()


def _parse_int(value) -> int | None:
    """Digits-only int parse (board values arrive as strings) — else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit() and value.strip():
        return int(value)
    return None


def parse_history(data: dict) -> list[Row]:
    """Parse a /history response; drop unknown industries or broken values.

    `signals` is absent on older rows — bps fields stay None there.
    """
    rows: list[Row] = []
    for item in (data or {}).get("history") or []:
        industry = _norm(item.get("industry"))
        price = _parse_int(item.get("priceMicro"))
        interval = item.get("intervalIndex")
        if industry not in INDUSTRIES or price is None or not isinstance(interval, int):
            continue
        sig = item.get("signals") or {}
        rows.append(Row(
            industry=industry,
            interval_index=interval,
            published_at=str(item.get("publishedAt") or ""),
            price_micro=price,
            factory_bps=_parse_int(sig.get("factoryBps")),
            production_bps=_parse_int(sig.get("productionBps")),
            demand_bps=_parse_int(sig.get("demandBps")),
            random_bps=_parse_int(sig.get("randomBps")),
        ))
    return rows


def history_csv_path() -> Path:
    return Path(config.IIB_HISTORY_CSV) if config.IIB_HISTORY_CSV else (
        Path(__file__).resolve().parent / "logs" / "iib_history.csv"
    )


def append_rows_csv(path: Path | str, rows: list[Row]) -> int:
    """Append rows idempotently, keyed on (industry, interval_index).

    Creates the file (with header) on first write. Returns how many rows
    were actually appended.
    """
    path = Path(path)
    existing: set[tuple[str, int]] = set()
    if path.exists():
        with path.open(newline="", encoding="utf-8") as fh:
            for rec in csv.reader(fh):
                if len(rec) >= 2 and rec[0].strip() and rec[1].strip().isdigit():
                    existing.add((rec[0].strip().lower(), int(rec[1])))
    fresh = [r for r in rows if (r.industry, r.interval_index) not in existing]
    if not fresh:
        return 0
    new_file = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        if new_file:
            writer.writerow(_CSV_HEADER)
        for r in fresh:
            writer.writerow(r.csv_line())
    return len(fresh)


def load_recent(path: Path | str) -> list[Row]:
    """Read the CSV mirror (skipping malformed lines), oldest first."""
    path = Path(path)
    rows: list[Row] = []
    if not path.exists():
        return rows
    with path.open(newline="", encoding="utf-8") as fh:
        for rec in csv.reader(fh):
            if len(rec) < len(_CSV_HEADER) or rec[0] == "industry":
                continue
            try:
                price = _parse_int(rec[3]) if rec[3] else None
                if price is None:
                    continue  # same validity rule as parse_history
                rows.append(Row(
                    industry=_norm(rec[0]),
                    interval_index=int(rec[1]),
                    published_at=rec[2],
                    price_micro=price,
                    factory_bps=_parse_int(rec[4]) if rec[4] else None,
                    production_bps=_parse_int(rec[5]) if rec[5] else None,
                    demand_bps=_parse_int(rec[6]) if rec[6] else None,
                    random_bps=_parse_int(rec[7]) if rec[7] else None,
                ))
            except (ValueError, IndexError):
                continue
    rows.sort(key=lambda r: (r.published_at, r.interval_index))
    return rows


# ---------------------------------------------------------------------------


def scores(industries: dict, window: int = 36) -> dict[str, float]:
    """Deterministic-edge score per industry, from recent history rows.

    Score = sum of (factory_bps + production_bps + demand_bps) over the last
    `window` rows that carry signal data (older rows have none and are
    skipped). The random component is deliberately excluded: it is
    zero-mean noise by design.
    """
    out: dict[str, float] = {}
    for industry, rows in (industries or {}).items():
        with_sig = [
            r for r in (rows or [])
            if r.factory_bps is not None or r.production_bps is not None
            or r.demand_bps is not None
        ]
        recent = with_sig[-window:] if window and window > 0 else with_sig
        out[industry] = float(sum(
            (r.factory_bps or 0) + (r.production_bps or 0) + (r.demand_bps or 0)
            for r in recent
        ))
    return out


def _drift_stddev(rows: list[Row]) -> float:
    vals = [
        (r.factory_bps or 0) + (r.production_bps or 0) + (r.demand_bps or 0)
        for r in rows
        if r.factory_bps is not None or r.production_bps is not None
        or r.demand_bps is not None
    ]
    if len(vals) < 2:
        return float("inf")
    return statistics.pstdev(vals)


def pick_target(
    industries: dict,
    week_change_pct: dict[str, float] | None = None,
    override: str = "auto",
    window: int | None = None,
) -> tuple[str, str]:
    """Pick the weekly target industry; returns (industry, reason).

    Order of preference:
      1. config override (any of INDUSTRIES, case-insensitive)
      2. highest deterministic-drift score (tie → lower bps volatility)
      3. least-negative week change when there is no signal data at all
    """
    target_override = _norm(override)
    if target_override in INDUSTRIES:
        return target_override, f"config override ({config.IIB_TARGET_INDUSTRY})"

    window = window if window else config.IIB_SCORE_UPDATES
    sc = scores(industries, window=window)
    if sc and any(v != 0.0 for v in sc.values()):
        ranked = sorted(
            INDUSTRIES,
            key=lambda i: (-sc.get(i, 0.0), _drift_stddev((industries or {}).get(i) or [])),
        )
        best = ranked[0]
        return best, (
            f"best 3-day deterministic drift: {best} {sc.get(best, 0.0):+.0f} bps"
        )

    change = week_change_pct or {}
    ranked = sorted(
        INDUSTRIES,
        key=lambda i: change[i] if i in change else float("-inf"),
        reverse=True,
    )
    best = ranked[0]
    pct = change.get(best)
    if pct is not None:
        return best, f"no signal data; least-negative week change ({best} {pct:+.2f}%)"
    return best, "no signal data; stable default order"


def week_of(now_utc: datetime) -> str:
    """ISO date of the UTC week's Monday."""
    monday = (now_utc - timedelta(days=now_utc.weekday())).date()
    return monday.isoformat()


def needs_weekly_action(market_week_id: str, invested_week_ids: set[str]) -> bool:
    return market_week_id not in (invested_week_ids or set())


def order_by_industry(items: list[dict], target: str | None) -> list[dict]:
    """Target-industry goods first (both groups PV-descending).

    Pure copy: the input list and item dicts are untouched. Ordering inside
    a single burn request does not change game totals — this prepares
    partial-burn steering modes and reads naturally in the Telegram output.
    """
    target = _norm(target)
    if target not in INDUSTRIES:
        return list(items)

    def _pv(item: dict) -> float:
        try:
            return float(item.get("final_value") or 0)
        except (TypeError, ValueError):
            return 0.0

    first = sorted((i for i in items if _norm(i.get("industry")) == target),
                   key=_pv, reverse=True)
    rest = sorted((i for i in items if _norm(i.get("industry")) != target),
                  key=_pv, reverse=True)
    return first + rest


def pv_by_industry(items: list[dict]) -> dict[str, float]:
    """Sum of final_value per (lowercased) industry."""
    out: dict[str, float] = {}
    for item in items or []:
        industry = _norm(item.get("industry"))
        if not industry:
            continue
        try:
            pv = float(item.get("final_value") or 0)
        except (TypeError, ValueError):
            continue
        out[industry] = out.get(industry, 0.0) + pv
    return out


def burn_summary(items: list[dict], target: str | None) -> str:
    """One measurement line for the Telegram redeem output."""
    pv = pv_by_industry(items)
    parts = [f"{ind} {pv[ind]:.0f}" for ind in sorted(pv)]
    target = _norm(target) or "-"
    return "Burned PV: " + (" · ".join(parts) if parts else "none") + f" · target={target}"
