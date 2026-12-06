"""Behavior tests for main._check_iib_auto gates (C2 attempts reset, I1 cadence).

Drives the real main._check_iib_auto with faked API surfaces and a temp
state file.
"""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

import intervals
import main
import scheduler


STATE_KEYS = (
    "iib_last_history", "iib_last_week_try", "iib_settle_last_check",
    "iib_last_week_attempt", "iib_grant_attempts",
    "iib_current_target", "iib_settlement", "iib_last_settlement",
    "iib_warn_date",
)


@pytest.fixture()
def wired(monkeypatch, tmp_path):
    """Fake API + notify + iib call surfaces around main._check_iib_auto."""
    monkeypatch.setattr(scheduler, "_STATE_FILE", tmp_path / "state.json")

    holder = {
        "notify": [],
        "history_fetches": 0,
        "week_id": "2",
        "cycle_calls": 0,
        # each weekly_cycle call shifts one (result, meta) pair; the last one repeats
        "cycle_answers": [("invested", {"industry": "food"})],
        "weekly_error": None,
        "settlement_text": None,
    }

    class FakeAPI:
        async def iib_eligibility(self, username):
            return {"success": True, "eligible": True}

        async def iib_leaderboard(self):
            return {"success": True, "previous": {"players": []}}

    async def fake_notify(text):
        holder["notify"].append(text)

    async def fake_snapshot(client):
        holder["history_fetches"] += 1
        return holder["week_id"], "2026-12-14T00:00:00.000Z", {}

    async def fake_weekly(client, username):
        holder["cycle_calls"] += 1
        if holder["weekly_error"]:
            raise holder["weekly_error"]
        if holder["cycle_answers"]:
            item = holder["cycle_answers"][-1] if len(holder["cycle_answers"]) == 1 \
                else holder["cycle_answers"].pop(0)
            return item
        return None, {}

    async def fake_settlement(client, username):
        return (holder["settlement_text"],
                {"weekEndsAt": "2026-12-07T00:00:00.000Z", "emp": 0.0})

    monkeypatch.setattr(main, "api", FakeAPI())
    monkeypatch.setattr(main, "_notify", fake_notify)
    monkeypatch.setattr(main.iib, "snapshot_history", fake_snapshot)
    monkeypatch.setattr(main.iib, "weekly_cycle", fake_weekly)
    monkeypatch.setattr(main.iib, "settlement_text", fake_settlement)
    monkeypatch.setattr(main.iib, "append_rows_csv", lambda *a, **k: 0)
    return holder


def _due(key: str, seconds_ago: float) -> None:
    scheduler.set_planned(
        key, datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)
    )


def _clear_state():
    for key in STATE_KEYS:
        scheduler.clear_planned(key)
        scheduler.set_data(key, {})


def _run_check(wired, *, due_history=False, due_settle=False, due_week=False):
    if due_history:
        _due("iib_last_history", intervals.IIB_CHECK_MIN_SECONDS + 1)
    if due_settle:
        _due("iib_settle_last_check", intervals.IIB_SETTLE_CHECK_SECONDS + 1)
    if due_week:
        _due("iib_last_week_try", intervals.IIB_TICK_GAP_SECONDS + 1)
    asyncio.run(main._check_iib_auto())


def test_weekly_attempts_reset_each_new_week(wired):
    """8 capped attempts in week 2 must not block week 3 (C2)."""
    _clear_state()
    wired["weekly_error"] = main.iib.GrantPendingError("not yet")
    for _ in range(intervals.IIB_GRANT_MAX_ATTEMPTS):
        _run_check(wired, due_history=True, due_week=True)
    assert wired["cycle_calls"] == intervals.IIB_GRANT_MAX_ATTEMPTS

    # new week: the cap must not stick
    wired["week_id"] = "3"
    wired["weekly_error"] = None
    wired["cycle_answers"] = [("invested text", {"industry": "food"})]
    _run_check(wired, due_history=True, due_week=True)
    assert wired["cycle_calls"] == intervals.IIB_GRANT_MAX_ATTEMPTS + 1
    assert any("Invested" in t or "invested" in t for t in wired["notify"])


def test_attempt_cap_notifies_once(wired):
    """Generic-exception cap path must warn the user (was silent pre-fix)."""
    _clear_state()
    wired["weekly_error"] = RuntimeError("boom")
    for _ in range(intervals.IIB_GRANT_MAX_ATTEMPTS):
        _run_check(wired, due_history=True, due_week=True)
    assert wired["cycle_calls"] == intervals.IIB_GRANT_MAX_ATTEMPTS
    assert len(wired["notify"]) == 1
    assert "gave up" in wired["notify"][0] or "stopped" in wired["notify"][0]


def test_invested_week_no_extra_history_fetches(wired):
    """After a successful invest, the 2h watcher is the only fetch driver (I1)."""
    _clear_state()
    _run_check(wired, due_history=True, due_settle=False, due_week=True)
    assert wired["cycle_calls"] == 1
    assert wired["history_fetches"] == 1

    # everything freshly armed, week resolved → the next tick fetches nothing
    _run_check(wired, due_history=False, due_settle=False, due_week=False)
    assert wired["history_fetches"] == 1
    assert wired["cycle_calls"] == 1


def test_offseason_fetch_cadence(wired):
    """Inactive market must not fetch every 5-min tick (I1)."""
    _clear_state()
    wired["week_id"] = None
    _run_check(wired, due_history=True, due_settle=True, due_week=True)
    assert wired["history_fetches"] == 1
    # timers armed despite no market
    assert scheduler.get_planned("iib_settle_last_check") is not None
    assert scheduler.get_planned("iib_last_week_try") is not None
    # immediately after: no new fetch, because watcher/settle timers hold
    _run_check(wired, due_history=False, due_settle=False, due_week=False)
    assert wired["history_fetches"] == 1
