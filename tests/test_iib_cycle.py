"""Weekly cycle, position text, settlement (iib.py) with a canned client."""

import asyncio

import pytest

import iib


class FakeClient:
    """Canned payloads mirroring the real board API shapes."""

    def __init__(self):
        self.calls: list[tuple] = []
        self.market = {
            "success": True, "active": True,
            "week": {"id": 3, "endsAt": "2026-12-14T00:00:00.000Z",
                     "startsAt": "2026-12-07T00:00:00.000Z"},
            "prices": [
                {"industry": "food", "priceMicro": "95240000"},
                {"industry": "pharma", "priceMicro": "98700000"},
            ],
        }
        self.dashboard = {
            "success": True,
            "dashboard": {
                "separateFree": True,
                "freePosition": None,
                "account": {"freeGrantMicro": "1000000000", "cashMicro": "0"},
            },
        }
        self.eligibility = {"success": True, "eligible": True}
        self.leaderboard = {
            "success": True,
            "previous": {
                "week": {"endsAt": "2026-12-07T00:00:00.000Z"},
                "players": [
                    {"username": "whale", "rewardMicro": "40000000",
                     "returnPercent": 4.0},
                    {"username": "tester", "rewardMicro": "12400000",
                     "returnPercent": 1.24},
                ],
            },
        }
        self.free_invest_error: Exception | None = None

    async def iib_market(self):
        self.calls.append(("market", (), {}))
        return self.market

    async def iib_eligibility(self, username):
        self.calls.append(("eligibility", (username,), {}))
        return self.eligibility

    async def iib_dashboard(self, username):
        self.calls.append(("dashboard", (username,), {}))
        return self.dashboard

    async def iib_enroll(self, username):
        self.calls.append(("enroll", (username,), {}))
        return {"success": True}

    async def iib_free_invest(self, username, industry):
        self.calls.append(("free_invest", (username, industry), {}))
        if self.free_invest_error is not None:
            raise self.free_invest_error
        return {"success": True}

    async def iib_leaderboard(self):
        self.calls.append(("leaderboard", (), {}))
        return self.leaderboard


def _c() -> FakeClient:
    return FakeClient()


def _settle_meta_stub(*_a, **_k):
    return {"industry": "pharma", "profitMicro": "12400000"}


def test_weekly_cycle_inactive_market():
    c = _c()
    c.market["active"] = False
    text, meta = asyncio.run(iib.weekly_cycle(c, "tester"))
    assert text is None and meta == {}
    assert not any(name == "free_invest" for name, *_ in c.calls)


def test_weekly_cycle_already_invested():
    c = _c()
    c.dashboard["dashboard"]["freePosition"] = {
        "industry": "pharma", "valueMicro": "990000000",
        "profitMicro": "-10000000", "rewardMicro": "0",
    }
    text, meta = asyncio.run(iib.weekly_cycle(c, "tester"))
    assert text is None and meta == {}
    assert not any(name == "free_invest" for name, *_ in c.calls)


def test_weekly_cycle_not_eligible():
    c = _c()
    c.eligibility = {"success": True, "eligible": False}
    text, meta = asyncio.run(iib.weekly_cycle(c, "tester"))
    assert text is not None and "1,000 EP/day" in text
    assert meta.get("warning") == "eligibility"
    assert not any(name == "free_invest" for name, *_ in c.calls)


def test_weekly_cycle_invests_best(monkeypatch):
    c = _c()
    # route target pick through fixed data (no CSV): force food via override
    monkeypatch.setattr(iib.config, "IIB_TARGET_INDUSTRY", "pharma")
    text, meta = asyncio.run(iib.weekly_cycle(c, "tester"))
    assert "Invested 1,000 free IIC in Pharma" in text
    assert meta == {"industry": "pharma"}
    assert any(name == "free_invest" and args[1] == "pharma"
               for name, args, _kw in c.calls)


def test_weekly_cycle_grant_pending(monkeypatch):
    from mde_api import MydEmpireAPIError

    c = _c()
    c.free_invest_error = MydEmpireAPIError("grant not yet allocated")
    monkeypatch.setattr(iib.config, "IIB_TARGET_INDUSTRY", "pharma")
    with pytest.raises(iib.GrantPendingError):
        asyncio.run(iib.weekly_cycle(c, "tester"))


def test_position_text_shapes_weekly_pct():
    c = _c()
    c.dashboard["dashboard"]["freePosition"] = {
        "industry": "pharma", "valueMicro": "1006300000",
        "investedMicro": "1000000000",
        "profitMicro": "6300000", "rewardMicro": "6300000",
    }
    text = asyncio.run(iib.position_text(c, "tester"))
    assert "=== IIB ===" in text
    assert "Pharma" in text
    assert "+0.63%" in text
    assert "6.3" in text
    assert "Week ends" in text


def test_position_text_never_raises():
    class Broken:
        async def iib_market(self):
            raise RuntimeError("boom")

        async def iib_dashboard(self, username):
            raise RuntimeError("boom")

    text = asyncio.run(iib.position_text(Broken(), "tester"))
    assert "unavailable" in text.lower()


def test_settlement_text_row():
    c = _c()
    text, meta = asyncio.run(iib.settlement_text(c, "tester"))
    assert text is not None
    assert "=== IIB settlement ===" in text
    assert "12.4 EMP" in text
    assert "+1.24%" in text
    assert meta["emp"] == 12.4
    assert meta["weekEndsAt"].startswith("2026-12-07")
    assert meta["returnPercent"] == 1.24


def test_settlement_text_no_row():
    c = _c()
    c.leaderboard["previous"]["players"] = []
    text, meta = asyncio.run(iib.settlement_text(c, "tester"))
    assert text is None and meta is None


def test_position_text_never_raises_on_weird_shapes():
    class WeirdAPI:
        async def iib_market(self):
            return {"success": True, "active": True,
                    "week": {"endsAt": "2026-12-14T00:00:00.000Z"},
                    "prices": [{"industry": "food", "priceMicro": None}]}

        async def iib_dashboard(self, username):
            return {"success": True,
                    "dashboard": {"freePosition": "garbage-not-a-dict",
                                  "positions": ["x", 42, None]}}

    text = asyncio.run(iib.position_text(WeirdAPI(), "tester"))
    assert "=== IIB ===" in text  # graceful string, no exception


def test_settlement_text_never_raises_on_weird_shapes():
    class WeirdAPI:
        async def iib_leaderboard(self):
            return {"success": True, "previous": {"week": {},
                    "players": [{"username": "tester",
                                 "rewardMicro": "abc",
                                 "returnPercent": "not-a-number"}]}}

    text, meta = asyncio.run(iib.settlement_text(WeirdAPI(), "tester"))
    assert text is not None  # renders with "—" instead of exploding
    assert "—" in text
    assert meta["returnPercent"] is None


def test_micro_formatting():
    # board display semantics: micro units → IIC with 3-dp rounding carry
    assert iib._micro("1234567890") == "1234.568"
    assert iib._micro("999000000") == "999"
    assert iib._micro("999999940") == "1000"  # rounding carries into the integer
    assert iib._micro(None) == "?"
