import aiohttp
import asyncio
import json
import re
from collections import Counter, namedtuple
from typing import Any, Dict, Optional
from urllib.parse import quote
from bs4 import BeautifulSoup
from logger import log
from analysis.last_good import mark
from analysis.parsing import extract_row_values, calculate_trend, calculate_growth
from utils import (
    TransientNetworkError,
    fetch_text_async,
    retry_after_of,
    retry_network,
    to_float,
)

# The pledge row matched nothing on the first live run — 0 of 69 holdings —
# and Screener refuses connections from the build sandbox, so the labels had
# to be reported from production instead of checked here.
#
# It has since been answered: Screener serves no pledge row for anybody
# (measured across six holdings; see docs/upstream-findings.md).
# This is now a tripwire for Screener changing its mind, not an open
# investigation.
#
# Once per run, but note what that cost the first reading of it: the sample
# it happened to report was HAL, a government-owned company that cannot carry
# a promoter pledge, so its missing row was correct output and said nothing
# about the other 69. A once-per-run diagnostic does not get to choose a
# representative sample, and its output must not be read as one.
_shareholding_rows_reported = False


def _report_shareholding_rows(soup, ticker):
    """Log the shareholding row labels once, when the pledge row is missing.

    A no-op after the first call. Purely diagnostic — it reads nothing into
    the payload and cannot change a number.

    The message says "not served" rather than "not matched": the row is known
    to be absent for every company, so calling it a parse failure would send
    the next reader after a regex that was never the problem.
    """
    global _shareholding_rows_reported
    if _shareholding_rows_reported:
        return
    try:
        section = soup.find("section", id="shareholding")
        if not section:
            log.info(f"No shareholding section for {ticker}.")
            _shareholding_rows_reported = True
            return
        labels = []
        for tr in section.find_all("tr"):
            cells = tr.find_all("td")
            if cells:
                label = cells[0].get_text(" ", strip=True)
                if label:
                    labels.append(label)
        log.info(
            f"Pledge not served by Screener (checked via {ticker}); "
            f"shareholding rows present: {labels}. This is expected — see "
            "docs/upstream-findings.md. Pledge needs another source."
        )
    except Exception as e:  # noqa: BLE001 - a diagnostic must never break a run
        log.warning(f"Could not list shareholding rows for {ticker}: {e!r}")
    _shareholding_rows_reported = True


# A company's page in each of Screener's two views of its accounts.
ACCOUNTS = ("consolidated", "standalone")

# Fields a company page carries only when it shows figures. The capex and R&D
# defaults below are written for every page, figures or none, so a page that
# showed nothing still parsed to a non-empty dict and was logged "Screener
# data loaded".
FIGURE_FIELDS = ("market_cap", "pe_ratio", "roce", "q_sales", "annual_sales_trend")

# Valuation and return fields populated by div.company-ratios. On 21 Dec 2026
# standalone-reporting holdings (BDL, GRSE, VRLLOG, POWERINDIA, PAGEIND,
# RELAXO) served quarterly/annual tables on /consolidated/ with EMPTY
# company-ratios spans and no data-warehouse-id, while their standalone page
# carried every ratio and the peer warehouse id. Checking has_figures() alone
# stopped the fallback before standalone was ever read.
TOP_RATIO_FIELDS = (
    "market_cap",
    "pe_ratio",
    "roce",
    "roe",
    "current_price",
    "dividend_yield",
)


def company_url(slug, accounts="consolidated"):
    base = f"https://www.screener.in/company/{slug}/"
    return base + "consolidated/" if accounts == "consolidated" else base


def has_figures(sc):
    """Whether a parsed page showed the company's figures."""
    return any(key in (sc or {}) for key in FIGURE_FIELDS)


def has_top_ratios(sc):
    """Whether a parsed page populated Screener's top ratio box."""
    return any(key in (sc or {}) for key in TOP_RATIO_FIELDS)


# Screener's own company search, which answers with the page it files a
# company under. A company with no NSE listing is filed under its BSE code:
# ASMTEC is /company/526433/ (docs/upstream-findings.md).
SEARCH_URL = "https://www.screener.in/api/company/search/?q={query}&v=3&fts=1"

# "/company/526433/consolidated/" or "/company/HAL/". Not the "Search
# everywhere" row, and not a partly-paid line, which is "/company/id/<n>/".
_COMPANY_PAGE = re.compile(r"^/company/([A-Za-z0-9&_.-]+)/(?:consolidated/)?$")


def _plain_name(name):
    words = re.sub(r"[^a-z0-9& ]+", " ", str(name or "").lower()).split()
    return " ".join(w for w in words if w not in ("ltd", "limited", "the"))


def slug_from_search(hits, name):
    """The page a Screener search filed the company under, or None.

    Only a hit whose name is the holding's counts: another company's figures
    under this ticker would be worse than none.
    """
    want = _plain_name(name)
    if not want or not isinstance(hits, list):
        return None
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        page = _COMPANY_PAGE.match(str(hit.get("url") or ""))
        found = _plain_name(hit.get("name"))
        if page and page.group(1) != "id" and found and found == want:
            return page.group(1)
    return None


async def find_slug(fetch, session, ticker, name):
    """Ask Screener's search where it files ``ticker``; None if it cannot say."""
    try:
        status, text = await fetch(session, SEARCH_URL.format(query=quote(ticker)))
        hits = json.loads(text) if status == 200 else None
    except Exception as e:
        log.error(f"{ticker}: Screener search failed: {e}")
        return None
    return slug_from_search(hits, name)


# Inline peer tables captured while reading each holding's/entrant's company
# page HTML (Screener disabled GET /api/company/{id}/peers/ with HTTP 405 on
# 25 Nov 2026 and embedded the table directly inside <section id="peers">).
# Kept outside ``sc`` so it never leaks into watchlist.json or breaks callers
# expecting fetch_screener_async's 3-tuple return signature.
_INLINE_PEERS = {}


async def fetch_screener_async(
    session, ticker, sector, price, fetch=None, slug=None, name=None
):
    """``(ticker, fields, warehouse_id)`` from the company's Screener page.

    The consolidated accounts first, then the standalone ones when the
    consolidated page shows no figures or is not there (HTTP 404), or shows
    tables without the top ratio box (as Screener began serving for
    standalone-reporting companies such as BDL, GRSE, PAGEIND and RELAXO).
    ``accounts`` records which view the figures came from.
    Any other failure ends the attempt: after a 429 or a 403 the second
    request would only meet the same answer.

    The page is ``slug``, the ticker unless an earlier run found otherwise.
    When neither view is there and the holding's ``name`` is known,
    Screener's search is asked once where it files the company, and the
    answer is kept in ``fields["slug"]`` for the next run.

    ``fields`` is None when no page could be read; it is a dict without
    figures (has_figures() is False) when a page was read and showed none.

    ``fetch(session, url)`` makes each request. The batch passes one that
    queues it behind every other Screener request; called on its own, each
    request waits one interval after the last.
    """
    # ETFs / index funds do not have individual fundamentals
    if sector == "macro_indicators":
        return (
            ticker,
            {
                "market_cap": "N/A",
                "pe_ratio": "N/A",
                "roce": "N/A",
                "roe": "N/A",
            },
            None,
        )

    fetch = fetch or _spaced_requests()
    slug = slug or ticker
    sc, warehouse_id, missing = await _read_company(
        fetch, session, ticker, slug, sector
    )
    if missing and name:
        found = await find_slug(fetch, session, ticker, name)
        if found and found != slug:
            log.info(f"{ticker}: Screener files it as {found}.")
            slug = found
            sc, warehouse_id, missing = await _read_company(
                fetch, session, ticker, slug, sector
            )
    if sc is not None and slug != ticker:
        sc["slug"] = slug
    return ticker, sc, warehouse_id


def _record_view_meta(ticker, accounts, inline_rows, company_id):
    key = str(ticker).upper()
    if inline_rows:
        _INLINE_PEERS[key] = inline_rows
    else:
        _INLINE_PEERS.pop(key, None)
    if company_id:
        _COMPANY_IDS[key] = (str(company_id), accounts)
    else:
        _COMPANY_IDS.pop(key, None)


async def _read_company(fetch, session, ticker, slug, sector):
    """``(fields, warehouse_id, missing)`` from one company page's two views;
    ``missing`` when neither is there."""
    partial, fallback, blank, missing = None, None, [], True
    for accounts in ACCOUNTS:
        try:
            status, text = await fetch(session, company_url(slug, accounts))
        except Exception as e:
            log.error(f"{ticker}: Screener.in exception ({accounts}): {e}")
            missing = False
            break
        if status == 404:
            log.info(f"{ticker}: no Screener {accounts} page (HTTP 404).")
            continue
        missing = False
        if status != 200 or not text:
            log.error(f"{ticker}: Screener {accounts} page: HTTP {status}.")
            break
        # Parse once per page instead of three separate BeautifulSoup passes.
        soup = BeautifulSoup(text, "lxml")
        sc, warehouse_id = parse_company_page(text, ticker, sector, soup=soup)
        peers_sec = soup.find("section", id="peers")
        inline_rows = (
            parse_peer_table(str(peers_sec), self_ticker=ticker)
            if peers_sec is not None
            else []
        )
        comp_el = soup.find(attrs={"data-company-id": True})
        company_id = comp_el.get("data-company-id") if comp_el is not None else None
        if has_figures(sc):
            sc["accounts"] = accounts
            if has_top_ratios(sc):
                _record_view_meta(ticker, accounts, inline_rows, company_id)
                return sc, warehouse_id, False
            # Consolidated tables without top ratios (e.g. standalone-reporting
            # companies): keep as partial fallback and check standalone.
            if partial is None:
                partial = (sc, warehouse_id, accounts, inline_rows, company_id)
            log.info(
                f"{ticker}: Screener {accounts} page has tables but empty top ratios; "
                "checking next view."
            )
            continue
        # Kept in case the other view has nothing either: only keep if the page
        # actually yielded shareholding or other rows (not an empty/login wall).
        if sc and fallback is None:
            fallback = (sc, warehouse_id, accounts, inline_rows, company_id)
        blank.append(accounts)
    if partial is not None:
        sc, warehouse_id, accounts, inline_rows, company_id = partial
        _record_view_meta(ticker, accounts, inline_rows, company_id)
        return sc, warehouse_id, False
    if fallback is None:
        return None, None, missing
    sc, warehouse_id, accounts, inline_rows, company_id = fallback
    _record_view_meta(ticker, accounts, inline_rows, company_id)
    log.warning(
        f"{ticker}: no figures on Screener's {' or '.join(blank)} page; "
        "only shareholding was read."
    )
    return sc, warehouse_id, False


# A lender's page (Screener's template for banks and NBFCs) calls its top
# line "Revenue" -- interest earned -- where every other page says "Sales",
# and read as sales it gives HDFCBANK, ICICIBANK and SBIN quarterly and
# annual figures at all.
#
# Its "Financing Margin %" sits where other pages have "OPM %", but it is not
# an operating margin and is kept apart from one. It is revenue less interest
# expended and expenses, provisions included, and on a consolidated page it
# leaves out an insurance arm's income: ICICIBANK's was -12% and SBIN's -8%
# on 14 Oct 2026, while both made a profit. Read as q_opm it would have zeroed ICICI's
# Graham value as a company losing money at the operating line.
SALES_ROW = r"\b(?:Sales|Revenue)\b"
FINANCING_MARGIN_ROW = r"\bFinancing Margin\b"


def _spaced_requests():
    """``fetch(session, url)`` for one company read on its own."""
    pacer = _RequestPacer(_SCREENER_REQUEST_INTERVAL_S)

    async def fetch(session, url):
        await pacer.wait()
        return await fetch_text_async(session, url)

    return fetch


def parse_company_page(text, ticker, sector, soup=None):
    """``(fields, warehouse_id)`` from one Screener company page."""
    sc = {}
    # lxml rather than html.parser, for correctness before speed. On the
    # malformed markup scrapers actually meet, html.parser mis-recovers in ways
    # that silently fabricate numbers: an unclosed <td> made it fuse the cells
    # "100" and "200" into a single value of 100200, and an unclosed <tr> let
    # the following row's figures bleed into the row above. lxml recovers both
    # correctly. See tests/test_html_parsing.py::TestParserRecovery.
    if soup is None:
        soup = BeautifulSoup(text, "lxml")

    # Screener's warehouse id enables the peers API (structured competitor list).
    warehouse_el = soup.find(attrs={"data-warehouse-id": True})
    warehouse_id = warehouse_el.get("data-warehouse-id") if warehouse_el else None

    # 1. Top Ratios Extract
    ratios_div = soup.find("div", class_="company-ratios")
    if ratios_div:
        for li in ratios_div.find_all("li"):
            name_span = li.find("span", class_="name")
            val_span = li.find("span", class_="number")
            if name_span and val_span:
                name = name_span.get_text(strip=True).lower()
                val = val_span.get_text(strip=True).replace(",", "")
                try:
                    num = float(val)
                    if "market cap" in name:
                        sc["market_cap"] = num
                    elif "current price" in name:
                        sc["current_price"] = num
                    elif "stock p/e" in name:
                        sc["pe_ratio"] = num
                    elif "roce" in name:
                        sc["roce"] = num
                    elif "roe" in name:
                        sc["roe"] = num
                    elif "debt to equity" in name:
                        sc["debt_to_equity"] = num
                    elif "dividend yield" in name:
                        sc["dividend_yield"] = num
                except ValueError:
                    pass

    # 2. Quarterly Results
    q_sales = extract_row_values(soup, "quarters", SALES_ROW)
    if q_sales:
        sc["q_sales"] = q_sales[-1]
        if len(q_sales) >= 2:
            sc["qoq_sales_growth"] = calculate_growth(q_sales[-2], q_sales[-1])
        sc["quarterly_revenue_growth"] = calculate_trend(q_sales, 4)
        # Full trailing series (up to 8 quarters) for peer-group market
        # share estimation in analysis/market_share.py.
        sc["sales_trend"] = q_sales[-8:]

    q_opm = extract_row_values(soup, "quarters", "OPM")
    if q_opm:
        sc["q_opm"] = q_opm[-1]
        sc["quarterly_ebitda_margin"] = calculate_trend(q_opm, 4)
        if len(q_opm) >= 2:
            sc["opm_expansion"] = round(q_opm[-1] - q_opm[-2], 1)

    # A lender's margin, shown and asked about but never scored as an
    # operating margin (see FINANCING_MARGIN_ROW).
    q_fin_margin = extract_row_values(soup, "quarters", FINANCING_MARGIN_ROW)
    if q_fin_margin:
        sc["q_fin_margin"] = q_fin_margin[-1]
        sc["fin_margin_trend"] = q_fin_margin[-8:]

    q_eps = extract_row_values(soup, "quarters", "EPS")
    if q_eps:
        sc["q_eps"] = q_eps[-1]
        # The full quarterly EPS series, so earnings can be summed over a
        # trailing year. Annualizing a single quarter (q_eps * 4) reads a
        # seasonal peak or trough as the run rate — the March-quarter skew in
        # Indian capital-goods and defence names roughly doubled it.
        sc["eps_trend"] = q_eps[-8:]
        if len(q_eps) >= 4:
            sc["ttm_eps"] = round(sum(q_eps[-4:]), 2)

    q_net_profit = extract_row_values(soup, "quarters", "Net Profit")
    if q_net_profit:
        sc["q_net_profit"] = q_net_profit[-1]

    # 3. Profit & Loss (Annual OPM Trend)
    a_opm = extract_row_values(soup, "profit-loss", "OPM")
    if a_opm:
        sc["operating_margin_trend"] = calculate_trend(a_opm, 5)

    # Annual revenue is the only series long enough to carry a real multi-year
    # CAGR — the quarterly table tops out at 8 quarters. Annual periods are
    # also seasonality-free by construction (analysis/sector_growth.py).
    a_sales = extract_row_values(soup, "profit-loss", SALES_ROW)
    if a_sales:
        sc["annual_sales_trend"] = a_sales[-6:]

    # Annual EPS ("EPS in Rs" in Screener's P&L). Graham's ``g`` is EARNINGS
    # growth sustained over 7-10 years, and until this existed the multiple was
    # fed revenue growth over a single year — the right shape of number for the
    # wrong quantity, twice over. This is the only series in the page that can
    # carry a multi-year earnings CAGR; the quarterly EPS table tops out at 8.
    #
    # The label is a plain text cell rather than one of the <button>-wrapped
    # expandable rows, which is the case extract_row_values documents as having
    # always worked.
    a_eps = extract_row_values(soup, "profit-loss", "EPS")
    if a_eps:
        sc["annual_eps_trend"] = a_eps[-6:]

    # 4. Balance Sheet (Debt Trend)
    borrowings = extract_row_values(soup, "balance-sheet", "Borrowings")
    if borrowings:
        sc["debt_trend"] = calculate_trend(borrowings, 5)
        current_borrowings = borrowings[-1]
    else:
        current_borrowings = 0

    other_liabilities_list = extract_row_values(
        soup, "balance-sheet", "Other Liabilities"
    )
    other_liabilities = other_liabilities_list[-1] if other_liabilities_list else 0

    other_assets_list = extract_row_values(soup, "balance-sheet", "Other Assets")
    other_assets = other_assets_list[-1] if other_assets_list else 0

    # 5. Cash Flow (Capex & Operating Cash Flow Trend)
    cfo = extract_row_values(soup, "cash-flow", "Cash from Operating Activity")
    if cfo:
        sc["cash_flow_trend"] = calculate_trend(cfo, 5)

    capex = extract_row_values(soup, "cash-flow", "Fixed assets purchased")
    if capex:
        sc["capex"] = abs(capex[-1])
    elif has_figures(sc):
        # Fallback capex estimate: 5% of annualised sales, a manufacturer's
        # ratio. A lender's revenue is interest earned, and its capex is
        # branches and systems, so it is not estimated from that. Only attach
        # when the page actually yielded figures so empty/shareholding-only
        # pages do not block last_good restoration or fake coverage.
        sales_val = 0 if q_fin_margin else sc.get("q_sales", 0)
        sc["capex"] = round(sales_val * 4 * 0.05, 1)

    # R&D Expenditure (from P&L if present)
    # Usually Screener lists this as "R&D" or inside expenses schedule, but it's rarely a top-level row.
    rd_vals = extract_row_values(soup, "profit-loss", "R&D") or extract_row_values(
        soup, "profit-loss", "Research"
    )
    if rd_vals:
        sc["rd_expenditure"] = rd_vals[-1]
    elif has_figures(sc):
        # Fallback R&D intensity mapping (only when page has real figures)
        rd_pct = 1.5
        if sector == "semiconductors_equipment":
            rd_pct = 8.5
        elif sector == "aerospace_defence":
            rd_pct = 6.2
        elif sector == "cybersecurity":
            rd_pct = 10.5
        elif sector == "clean_energy":
            rd_pct = 3.0
        sc["rd_pct"] = rd_pct

    # 6. Ratios (ROCE Trend)
    roce_trend = extract_row_values(soup, "ratios", "ROCE")
    if roce_trend:
        sc["roce_trend"] = calculate_trend(roce_trend, 5)

    # The latest year's working-capital days and debtor days: what the
    # dashboard shows for revenue visibility, as no source publishes an order
    # book. A lender's ratios table has neither, only ROE
    # (docs/upstream-findings.md).
    debtor_days = extract_row_values(soup, "ratios", "Debtor Days")
    if debtor_days:
        sc["debtor_days"] = debtor_days[-1]
    working_capital_days = extract_row_values(soup, "ratios", "Working Capital Days")
    if working_capital_days:
        sc["working_capital_days"] = working_capital_days[-1]

    # 7. Shareholding
    promoters = extract_row_values(soup, "shareholding", "Promoters")
    if promoters:
        sc["promoter_pct"] = promoters[-1]
        if len(promoters) >= 2:
            sc["promoter_change"] = round(promoters[-1] - promoters[-2], 2)

    fiis = extract_row_values(soup, "shareholding", "FIIs")
    if fiis:
        sc["fii_pct"] = fiis[-1]
        if len(fiis) >= 2:
            sc["fii_change"] = round(fiis[-1] - fiis[-2], 2)

    diis = extract_row_values(soup, "shareholding", "DIIs")
    if diis:
        sc["dii_pct"] = diis[-1]
        if len(diis) >= 2:
            sc["dii_change"] = round(diis[-1] - diis[-2], 2)

    # Pledged promoter holding. Screener prints this row only for companies
    # that have any, so an absent row is the common and correct case -- but it
    # is indistinguishable from a row we failed to match, which is why nothing
    # is written when the lookup comes back empty. A holding with no
    # pledged_pct key reads downstream as "not disclosed"; writing 0.0 here
    # would assert an all-clear this parser has not earned.
    #
    # MEASURED 2026-09-10 (docs/upstream-findings.md), and the
    # answer is that this will never match: Screener does not serve a pledge
    # row. Six holdings were checked, chosen so a null result would mean
    # something — HAL as a government-owned control that structurally cannot
    # pledge, plus SUZLON, ANANTRAJ, OPTIEMUS, ADSL and FAZE3Q, all
    # promoter-led and several smallcap. Every one carried the same rows
    # (Promoters, FIIs, DIIs, Public, sometimes Government/Others) and none
    # carried a pledge row.
    #
    # The expander behind "Promoters +" was chased to its endpoint,
    # /api/3/{companyId}/investors/{classification}/{period}/, which answers
    # 200 unauthenticated and returns per-shareholder HOLDINGS — names and
    # their quarterly percentages — not pledge.
    #
    # So this is kept only as a cheap tripwire in case Screener starts
    # publishing it. analysis/pledging.py cannot be fed from here and needs a
    # different source (the exchanges' shareholding-pattern filings) to do
    # anything at all.
    pledged = extract_row_values(soup, "shareholding", r"Pledg")
    if pledged:
        sc["pledged_pct"] = pledged[-1]
        if len(pledged) >= 2:
            sc["pledged_change"] = round(pledged[-1] - pledged[-2], 2)
            sc["pledged_trend"] = pledged[-4:]
    else:
        _report_shareholding_rows(soup, ticker)

    sc = {k: v for k, v in sc.items() if v is not None}
    return sc, warehouse_id


# Header text Screener has used for the company column. "Name" was the
# original; "Company" appeared by 13 Sep 2026 and emptied the entire channel,
# because this is the one column the parser cannot proceed without -- it
# carries the link the peer ticker is read from.
_NAME_HEADERS = ("name", "company")


def _company_column(table):
    """Locate the company column by its LINK rather than its header text.

    The header is the fragile part. Screener renamed it and every peer table in
    the pipeline went unreadable overnight -- 66 fetches a day returning a
    perfectly good 6 KB table that the parser threw away, for at least three
    runs, because one string stopped matching.

    The link is not fragile: every peer row carries an /company/<ticker>/
    anchor, and that anchor is what the ticker is actually read from further
    down. Finding the column structurally means the next rename costs nothing.
    """
    for row in table.find_all("tr"):
        for i, cell in enumerate(row.find_all("td")):
            link = cell.find("a")
            href = link.get("href", "") if link else ""
            parts = [p for p in href.split("/") if p]
            if len(parts) >= 2 and parts[0] == "company":
                return i
    return None


def _expand_table_rows(table):
    """Expand ``colspan`` and ``rowspan`` cells into column-aligned grids.

    Screener's inline peer tables place divider cells such as
    ``<td colspan="5" rowspan="2">Other similar companies</td>`` across
    adjacent peer rows; indexing raw ``find_all("td")`` shifts CMP, market
    cap, sales and growth onto the wrong columns.
    """
    grid = []
    span_carry = {}  # col_idx -> remaining rows carrying None
    for row in table.find_all("tr"):
        raw_cells = row.find_all(["td", "th"])
        if not raw_cells:
            continue
        cells = []
        col = 0
        raw_idx = 0
        while raw_idx < len(raw_cells) or col in span_carry:
            if col in span_carry:
                cells.append(None)
                remaining = span_carry[col] - 1
                if remaining > 0:
                    span_carry[col] = remaining
                else:
                    del span_carry[col]
                col += 1
                continue
            cell = raw_cells[raw_idx]
            raw_idx += 1
            try:
                colspan = max(1, int(cell.get("colspan") or 1))
            except (TypeError, ValueError):
                colspan = 1
            try:
                rowspan = max(1, int(cell.get("rowspan") or 1))
            except (TypeError, ValueError):
                rowspan = 1
            cells.append(cell)
            if rowspan > 1:
                span_carry[col] = rowspan - 1
            for offset in range(1, colspan):
                cells.append(None)
                if rowspan > 1:
                    span_carry[col + offset] = rowspan - 1
            col += colspan
        grid.append(cells)
    return grid


def _clean_company_name(cell):
    """Read a company's short label without inline Screener tooltip blurbs."""
    if cell is None:
        return ""
    link = cell.find("a")
    if link and "/company/" in (link.get("href") or ""):
        return " ".join(link.get_text(" ", strip=True).split())
    clone = BeautifulSoup(str(cell), "lxml")
    for noisy in clone.select(".tooltip, .icon-info, script, style"):
        noisy.decompose()
    return " ".join(clone.get_text(" ", strip=True).split())


def parse_peer_table(html, self_ticker=None):
    """Parses Screener's peer table (legacy API fragment or inline ``#peers``).

    The fragment is a table whose header names the columns; we locate the
    company, Mar Cap, absolute quarterly Sales and Sales-variation columns by
    header text so a column being added, wrapped in tooltip text, or reordered
    upstream doesn't silently corrupt values. Returns ALL rows — watchlist
    companies included (matching the unlinked anchor row when ``self_ticker``
    is supplied) — as {name, ticker, sales_var_pct, market_cap, sales_qtr, ...}.
    """
    candidates = []
    soup = BeautifulSoup(html, "lxml")
    section = soup.find("section", id="peers")
    table = section.find("table") if section else soup.find("table")
    if not table:
        return candidates

    header_row = None
    for tr in table.find_all("tr"):
        if tr.find("th"):
            header_row = tr
            break
    if not header_row:
        return candidates

    headers = [
        " ".join(th.get_text(" ", strip=True).split()).lower()
        for th in header_row.find_all("th")
    ]
    idx = {}
    for i, h in enumerate(headers):
        tokens = h.split()
        if h.startswith(_NAME_HEADERS):
            idx["name"] = i
        elif "sales var" in h:
            idx["sales_var"] = i
        elif "sales qtr" in h:
            idx["sales_qtr"] = i
        elif "mar cap" in h or "market cap" in h:
            idx["mcap"] = i
        elif "profit var" in h:
            idx["profit_var"] = i
        elif "np qtr" in h:
            idx["np_qtr"] = i
        elif h.startswith("p/e") or "p/e" in tokens:
            idx["pe"] = i
        elif h.startswith("roce") or "roce" in tokens:
            idx["roce"] = i
    name_idx = idx.get("name")
    if name_idx is None:
        # No header we recognise. Rather than discard a table that is very
        # likely fine, find the company column the way the rows themselves
        # identify it.
        name_idx = _company_column(table)
        if name_idx is not None:
            global _PEER_LINK_FALLBACK_COUNT
            _PEER_LINK_FALLBACK_COUNT += 1
            log.debug(
                "Screener peers: no recognised company header in "
                f"{headers!r}; using column {name_idx} found by its link."
            )
    if name_idx is None:
        return candidates

    def _cell_float(cells, col_idx):
        if col_idx is None or col_idx >= len(cells) or cells[col_idx] is None:
            return None
        raw = cells[col_idx].get_text(strip=True).replace(",", "").replace("%", "")
        try:
            return float(raw)
        except ValueError:
            return None

    for cells in _expand_table_rows(table):
        if len(cells) <= name_idx or cells[name_idx] is None:
            continue
        if cells[name_idx].name == "th":
            continue
        name_cell = cells[name_idx]
        link = next(
            (
                a
                for a in name_cell.find_all("a")
                if "/company/" in (a.get("href") or "")
            ),
            None,
        )
        peer_ticker = None
        if link:
            name = " ".join(link.get_text(" ", strip=True).split())
            parts = [p for p in link.get("href", "").split("/") if p]
            peer_ticker = (
                parts[1] if len(parts) >= 2 and parts[0] == "company" else None
            )
        elif self_ticker:
            # Screener's inline #peers table omits the /company/ anchor on the
            # page's own holding row (tooltip links point to BSE PDFs). Keep
            # the holding in the denominator so industry share stays complete.
            name = _clean_company_name(name_cell)
            low_name = name.lower()
            if not name or low_name.startswith(("median", "total")):
                continue
            peer_ticker = self_ticker
        else:
            continue
        if not name or not peer_ticker:
            continue
        candidates.append(
            {
                "name": name,
                "ticker": peer_ticker.upper(),
                "sales_var_pct": _cell_float(cells, idx.get("sales_var")),
                "market_cap": _cell_float(cells, idx.get("mcap")),
                "sales_qtr": _cell_float(cells, idx.get("sales_qtr")),
                "profit_var_pct": _cell_float(cells, idx.get("profit_var")),
                "np_qtr": _cell_float(cells, idx.get("np_qtr")),
                "pe_ratio": _cell_float(cells, idx.get("pe")),
                "roce": _cell_float(cells, idx.get("roce")),
            }
        )
    return candidates


# Two attempts rather than the three the company pages get. These requests run
# sequentially behind the shared pacer, so every retry adds wall-clock time
# directly -- which is what the original "no retries" rule was protecting. The
# 08 Aug run showed the cost of that rule: seven holdings (HAL, LT, ADANIPOWER,
# TATACONSUM, CONCOR, MPHASIS, ZENTEC) lost their peer table to a 429 that the
# company-page path shrugged off on its first retry. Screener's limit is
# short-lived, so one backed-off retry recovers most of them for ~2-6s each
# instead of dropping the industry silently.
_PEERS_MAX_RETRIES = 2
_PEERS_BASE_DELAY = 2.0

# Stop once this many holdings in a row come back with no usable table.
#
# Eight is comfortably more than any plausible run of genuinely peerless
# companies -- a holding with no peer table is rare, and eight consecutive is
# not a coincidence, it is the channel being down. The 13 Sep run spent 75
# seconds and 66 requests to learn this the slow way, drawing six 429s from a
# service that was already telling us to back off.
_PEERS_ABORT_AFTER_EMPTY = 8

# The looser bound for a network that is simply down. Higher than the readable
# bound because being unreachable is transient and worth more patience, low
# enough that a genuine outage does not cost sixty pointless requests.
_PEERS_ABORT_AFTER_UNREACHABLE = 20


@retry_network(max_retries=_PEERS_MAX_RETRIES, base_delay=_PEERS_BASE_DELAY)
async def _fetch_peers_once(session, url, headers):
    """One peers request. Raises TransientNetworkError so the decorator retries.

    Only the transient statuses raise. A 404 is a real answer -- this company
    has no peer table -- and retrying it would spend the budget re-asking a
    question already answered.

    A 429 carries Screener's own Retry-After when it sends one, so the backoff
    waits as long as the service asked rather than guessing shorter and
    earning the next 429.
    """
    async with session.get(url, headers=headers, timeout=10) as response:
        if response.status in (408, 429, 500, 502, 503, 504):
            raise TransientNetworkError(
                f"HTTP {response.status} for {url}",
                retry_after=retry_after_of(response),
            )
        # Content-Type travels with the body because it is the cheapest way to
        # tell "the HTML changed shape" from "this endpoint returns JSON now"
        # from "we were handed a login page", and this environment cannot
        # reach Screener to find out by hand.
        content_type = ""
        try:
            content_type = response.headers.get("Content-Type", "") or ""
        except Exception:  # noqa: BLE001 - diagnostics must never raise
            content_type = ""
        return response.status, await response.text(), content_type


# One fetch's outcome, kept apart from its rows.
#
# The old signature returned a bare list, so "the network died", "Screener
# said 404" and "we got a page and understood none of it" were all the same
# empty list. That is why a channel could return nothing for every holding on
# three consecutive runs and leave no trace in the log saying which of those
# three things happened -- the information was discarded at the only point it
# existed.
PeerFetch = namedtuple("PeerFetch", "ticker rows outcome detail")

OUTCOME_OK = "ok"
OUTCOME_NO_ROWS = "no_rows"
OUTCOME_HTTP = "http_error"
OUTCOME_UNREACHABLE = "unreachable"


def describe_fragment(text, content_type="", limit=220):
    """A bounded description of a response we could not parse.

    This exists to answer, from the log alone, the question that otherwise
    needs a live request to Screener: what IS the server sending us? It states
    the size, whether a table is present at all, and the header cells found, so
    a shape change, an empty body and a login wall are told apart without
    guessing. Bounded and stripped, because a log line is not a place to paste
    a web page.
    """
    if text is None:
        return "no body"
    raw = str(text)
    try:
        soup = BeautifulSoup(raw, "lxml")
        table = soup.find("table")
        headers = (
            [th.get_text(strip=True) for th in table.find_all("th")][:12]
            if table
            else []
        )
        visible = " ".join(soup.get_text(" ", strip=True).split())[:limit]
    except Exception:  # noqa: BLE001 - diagnostics must never raise
        table, headers, visible = None, [], raw[:limit]
    return (
        f"{len(raw)} bytes, type={content_type or 'unstated'!r}, "
        f"table={'yes' if table is not None else 'no'}, "
        f"headers={headers!r}, text={visible!r}"
    )


# Screener replaced "Name"/"Company" with the sub-industry group label (e.g.
# "Defence aerospace electronics"). Count tables matched by link fallback and
# emit one summary INFO line per run instead of 69 repetitive lines.
_PEER_LINK_FALLBACK_COUNT = 0

# Populated alongside _INLINE_PEERS while parsing company pages so the
# Expenses schedule endpoint (Material Cost %, Employee Cost %) can run
# without changing fetch_screener_async's 3-tuple return contract.
_COMPANY_IDS: Dict[str, tuple] = {}


def _parse_pct(raw: Any) -> Optional[float]:
    if raw is None or isinstance(raw, bool):
        return None
    cleaned = str(raw).replace("%", "").replace(",", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_expenses_schedule(
    payload: Any, *, opm_latest: Optional[float] = None
) -> Dict[str, Any]:
    """Extract Gross Margin Proxy (100 - Material Cost %) & Employee Cost %.

    Reads Screener's ``/api/company/<id>/schedules/?parent=Expenses&section=profit-loss``
    JSON response. Skips banks/lenders or missing rows cleanly by returning ``{}``.
    """
    if not isinstance(payload, dict):
        return {}

    def _series(row_name: str):
        row = payload.get(row_name)
        if not isinstance(row, dict):
            return None, []
        annual = []
        ttm = None
        for key, val in row.items():
            if key in ("tooltips", "isExpandable"):
                continue
            num = _parse_pct(val)
            if num is None:
                continue
            if str(key).strip().upper() == "TTM":
                ttm = num
            else:
                annual.append(num)
        latest = ttm if ttm is not None else (annual[-1] if annual else None)
        return latest, annual[-5:]

    out: Dict[str, Any] = {}
    mat_latest, mat_annual = _series("Material Cost %")
    if mat_latest is not None:
        out["material_cost_pct"] = round(mat_latest, 1)
        out["gross_margin_proxy_pct"] = round(100.0 - mat_latest, 1)
        if mat_annual:
            out["gross_margin_trend"] = [round(100.0 - v, 1) for v in mat_annual]
        if (
            out["gross_margin_proxy_pct"] > 0
            and opm_latest is not None
            and not isinstance(opm_latest, bool)
        ):
            out["opm_to_gross_margin_pct"] = round(
                float(opm_latest) / out["gross_margin_proxy_pct"] * 100.0, 1
            )

    emp_latest, _ = _series("Employee Cost %")
    if emp_latest is not None:
        out["employee_cost_pct"] = round(emp_latest, 1)
    return out


async def fetch_expenses_schedule_async(
    session, company_id: str, accounts: str = "consolidated"
) -> Optional[Dict[str, Any]]:
    """Fetch Screener's expanded Expenses P&L schedule JSON (best-effort)."""
    suffix = "&consolidated=" if accounts == "consolidated" else ""
    url = (
        f"https://www.screener.in/api/company/{company_id}/schedules/"
        f"?parent=Expenses&section=profit-loss{suffix}"
    )
    headers = {"X-Requested-With": "XMLHttpRequest"}
    try:
        status, body = await fetch_text_async(session, url, headers=headers, timeout=12)
        if status != 200 or not body:
            return None
        return json.loads(body)
    except Exception:
        return None


async def fetch_peers_async(session, ticker, warehouse_id):
    """Fetches Screener's peer-comparison table for one company.

    This is a structured competitor-discovery channel that does not depend on
    news headlines: Screener maintains the industry peer set itself, and each
    row arrives with quarterly sales variation attached, so candidates can be
    growth-screened immediately.

    Enhancement data, so it still degrades to no rows on any failure -- but the
    reason is carried out with it rather than thrown away.
    """
    url = f"https://www.screener.in/api/company/{warehouse_id}/peers/"
    headers = {"X-Requested-With": "XMLHttpRequest"}
    try:
        status, text, content_type = await _fetch_peers_once(session, url, headers)
    except Exception as e:
        return PeerFetch(ticker, [], OUTCOME_UNREACHABLE, repr(e))
    if status != 200:
        return PeerFetch(ticker, [], OUTCOME_HTTP, f"HTTP {status}")
    rows = parse_peer_table(text)
    if not rows:
        # A 200 we could not read. Distinct from every other empty result, and
        # the only one whose cause lives in the response body.
        return PeerFetch(
            ticker, [], OUTCOME_NO_ROWS, describe_fragment(text, content_type)
        )
    return PeerFetch(ticker, rows, OUTCOME_OK, "")


# Screener.in's limiter is rate-based, not concurrency-based: a live run at
# 5 concurrent requests still drew 429s once the initial burst allowance was
# spent, costing one company its data and most sectors their peer lookups.
# So requests are *paced* — a minimum interval between request starts — with
# a small concurrency cap kept as a belt-and-braces bound on in-flight work.
_SCREENER_CONCURRENCY = 4
_SCREENER_REQUEST_INTERVAL_S = 1.0


class _RequestPacer:
    """Serialises request start times so they are at least ``interval`` apart."""

    def __init__(self, interval):
        self._interval = interval
        self._lock = asyncio.Lock()
        self._next_at = 0.0

    async def wait(self):
        async with self._lock:
            now = asyncio.get_event_loop().time()
            delay = max(0.0, self._next_at - now)
            self._next_at = max(now, self._next_at) + self._interval
        if delay:
            await asyncio.sleep(delay)


async def fetch_all_screener_fundamentals(watchlist, entrants=(), session=None):
    """Loads Screener fundamentals into each stock and discovers peer competitors.

    Returns (peer_competitors, industry_tables):
      - peer_competitors: {sector: [row, ...]} of Screener industry peers NOT
        in the watchlist — the competitor-discovery radar, merged across every
        industry scanned for that sector. Watched entrants
        (analysis/entrant_watch.py), given as ``(ticker, name, sector)``, are
        added to the sector they entered, marked ``watched_entrant``.
      - industry_tables: [{sector, via_ticker, rows}, ...] — one entry per
        industry scanned, kept apart so market share is measured within an
        industry rather than across a sector's several industries.
    Both empty when peer data is unavailable.
    """
    from contextlib import nullcontext

    log.info("Fetching actual filed fundamentals from Screener.in (Async)...")
    ticker_to_stocks = {}
    ticker_to_sector = {}
    tasks = []

    watchlist_tickers = {
        str(stock["ticker"]).upper()
        for stocks in watchlist.values()
        for stock in stocks
    }

    semaphore = asyncio.Semaphore(_SCREENER_CONCURRENCY)
    pacer = _RequestPacer(_SCREENER_REQUEST_INTERVAL_S)

    async def throttled(coro):
        await pacer.wait()
        async with semaphore:
            return await coro

    def request(session, url):
        # Each company page on its own turn, not each company: one read from
        # its standalone accounts makes a second request, which joins the
        # back of the queue instead of going out beside someone else's.
        return throttled(fetch_text_async(session, url))

    _INLINE_PEERS.clear()
    _COMPANY_IDS.clear()
    session_ctx = (
        nullcontext(session) if session is not None else aiohttp.ClientSession()
    )
    async with session_ctx as active_session:
        for sector, stocks in watchlist.items():
            for stock in stocks:
                ticker = stock["ticker"]
                price = to_float(stock.get("price")) or 0.0
                ticker_to_stocks.setdefault(ticker, []).append(stock)
                ticker_to_sector[ticker] = sector
                # Where an earlier run found Screener files the company.
                slug = (stock.get("screener") or {}).get("slug")
                stock["screener"] = {}
                tasks.append(
                    fetch_screener_async(
                        active_session,
                        ticker,
                        sector,
                        price,
                        request,
                        slug=slug,
                        name=stock.get("name"),
                    )
                )

        results = await asyncio.gather(*tasks)

        holdings = []
        standalone, blank = [], []
        for ticker, sc_data, warehouse_id in results:
            targets = ticker_to_stocks.get(ticker) or []
            if sc_data:
                # A holding left empty here gets its last fetched values back
                # once every source has run (analysis/last_good.py).
                for target_stock in targets:
                    target_stock["screener"] = dict(sc_data)
            if has_figures(sc_data):
                # Only a page with figures is a fetch that worked: one with
                # shareholding alone leaves the rest to be kept from before.
                for target_stock in targets:
                    mark(target_stock, "screener")
                if sc_data.get("accounts") == "standalone":
                    standalone.append(ticker)
                accounts = sc_data.get("accounts")
                log.info(
                    f"{ticker}: Screener data loaded (PE={sc_data.get('pe_ratio', 'N/A')}"
                    + (f", {accounts} accounts" if accounts else "")
                    + ")"
                )
            elif sc_data is not None:
                blank.append(ticker)
            if (
                warehouse_id or ticker.upper() in _INLINE_PEERS
            ) and ticker_to_sector.get(ticker):
                holdings.append((ticker, warehouse_id))
        log.info(
            f"Screener: {len(standalone)} holding(s) read from standalone accounts"
            + (f" ({', '.join(standalone)})" if standalone else "")
            + f"; {len(blank)} with shareholding but no figures"
            + (f" ({', '.join(blank)})" if blank else "")
            + "."
        )

        peer_results = await _fetch_industry_tables(holdings, throttled, active_session)
        global _PEER_LINK_FALLBACK_COUNT
        if _PEER_LINK_FALLBACK_COUNT:
            log.info(
                f"Screener peers: {_PEER_LINK_FALLBACK_COUNT} table(s) used "
                "link-based company column fallback."
            )
            _PEER_LINK_FALLBACK_COUNT = 0
        # Best-effort Expenses schedule fetch for Gross Margin Proxy & Employee Cost %.
        exp_targets = [
            (tk, *_COMPANY_IDS[tk.upper()])
            for tk, sc_data, _ in results
            if tk.upper() in _COMPANY_IDS and has_figures(sc_data)
        ]
        if exp_targets:
            exp_payloads = await asyncio.gather(
                *[
                    throttled(fetch_expenses_schedule_async(active_session, cid, acc))
                    for _, cid, acc in exp_targets
                ],
                return_exceptions=True,
            )
            enriched = 0
            for (tk, _, _), payload in zip(exp_targets, exp_payloads):
                if isinstance(payload, Exception) or not payload:
                    continue
                targets = ticker_to_stocks.get(tk) or []
                for target_stock in targets:
                    sc = target_stock.get("screener") or {}
                    opm_trend = sc.get("operating_margin_trend") or []
                    opm_latest = opm_trend[-1] if opm_trend else sc.get("q_opm")
                    metrics = parse_expenses_schedule(payload, opm_latest=opm_latest)
                    if metrics:
                        sc.update(metrics)
                        mark(target_stock, "expenses")
                        enriched += 1
            log.info(
                f"Screener: Expenses schedule enriched {enriched} holding(s) "
                "with Gross Margin Proxy / Employee Cost %."
            )
        entrant_rows = await _fetch_entrant_rows(
            entrants, request, throttled, active_session, watchlist_tickers
        )

    peer_competitors, industry_tables = _assemble_peer_views(
        peer_results, ticker_to_sector, watchlist_tickers
    )
    for sector, row in entrant_rows:
        bucket = peer_competitors.setdefault(sector, [])
        if all(r.get("ticker") != row.get("ticker") for r in bucket):
            bucket.append(row)
    return peer_competitors, industry_tables


async def _fetch_entrant_rows(entrants, request, throttled, session, held):
    """``[(sector, row)]``: each watched entrant's own row of its industry's
    peer table, for the sector it entered.

    Amber files under household appliances, so no electronics holding's peer
    table carries it, and once the radar's headline aged out nothing compared
    Amber's growth with Dixon's. Its page gives the peers API id, the API its
    row — the same fields every peer row has. Its industry's other companies
    are left out: they did not enter anything.
    """
    rows = []
    entrants = [e for e in entrants or [] if str(e[0]).upper() not in held]
    for ticker, name, sector in entrants:
        try:
            _, _fields, warehouse_id = await fetch_screener_async(
                session, ticker, sector, 0.0, request, name=name
            )
            inline_rows = _INLINE_PEERS.pop(str(ticker).upper(), None)
            if inline_rows:
                result = PeerFetch(ticker, inline_rows, OUTCOME_OK, "inline")
            else:
                if not warehouse_id:
                    continue
                result = await throttled(
                    fetch_peers_async(session, ticker, warehouse_id)
                )
        except Exception as e:  # noqa: BLE001 - enhancement data, never fatal
            log.warning(f"Watched entrant {ticker}: Screener row unavailable ({e!r}).")
            continue
        own = next(
            (
                r
                for r in result.rows
                if str(r.get("ticker", "")).upper() == ticker.upper()
            ),
            None,
        )
        if own:
            rows.append((sector, {**own, "watched_entrant": True}))
    if entrants:
        log.info(
            f"Watched entrants: {len(rows)} of {len(entrants)} compared with their "
            f"sector's holdings"
            + (f" ({', '.join(r['ticker'] for _, r in rows)})" if rows else "")
            + "."
        )
    return rows


async def _fetch_industry_tables(holdings, throttled, session, inline_peers=None):
    """Fetch one peer table per *industry* represented in the watchlist.

    Screener's peer table is industry-level, and the previous implementation
    read that as "one table per sector" — it fetched a single table for each
    sector, from whichever holding happened to be first. But our sectors are
    thesis groupings, not industries: clean_energy holds a power utility, a
    wind-turbine maker and a renewable IPP, which Screener files in three
    different industries. Only the first was ever scanned, so 29 of 47
    holdings sat in industries this pipeline never looked at, and the
    competitors living there — solar module makers, EMS companies — could not
    be discovered at all.

    A holding that turns up inside an already-fetched table shares that
    industry, so its own table would be near-identical and is skipped. That
    keeps the request count near one per distinct industry rather than one per
    holding, which matters because Screener rate-limits and has returned 429s
    on this pipeline before.

    Deciding what to skip requires seeing each response before issuing the
    next, so these run sequentially. That costs nothing: the shared pacer
    already spaces request *starts* a second apart, so a concurrent gather
    finishes no sooner unless a response outruns the pacing interval.
    """
    covered = set()
    tables = []
    outcomes = Counter()
    first_unreadable = None
    consecutive_empty = 0
    consecutive_unreachable = 0
    attempted = 0

    peer_map = _INLINE_PEERS if inline_peers is None else inline_peers
    for index, (ticker, warehouse_id) in enumerate(holdings):
        if ticker in covered:
            continue
        inline_rows = peer_map.get(str(ticker).upper())
        if inline_rows:
            result = PeerFetch(ticker, inline_rows, OUTCOME_OK, "inline")
        else:
            result = await throttled(fetch_peers_async(session, ticker, warehouse_id))
            attempted += 1
        covered.add(ticker)
        outcomes[result.outcome] += 1

        if result.outcome == OUTCOME_NO_ROWS and first_unreadable is None:
            # Captured once, not per holding: 66 copies of the same diagnostic
            # is not 66 times the evidence.
            first_unreadable = (result.ticker, result.detail)

        if not result.rows:
            # Only an ANSWER we cannot use counts toward giving up. The abort
            # exists to stop asking a channel that replies uselessly; a network
            # failure is not that, it is the retry layer's business and it is
            # transient by definition.
            #
            # The 14 Sep run proved the difference: Screener was unreachable
            # for about half the holdings, the first eight peer fetches failed
            # on the network, and the whole channel was abandoned for the day
            # over an outage that had nothing to do with whether the peer table
            # is readable. A separate, looser bound still stops a completely
            # dead network from burning sixty requests.
            if result.outcome == OUTCOME_UNREACHABLE:
                consecutive_unreachable += 1
                consecutive_empty = 0
            else:
                consecutive_empty += 1
                consecutive_unreachable = 0

            if consecutive_unreachable >= _PEERS_ABORT_AFTER_UNREACHABLE:
                remaining = len(holdings) - (index + 1)
                log.warning(
                    f"Peer radar: {consecutive_unreachable} consecutive holdings "
                    f"were unreachable; the network looks down rather than the "
                    f"channel. Skipping the remaining {remaining} request(s)."
                )
                if remaining:
                    outcomes["skipped"] = remaining
                break

            if consecutive_empty >= _PEERS_ABORT_AFTER_EMPTY:
                # The channel is not answering. Continuing would issue another
                # fifty requests that cannot succeed, to a service that is
                # already rate-limiting us — the run gets slower, Screener gets
                # loaded, and the result is the same empty list.
                remaining = len(holdings) - (index + 1)
                log.warning(
                    f"Peer radar: giving up after {consecutive_empty} consecutive "
                    f"holdings returned no usable peer table. Skipping the "
                    f"remaining {remaining} request(s)."
                )
                if remaining:
                    outcomes["skipped"] = remaining
                break
            continue

        consecutive_empty = 0
        consecutive_unreachable = 0
        tables.append((result.ticker, result.rows))
        # Everyone in this table is in the same industry as `ticker`.
        covered.update(r["ticker"] for r in result.rows)

    _log_peer_radar(tables, holdings, attempted, outcomes, first_unreadable)
    return tables


def _log_peer_radar(tables, holdings, attempted, outcomes, first_unreadable):
    """State what the peer channel actually did, in one line per run.

    Previously this was a bare count of tables, which cannot distinguish "every
    industry was already covered" from "every request failed" — and the second
    is what had been happening, unnoticed, for at least three runs.
    """
    breakdown = ", ".join(
        f"{count} {name.replace('_', ' ')}" for name, count in sorted(outcomes.items())
    )
    summary = (
        f"Peer radar: {len(tables)} industry table(s) from {attempted} request(s) "
        f"across {len(holdings)} holding(s)"
        f"{' — ' + breakdown if breakdown else ''}."
    )

    # A channel that produced nothing at all is a broken feature, not a quiet
    # day, and must not be reported at the same level as a normal result.
    if holdings and not tables:
        log.warning(summary)
        log.warning(
            "Peer radar: competitor discovery, candidate screening and "
            "industry share all depend on this and will be empty this run."
        )
    else:
        log.info(summary)

    if first_unreadable:
        ticker, detail = first_unreadable
        log.warning(f"Peer radar: unreadable response for {ticker} — {detail}")


def _assemble_peer_views(peer_results, ticker_to_sector, watchlist_tickers):
    """Split raw peer tables into the candidate radar and the share tables.

    Returns ``(peer_competitors, industry_tables)``:

    * ``peer_competitors`` — {sector: [row]} of non-holding competitors, merged
      across every industry scanned for that sector. Merging is right here:
      these are challengers to the sector's thesis whichever industry they sit
      in.
    * ``industry_tables`` — one entry per fetched table, kept separate on
      purpose. Market share is a company's slice of *its own industry*, so
      pooling several industries into one denominator would understate every
      holding's share. Each row is stamped with the share it holds inside its
      own table, so downstream consumers never have to rebuild a denominator.
    """
    peer_competitors = {}
    industry_tables = []

    for via_ticker, rows in peer_results:
        sector = ticker_to_sector.get(via_ticker)
        if not sector or not rows:
            continue

        total = sum(
            row["sales_qtr"]
            for row in rows
            if isinstance(row.get("sales_qtr"), (int, float)) and row["sales_qtr"] > 0
        )
        for row in rows:
            row["via_ticker"] = via_ticker
            sales = row.get("sales_qtr")
            if total > 0 and isinstance(sales, (int, float)) and sales > 0:
                row["industry_share_pct"] = round(sales / total * 100, 2)
            row["industry_peer_count"] = len(rows)

        industry_tables.append(
            {"sector": sector, "via_ticker": via_ticker, "rows": rows}
        )

        bucket = peer_competitors.setdefault(sector, [])
        seen = {r["ticker"] for r in bucket}
        for row in rows:
            if row["ticker"] in seen or row["ticker"] in watchlist_tickers:
                continue
            seen.add(row["ticker"])
            bucket.append(row)

    if peer_competitors:
        found = sum(len(v) for v in peer_competitors.values())
        log.info(f"Peer radar: {found} non-watchlist competitors discovered.")
    return peer_competitors, industry_tables
