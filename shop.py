"""Empire Shop Limited Writ Pack batch automation.

The offer: buy a pack (same contents/odds as a Genesis Pack) for 500 EMP +
3 SMP + 1 Fragment, max 3 purchases per player per 30 days, max 3 per
transaction, each used Writ gets a 30-day cooldown. The bot buys when the
resources cover the recipe, opens every sealed pack, and reports drops.
HIVE never enters this path (spec non-goal).
"""

from dataclasses import dataclass

PACK_MAX_PER_TICK_LIMIT = 6  # open-calls cap per tick (safety, not a cost)


@dataclass
class PackStatus:
    enabled: bool
    purchasable: int
    emp_cost: int
    smp_cost: int
    fragment_cost: int
    batch_remaining: int
    raw: dict


def _num(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _int(value) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def parse_pack_status(data: dict) -> PackStatus:
    """Shape-tolerant status parse; malformed → disabled, purchasable 0."""
    if not isinstance(data, dict) or not data.get("enabled") or not data.get("success", True):
        return PackStatus(False, 0, 0, 0, 0, 0, data or {})
    cfg = data.get("config") or {}
    return PackStatus(
        enabled=bool(data.get("enabled")),
        purchasable=max(0, _int(data.get("purchasable"))),
        emp_cost=_int(cfg.get("empCost")),
        smp_cost=_int(cfg.get("smpCost")),
        fragment_cost=_int(cfg.get("fragmentCost")),
        batch_remaining=max(0, _int(cfg.get("batchRemaining"))),
        raw=data,
    )


def parse_balances(data: dict) -> tuple[float, float, float]:
    """(emp, smp, fragments) from /foundry-balances; malformed → zeros."""
    if not isinstance(data, dict) or not data.get("success", True):
        return (0.0, 0.0, 0.0)
    return (
        _num(data.get("empBalance")),
        _num(data.get("smpBalance")),
        _num(data.get("imperialFragments")),
    )


def affordable_quantity(
    status: PackStatus,
    emp: float,
    smp: float,
    fragments: float,
    max_packages: int,
) -> int:
    """How many packs the resources cover right now: 0..min caps.

    Caps: status.purchasable (writs + 30-day cap + per-tx), batch stock,
    PACK_MAX_PER_TICK, and the recipe cost ×n for each resource.
    """
    if not status or not status.enabled:
        return 0
    cap = min(
        status.purchasable,
        status.batch_remaining,
        max(0, int(max_packages)),
    )
    if cap <= 0:
        return 0
    for n in range(cap, 0, -1):
        if (
            emp >= status.emp_cost * n
            and smp >= status.smp_cost * n
            and fragments >= status.fragment_cost * n
        ):
            return n
    return 0
