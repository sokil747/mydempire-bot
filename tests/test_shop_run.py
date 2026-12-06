"""run_pack_check orchestration behavior (review-focus pinning tests)."""

import asyncio

import shop
from shop import run_pack_check

RICH = {"success": True, "username": "bob", "empBalance": 3000.0,
        "smpBalance": 9.0, "imperialFragments": 3.0}
POOR = {"success": True, "username": "bob", "empBalance": 0.0,
        "smpBalance": 3.0, "imperialFragments": 0.0}
STATUS_OK = {
    "success": True, "enabled": True, "purchasable": 2,
    "playerLimit": 3, "purchasesLast30Days": 0,
    "config": {"empCost": 500, "smpCost": 3, "fragmentCost": 1,
               "batchRemaining": 39, "batchQuantity": 50},
    "writCount": 3, "eligibleWritCount": 2, "cooldowns": [],
}
STATUS_DISABLED = {"success": True, "enabled": False, "purchasable": 0,
                   "config": {"empCost": 500, "smpCost": 3, "fragmentCost": 1,
                              "batchRemaining": 39}}


class FakeClient:
    def __init__(self):
        self.calls = []
        self.status = dict(STATUS_OK)
        self.balances = dict(RICH)
        self.sealed = 0
        self.overview = {"lands": [{"land_id": 1, "land_tier": "L1"}]}
        self.overview_after = None
        self.purchases: list[int] = []
        self.fail_purchase = False
        self.open_payload = {"success": True, "rewards": [
            {"type": "LAND", "land_tier": "L2", "land_id": 4242}]}

    async def writ_pack_status(self, username):
        self.calls.append(("status", username))
        return self.status

    async def foundry_balances(self, username):
        self.calls.append(("balances", username))
        return self.balances

    async def empire_overview(self, username):
        self.calls.append(("overview", username))
        if self.calls.count(("overview", username)) > 1 and self.overview_after is not None:
            return self.overview_after
        return self.overview

    async def writ_pack_purchase(self, username, quantity):
        self.calls.append(("purchase", username))
        self.purchases.append(quantity)
        if self.fail_purchase:
            from mde_api import MydEmpireAPIError
            raise MydEmpireAPIError("Insufficient EMP balance")
        return {"success": True, "message": f"Purchased {quantity} pack(s)."}

    async def unopened_packs(self, username):
        self.calls.append(("unopened", username))
        return {"username": username, "totalUnopenedPacks": self.sealed}

    async def open_pack(self, username):
        self.calls.append(("open", username))
        self.sealed = max(0, self.sealed - 1)
        return self.open_payload


def test_run_pack_check_affordability_gate():
    c = FakeClient()
    c.balances = dict(POOR)
    text = asyncio.run(run_pack_check(c, "bob"))
    assert text is None
    assert c.purchases == []
    assert not any(name == "purchase" for name, _ in c.calls)
    assert not any(name == "open" for name, _ in c.calls)


def test_status_disabled_zero_calls():
    c = FakeClient()
    c.status = dict(STATUS_DISABLED)
    text = asyncio.run(run_pack_check(c, "bob"))
    assert text is None
    assert c.calls == [("status", "bob")]


def test_purchase_called_once_per_tick():
    c = FakeClient()
    c.sealed = 2
    text = asyncio.run(run_pack_check(c, "bob"))
    assert c.purchases == [2]  # one POST, quantity = min(purchasable, affordable, 3)
    assert "Purchased 2" in text
    assert c.calls.count(("purchase", "bob")) == 1


def test_run_pack_check_opens_leftovers_when_not_affordable():
    """Packs sealed from an earlier tick must open even when EMP dried up."""
    c = FakeClient()
    c.balances = dict(POOR)   # 0 EMP / 3 SMP / 0 fragments → unaffordable
    c.sealed = 1
    text = asyncio.run(run_pack_check(c, "bob"))
    assert text is not None
    assert "Pack opened" in text
    assert not any(name == "purchase" for name, _ in c.calls)


def test_run_pack_check_idle_returns_none_when_nothing_to_do():
    c = FakeClient()
    c.balances = dict(POOR)
    c.sealed = 0
    assert asyncio.run(run_pack_check(c, "bob")) is None


def test_run_pack_check_purchase_credit_lag_noted():
    """Purchase POST lands but unopened-packs still reads 0 → say so."""
    c = FakeClient()
    c.sealed = 0
    text = asyncio.run(run_pack_check(c, "bob"))
    assert c.purchases == [2]
    assert "next hourly check" in text


def test_status_text_disabled_shows_sealed():
    import shop

    class C:
        async def writ_pack_status(self, username):
            return dict(STATUS_DISABLED)

        async def foundry_balances(self, username):
            return dict(POOR)

        async def unopened_packs(self, username):
            return {"username": username, "totalUnopenedPacks": 2}

    text = asyncio.run(shop.status_text(C(), "bob"))
    assert "2" in text and "sealed" in text.lower()


def test_run_pack_check_insufficient_funds_retry():
    c = FakeClient()
    c.fail_purchase = True
    text = asyncio.run(run_pack_check(c, "bob"))
    assert text is not None
    assert "Purchase failed" in text
    assert "Insufficient EMP" in text
    assert c.sealed == 0  # nothing opened after a failed purchase


def test_run_pack_check_full_flow_reports_land():
    c = FakeClient()
    c.sealed = 1
    c.overview_after = {"lands": [
        {"land_id": 1, "land_tier": "L1"},
        {"land_id": 4242, "land_tier": "L2"},
    ]}
    text = asyncio.run(run_pack_check(c, "bob"))
    assert "Pack opened: land L2" in text
    assert "New land: L2 land_id 4242" in text
