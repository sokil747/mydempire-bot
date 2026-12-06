"""scheduler data helpers + main.py IIB wiring presence checks."""

import pytest

import scheduler


def test_get_set_data_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler, "_STATE_FILE", tmp_path / "state.json")
    scheduler.set_data("x", {"a": 1, "b": [1, 2]})
    assert scheduler.get_data("x") == {"a": 1, "b": [1, 2]}
    assert scheduler.get_planned("x") is None  # separate namespaces
    scheduler.set_data("empty", {})
    assert scheduler.get_data("empty") == {}


def test_get_data_missing_returns_none(tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler, "_STATE_FILE", tmp_path / "state.json")
    assert scheduler.get_data("nothing-here") is None


def test_get_data_ignores_planned_datetime_shapes(tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler, "_STATE_FILE", tmp_path / "state.json")
    scheduler.set_planned("dt", __import__("datetime").datetime(
        2026, 12, 7, 10, 0, tzinfo=__import__("datetime").timezone.utc
    ))
    # planned times aren't dicts -> get_data returns None (namespace split)
    assert scheduler.get_data("dt") is None


def test_main_wiring_present():
    import main

    assert callable(main._check_iib_auto)
    # /iib command registered on the dispatcher
    assert any(
        getattr(getattr(h, "callback", None), "__name__", "") == "cmd_iib"
        for h in main.dp.message.handlers
    )


def _command_filters(handler):
    """Command(filter) objects across aiogram's FilterObject wrapping."""
    try:
        from aiogram.filters.command import Command

        found = []
        for f in (handler.filters or []):
            cand = getattr(f, "callback", f)
            if isinstance(cand, Command):
                found.append(cand)
        return found
    except Exception:  # noqa: BLE001
        return []


def test_iib_command_filter_is_iib_not_diwali():
    import main

    cmds = [
        c
        for h in main.dp.message.handlers
        if getattr(getattr(h, "callback", None), "__name__", "") == "cmd_iib"
        for f in _command_filters(h)
        for c in (f.commands or ())
    ]
    assert "iib" in cmds
    assert "diwali" not in cmds


def test_diwali_command_not_shadowed():
    import main

    diwali_handlers = [
        h
        for h in main.dp.message.handlers
        for f in _command_filters(h)
        if "diwali" in (f.commands or ())
    ]
    names = {
        getattr(h.callback, "__name__", "") for h in diwali_handlers
    }
    assert names == {"cmd_diwali"}
