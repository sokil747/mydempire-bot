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
