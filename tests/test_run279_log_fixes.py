"""Regression tests for Run #279 log noise & HTTP 429 fixes."""

import asyncio
import logging
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import utils  # noqa: E402
from analysis.growth import update_single_stock  # noqa: E402
from analysis.rotation import detect_emerging_players  # noqa: E402
from providers import screener  # noqa: E402


def test_gnews_fetch_is_paced_and_capped(monkeypatch):
    monkeypatch.setattr(utils, "_GNEWS_MIN_GAP_S", 0.05)
    monkeypatch.setattr(utils, "_GNEWS_CONCURRENCY", 2)
    active = 0
    peak = 0
    starts = []

    class _FakeResp:
        status = 200
        headers = {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def text(self):
            return "ok"

    class _FakeSession:
        def get(self, url, headers=None, timeout=15):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            starts.append(time.monotonic())
            return _FakeResp()

    async def _run():
        s = _FakeSession()
        # Wrap get to measure real async overlap while inside the gate
        orig_get = s.get

        class _SlowResp(_FakeResp):
            async def text(self):
                nonlocal active
                await asyncio.sleep(0.03)
                active -= 1
                return "ok"

        def _get(url, headers=None, timeout=15):
            orig_get(url, headers=headers, timeout=timeout)
            return _SlowResp()

        s.get = _get
        urls = [f"https://news.google.com/rss/search?q={i}" for i in range(4)]
        return await asyncio.gather(*(utils.fetch_text_async(s, u) for u in urls))

    res = asyncio.run(_run())
    assert len(res) == 4
    assert peak <= 2
    assert starts[-1] - starts[0] >= 0.10


def test_screener_peer_header_fallback_counts_without_info_spam(caplog):
    screener._PEER_LINK_FALLBACK_COUNT = 0
    html = """
    <section id="peers"><table>
      <thead><tr><th>Defence aerospace electronics</th><th>CMP Rs.</th><th>Mar Cap Rs.Cr.</th><th>Sales Qtr Rs.Cr.</th><th>Qtr Sales Var %</th></tr></thead>
      <tbody><tr><td><a href="/company/HAL/consolidated/">HAL</a></td><td>4000</td><td>260000</td><td>7000</td><td>15</td></tr></tbody>
    </table></section>
    """
    with caplog.at_level(logging.INFO):
        rows = screener.parse_peer_table(html)
    assert len(rows) == 1
    assert screener._PEER_LINK_FALLBACK_COUNT == 1
    assert not any("no recognised company header" in r.message for r in caplog.records)
    screener._PEER_LINK_FALLBACK_COUNT = 0


def test_update_single_stock_remembers_bse_symbol_fallback(monkeypatch):
    calls = []

    def _fake_fetch(symbol, fetch_price=True):
        calls.append(symbol)
        if symbol.endswith(".NS"):
            return {"price": None}
        return {"price": 1250.5}

    monkeypatch.setattr("providers.yahoo.fetch_stock_data", _fake_fetch)
    stock = {"ticker": "ASMTEC", "name": "ASM Technologies"}
    update_single_stock(stock)
    assert stock["yahoo_symbol"] == "ASMTEC.BO"
    assert stock["price"] == "1250.50"
    assert calls == ["ASMTEC.NS", "ASMTEC.BO"]

    # Second run skips .NS entirely and hits .BO directly.
    calls.clear()
    update_single_stock(stock)
    assert calls == ["ASMTEC.BO"]


def test_rotation_skips_parenthetical_aliases_and_generic_phrases():
    watchlist = {
        "surveillance_security": [
            {"ticker": "CPPLUS", "name": "Aditya Infotech (CP PLUS)"}
        ]
    }
    brief = {
        "logistics_heavy_capital": [
            {"title": "NITI Aayog pushes Maritime Infrastructure plan"},
            {"title": "Budget aims to Improve Infrastructure across ports"},
            {"title": "Afcons Infrastructure wins Rs 1,200 crore order"},
        ],
        "surveillance_security": [
            {"title": "CP PLUS launches new CCTV camera line"},
        ],
    }
    out = detect_emerging_players(brief, watchlist)
    found = [name for names in out.values() for name in names]
    assert "CP PLUS" not in found
    assert "NITI Aayog" not in found
    assert "Maritime Infrastructure" not in found
    assert "Improve Infrastructure" not in found
    assert "Afcons Infrastructure" in found


def test_clean_news_item_preserves_internal_dashes():
    from providers.rss import clean_news_item

    entry = {
        "title": "HAL - Tejas order boost - Economic Times",
        "link": "https://example.com",
        "published": "",
        "summary": "",
        "source": {"title": "Economic Times"},
    }
    item = clean_news_item(entry, "HAL")
    assert item["title"] == "HAL - Tejas order boost"
    assert item["source"] == "Economic Times"


def test_update_live_stock_prices_handles_single_ticker_multiindex_and_macro(
    monkeypatch,
):
    import pandas as pd
    import analysis.growth as growth

    cols = pd.MultiIndex.from_product([["HAL.NS", "MAKEINDIA.NS"], ["Close", "Volume"]])
    df = pd.DataFrame(
        [[4000.0, 100000.0, 165.5, 5000.0], [4100.0, 120000.0, 167.25, 6000.0]],
        index=pd.date_range("2026-12-10", periods=2),
        columns=cols,
    )
    monkeypatch.setattr(growth.yf, "download", lambda *a, **kw: df)
    monkeypatch.setattr(
        "providers.yahoo.fetch_stock_data",
        lambda sym, fetch_price=True: {"price": None},
    )
    wl = {
        "aerospace_defence": [{"ticker": "HAL", "name": "Hindustan Aeronautics"}],
        "macro_indicators": [{"ticker": "MAKEINDIA", "name": "ETF"}],
    }
    res = growth.update_live_stock_prices(wl)
    assert res["updated"] == 1 and res["total"] == 1
    assert wl["aerospace_defence"][0]["price"] == "4100.00"
    assert wl["macro_indicators"][0]["price"] == "167.25"
    assert "price" in wl["macro_indicators"][0]["_fetched"]


def test_update_live_stock_prices_single_holding_multiindex(monkeypatch):
    import pandas as pd
    import analysis.growth as growth

    cols = pd.MultiIndex.from_product([["HAL.NS"], ["Close", "Volume"]])
    df = pd.DataFrame(
        [[4000.0, 100000.0]],
        index=pd.date_range("2026-12-10", periods=1),
        columns=cols,
    )
    monkeypatch.setattr(growth.yf, "download", lambda *a, **kw: df)
    monkeypatch.setattr(
        "providers.yahoo.fetch_stock_data",
        lambda sym, fetch_price=True: {"price": None},
    )
    wl = {"aerospace_defence": [{"ticker": "HAL", "name": "HAL"}]}
    res = growth.update_live_stock_prices(wl)
    assert res["updated"] == 1 and res["total"] == 1
    assert wl["aerospace_defence"][0]["price"] == "4000.00"
