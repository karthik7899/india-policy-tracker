"""Tests for the rare_earth_critical_minerals sector registration & fit rules."""

import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from analysis.sector_fit import fits, keywords  # noqa: E402
from analysis.track_record import SECTOR_INDEX  # noqa: E402
from config import (  # noqa: E402
    PLI_SCHEMES,
    SECTOR_METADATA,
    SECTOR_QUERIES,
    STOCK_WATCHLIST,
)
from emails.mailer import build_html_email  # noqa: E402


def test_rare_earth_sector_registered_everywhere():
    key = "rare_earth_critical_minerals"
    assert key in SECTOR_METADATA
    assert SECTOR_METADATA[key]["theme_tag"] == "re_industrialization"
    assert key in SECTOR_QUERIES and len(SECTOR_QUERIES[key]) >= 3
    assert key in STOCK_WATCHLIST and len(STOCK_WATCHLIST[key]) == 5
    assert SECTOR_INDEX[key] == ("Nifty Metal", ("^CNXMETAL",))
    assert any(key in targets for _, _, targets in PLI_SCHEMES)

    seed_tickers = [s["ticker"] for s in STOCK_WATCHLIST[key]]
    assert seed_tickers == ["GMDCLTD", "NATIONALUM", "HINDCOPPER", "MIDHANI", "MOIL"]

    with open("watchlist.json", "r", encoding="utf-8") as f:
        wl = json.load(f)
    # watchlist.json is live-rotated by daily runs (e.g. NATIONALUM -> VAML),
    # so assert the sector stays populated with valid tickers instead of
    # pinning rotated holdings.
    assert key in wl and len(wl[key]) >= 1
    assert all(isinstance(s.get("ticker"), str) and s["ticker"] for s in wl[key])


def test_rare_earth_sector_fit_accepts_miners_and_rejects_unrelated():
    key = "rare_earth_critical_minerals"
    assert fits(key, "Aluminum", keywords("integrated alumina producer")) is True
    assert fits(key, "Copper", keywords("copper miner")) is True
    assert (
        fits(
            key,
            "Other Industrial Metals & Mining",
            keywords("manganese ore producer"),
        )
        is True
    )
    assert (
        fits(
            key,
            "Thermal Coal",
            keywords("lignite and rare earth multi-mineral exploration blocks"),
        )
        is True
    )
    assert (
        fits(
            key,
            "Steel",
            keywords("titanium superalloys and specialty magnetic alloys"),
        )
        is True
    )
    # Plain coal miner / IT company without critical-mineral keywords is refused.
    assert fits(key, "Thermal Coal", keywords("thermal coal mining only")) is False
    assert (
        fits(key, "Information Technology Services", keywords("ERP software")) is False
    )


def test_weekly_email_includes_rare_earth_sector_and_all_19_sectors():
    html = build_html_email({}, {}, weekly=True)
    assert "All 28 Sectors" in html
    assert "Rare Earth &amp; Critical Minerals" in html
