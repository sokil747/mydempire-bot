"""Deterministic-edge scoring and weekly target pick (iib.py)."""

from datetime import datetime, timedelta, timezone

from iib import INDUSTRIES, Row, needs_weekly_action, pick_target, scores, week_of


def _rows(industry: str, updates: list[tuple], start: datetime):
    """Build rows at 2h intervals from (factory, production, demand) tuples."""
    out = []
    for i, sig in enumerate(updates):
        at = (start + timedelta(hours=2 * i)).isoformat()
        out.append(Row(
            industry=industry, interval_index=i, published_at=at,
            price_micro=100_000_000 + 10_000 * i,
            factory_bps=sig[0], production_bps=sig[1],
            demand_bps=sig[2], random_bps=sig[3]),
        )
    return out


def _industries():
    start = datetime(2026, 12, 7, tzinfo=timezone.utc)
    return {
        # pharma: -18 deterministic bps per update over 12 updates
        "pharma": _rows("pharma", [(1, 5, -24, r) for r in (3, -3, 5, -1, 4, -4, 2, 0, -2, 6, -6, 1)], start),
        # food: +10 deterministic bps per update
        "food": _rows("food", [(0, 0, 10, r) for r in (1, -1, 2, -2, 1, 1, -1, 0, 2, -2, 1, 0)], start),
    }


def test_scores_prefers_positive_deterministic_edge():
    data = _industries()
    s = scores(data)
    assert s["food"] == 12 * 10
    assert s["pharma"] == 12 * -18


def test_scores_sums_bps_only_last_window():
    data = _industries()
    # with a tiny window, only the tail rows count
    s = scores(data, window=2)
    assert s["food"] == 10 * 2


def test_scores_handles_none_bps():
    start = datetime(2026, 12, 7, tzinfo=timezone.utc)
    rows = [
        Row("food", i, (start.strftime("%Y-%m-%dT%H:%M:%SZ")),
            None, None, None, None, None)
        for i in range(5)
    ]
    rows.append(Row("food", 99, "x", 99_000_000, 2, 3, 4, None))
    s = scores({"food": rows})
    assert s["food"] == 9


def test_pick_highest_score():
    industry, reason = pick_target(_industries())
    assert industry == "food"
    assert "food" in reason


def test_pick_override():
    industry, reason = pick_target(_industries(), override="Chemical")
    assert industry == "chemical"
    assert "override" in reason.lower()


def test_pick_fallback_week_change():
    industry, reason = pick_target(
        {i: [] for i in INDUSTRIES},
        week_change_pct={"food": -4.76, "pharma": -1.30, "textile": -1.43},
    )
    assert industry == "pharma"


def test_pick_override_validates():
    industry, reason = pick_target(_industries(), override="casino")
    assert industry == "food"  # unknown override ignored → auto pick


def test_week_of_monday_anchor():
    tue = datetime(2026, 12, 8, tzinfo=timezone.utc)
    sun = datetime(2026, 12, 13, tzinfo=timezone.utc)
    mon = datetime(2026, 12, 14, tzinfo=timezone.utc)
    assert week_of(tue) == "2026-12-07"
    assert week_of(sun) == "2026-12-07"
    assert week_of(mon) == "2026-12-14"


def test_needs_weekly_action():
    assert needs_weekly_action("2026-12-14", set())
    assert needs_weekly_action("2026-12-14", {"2026-12-07"})
    assert not needs_weekly_action("2026-12-14", {"2026-12-14"})
