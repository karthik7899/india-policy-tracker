import math
import threading
import yfinance as yf

from utils import to_float

_TICKER_CACHE = {}
_CACHE_LOCK = threading.Lock()


def get_cached_ticker(yahoo_ticker):
    """Retrieves a cached yf.Ticker object for the pipeline run.

    Deliberately takes no session argument: yfinance's YfData is a
    process-wide singleton with its own pooled, curl_cffi-backed session.
    Passing a plain requests.Session reassigns that shared session (racy
    under threads) and drops browser-impersonation headers, causing silent
    fetch failures. Let yfinance manage its own session.
    """
    with _CACHE_LOCK:
        if yahoo_ticker not in _TICKER_CACHE:
            _TICKER_CACHE[yahoo_ticker] = yf.Ticker(yahoo_ticker)
        return _TICKER_CACHE[yahoo_ticker]


def frame_for_symbol(frame, symbol):
    """Extract one symbol's OHLCV frame from a ``yf.download`` result.

    yfinance 1.x keeps ``(ticker, field)`` MultiIndex columns even when a
    single symbol is requested, so branching on ``len(symbols) == 1`` silently
    returns no ``Close`` column. Inspecting ``columns.nlevels`` handles both
    shapes.
    """
    cols = getattr(frame, "columns", None)
    if cols is None:
        return None
    if getattr(cols, "nlevels", 1) > 1:
        return frame[symbol] if symbol in cols.get_level_values(0) else None
    return frame


def fetch_stock_data(yahoo_ticker, timeout=10, fetch_price=True):
    """
    Fetches stock data from Yahoo Finance and normalizes the fields.
    Returns a dictionary of normalized metrics.
    """
    ticker_obj = get_cached_ticker(yahoo_ticker)
    data = {
        "price": None,
        "rating": "N/A",
        "revenue_growth": None,
        "earnings_growth": None,
        "analyst_count": None,
        "target_median": None,
        "target_high": None,
        "target_low": None,
        "target": None,
        "rec_score": None,
    }

    # Fetch price
    if fetch_price:
        try:
            hist = ticker_obj.history(period="1d", timeout=timeout)
            if not hist.empty:
                close_val = to_float(hist["Close"].iloc[-1])
                if close_val is not None and math.isfinite(close_val):
                    data["price"] = close_val
        except Exception:
            pass

    try:
        info = ticker_obj.info
    except Exception:
        info = None
    if isinstance(info, dict) and info:
        _parse_targets(data, info)
        _parse_recommendations(data, info)
        _parse_growth_metrics(data, info)
        _parse_profile(data, info)

    return data


def _parse_profile(data, info):
    """What the company does, for analysis/sector_fit.py: Yahoo's industry
    and the keyword groups its business summary carries. The summary itself
    is not kept — a paragraph per holding would bloat watchlist.json for the
    sake of a handful of words."""
    from analysis.sector_fit import capabilities, keywords

    industry = info.get("industry")
    if industry:
        data["yahoo_industry"] = str(industry)
    summary = info.get("longBusinessSummary")
    if summary:
        data["business_keywords"] = keywords(summary)
        caps = capabilities(summary)
        if caps:
            data["capabilities"] = caps


def _parse_targets(data, info):
    median_target = to_float(info.get("targetMedianPrice"))
    mean_target = to_float(info.get("targetMeanPrice"))
    high_target = to_float(info.get("targetHighPrice"))
    low_target = to_float(info.get("targetLowPrice"))
    analyst_count = to_float(info.get("numberOfAnalystOpinions"))

    if analyst_count and analyst_count > 0:
        data["analyst_count"] = int(analyst_count)

    chosen_target = None
    if median_target and median_target > 0:
        chosen_target = median_target
        data["target_median"] = f"{chosen_target:.2f}"
    if mean_target and mean_target > 0:
        if chosen_target is None:
            chosen_target = mean_target
        data["target"] = f"{mean_target:.2f}"
    if chosen_target:
        data["target"] = f"{chosen_target:.2f}"

    if high_target and high_target > 0:
        data["target_high"] = f"{high_target:.2f}"
    if low_target and low_target > 0:
        data["target_low"] = f"{low_target:.2f}"


def consensus_target(info):
    """The analysts' price target, by the rule holdings use (the median, else
    the mean), or None where no analyst covers the stock."""
    data = {"analyst_count": None, "target": None}
    _parse_targets(data, info or {})
    return float(data["target"]) if data["analyst_count"] and data["target"] else None


def has_analyst_consensus(stock):
    """Whether a holding's target is the analysts', rather than the pipeline's
    own estimate (dashboard/builder.py) or none at all."""
    from utils import to_float

    return bool(to_float(stock.get("analyst_count"))) and bool(stock.get("target"))


def recommendation(info):
    """The analysts' recommendation as shown ("Strong Buy"), or "N/A".

    Yahoo says "none" where nobody recommends anything, and title-cased it
    read as a rating: 17 holdings' pages said "None" on 24 Oct.
    """
    key = str((info or {}).get("recommendationKey") or "").strip()
    return "N/A" if key.lower() in ("", "none") else key.replace("_", " ").title()


def _parse_recommendations(data, info):
    data["rating"] = recommendation(info)
    rec_mean = to_float(info.get("recommendationMean"))
    if rec_mean is not None:
        data["rec_score"] = round(rec_mean, 1)


def _parse_growth_metrics(data, info):
    rev_growth = to_float(info.get("revenueGrowth"))
    if rev_growth is not None:
        growth_pct = rev_growth * 100
        sign = "+" if growth_pct > 0 else ""
        data["revenue_growth"] = f"{sign}{growth_pct:.1f}%"

    earn_growth = to_float(info.get("earningsGrowth"))
    if earn_growth is not None:
        eg_pct = earn_growth * 100
        sign = "+" if eg_pct > 0 else ""
        data["earnings_growth"] = f"{sign}{eg_pct:.1f}%"
