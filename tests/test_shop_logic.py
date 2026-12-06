"""Pack status parsing + affordability math (shop.py pure helpers)."""

import shop
from shop import PackStatus, affordable_quantity, parse_balances, parse_pack_status

# live capture 2026-12-06 (batch 1, 39/50 remaining)
LIVE_STATUS = {
    "success": True, "enabled": True,
    "config": {"empCost": 500, "smpCost": 3, "fragmentCost": 1,
               "batchQuantity": 50, "batchRemaining": 39, "batchNumber": 1},
    "writCount": 3, "eligibleWritCount": 2,
    "cooldowns": [{"writNftId": 3948, "cooldownUntil": "2027-01-05T14:17:09.955Z"}],
    "purchasesLast30Days": 1, "playerLimit": 3, "playerRemaining": 2,
    "purchasable": 2,
}

LIVE_BALANCES = {
    "success": True, "username": "stranger27",
    "empBalance": 1003.0, "smpBalance": 3, "imperialFragments": 0,
}


def test_parse_pack_status_live_shape():
    st = parse_pack_status(LIVE_STATUS)
    assert st.enabled is True and st.purchasable == 2
    assert st.emp_cost == 500 and st.smp_cost == 3 and st.fragment_cost == 1
    assert st.batch_remaining == 39


def test_parse_pack_status_malformed():
    st = parse_pack_status(None)
    assert st.enabled is False and st.purchasable == 0
    st2 = parse_pack_status({"success": True})
    assert st2.enabled is False and st2.purchasable == 0


def test_parse_balances():
    assert parse_balances(LIVE_BALANCES) == (1003.0, 3.0, 0.0)
    assert parse_balances(None) == (0.0, 0.0, 0.0)


def test_affordable_two_packs_at_exact_recipe():
    st = parse_pack_status(LIVE_STATUS)
    n = affordable_quantity(st, emp=1000.0, smp=6.0, fragments=2.0, max_packages=3)
    assert n == 2  # purchasable caps at 2


def test_affordable_one_when_short():
    st = parse_pack_status(LIVE_STATUS)
    assert affordable_quantity(st, emp=600.0, smp=3.0, fragments=1.0, max_packages=3) == 1
    assert affordable_quantity(st, emp=600.0, smp=3.0, fragments=0.0, max_packages=3) == 0


def test_affordable_none_when_disabled_or_starved():
    st = parse_pack_status(LIVE_STATUS)
    starved = PackStatus(enabled=False, purchasable=2, emp_cost=500,
                         smp_cost=3, fragment_cost=1, batch_remaining=39, raw={})
    assert affordable_quantity(starved, 5000, 30, 10, 3) == 0
    assert affordable_quantity(st, emp=0, smp=0, fragments=0, max_packages=3) == 0
    # batch remaining caps too
    low_batch = PackStatus(enabled=True, purchasable=5, emp_cost=500,
                           smp_cost=3, fragment_cost=1, batch_remaining=0, raw={})
    assert affordable_quantity(low_batch, 5000, 30, 10, 3) == 0
