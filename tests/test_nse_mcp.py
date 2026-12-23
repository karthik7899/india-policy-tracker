"""Unit tests for providers/nse_mcp.py."""

import asyncio
import json

from providers import nse_mcp


class _FakeResponse:
    def __init__(self, body, status=200, content_type="application/json"):
        self._body = body
        self.status = status
        self.headers = {"Content-Type": content_type}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def text(self):
        return self._body


class _FakeSession:
    def __init__(self, handler):
        self._handler = handler
        self.calls = []

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append((url, json))
        return self._handler(url, json)


def _rpc_ok(payload, *, sse=False):
    envelope = {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"content": [{"text": json.dumps(payload)}]},
    }
    if sse:
        return _FakeResponse(
            f"event: message\ndata: {json.dumps(envelope)}\n\n",
            content_type="text/event-stream",
        )
    return _FakeResponse(json.dumps(envelope))


def test_parse_bulk_quotes_normalizes_and_skips_bad_rows():
    parsed = nse_mcp.parse_bulk_quotes(
        {
            "quotes": [
                {
                    "symbol": "bel",
                    "close": 426.126,
                    "open": 420,
                    "high": 430,
                    "low": 418,
                    "prev_close": 421.5,
                    "pct_change": 1.1,
                    "volume": 123456,
                    "date": "2026-12-23",
                },
                {"symbol": "ZERO", "close": 0},
                {"symbol": "BAD", "close": "nope"},
                {"symbol": "", "close": 100},
                {"symbol": "INF", "close": float("inf")},
                "garbage",
            ]
        }
    )
    assert list(parsed.keys()) == ["BEL"]
    assert parsed["BEL"] == {
        "price": 426.13,
        "open": 420.0,
        "high": 430.0,
        "low": 418.0,
        "prev_close": 421.5,
        "pct_change": 1.1,
        "volume": 123456,
        "date": "2026-12-23",
    }
    assert nse_mcp.parse_bulk_quotes(None) == {}


def test_parse_market_context_compacts_fields_and_handles_empty():
    ctx = nse_mcp.parse_market_context(
        index_snapshot={
            "date": "2026-12-23",
            "total_indices": 153,
            "indices": [
                {
                    "indexName": "Nifty 50",
                    "close": 25526.0,
                    "pctChange": 0.24,
                    "pe": 20.79,
                    "pb": 3.13,
                    "divYield": 1.34,
                    "turnoverCr": 21656.58,
                },
                {"indexName": "", "close": 100},
            ],
        },
        index_valuation={
            "index": "Nifty 50",
            "date": "2026-12-23",
            "close": 25526.0,
            "pe": {
                "current": 20.79,
                "min": 18.99,
                "min_date": "2026-10-28",
                "max": 22.92,
                "max_date": "2026-01-02",
                "median": 20.71,
                "mean": 20.81,
                "percentile": 54.52,
                "observations": 246,
            },
            "window_from": "2025-12-23",
            "window_to": "2026-12-23",
            "trading_days": 246,
        },
        market_mood={
            "date": "2026-12-23",
            "benchmarks": {"Nifty 50": {"close": 25526.0, "change_pct": 0.24}},
            "index_breadth": {"up": 125, "down": 20, "reading": "broad advance"},
            "stock_breadth": {"up": 1580, "down": 1378, "reading": "mixed"},
            "india_vix": {"level": 13.07, "change_1d_pct": -2.28},
            "method": "long text dropped",
        },
        market_breadth={
            "date": "2026-12-22",
            "total_stocks": 3767,
            "advances": 958,
            "declines": 2710,
            "unchanged": 99,
            "ad_ratio": 0.354,
            "total_volume": 5037196440,
        },
    )
    assert ctx["source"] == nse_mcp.SOURCE_NAME
    assert ctx["as_of"] == "2026-12-23"
    assert ctx["indices_total"] == 153
    assert len(ctx["indices"]) == 1
    assert ctx["nifty50_valuation"]["pe"]["percentile"] == 54.5
    assert ctx["india_vix"]["level"] == 13.07
    assert ctx["market_breadth"]["ad_ratio"] == 0.35
    assert "method" not in ctx
    assert nse_mcp.parse_market_context() == {}


def test_rpc_response_handles_sse_and_rejects_errors():
    sse_resp = nse_mcp._parse_rpc_body(
        'event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{"content":[{"text":"{\\"ok\\":true}"}]}}\n\n',
        "text/event-stream",
    )
    assert nse_mcp._extract_tool_payload(sse_resp) == {"ok": True}
    assert nse_mcp._extract_tool_payload({"error": {"code": -32000}}) is None
    assert (
        nse_mcp._extract_tool_payload(
            {"result": {"isError": True, "content": [{"text": "{}"}]}}
        )
        is None
    )
    assert (
        nse_mcp._extract_tool_payload(
            {"result": {"content": [{"text": "java.lang.NullPointerException: boom"}]}}
        )
        is None
    )


def test_fetch_bulk_quotes_chunks_and_survives_partial_failure():
    symbols = [f"S{i:03d}" for i in range(120)]

    def handler(url, body):
        chunk = body["params"]["arguments"]["symbols"]
        if len(chunk) == 20:
            return _FakeResponse("bad gateway", status=502)
        return _rpc_ok(
            {
                "quotes": [
                    {"symbol": s, "close": 100.0, "date": "2026-12-23"} for s in chunk
                ]
            },
            sse=(chunk[0] == "S050"),
        )

    session = _FakeSession(handler)
    quotes = asyncio.run(nse_mcp.fetch_bulk_quotes_async(session, symbols + ["S000"]))
    assert len(session.calls) == 3
    assert [len(c[1]["params"]["arguments"]["symbols"]) for c in session.calls] == [
        50,
        50,
        20,
    ]
    assert len(quotes) == 100


def test_fetch_bundle_excludes_macro_and_tolerates_context_errors():
    wl = {
        "defence": [{"ticker": "hal"}, {"ticker": "BEL"}],
        "macro_indicators": [{"ticker": "NIFTYBEES"}],
    }

    def handler(url, body):
        name = body["params"]["name"]
        if name == "get_bulk_quote":
            return _rpc_ok(
                {"quotes": [{"symbol": "HAL", "close": 4000.0, "date": "2026-12-23"}]}
            )
        if name == "get_market_mood":
            return _rpc_ok({"date": "2026-12-23", "india_vix": {"level": 13.0}})
        return _FakeResponse("error", status=500)

    session = _FakeSession(handler)
    quotes, context = asyncio.run(nse_mcp.fetch_nse_mcp_bundle_async(session, wl))
    bulk_args = [
        c[1]["params"]["arguments"]["symbols"]
        for c in session.calls
        if c[1]["params"]["name"] == "get_bulk_quote"
    ]
    assert bulk_args == [["BEL", "HAL"]]
    assert quotes["HAL"]["price"] == 4000.0
    assert context["india_vix"]["level"] == 13.0
    assert "indices" not in context


def test_apply_mcp_price_fallback_preserves_fresh_yahoo_and_fills_missing_or_stale():
    wl = {
        "defence": [
            {
                "ticker": "FRESH",
                "price": "100.00",
                "_fetched": {"price": "2026-12-23T12:00:05+00:00"},
            },
            {
                "ticker": "STALE",
                "price": "200.00",
                "target": "250.00",
                "_fetched": {"price": "2026-12-22T01:00:00+00:00"},
            },
            {"ticker": "MISSING", "price": None},
            {"ticker": "NOQUOTE", "price": None},
        ],
        "macro_indicators": [{"ticker": "NIFTYBEES", "price": None}],
    }
    quotes = {
        "FRESH": {"price": 999.0},
        "STALE": {"price": 200.0},
        "MISSING": {"price": 350.5},
        "NIFTYBEES": {"price": 260.0},
    }
    filled = nse_mcp.apply_mcp_price_fallback(
        wl, quotes, fetched_since="2026-12-23T12:00:00+00:00"
    )
    assert filled == ["STALE", "MISSING"]
    assert wl["defence"][0]["price"] == "100.00"
    assert wl["defence"][1]["price"] == "200.00"
    assert wl["defence"][1]["_fetched"]["price"] != "2026-12-22T01:00:00+00:00"
    assert wl["defence"][1]["growth_pct"] == "+25.0%"
    assert wl["defence"][2]["price"] == "350.50"
    assert "_fetched" in wl["defence"][2]
    assert wl["defence"][3]["price"] is None
    assert wl["macro_indicators"][0]["price"] is None
