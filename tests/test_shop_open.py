"""Pack opening + drop summaries (shop.py)."""

import asyncio

import shop
from shop import diff_lands, land_ids, open_sealed, summarize_open_response


def test_land_summary():
    res = {"success": True, "rewards": [
        {"type": "LAND", "land_tier": "L2", "land_id": 1234},
        {"type": "EMP", "amount": 100},
    ]}
    text = summarize_open_response(res)
    assert "L2" in text and "land" in text.lower()
    assert "100" in text


def test_blueprint_summary():
    res = {"success": True, "rewards": [
        {"type": "BLUEPRINT", "blueprint_tier": "B3", "industry": "PHARMA"},
        {"type": "RELIC", "name": "Founder Relic"},
    ]}
    text = summarize_open_response(res)
    assert "B3" in text and "PHARMA" in text
    assert "Relic" in text or "relic" in text.lower()


def test_summarize_open_response_unknown_shape():
    # nothing recognizable → still a calm one-liner, never raises
    assert "Pack opened" in summarize_open_response({"success": True, "weird": {"deep": ["x"]}})
    assert "Pack opened" in summarize_open_response("not-even-a-dict")
    assert "Pack opened" in summarize_open_response(None)
    assert "Pack opened" in summarize_open_response([1, {"nonsense": True}])


def test_summary_counts_multiple_lands():
    res = {"success": True, "rewards": [
        {"type": "LAND", "land_tier": "L1"}, {"type": "LAND", "land_tier": "L3"},
    ]}
    assert summarize_open_response(res).count("L") >= 2


def test_land_ids_and_diff():
    overview = {"lands": [
        {"land_id": 5436, "land_tier": "L1", "factories": []},
        {"land_id": 3876, "land_tier": "L2"},
        {"land_id": "999", "land_tier": "L3"},  # string id tolerated
        {"no_id": True},
    ]}
    ids = land_ids(overview)
    assert ids == {5436, 3876, 999}
    assert land_ids(None) == set()
    assert land_ids({"lands": "x"}) == set()
    assert diff_lands({1, 2}, {1, 2, 3}) == {3}
    assert diff_lands({1}, {1}) == set()


def test_open_skips_when_none_sealed():
    class C:
        calls = []

        async def unopened_packs(self, username):
            self.calls.append(("unopened", username))
            return {"username": username, "totalUnopenedPacks": 0}

        async def open_pack(self, username):
            self.calls.append(("open", username))
            return {"success": True}

    c = C()
    lines = asyncio.run(open_sealed(c, "bob"))
    assert lines == []
    assert c.calls == [("unopened", "bob")]


def test_open_loop_bounded_by_max_opens():
    class C:
        async def unopened_packs(self, username):
            return {"username": username, "totalUnopenedPacks": 5}  # never decrements

        async def open_pack(self, username):
            return {"success": True, "rewards": [{"type": "EMP", "amount": 50}]}

    lines = asyncio.run(open_sealed(C(), "bob", max_opens=6))
    assert len(lines) == 6
    assert all("50" in line for line in lines)
