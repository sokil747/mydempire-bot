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
