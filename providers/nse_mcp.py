"""Official NSE MCP (nse-bhavcopy) client for fast EOD quotes and market context.

Talks directly to NSE's stateless Streamable HTTP JSON-RPC endpoint with the
pipeline's shared ``aiohttp.ClientSession`` (no Akamai cookies, no API key, no
extra SDK dependency).

Scope and limits:
- ``get_bulk_quote`` accepts up to 50 symbols per call; the full watchlist runs
  in parallel chunks as a fast price fallback when Yahoo drops or lags a ticker.
- Historical bars from NSE MCP are unadjusted for splits/bonuses and carry
  ``deliveryQty: 0``, so Screener, ``providers/nse_delivery.py``, filings,
  deals, and Yahoo's adjusted history / analyst consensus remain untouched.
- NSE labels MCP data for informational/educational use only with no SLA; every
  call fails closed so an outage never breaks the briefing run.
"""

import asyncio
import datetime
import json
import math
from typing import Any, Dict, Iterable, List, Optional, Tuple

import aiohttp

from logger import log

BHAVCOPY_URL = "https://mcp.nseindia.in/bhavcopy/cm/mcp"
BULK_QUOTE_LIMIT = 50
SOURCE_NAME = "NSE MCP (nse-bhavcopy)"
SOURCE_URL = "https://www.nseindia.in/nse-mcp"
ATTRIBUTION = (
    "NSE official MCP (nse-bhavcopy); informational use only, unadjusted EOD prices"
)
_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
    "User-Agent": "india-policy-tracker/1.0",
}


def _finite(value: Any) -> Optional[float]:
    try:
        if value is None or value == "" or isinstance(value, bool):
            return None
        num = float(value)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _rounded(value: Any, digits: int = 2) -> Optional[float]:
    num = _finite(value)
    return round(num, digits) if num is not None else None


def _int_val(value: Any) -> Optional[int]:
    num = _finite(value)
    return int(num) if num is not None else None


def _parse_rpc_body(raw: str, content_type: str = "") -> Optional[Dict[str, Any]]:
    """Decode a JSON-RPC response served as JSON or Streamable HTTP SSE."""
    if not raw:
        return None
    if "text/event-stream" in (content_type or "").lower():
        data_lines = [
            line[5:].strip()
            for line in raw.splitlines()
            if line.startswith("data:") and line[5:].strip()
        ]
        if not data_lines:
            return None
        raw = data_lines[-1]
    try:
        parsed = json.loads(raw)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _extract_tool_payload(rpc_response: Any) -> Any:
    """Return parsed JSON payload from a JSON-RPC ``tools/call`` envelope."""
    if not isinstance(rpc_response, dict):
        return None
    if rpc_response.get("error"):
        return None
    result = rpc_response.get("result")
    if not isinstance(result, dict) or result.get("isError"):
        return None
    content = result.get("content")
    if not isinstance(content, list):
        return None
    for item in content:
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        if isinstance(text, str):
            text = text.strip()
            if not text or not text.startswith(("{", "[")):
                return None
            try:
                return json.loads(text)
            except ValueError:
                return None
    return None


def _watchlist_symbols(watchlist: Dict[str, Any]) -> List[str]:
    symbols = set()
    for sector, stocks in (watchlist or {}).items():
        if sector == "macro_indicators" or not isinstance(stocks, list):
            continue
        for stock in stocks:
            if not isinstance(stock, dict):
                continue
            ticker = str(stock.get("ticker") or "").strip().upper()
            if ticker:
                symbols.add(ticker)
    return sorted(symbols)


def parse_bulk_quotes(payload: Any) -> Dict[str, Dict[str, Any]]:
    """Return ``SYMBOL -> normalized quote`` from ``get_bulk_quote`` output."""
    if not isinstance(payload, dict):
        return {}
    rows = payload.get("quotes")
    if not isinstance(rows, list):
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol") or "").strip().upper()
        close = _finite(row.get("close"))
        if not symbol or close is None or close <= 0:
            continue
        out[symbol] = {
            "price": round(close, 2),
            "open": _rounded(row.get("open")),
            "high": _rounded(row.get("high")),
            "low": _rounded(row.get("low")),
            "prev_close": _rounded(row.get("prev_close")),
            "pct_change": _rounded(row.get("pct_change")),
            "volume": _int_val(row.get("volume")),
            "date": row.get("date"),
        }
    return out


def _trim_index_row(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    name = str(row.get("indexName") or "").strip()
    close = _rounded(row.get("close"))
    if not name or close is None:
        return None
    return {
        "name": name,
        "close": close,
        "pct_change": _rounded(row.get("pctChange")),
        "pe": _rounded(row.get("pe")),
        "pb": _rounded(row.get("pb")),
        "div_yield": _rounded(row.get("divYield")),
        "turnover_cr": _rounded(row.get("turnoverCr")),
    }


def _trim_valuation_stat(stat: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(stat, dict):
        return None
    current = _rounded(stat.get("current"))
    if current is None:
        return None
    return {
        "current": current,
        "min": _rounded(stat.get("min")),
        "min_date": stat.get("min_date"),
        "max": _rounded(stat.get("max")),
        "max_date": stat.get("max_date"),
        "median": _rounded(stat.get("median")),
        "mean": _rounded(stat.get("mean")),
        "percentile": _rounded(stat.get("percentile"), 1),
        "observations": _int_val(stat.get("observations")),
    }


def parse_market_context(
    index_snapshot: Any = None,
    index_valuation: Any = None,
    market_mood: Any = None,
    market_breadth: Any = None,
) -> Dict[str, Any]:
    """Assemble a compact, attribution-tagged market context dict."""
    context: Dict[str, Any] = {}
    dates: List[str] = []

    if isinstance(market_mood, dict):
        if isinstance(market_mood.get("date"), str):
            dates.append(market_mood["date"])
        benchmarks = market_mood.get("benchmarks")
        if isinstance(benchmarks, dict) and benchmarks:
            context["benchmarks"] = {
                str(name): {
                    "close": _rounded(vals.get("close")),
                    "change_pct": _rounded(vals.get("change_pct")),
                }
                for name, vals in benchmarks.items()
                if isinstance(vals, dict) and _finite(vals.get("close")) is not None
            }
        for key in ("index_breadth", "stock_breadth"):
            val = market_mood.get(key)
            if isinstance(val, dict) and val:
                context[key] = dict(val)
        vix = market_mood.get("india_vix")
        if isinstance(vix, dict) and _finite(vix.get("level")) is not None:
            context["india_vix"] = dict(vix)

    if isinstance(market_breadth, dict):
        if isinstance(market_breadth.get("date"), str):
            dates.append(market_breadth["date"])
        if _int_val(market_breadth.get("total_stocks")) is not None:
            context["market_breadth"] = {
                "date": market_breadth.get("date"),
                "total_stocks": _int_val(market_breadth.get("total_stocks")),
                "advances": _int_val(market_breadth.get("advances")),
                "declines": _int_val(market_breadth.get("declines")),
                "unchanged": _int_val(market_breadth.get("unchanged")),
                "ad_ratio": _rounded(market_breadth.get("ad_ratio")),
                "total_volume": _int_val(market_breadth.get("total_volume")),
            }

    if isinstance(index_valuation, dict):
        if isinstance(index_valuation.get("date"), str):
            dates.append(index_valuation["date"])
        pe = _trim_valuation_stat(index_valuation.get("pe"))
        pb = _trim_valuation_stat(index_valuation.get("pb"))
        div_yield = _trim_valuation_stat(index_valuation.get("div_yield_pct"))
        if pe or pb or div_yield:
            context["nifty50_valuation"] = {
                "index": index_valuation.get("index") or "Nifty 50",
                "date": index_valuation.get("date"),
                "close": _rounded(index_valuation.get("close")),
                "pe": pe,
                "pb": pb,
                "div_yield_pct": div_yield,
                "window_from": index_valuation.get("window_from"),
                "window_to": index_valuation.get("window_to"),
                "trading_days": _int_val(index_valuation.get("trading_days")),
            }

    if isinstance(index_snapshot, dict):
        if isinstance(index_snapshot.get("date"), str):
            dates.append(index_snapshot["date"])
        raw_indices = index_snapshot.get("indices")
        if isinstance(raw_indices, list):
            trimmed = [
                row
                for item in raw_indices
                if isinstance(item, dict)
                for row in (_trim_index_row(item),)
                if row is not None
            ]
            if trimmed:
                context["indices_total"] = _int_val(
                    index_snapshot.get("total_indices")
                ) or len(trimmed)
                context["indices"] = trimmed

    if not context:
        return {}

    return {
        "source": SOURCE_NAME,
        "source_url": SOURCE_URL,
        "attribution": ATTRIBUTION,
        "as_of": max(dates) if dates else None,
        **context,
    }


async def _call_tool_async(
    session,
    tool_name: str,
    arguments: Dict[str, Any],
    *,
    url: str = BHAVCOPY_URL,
    timeout: int = 15,
) -> Any:
    """Invoke one stateless NSE MCP tool; return parsed JSON or ``None``."""
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments},
    }
    try:
        async with session.post(
            url,
            json=payload,
            headers=_HEADERS,
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as resp:
            raw = await resp.text()
            if resp.status != 200:
                log.warning(f"NSE MCP {tool_name} unavailable (HTTP {resp.status}).")
                return None
            content_type = resp.headers.get("Content-Type", "")
        rpc = _parse_rpc_body(raw, content_type)
        data = _extract_tool_payload(rpc)
        if data is None:
            log.warning(f"NSE MCP {tool_name} returned an unreadable/error payload.")
        return data
    except Exception as e:  # noqa: BLE001
        log.warning(f"NSE MCP {tool_name} failed safely: {e!r}")
        return None


async def fetch_bulk_quotes_async(
    session,
    symbols: Iterable[str],
    *,
    timeout: int = 15,
) -> Dict[str, Dict[str, Any]]:
    """Fetch EOD quotes for ``symbols`` in parallel chunks of up to 50."""
    unique = sorted({str(s).strip().upper() for s in symbols or () if str(s).strip()})
    if not unique:
        return {}
    chunks = [
        unique[i : i + BULK_QUOTE_LIMIT]
        for i in range(0, len(unique), BULK_QUOTE_LIMIT)
    ]
    responses = await asyncio.gather(
        *[
            _call_tool_async(
                session, "get_bulk_quote", {"symbols": chunk}, timeout=timeout
            )
            for chunk in chunks
        ]
    )
    quotes: Dict[str, Dict[str, Any]] = {}
    for resp in responses:
        quotes.update(parse_bulk_quotes(resp))
    log.info(
        f"NSE MCP quotes: matched {len(quotes)}/{len(unique)} symbol(s) "
        f"in {len(chunks)} batch call(s)."
    )
    return quotes


async def fetch_market_context_async(session, *, timeout: int = 15) -> Dict[str, Any]:
    """Fetch index snapshot, Nifty 50 valuation, market mood, and breadth."""
    snap, val, mood, breadth = await asyncio.gather(
        _call_tool_async(session, "get_index_snapshot", {}, timeout=timeout),
        _call_tool_async(
            session,
            "get_index_valuation",
            {"indexName": "NIFTY 50", "months": 12},
            timeout=timeout,
        ),
        _call_tool_async(session, "get_market_mood", {}, timeout=timeout),
        _call_tool_async(session, "get_market_breadth", {}, timeout=timeout),
    )
    context = parse_market_context(
        index_snapshot=snap,
        index_valuation=val,
        market_mood=mood,
        market_breadth=breadth,
    )
    if context:
        log.info(
            f"NSE MCP market context: as of {context.get('as_of') or 'unknown'} "
            f"({len(context.get('indices') or [])} indices)."
        )
    else:
        log.warning("NSE MCP market context unavailable this run.")
    return context


async def fetch_nse_mcp_bundle_async(
    session, watchlist: Dict[str, Any], *, timeout: int = 15
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """Fetch bulk watchlist quotes and market context concurrently."""
    symbols = _watchlist_symbols(watchlist)
    quotes, context = await asyncio.gather(
        fetch_bulk_quotes_async(session, symbols, timeout=timeout),
        fetch_market_context_async(session, timeout=timeout),
    )
    return quotes, context


def _parse_iso(stamp: Any) -> Optional[datetime.datetime]:
    if not isinstance(stamp, str) or not stamp:
        return None
    try:
        dt = datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except ValueError:
        return None


def _needs_price_fallback(
    stock: Dict[str, Any], cutoff: Optional[datetime.datetime]
) -> bool:
    price = _finite(stock.get("price"))
    if price is None or price <= 0:
        return True
    if cutoff is None:
        return False
    fetched = _parse_iso((stock.get("_fetched") or {}).get("price"))
    return fetched is None or fetched < cutoff


def apply_mcp_price_fallback(
    watchlist: Dict[str, Any],
    quotes: Dict[str, Dict[str, Any]],
    *,
    fetched_since: Optional[str] = None,
) -> List[str]:
    """Fill missing or stale prices from NSE MCP quotes without overwriting fresh Yahoo prices."""
    if not quotes:
        return []
    from analysis.growth import _calculate_growth_pct
    from analysis.last_good import mark
    from utils import to_float

    cutoff = _parse_iso(fetched_since)
    filled: List[str] = []
    for sector, stocks in (watchlist or {}).items():
        if sector == "macro_indicators" or not isinstance(stocks, list):
            continue
        for stock in stocks:
            if not isinstance(stock, dict):
                continue
            ticker = str(stock.get("ticker") or "").strip().upper()
            if not ticker:
                continue
            quote = quotes.get(ticker)
            if not quote or not _needs_price_fallback(stock, cutoff):
                continue
            stock["price"] = f"{quote['price']:.2f}"
            mark(stock, "price")
            if to_float(stock.get("target")) is not None:
                _calculate_growth_pct(stock, quote["price"], ticker)
            filled.append(ticker)
    if filled:
        log.info(
            f"NSE MCP price fallback: filled {len(filled)} holding(s) "
            f"({', '.join(filled[:15])})."
        )
    return filled
