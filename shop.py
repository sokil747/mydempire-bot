"""Empire Shop Limited Writ Pack batch automation.

The offer: buy a pack (same contents/odds as a Genesis Pack) for 500 EMP +
3 SMP + 1 Fragment, max 3 purchases per player per 30 days, max 3 per
transaction, each used Writ gets a 30-day cooldown. The bot buys when the
resources cover the recipe, opens every sealed pack, and reports drops.
HIVE never enters this path (spec non-goal).
"""

from dataclasses import dataclass

import config

PACK_MAX_PER_TICK_LIMIT = 6  # open-calls cap per tick (safety, not a cost)

def _pack_max() -> int:
    """Packs per purchase request; falls back to 3 before config lands."""
    return max(1, int(getattr(config, "PACK_MAX_PER_TICK", 3)))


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


# ---------------------------------------------------------------------------


def land_ids(overview: dict) -> set[int]:
    """int land_id set from an empire-overview payload (shape-tolerant)."""
    return set(land_tiers(overview))


def land_tiers(overview: dict) -> dict[int, str]:
    """{land_id: land_tier} from an empire-overview payload (safe)."""
    if not isinstance(overview, dict):
        return {}
    out: dict[int, str] = {}
    for land in (overview.get("lands") or []):
        if not isinstance(land, dict):
            continue
        lid = land.get("land_id")
        if lid is None:
            continue
        try:
            out[int(lid)] = str(land.get("land_tier") or "?").strip().upper() or "?"
        except (TypeError, ValueError):
            continue
    return out


def diff_lands(before: set[int], after: set[int]) -> set[int]:
    return (after or set()) - (before or set())


def _fmt_drop(item) -> str | None:
    """One drop item → short text; None when not recognisable."""
    if not isinstance(item, dict):
        return None
    kind = str(item.get("type") or "").strip().upper()
    tier = str(item.get("land_tier") or item.get("blueprint_tier") or "").strip()
    industry = str(item.get("industry") or "").strip()
    name = str(item.get("name") or "").strip()
    amount = item.get("amount")
    if kind in ("LAND", "LAND_NFT", "LAND_NFTS") or tier.startswith("L"):
        return f"land {tier or '?'}"
    if "BLUEPRINT" in kind:
        return "blueprint" + (f" {tier}" if tier else "") + (f" {industry}" if industry else "")
    if "RELIC" in kind:
        return "relic" + (f" {name}" if name else "")
    if "WRIT" in kind:
        return "writ"
    if "EMP" in kind and amount is not None:
        return f"EMP {_num(amount):.0f}"
    if kind == "CRATE":
        return "crate"
    return None


def summarize_open_response(data) -> str:
    """One human line per opened pack; degrades gracefully on any shape."""
    lines: list[str] = []
    items: list = []
    if isinstance(data, dict):
        items = (data.get("rewards") or data.get("contents") or data.get("drops")
                 or data.get("items") or [])
        if isinstance(items, dict):
            items = [items]
    elif isinstance(data, list):
        items = data
    if isinstance(items, list):
        for item in items:
            text = _fmt_drop(item)
            if text:
                lines.append(text)
    if not lines:
        return "Pack opened."
    return "Pack opened: " + ", ".join(lines) + "."


async def open_sealed(client, username: str, max_opens: int = 6) -> list[str]:
    """Open every sealed pack (max `max_opens` calls), return summary lines.

    Re-reads the unopened count each loop so a slow backend credit is
    picked up on the next tick, and a stuck count cannot loop forever.
    """
    summaries: list[str] = []
    for _ in range(max(1, int(max_opens))):
        try:
            sealed = await client.unopened_packs(username)
            total = _int((sealed or {}).get("totalUnopenedPacks"))
            if total <= 0:
                break
            opened = await client.open_pack(username)
        except Exception as exc:  # noqa: BLE001
            summaries.append(f"Open failed: {exc}")
            break
        summaries.append(summarize_open_response(opened))
    return summaries


# ---------------------------------------------------------------------------


async def run_pack_check(client, username: str) -> str | None:
    """One hourly cycle: afford check → buy (one POST) → open → report.

    Returns Telegram text or None when nothing happened. Never raises.
    """
    try:
        status = parse_pack_status(await client.writ_pack_status(username))
        if not status.enabled:
            return None
        emp, smp, fragments = parse_balances(await client.foundry_balances(username))
        qty = affordable_quantity(status, emp, smp, fragments, _pack_max())
    except Exception as exc:  # noqa: BLE001
        return f"=== Writ pack ===\nStatus check failed: {exc}"

    if not status.enabled:
        return None

    # not affordable / zero purchasable: still unveil sealed leftovers so
    # packs bought in a previous tick never sit sealed for days while
    # resources rebuild (+1 GET per idle tick)
    if qty <= 0 or status.purchasable <= 0:
        try:
            open_lines = await open_sealed(client, username, max_opens=PACK_MAX_PER_TICK_LIMIT)
        except Exception as exc:  # noqa: BLE001
            return f"=== Writ pack ===\nOpen check failed: {exc}"
        if not open_lines:
            return None
        text = "\n".join(open_lines).strip()
        return f"=== Writ pack ===\nUnsealing leftover packs while resources rebuild:\n{text}"

    try:
        # land snapshot BEFORE buying so pack lands can be diffed afterwards
        before_ok = True
        try:
            before_lands = land_tiers(await client.empire_overview(username))
        except Exception:  # noqa: BLE001
            before_ok = False
            before_lands = {}

        result = await client.writ_pack_purchase(username, qty)
    except Exception as exc:  # noqa: BLE001
        # backend revalidates funds (e.g. "Insufficient EMP balance"): surface
        # once, retry next hour — not a permanent failure
        return f"=== Writ pack ===\nPurchase failed: {exc}"

    lines = [str((result or {}).get("message") or f"Purchased {qty} pack(s).")]

    try:
        open_lines = await open_sealed(
            client, username, max_opens=PACK_MAX_PER_TICK_LIMIT
        )
        lines.extend(open_lines)
        if not open_lines:
            # credit lag: purchase succeeded, contents not queryable yet
            lines.append("Packs will open on the next hourly check once credited.")
    except Exception as exc:  # noqa: BLE001
        lines.append(f"Open failed: {exc}")

    # land diff after opening (best effort; skipped when the snapshot failed —
    # an empty diff must never report every existing land as new)
    if before_ok:
        try:
            after = land_tiers(await client.empire_overview(username))
            for lid in sorted(diff_lands(set(before_lands), set(after))):
                tier = after.get(lid) or "?"
                lines.append(f"New land: {tier} land_id {lid} — factories flow "
                             "into normal automation (maintenance/claims/fulfillment)")
        except Exception:  # noqa: BLE001
            pass

    text = "\n".join(lines).strip()
    return f"=== Writ pack ===\n{text}" if text else None


async def status_text(client, username: str) -> str:
    """Status + balances + what the bot would buy right now (/packs)."""
    sealed_line = ""
    try:
        sealed = await client.unopened_packs(username)
        n = _int((sealed or {}).get("totalUnopenedPacks"))
        if n > 0:
            sealed_line = f"\nSealed packs waiting to open: {n} (next hourly check)"
    except Exception:  # noqa: BLE001
        sealed_line = ""
    try:
        status = parse_pack_status(await client.writ_pack_status(username))
        emp, smp, fragments = parse_balances(await client.foundry_balances(username))
    except Exception as exc:  # noqa: BLE001
        return f"=== Writ pack ===\nStatus unavailable: {exc}{sealed_line}"
    if not status.enabled:
        return ("=== Writ pack ===\nWrit pack purchases are currently closed."
                + sealed_line)
    cfg = status
    need = f"{cfg.emp_cost} EMP + {cfg.smp_cost} SMP + {cfg.fragment_cost} Fragment"
    qty = affordable_quantity(status, emp, smp, fragments, _pack_max())
    lines = [
        f"Batch stock: {cfg.batch_remaining} remaining · "
        f"purchasable now: {status.purchasable} "
        f"(30-day cap {status.raw.get('purchasesLast30Days', '?')}/"
        f"{status.raw.get('playerLimit', '?')}, eligible writs "
        f"{status.raw.get('eligibleWritCount', '?')})",
        f"Balances: EMP {emp:.2f} · SMP {smp:.0f} · Fragments {fragments:.0f}",
        f"Recipe per pack: {need}",
        (f"Bot would buy {qty} pack(s) this hour."
         if qty else "Not affordable yet — the bot waits until resources cover the recipe."),
    ]
    return "=== Writ pack ===\n" + "\n".join(lines) + sealed_line
