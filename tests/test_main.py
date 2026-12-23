import unittest
from unittest.mock import patch
import main


class TestSaveDataForDashboard(unittest.TestCase):
    @patch("utils.atomic_write_json")
    def test_save_data_for_dashboard(self, mock_atomic_write):
        brief_data = {
            "policy_news": ["policy"],
            "market_news": ["market"],
            "emerging_players": ["player"],
            "curation_log": ["log"],
        }
        watchlist = {"AAPL": {"name": "Apple"}}

        if hasattr(main, "log"):
            with patch("main.log.info") as mock_log:
                main.save_data_for_dashboard(brief_data, watchlist)
        else:
            main.save_data_for_dashboard(brief_data, watchlist)

        self.assertTrue(mock_atomic_write.called)
        self.assertEqual(mock_atomic_write.call_args[0][1], "dashboard_data.json")

        args, kwargs = mock_atomic_write.call_args
        output_data = args[0]

        self.assertIn("last_updated", output_data)
        self.assertIn("watchlist", output_data)
        self.assertEqual(output_data["watchlist"], watchlist)

        # Accommodate both implementations
        if "news" in output_data:
            self.assertEqual(output_data["news"], ["policy", "market"])
            self.assertEqual(output_data["emerging_players"], ["player"])
            self.assertEqual(output_data["curation_log"], ["log"])
        else:
            self.assertEqual(output_data["briefing"], brief_data)
            self.assertIn("sectors", output_data)


if __name__ == "__main__":
    unittest.main()


def test_run_pipeline_shares_session_overlaps_io_and_reuses_nse_bundle(monkeypatch):
    import asyncio
    from unittest.mock import MagicMock

    order = []
    seen_sessions = {}
    screener_started = asyncio.Event()
    delivery_done = asyncio.Event()
    mtf_done = asyncio.Event()
    nse_mcp_done = asyncio.Event()

    class _FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    fake_session = _FakeSession()
    wl = {
        "aerospace_defence": [
            {"ticker": "HAL", "name": "Hindustan Aeronautics", "price": "4000.00"}
        ]
    }
    nse_filings_sample = [
        {
            "company": "Hindustan Aeronautics",
            "filing": "Order win",
            "industry": "aerospace_defence",
            "date": "22 Dec 2026",
            "source": "NSE",
            "link": "https://nsearchives.nseindia.com/x.pdf",
        }
    ]
    override_seen = {}

    async def fake_all_feeds():
        return {"aerospace_defence": []}

    async def fake_screener(watchlist, entrants=(), session=None):
        seen_sessions["screener"] = session
        order.append("screener_start")
        screener_started.set()
        await asyncio.wait_for(
            asyncio.gather(delivery_done.wait(), mtf_done.wait(), nse_mcp_done.wait()),
            timeout=1.0,
        )
        watchlist["aerospace_defence"][0]["screener"] = {"pe_ratio": 35.0}
        order.append("screener_end")
        return {}, []

    async def fake_delivery(session):
        seen_sessions["delivery"] = session
        await asyncio.wait_for(screener_started.wait(), timeout=1.0)
        order.append("delivery_fetched")
        delivery_done.set()
        return {
            "HAL": {
                "deliv_pct": 55.0,
                "turnover_cr": 10.0,
                "trades": 500,
                "series": "EQ",
            }
        }

    async def fake_mtf(session, watchlist):
        seen_sessions["mtf"] = session
        await asyncio.wait_for(screener_started.wait(), timeout=1.0)
        order.append("mtf_fetched")
        mtf_done.set()
        return {"HAL": {"mtf_outstanding_cr": 120.0, "mtf_status": "available"}}

    async def fake_nse_mcp(session, watchlist):
        seen_sessions["nse_mcp"] = session
        await asyncio.wait_for(screener_started.wait(), timeout=1.0)
        order.append("nse_mcp_fetched")
        nse_mcp_done.set()
        return {"HAL": {"price": 4010.0, "date": "2026-12-23"}}, {"as_of": "2026-12-23"}

    def fake_apply_delivery(watchlist, rows):
        order.append("apply_delivery")
        watchlist["aerospace_defence"][0]["screener"]["deliv_pct"] = 55.0
        return 1

    def fake_apply_mtf(watchlist, rows):
        order.append("apply_mtf")
        watchlist["aerospace_defence"][0]["screener"]["mtf_status"] = "available"
        return 1

    def fake_apply_mcp_fallback(watchlist, quotes, fetched_since=None):
        order.append("apply_mcp_fallback")
        return []

    def fake_restore(watchlist, prior):
        order.append("last_good_restore")
        return {"kept": 0, "holdings": 0, "dropped": 0, "oldest": None}

    def fake_nse_bundle(watchlist, symbols=()):
        order.append(("nse_bundle", tuple(symbols)))
        return nse_filings_sample, {"events": [], "published": {}, "errors": []}

    async def fake_exchange_filings(
        session, watchlist, held_out=None, nse_filings_override=None
    ):
        seen_sessions["filings"] = session
        override_seen["filings"] = nse_filings_override
        return nse_filings_override or []

    async def fake_empty_list(*a, **kw):
        return []

    async def fake_empty_pair(*a, **kw):
        return [], []

    async def fake_zero(*a, **kw):
        return 0

    class _FakeStore:
        def __init__(self):
            self.data = {"briefing": {}}

        def deduplicate_and_merge(self, category, items, keys):
            return list(items)

    monkeypatch.setattr(main.aiohttp, "ClientSession", lambda: fake_session)
    monkeypatch.setattr(main, "load_watchlist", lambda: wl)
    monkeypatch.setattr(main, "save_watchlist", lambda *a, **kw: None)
    monkeypatch.setattr(main, "save_data_for_dashboard", lambda *a, **kw: None)
    monkeypatch.setattr(main, "load_isin_master", lambda: {"HAL": "INE066F01020"})
    monkeypatch.setattr(main, "load_registered_names", lambda: {})
    monkeypatch.setattr(main, "fetch_all_feeds_async", fake_all_feeds)
    monkeypatch.setattr(main, "auto_curate_watchlist", lambda *a, **kw: ({}, []))
    monkeypatch.setattr(
        main,
        "update_live_stock_prices",
        lambda *a, **kw: {"updated": 1, "total": 1, "weekly_closes": {}},
    )
    monkeypatch.setattr(main, "fetch_all_screener_fundamentals", fake_screener)
    monkeypatch.setattr(main, "fetch_delivery_async", fake_delivery)
    monkeypatch.setattr(main, "fetch_mtf_async", fake_mtf)
    monkeypatch.setattr(main, "fetch_nse_mcp_bundle_async", fake_nse_mcp)
    monkeypatch.setattr(main, "apply_delivery", fake_apply_delivery)
    monkeypatch.setattr(main, "apply_mtf", fake_apply_mtf)
    monkeypatch.setattr(main, "apply_mcp_price_fallback", fake_apply_mcp_fallback)
    monkeypatch.setattr(main.last_good, "restore", fake_restore)
    monkeypatch.setattr(
        "providers.nse_announcements.fetch_filings_and_calendar", fake_nse_bundle
    )
    monkeypatch.setattr(main, "fetch_exchange_filings_async", fake_exchange_filings)
    monkeypatch.setattr(main, "scrape_pib_pli_approvals_async", fake_empty_list)
    monkeypatch.setattr(main, "fetch_advanced_rss_feeds_async", fake_empty_pair)
    monkeypatch.setattr(main, "check_sebi_sid_filings_async", fake_empty_list)
    monkeypatch.setattr(main, "fetch_institutional_activity_async", fake_empty_list)
    monkeypatch.setattr(main, "fetch_nse_deals_async", fake_empty_list)

    async def fake_bse_deals(session, watchlist):
        seen_sessions["bse_deals"] = session
        return []

    monkeypatch.setattr(main, "fetch_bse_deals_async", fake_bse_deals)
    monkeypatch.setattr(main, "refresh_isin_master_async", fake_zero)
    monkeypatch.setattr(main, "fetch_global_event_feeds_async", fake_empty_list)
    monkeypatch.setattr(main, "fetch_state_policy_async", fake_empty_list)
    monkeypatch.setattr(
        "providers.publisher_feeds.fetch_publisher_news_async", fake_empty_list
    )
    monkeypatch.setattr("history.store.HistoryStore", _FakeStore)
    monkeypatch.setattr("history.store.write_coverage_sidecars", lambda *a: 0)
    monkeypatch.setattr("analysis.entrant_watch.load_watched", lambda: [])
    monkeypatch.setattr("analysis.entrant_watch.save_watched", lambda *a: None)
    monkeypatch.setattr(main.postmortem, "load_ledger", lambda: [])
    monkeypatch.setattr(main.postmortem, "save_ledger", lambda *a: None)
    monkeypatch.setattr(
        main.postmortem, "score_pending_decisions", lambda *a, **kw: None
    )
    monkeypatch.setattr(main, "build_dashboard_views", lambda *a, **kw: None)
    monkeypatch.setattr("analysis.track_record.build_track_record", lambda *a, **kw: {})
    monkeypatch.setattr(
        "analysis.backtesting.build_institutional_baseline", lambda *a, **kw: []
    )
    monkeypatch.setattr(
        "analysis.input_cost.compute_input_cost_shock",
        lambda *a, **kw: {"sectors": {}, "inputs": {}, "unmeasured": []},
    )
    monkeypatch.setattr(
        "analysis.llm_reader.read_headlines",
        lambda *a, **kw: (
            {},
            {"read": 0, "cached": 0, "pending": 0, "skipped": "test", "model": None},
        ),
    )
    monkeypatch.setattr(
        "analysis.llm_reader.reconcile",
        lambda events, *a, **kw: (
            events,
            {"corroborated": 0, "disagreed": 0, "llm_only": 0},
        ),
    )
    monkeypatch.setattr(
        "analysis.thesis_check.run_thesis_check",
        lambda *a, **kw: {"status": {"skipped": "test"}, "items": {}},
    )
    monkeypatch.setattr(
        "analysis.company_research.build_company_research",
        lambda *a, **kw: {"status": {"skipped": "test"}, "companies": {}},
    )
    monkeypatch.setattr("analysis.portfolio.build_portfolios", lambda *a, **kw: {})
    monkeypatch.setattr(
        "analysis.early_warning.generate_early_warnings", lambda *a, **kw: []
    )
    monkeypatch.setattr(
        "analysis.entity_graph.record_partner_proposals", lambda *a, **kw: None
    )
    monkeypatch.setattr(
        "analysis.entity_graph.record_supply_chain_proposals", lambda *a, **kw: None
    )
    monkeypatch.setattr(
        "analysis.entity_graph.drop_namesake_proposals", lambda *a, **kw: None
    )
    monkeypatch.setattr(
        "analysis.entity_graph.harvest_partner_edges", lambda *a, **kw: None
    )
    monkeypatch.setattr(
        main,
        "build_briefing_email",
        lambda *a, **kw: {"subject": "test", "html": "<p>ok</p>", "text": "ok"},
    )
    monkeypatch.setattr(main, "send_email", MagicMock())
    monkeypatch.setattr("health.log_run_health", lambda *a, **kw: True)

    assert asyncio.run(main.run_pipeline()) is True
    assert seen_sessions == {
        "screener": fake_session,
        "delivery": fake_session,
        "mtf": fake_session,
        "nse_mcp": fake_session,
        "bse_deals": fake_session,
        "filings": fake_session,
    }
    assert order.index("screener_end") < order.index("apply_delivery")
    assert order.index("screener_end") < order.index("apply_mtf")
    assert order.index("screener_end") < order.index("apply_mcp_fallback")
    assert order.index("apply_delivery") < order.index("last_good_restore")
    assert order.index("apply_mtf") < order.index("last_good_restore")
    assert order.index("apply_mcp_fallback") < order.index("last_good_restore")
    assert ("nse_bundle", ("HAL",)) in order
    assert override_seen["filings"] == nse_filings_sample
