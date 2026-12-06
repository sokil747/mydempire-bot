"""History row parsing + idempotent CSV cache (iib.py data layer)."""

import iib

SAMPLE = {
    "success": True,
    "week": {
        "id": 3,
        "startsAt": "2026-12-07T00:00:00.000Z",
        "endsAt": "2026-12-14T00:00:00.000Z",
    },
    "active": True,
    "history": [
        {"industry": "pharma", "intervalIndex": 84,
         "publishedAt": "2026-12-07T02:00:30.000Z", "priceMicro": "99000000",
         "signals": {"factoryBps": 1, "productionBps": 5, "demandBps": -24,
                     "randomBps": 46}},
        {"industry": "pharma", "intervalIndex": 85,
         "publishedAt": "2026-12-07T04:00:30.000Z", "priceMicro": "99100000"},
        {"industry": "pharma", "intervalIndex": 86,
         "publishedAt": "2026-12-07T06:00:30.000Z", "priceMicro": "abc"},
        {"industry": "casino", "intervalIndex": 87,
         "publishedAt": "2026-12-07T08:00:30.000Z", "priceMicro": "99000000"},
        {"industry": "food", "intervalIndex": "x",
         "publishedAt": "2026-12-07T10:00:30.000Z", "priceMicro": "99000000"},
    ],
}

SAMPLE2 = {
    "success": True, "active": True,
    "history": [
        {"industry": "food", "intervalIndex": 90,
         "publishedAt": "2026-12-07T20:00:30.000Z", "priceMicro": "99200000",
         "signals": {"factoryBps": 0, "productionBps": 2, "demandBps": 10,
                     "randomBps": -5}},
    ],
}


def test_parse_history_keeps_valid_only_signals_optional():
    rows = iib.parse_history(SAMPLE)
    assert len(rows) == 2
    full, no_sig = rows
    assert full.industry == "pharma" and full.interval_index == 84
    assert full.price_micro == 99000000
    assert full.factory_bps == 1 and full.production_bps == 5
    assert full.demand_bps == -24 and full.random_bps == 46
    assert no_sig.price_micro == 99100000
    assert no_sig.demand_bps is None and no_sig.random_bps is None


def test_csv_append_idempotent(tmp_path):
    rows = iib.parse_history(SAMPLE)
    assert len(rows) == 2
    p = tmp_path / "h.csv"
    assert iib.append_rows_csv(p, rows) == 2
    assert iib.append_rows_csv(p, rows) == 0
    # a later week's rows append; old re-offers are skipped again
    first = iib.append_rows_csv(p, iib.parse_history(SAMPLE2))
    assert first == 1
    assert iib.append_rows_csv(p, rows) == 0
    loaded = iib.load_recent(p)
    assert len(loaded) == 3
    assert loaded[0].published_at <= loaded[-1].published_at
    assert loaded[-1].interval_index == 90
    assert loaded[-1].demand_bps == 10


def test_load_skips_bad_lines(tmp_path):
    p = tmp_path / "h.csv"
    p.write_text(
        "garbage,line\n"
        "industry,interval_index,published_at,price_micro,"
        "factory_bps,production_bps,demand_bps,random_bps\n"
        "pharma,1,2026-12-07T02:00:30Z,99000000,1,5,-24,46\n"
        "pharma,2,2026-12-07T04:00:30Z,notanumber,,,,\n"
    )
    rows = iib.load_recent(p)
    assert len(rows) == 1
    assert rows[0].industry == "pharma" and rows[0].price_micro == 99000000
