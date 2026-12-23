"""BSE daily bulk deal disclosures from beta.bseindia.com's legacy HTML table.

``api.bseindia.com`` returns HTTP 403 to automated clients, so
``providers/bse_announcements.py`` stays disabled. BSE's legacy ASP.NET report
host (``beta.bseindia.com``) serves the public bulk-deals table as plain HTML
without cookies or API keys.

Rows are matched strictly by uppercase security ID (or an explicit ``bse_code``
/ ``scrip_code`` on a holding) — never fuzzy-matched by company name — and
normalized to the same ``exchange_disclosed`` schema as
``providers/nse_deals.py``. Because this is a legacy HTML endpoint with no SLA,
every error fails closed as an empty list.
"""

import math
from typing import Any, Dict, List, Optional

from bs4 import BeautifulSoup

from logger import log

BULK_DEALS_URL = "https://beta.bseindia.com/markets/equity/EQReports/bulk_deals.aspx"
HEADERS = {
    "User-Agent": "india-policy-tracker/1.0",
    "Accept": "text/html,application/xhtml+xml",
}
_TABLE_ID = "ContentPlaceHolder1_gvbulk_deals"


def _norm_header(text: str) -> str:
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


def _collapse_ws(text: Any) -> str:
    return " ".join(str(text or "").split())


def _parse_number(raw: Any) -> Optional[float]:
    text = _collapse_ws(raw).replace(",", "")
    if not text:
        return None
    try:
        val = float(text)
        return val if math.isfinite(val) else None
    except ValueError:
        return None


def _parse_action(raw: Any) -> Optional[str]:
    token = _collapse_ws(raw).upper()
    if token in ("B", "BUY"):
        return "Buy"
    if token in ("S", "SELL"):
        return "Sell"
    return None


def _build_tracking_maps(watchlist: Dict[str, Any]):
    by_ticker: Dict[str, str] = {}
    by_code: Dict[str, tuple] = {}
    for sector, stocks in (watchlist or {}).items():
        if sector == "macro_indicators" or not isinstance(stocks, list):
            continue
        for stock in stocks:
            if not isinstance(stock, dict) or not stock.get("ticker"):
                continue
            ticker = str(stock["ticker"]).strip().upper()
            name = str(stock.get("name") or ticker)
            by_ticker[ticker] = name
            for key in ("bse_code", "scrip_code"):
                code = _collapse_ws(stock.get(key))
                if code:
                    by_code[code] = (ticker, name)
    return by_ticker, by_code


def _find_deals_table(soup: BeautifulSoup):
    table = soup.find("table", id=_TABLE_ID)
    if table is not None:
        return table
    matches = []
    for candidate in soup.find_all("table"):
        rows = candidate.find_all("tr")
        if len(rows) < 2:
            continue
        headers = {
            _norm_header(cell.get_text(" ", strip=True))
            for cell in rows[0].find_all(["th", "td"])
        }
        if {"dealdate", "securitycode", "clientname", "quantity"}.issubset(headers):
            matches.append(candidate)
    if not matches:
        return None
    # Prefer the innermost matching table to avoid ASP.NET layout wrappers.
    return min(matches, key=lambda t: len(t.find_all("tr")))


def _col_index(headers: List[str], *candidates: str) -> Optional[int]:
    normed = [_norm_header(h) for h in headers]
    for cand in candidates:
        target = _norm_header(cand)
        if target in normed:
            return normed.index(target)
    return None


def parse_bse_bulk_deals_html(
    html: str,
    tracked: Dict[str, str],
    by_code: Optional[Dict[str, tuple]] = None,
) -> List[Dict[str, Any]]:
    """Parse BSE bulk-deals HTML rows into normalized transaction dicts."""
    if not html or not tracked:
        return []
    by_code = by_code or {}
    out: List[Dict[str, Any]] = []
    try:
        soup = BeautifulSoup(html, "html.parser")
        table = _find_deals_table(soup)
        if table is None:
            return []
        rows = table.find_all("tr")
        if len(rows) < 2:
            return []
        headers = [c.get_text(" ", strip=True) for c in rows[0].find_all(["th", "td"])]
        idx_date = _col_index(headers, "Deal Date", "Date")
        idx_code = _col_index(headers, "Security Code", "Scrip Code")
        idx_name = _col_index(headers, "Security Name", "Scrip Name")
        idx_client = _col_index(headers, "Client Name", "Client")
        idx_action = _col_index(headers, "Deal Type *", "Deal Type", "Buy/Sell")
        idx_qty = _col_index(headers, "Quantity", "Quantity Traded")
        idx_price = _col_index(headers, "Price **", "Price")
        if None in (idx_client, idx_action, idx_qty) or (
            idx_name is None and idx_code is None
        ):
            return []

        for tr in rows[1:]:
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            needed = [
                i
                for i in (idx_date, idx_code, idx_name, idx_client, idx_action, idx_qty)
                if i is not None
            ]
            if len(cells) <= max(needed):
                continue
            sec_name = (
                _collapse_ws(cells[idx_name]).upper() if idx_name is not None else ""
            )
            sec_code = _collapse_ws(cells[idx_code]) if idx_code is not None else ""
            if sec_name in tracked:
                ticker, company = sec_name, tracked[sec_name]
            elif sec_code in by_code:
                ticker, company = by_code[sec_code]
            else:
                continue

            participant = _collapse_ws(cells[idx_client])
            action = _parse_action(cells[idx_action])
            quantity = _parse_number(cells[idx_qty])
            price = (
                _parse_number(cells[idx_price])
                if idx_price is not None and len(cells) > idx_price
                else None
            )
            if not participant or not action or quantity is None or quantity <= 0:
                continue
            if price is not None and price <= 0:
                price = None
            deal_date = _collapse_ws(cells[idx_date]) if idx_date is not None else None
            out.append(
                {
                    "ticker": ticker,
                    "company": company,
                    "headline": (
                        f"{participant} {action.lower()} {quantity:,.0f} shares "
                        f"in {company} (bulk)"
                    ),
                    "participant": participant,
                    "buyer": participant if action == "Buy" else None,
                    "seller": participant if action == "Sell" else None,
                    "action": action,
                    "quantity": int(quantity),
                    "price": round(price, 2) if price is not None else None,
                    "value_cr": (
                        round(quantity * price / 1e7, 3) if price is not None else None
                    ),
                    "deal_type": "Bulk",
                    "source": "BSE",
                    "source_url": BULK_DEALS_URL,
                    "confidence": "exchange_disclosed",
                    "date": deal_date,
                }
            )
    except Exception as exc:  # noqa: BLE001 - optional legacy HTML source
        log.warning(f"BSE bulk deals parse skipped ({type(exc).__name__}).")
    return out


async def fetch_bse_deals_async(session, watchlist) -> List[Dict[str, Any]]:
    """Fetch current BSE bulk deals from beta.bseindia.com; fail closed."""
    tracked, by_code = _build_tracking_maps(watchlist)
    if not tracked:
        return []
    try:
        async with session.get(BULK_DEALS_URL, headers=HEADERS, timeout=20) as response:
            if response.status != 200:
                log.warning(f"BSE bulk deals unavailable (HTTP {response.status}).")
                return []
            body = await response.text()
        rows = parse_bse_bulk_deals_html(body, tracked, by_code=by_code)
        log.info(f"BSE bulk deals: {len(rows)} tracked transaction(s).")
        return rows
    except Exception as exc:  # noqa: BLE001 - optional legacy HTML source
        log.warning(f"BSE bulk deals fetch unavailable ({type(exc).__name__}).")
        return []
