"""Settlement merge into the daily stats row (main._stats_with_iib)."""

from main import _stats_with_iib


def _base_stats():
    return {
        "date": "06/12/2026",
        "globalProductionEpDay": 1.0,
        "rewardCycleBaseEp": 2.0,
        "treasuryHealthHive": 3.0,
        "rewardPoolHive": 4.0,
        "packsSold": 0,
        "activeFactories": 88,
        "buildingFactories": 2,
        "inactiveFactories": 0,
    }


def test_merge_with_settlement():
    settled = {
        "weekId": "2", "weekEndsAt": "2026-12-07T00:00:00.000Z",
        "industry": "pharma", "emp": 12.4, "returnPercent": 1.24,
    }
    stats = _stats_with_iib(_base_stats(), settled)
    assert stats["iibTargetIndustry"] == "pharma"
    assert stats["iibEmpEarned"] == 12.4


def test_merge_without_settlement():
    stats = _stats_with_iib(_base_stats(), None)
    assert stats["iibTargetIndustry"] == ""
    assert stats["iibEmpEarned"] == ""
