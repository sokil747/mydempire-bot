"""Target-first burn ordering + per-industry PV bookkeeping (iib.py)."""

from iib import burn_summary, order_by_industry, pv_by_industry

ITEMS = [
    {"id": 1, "industry": "FOOD", "final_value": 100.0},
    {"id": 2, "industry": "PHARMA", "final_value": 300.0},
    {"id": 3, "industry": "PHARMA", "final_value": 50.0},
    {"id": 4, "industry": "TEXTILE", "final_value": 80.0},
]


def test_order_target_first_by_pv_desc():
    out = order_by_industry(ITEMS, "pharma")
    ids = [i["id"] for i in out]
    assert ids == [2, 3, 1, 4]  # pharma PV desc, then the rest PV desc


def test_order_none_is_identity():
    out = order_by_industry(ITEMS, None)
    assert [i["id"] for i in out] == [i["id"] for i in ITEMS]


def test_order_unknown_industry_is_identity():
    out = order_by_industry(ITEMS, "casino")
    assert [i["id"] for i in out] == [i["id"] for i in ITEMS]


def test_items_not_mutated():
    original = [i.copy() for i in ITEMS]
    order_by_industry(ITEMS, "pharma")
    assert [i["id"] for i in ITEMS] == [i["id"] for i in original]


def test_pv_by_industry():
    pv = pv_by_industry(ITEMS)
    assert pv == {"food": 100.0, "pharma": 350.0, "textile": 80.0}


def test_pv_by_industry_empty_and_malformed():
    assert pv_by_industry([]) == {}
    assert pv_by_industry([{"id": 9}, {"id": 8, "final_value": "x"}]) == {}


def test_burn_summary():
    line = burn_summary(ITEMS, "pharma")
    assert "target=pharma" in line
    assert "pharma 350" in line
