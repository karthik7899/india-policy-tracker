"""Tests for the Wave 1 + Wave 2 sector expansion (28 non-macro sectors)."""

import json
import subprocess

from analysis.llm_reader import _POLICY_SECTORS
from analysis.sector_fit import SECTOR_FIT, fits
from analysis.track_record import SECTOR_INDEX
from config import PLI_SCHEMES, SECTOR_METADATA, SECTOR_QUERIES, STOCK_WATCHLIST
from emails.mailer import build_html_email

NEW_SECTORS = (
    "auto_ev_components",
    "capital_markets_insurance",
    "consumer_retail_platforms",
    "pharma_cdmo_apis",
    "power_grid_transmission",
    "railways_metro_infra",
    "specialty_chemicals",
    "specialty_steel_metals",
    "telecom_spacetech",
)


def _load_watchlist():
    with open("watchlist.json", encoding="utf-8") as f:
        return json.load(f)


def test_all_nine_new_sectors_registered_everywhere():
    wl = _load_watchlist()
    for sec in NEW_SECTORS:
        assert sec in SECTOR_METADATA
        assert sec in SECTOR_QUERIES and len(SECTOR_QUERIES[sec]) >= 3
        assert sec in SECTOR_FIT
        assert sec in STOCK_WATCHLIST and len(STOCK_WATCHLIST[sec]) == 5
        assert sec in wl and len(wl[sec]) >= 1
        assert all(isinstance(s.get("ticker"), str) and s["ticker"] for s in wl[sec])
        assert sec in _POLICY_SECTORS
        assert SECTOR_METADATA[sec].get("theme_tag")


def test_all_pli_schemes_now_map_to_sectors():
    empty = [name for name, _, targets in PLI_SCHEMES if not targets]
    assert empty == [], f"PLI schemes with empty targets: {empty}"
    pli_map = {name: targets for name, _, targets in PLI_SCHEMES}
    assert "pharma_cdmo_apis" in pli_map["Bulk Drugs"]
    assert "pharma_cdmo_apis" in pli_map["Medical Devices"]
    assert "pharma_cdmo_apis" in pli_map["Pharmaceuticals"]
    assert "specialty_steel_metals" in pli_map["Specialty Steel"]
    assert "auto_ev_components" in pli_map["Automobile"]
    assert "auto_ev_components" in pli_map["ACC Battery"]
    assert "telecom_spacetech" in pli_map["Telecom"]


def test_new_sector_indices_only_where_matched():
    assert SECTOR_INDEX["pharma_cdmo_apis"][0] == "Nifty Pharma"
    assert SECTOR_INDEX["auto_ev_components"][0] == "Nifty Auto"
    assert SECTOR_INDEX["specialty_steel_metals"][0] == "Nifty Metal"


def test_new_holdings_fit_sectors_and_no_duplicates():
    wl = _load_watchlist()
    seen = set()
    for sec, stocks in wl.items():
        if not isinstance(stocks, list):
            continue
        for s in stocks:
            tk = s["ticker"]
            assert tk not in seen, f"Duplicate ticker {tk} in {sec}"
            seen.add(tk)
    for sec in NEW_SECTORS:
        for s in wl[sec]:
            assert (
                fits(sec, s.get("yahoo_industry"), s.get("business_keywords") or [])
                is True
            ), f"{s['ticker']} failed sector_fit for {sec}"


def test_existing_sectors_and_holdings_preserved():
    raw = subprocess.check_output(
        ["git", "show", "HEAD:watchlist.json"], text=True, encoding="utf-8"
    )
    before = json.loads(raw)
    after = _load_watchlist()
    for sec, stocks in before.items():
        assert sec in after, f"Removed sector {sec}"
        before_tickers = {s["ticker"] for s in stocks}
        after_tickers = {s["ticker"] for s in after[sec]}
        assert before_tickers == after_tickers, f"Changed holdings in {sec}"


def test_weekly_email_renders_all_28_sectors_and_daily_caps_at_12():
    wl = _load_watchlist()
    data = {
        "sector_blocks": [
            {
                "id": sec,
                "label": meta["label"],
                "icon": meta["icon"],
                "news": [
                    {"title": f"{meta['label']} policy update", "date": "2026-12-20"}
                ],
            }
            for sec, meta in SECTOR_METADATA.items()
            if sec != "macro_indicators"
        ],
    }
    weekly_html = build_html_email(data, wl, weekly=True)
    assert "All 28 Sectors" in weekly_html
    assert len(weekly_html.encode("utf-8")) < 102 * 1024

    daily_html = build_html_email(data, wl, weekly=False)
    assert "Top 12 of 28" in daily_html
