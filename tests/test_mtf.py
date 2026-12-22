from providers.mtf import apply_mtf, parse_mtf_payload


def test_parse_mtf_payload_normalizes_stock_book_and_change():
    payload = {
        "meta": {"as_of": "2026-11-13"},
        "stocks": [
            {
                "symbol": "BDL",
                "outstanding_cr": "245.60",
                "change_1m_pct": "18.4",
                "change_1w_pct": "-2.1",
                "rank": 27,
            },
            {"symbol": "UNKNOWN", "outstanding_cr": None},
            {"symbol": "", "outstanding_cr": 10},
        ],
    }
    rows = parse_mtf_payload(payload)
    assert rows["BDL"]["mtf_outstanding_cr"] == 245.6
    assert rows["BDL"]["mtf_change_1m_pct"] == 18.4
    assert rows["BDL"]["mtf_change_1w_pct"] == -2.1
    assert rows["BDL"]["mtf_as_of"] == "2026-11-13"
    assert rows["BDL"]["mtf_status"] == "available"
    assert rows["BDL"]["mtf_source_url"].endswith("/methodology")
    assert "UNKNOWN" not in rows


def test_parse_mtf_payload_does_not_turn_missing_or_negative_book_into_zero():
    assert (
        parse_mtf_payload({"stocks": [{"symbol": "A", "outstanding_cr": None}]}) == {}
    )
    assert parse_mtf_payload({"stocks": [{"symbol": "A", "outstanding_cr": -2}]}) == {}


def test_apply_mtf_only_updates_matched_holdings_and_preserves_unknowns():
    watchlist = {
        "industry": [
            {"ticker": "BDL", "screener": {"pe_ratio": 30}},
            {"ticker": "ABC", "screener": {"pe_ratio": 20}},
        ]
    }
    rows = {
        "BDL": {
            "mtf_outstanding_cr": 245.6,
            "mtf_status": "available",
            "mtf_source": "test",
        }
    }
    assert apply_mtf(watchlist, rows) == 1
    assert watchlist["industry"][0]["screener"]["mtf_outstanding_cr"] == 245.6
    assert watchlist["industry"][1]["screener"] == {"pe_ratio": 20}
    assert "mtf" in watchlist["industry"][0]["_fetched"]
    assert "_fetched" not in watchlist["industry"][1]


def test_fetch_mtf_uses_fetch_text_async_and_warns_on_errors_and_truncation(
    monkeypatch,
):
    import asyncio
    import json
    from unittest.mock import patch
    from providers import mtf

    called = {}

    async def fake_ok(session, url, timeout=20):
        called["url"] = url
        stocks = [
            {"symbol": f"S{i}", "outstanding_cr": float(i + 1)} for i in range(1000)
        ]
        stocks[0]["symbol"] = "BDL"
        return 200, json.dumps({"stocks": stocks})

    monkeypatch.setattr("utils.fetch_text_async", fake_ok)
    with patch.object(mtf, "log") as mock_log:
        rows = asyncio.run(mtf.fetch_mtf_async(None, {"sec": [{"ticker": "BDL"}]}))
    assert called["url"] == mtf.API_URL
    assert "BDL" in rows
    assert any("truncated" in str(c) for c in mock_log.warning.call_args_list)

    async def fake_503(session, url, timeout=20):
        return 503, ""

    monkeypatch.setattr("utils.fetch_text_async", fake_503)
    with patch.object(mtf, "log") as mock_log:
        assert (
            asyncio.run(mtf.fetch_mtf_async(None, {"sec": [{"ticker": "BDL"}]})) == {}
        )
    mock_log.warning.assert_called_once()

    async def fake_boom(session, url, timeout=20):
        raise TimeoutError("timed out")

    monkeypatch.setattr("utils.fetch_text_async", fake_boom)
    with patch.object(mtf, "log") as mock_log:
        assert (
            asyncio.run(mtf.fetch_mtf_async(None, {"sec": [{"ticker": "BDL"}]})) == {}
        )
    mock_log.warning.assert_called_once()


def test_parse_mtf_payload_supports_live_camelcase_schema():
    """Exact shape from margintradingfacility.com/api/stocks on 2026-12-22."""
    payload = {
        "asOf": "17 Dec 2026",
        "exchange": "NSE",
        "totalFundedStocks": 2262,
        "count": 1,
        "stocks": [
            {
                "sym": "RELIANCE",
                "outstandingCr": 4876.3139,
                "chg7d": -2.72,
                "chg30d": -7.50,
                "exposureGrowth7": 3.1005,
                "exposureGrowth30": 5.438,
            }
        ],
    }
    rows = parse_mtf_payload(payload)
    assert rows["RELIANCE"]["mtf_outstanding_cr"] == 4876.31
    assert rows["RELIANCE"]["mtf_as_of"] == "17 Dec 2026"
    # Must read exposureGrowth (MTF book), not chg7d/chg30d (stock price).
    assert rows["RELIANCE"]["mtf_change_1w_pct"] == 3.1
    assert rows["RELIANCE"]["mtf_change_1m_pct"] == 5.44
    assert rows["RELIANCE"]["mtf_status"] == "available"


def test_fetch_mtf_warns_when_total_funded_exceeds_returned_rows(monkeypatch):
    import asyncio
    import json
    from unittest.mock import patch
    from providers import mtf

    async def fake_capped(session, url, timeout=20):
        return 200, json.dumps(
            {
                "asOf": "17 Dec 2026",
                "totalFundedStocks": 2262,
                "stocks": [{"sym": "RELIANCE", "outstandingCr": 4876.31}],
            }
        )

    monkeypatch.setattr("utils.fetch_text_async", fake_capped)
    with patch.object(mtf, "log") as mock_log:
        rows = asyncio.run(mtf.fetch_mtf_async(None, {"sec": [{"ticker": "RELIANCE"}]}))
    assert "RELIANCE" in rows
    assert any("1 of 2262" in str(c) for c in mock_log.warning.call_args_list)
