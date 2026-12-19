import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from analysis.market_share import compute_peer_market_share  # noqa: E402
from analysis.early_warning import generate_early_warnings  # noqa: E402
from analysis.rotation import detect_emerging_players  # noqa: E402
from providers.screener import parse_peer_table  # noqa: E402
from providers.screener import _assemble_peer_views  # noqa: E402
from providers.screener import _fetch_industry_tables  # noqa: E402


def _stock(ticker, sales_trend=None, **screener_extra):
    screener = dict(screener_extra)
    if sales_trend is not None:
        screener["sales_trend"] = sales_trend
    return {"ticker": ticker, "name": f"{ticker} Ltd", "screener": screener}


# ---------------------------------------------------------------------------
# compute_peer_market_share
# ---------------------------------------------------------------------------


def test_share_and_trend_math():
    # A: 100 -> 100, B: 100 -> 300 over 4 quarters. B triples; A's share
    # falls from 50% to 25%.
    watchlist = {
        "sector": [
            _stock("AAA", [100, 100, 100, 100, 100]),
            _stock("BBB", [100, 150, 200, 250, 300]),
        ]
    }
    rollup = compute_peer_market_share(watchlist)

    rows = {r["ticker"]: r for r in rollup["sector"]}
    assert rows["AAA"]["share_pct"] == 25.0
    assert rows["AAA"]["share_prev_pct"] == 50.0
    assert rows["AAA"]["change_pp"] == -25.0
    assert rows["BBB"]["change_pp"] == 25.0
    assert rows["AAA"]["lookback_quarters"] == 4

    # Annotations written back onto the stock for downstream signals/UI.
    sc = watchlist["sector"][0]["screener"]
    assert sc["peer_share_pct"] == 25.0
    assert sc["peer_share_change_pp"] == -25.0
    assert sc["peer_group_size"] == 2


def test_rollup_sorted_by_share_desc():
    watchlist = {
        "sector": [
            _stock("SMALL", [10, 10]),
            _stock("BIG", [90, 90]),
        ]
    }
    rollup = compute_peer_market_share(watchlist)
    assert [r["ticker"] for r in rollup["sector"]] == ["BIG", "SMALL"]


def test_lookback_adapts_to_thinnest_series():
    watchlist = {
        "sector": [
            _stock("AAA", [100, 100, 100, 100, 100]),
            _stock("BBB", [100, 120]),  # only 2 quarters
        ]
    }
    rollup = compute_peer_market_share(watchlist)
    assert rollup["sector"][0]["lookback_quarters"] == 1


def test_single_member_sector_skipped():
    watchlist = {"sector": [_stock("ONLY", [100, 110, 120])]}
    assert compute_peer_market_share(watchlist) == {}
    assert "peer_share_pct" not in watchlist["sector"][0]["screener"]


def test_macro_indicators_skipped():
    watchlist = {
        "macro_indicators": [
            _stock("ETF1", [100, 100]),
            _stock("ETF2", [100, 100]),
        ]
    }
    assert compute_peer_market_share(watchlist) == {}


def test_invalid_or_nonpositive_series_excluded():
    watchlist = {
        "sector": [
            _stock("GOOD1", [100, 100]),
            _stock("GOOD2", [50, 60]),
            _stock("ZERO", [0, 100]),
            _stock("JUNK", ["n/a", 100]),
            {"ticker": "NOSC", "name": "No Screener"},
        ]
    }
    rollup = compute_peer_market_share(watchlist)
    assert {r["ticker"] for r in rollup["sector"]} == {"GOOD1", "GOOD2"}


# ---------------------------------------------------------------------------
# Early-warning signals: market share shifts
# ---------------------------------------------------------------------------


def _share_warnings(watchlist):
    return [
        w
        for w in generate_early_warnings({}, watchlist)
        if w["category"] == "Market Share"
    ]


def test_share_loss_flagged_as_risk():
    watchlist = {
        "sector": [
            _stock("AAA", [100, 100, 100, 100, 100]),
            _stock("BBB", [100, 150, 200, 250, 300]),
        ]
    }
    compute_peer_market_share(watchlist)
    warnings = _share_warnings(watchlist)

    loss = [w for w in warnings if w["direction"] == "risk"]
    assert len(loss) == 1
    assert loss[0]["ticker"] == "AAA"
    assert loss[0]["severity"] == "High"  # -25pp is far past the -2pp critical bar
    assert "50.0% → 25.0%" in loss[0]["signal"]

    gain = [w for w in warnings if w["direction"] == "opportunity"]
    assert len(gain) == 1 and gain[0]["ticker"] == "BBB"


def test_small_share_drift_not_flagged():
    # 50.0% -> 49.8% over the window: inside the dead zone.
    watchlist = {
        "sector": [
            _stock("AAA", [1000, 996]),
            _stock("BBB", [1000, 1004]),
        ]
    }
    compute_peer_market_share(watchlist)
    assert _share_warnings(watchlist) == []


# ---------------------------------------------------------------------------
# Early-warning signals: growth-laggard fallback
# ---------------------------------------------------------------------------


def _laggard_warnings(watchlist):
    return [
        w
        for w in generate_early_warnings({}, watchlist)
        if w["category"] == "Growth Laggard"
    ]


def test_growth_laggard_fires_without_share_data():
    watchlist = {
        "sector": [
            _stock("FAST1", qoq_sales_growth=25.0),
            _stock("FAST2", qoq_sales_growth=20.0),
            _stock("SLOW", qoq_sales_growth=2.0),
        ]
    }
    warnings = _laggard_warnings(watchlist)
    assert len(warnings) == 1
    assert warnings[0]["ticker"] == "SLOW"
    assert warnings[0]["direction"] == "risk"


def test_growth_laggard_suppressed_when_share_data_exists():
    watchlist = {
        "sector": [
            _stock("FAST1", sales_trend=[100, 130], qoq_sales_growth=25.0),
            _stock("FAST2", sales_trend=[100, 125], qoq_sales_growth=20.0),
            _stock("SLOW", sales_trend=[100, 101], qoq_sales_growth=2.0),
        ]
    }
    compute_peer_market_share(watchlist)
    # The direct share signal covers SLOW; the proxy must stay quiet.
    assert _laggard_warnings(watchlist) == []


def test_growth_laggard_needs_three_peers():
    watchlist = {
        "sector": [
            _stock("FAST", qoq_sales_growth=25.0),
            _stock("SLOW", qoq_sales_growth=1.0),
        ]
    }
    assert _laggard_warnings(watchlist) == []


# ---------------------------------------------------------------------------
# Competitive threats fed by the Screener peer radar (non-headline channel)
# ---------------------------------------------------------------------------


def test_peer_radar_feeds_competitive_threats():
    watchlist = {
        "sector": [_stock("INCUMBENT", qoq_sales_growth=4.0)],
    }
    data = {
        "peer_competitors": {
            "sector": [
                {"name": "Rising Rival", "ticker": "RIVAL", "sales_var_pct": 42.0}
            ]
        }
    }
    warnings = [
        w
        for w in generate_early_warnings(data, watchlist)
        if w["category"] == "Competitive Threat"
    ]
    assert len(warnings) == 1
    assert warnings[0]["ticker"] == "INCUMBENT"
    assert "Rising Rival" in warnings[0]["signal"]


def test_slow_peers_do_not_trigger_threats():
    watchlist = {"sector": [_stock("INCUMBENT", qoq_sales_growth=4.0)]}
    data = {
        "peer_competitors": {
            "sector": [{"name": "Sleepy Rival", "ticker": "ZZZ", "sales_var_pct": 6.0}]
        }
    }
    warnings = [
        w
        for w in generate_early_warnings(data, watchlist)
        if w["category"] == "Competitive Threat"
    ]
    assert warnings == []


# ---------------------------------------------------------------------------
# parse_peer_table (Screener peers-API fragment)
# ---------------------------------------------------------------------------

_PEERS_HTML = """
<table>
  <thead>
    <tr>
      <th>S.No.</th><th>Name</th><th>CMP Rs.</th><th>P/E</th>
      <th>Mar Cap Rs.Cr.</th><th>Div Yld %</th><th>NP Qtr Rs.Cr.</th>
      <th>Qtr Profit Var %</th><th>Sales Qtr Rs.Cr.</th>
      <th>Qtr Sales Var %</th><th>ROCE %</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td>1.</td><td><a href="/company/RIVAL/consolidated/">Rising Rival</a></td>
      <td>250.0</td><td>30</td><td>12,500</td><td>0.5</td><td>80</td>
      <td>12</td><td>1,000</td><td>42.5</td><td>18</td>
    </tr>
    <tr>
      <td>2.</td><td><a href="/company/TRACKED/">Already Tracked</a></td>
      <td>100</td><td>20</td><td>5,000</td><td>1</td><td>50</td>
      <td>5</td><td>400</td><td>10</td><td>15</td>
    </tr>
    <tr>
      <td>3.</td><td>Median: 10 companies</td>
      <td></td><td></td><td></td><td></td><td></td><td></td><td></td><td></td><td></td>
    </tr>
  </tbody>
</table>
"""


def test_parse_peer_table_extracts_all_rows():
    rows = parse_peer_table(_PEERS_HTML)
    assert [r["ticker"] for r in rows] == ["RIVAL", "TRACKED"]
    rival = rows[0]
    assert rival["name"] == "Rising Rival"
    assert rival["sales_var_pct"] == 42.5
    assert rival["market_cap"] == 12500.0
    assert rival["sales_qtr"] == 1000.0
    assert rows[1]["sales_qtr"] == 400.0


def test_parse_peer_table_captures_profit_and_valuation_columns():
    """Profit, P/E and ROCE ride along in the same fragment.

    Without them a candidate can only be screened on revenue, which is why
    discovery leaned on press coverage instead of fundamentals.
    """
    rival = parse_peer_table(_PEERS_HTML)[0]
    assert rival["profit_var_pct"] == 12.0
    assert rival["np_qtr"] == 80.0
    assert rival["pe_ratio"] == 30.0
    assert rival["roce"] == 18.0


def test_parse_peer_table_tolerates_missing_columns():
    """A narrower table must yield None for absent fields, never a wrong index."""
    narrow = """
    <table><thead><tr><th>Name</th><th>Sales Qtr Rs.Cr.</th></tr></thead>
    <tbody><tr><td><a href="/company/SOLO/">Solo Co</a></td><td>900</td></tr></tbody>
    </table>
    """
    row = parse_peer_table(narrow)[0]
    assert row["sales_qtr"] == 900.0
    assert row["profit_var_pct"] is None
    assert row["market_cap"] is None


# The shape Screener actually served on 13 Sep 2026, reconstructed from the
# diagnostic the pipeline logged:
#
#   5999 bytes, type='text/html; charset=utf-8', table=yes,
#   headers=['S.No.', 'Company', 'CMPRs.', 'P/E', 'Mar CapRs.Cr.', 'Div Yld%',
#            'NP QtrRs.Cr.', 'Qtr Profit Var%', 'Sales QtrRs.Cr.',
#            'Qtr Sales Var%', 'ROCE%']
#   text='... 1. Hind.Aeronautics 4905.00 35.19 328034.14 0.92 1589.66 14.88
#         5515.17 14.45 31.97 2. Bharat Elect'
#
# Two things differ from the old fixture: the column is called "Company" now,
# not "Name", and the units sit in nested elements so a strip-only get_text
# runs them into the label ("Mar CapRs.Cr."). The first of those emptied the
# entire channel for at least three runs.
_PEERS_HTML_RENAMED = """
<table>
  <thead>
    <tr>
      <th>S.No.</th><th>Company</th><th>CMP<span>Rs.</span></th><th>P/E</th>
      <th>Mar Cap<span>Rs.Cr.</span></th><th>Div Yld<span>%</span></th>
      <th>NP Qtr<span>Rs.Cr.</span></th><th>Qtr Profit Var<span>%</span></th>
      <th>Sales Qtr<span>Rs.Cr.</span></th><th>Qtr Sales Var<span>%</span></th>
      <th>ROCE<span>%</span></th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td>1.</td><td><a href="/company/HAL/consolidated/">Hind.Aeronautics</a></td>
      <td>4905.00</td><td>35.19</td><td>328034.14</td><td>0.92</td>
      <td>1589.66</td><td>14.88</td><td>5515.17</td><td>14.45</td><td>31.97</td>
    </tr>
    <tr>
      <td>2.</td><td><a href="/company/BEL/">Bharat Electron</a></td>
      <td>404.35</td><td>48.10</td><td>295566.00</td><td>1.20</td>
      <td>2100.00</td><td>10.00</td><td>4500.00</td><td>12.00</td><td>28.00</td>
    </tr>
  </tbody>
</table>
"""


def test_parse_peer_table_reads_the_renamed_company_column():
    """Screener renamed Name to Company and the parser returned [] for every
    holding, every run — a perfectly good 6 KB table thrown away over one
    string."""
    rows = parse_peer_table(_PEERS_HTML_RENAMED)

    assert [r["ticker"] for r in rows] == ["HAL", "BEL"]
    assert rows[0]["name"] == "Hind.Aeronautics"
    assert rows[0]["market_cap"] == 328034.14
    assert rows[0]["sales_qtr"] == 5515.17
    assert rows[0]["sales_var_pct"] == 14.45
    assert rows[0]["pe_ratio"] == 35.19
    assert rows[0]["roce"] == 31.97
    assert rows[0]["np_qtr"] == 1589.66
    assert rows[0]["profit_var_pct"] == 14.88


def test_nested_units_do_not_break_the_numeric_columns():
    """Units live in their own elements, so a strip-only read gives
    "Mar CapRs.Cr.". Every numeric column must still land on the right index."""
    rows = parse_peer_table(_PEERS_HTML_RENAMED)
    assert rows[1]["market_cap"] == 295566.0
    assert rows[1]["sales_qtr"] == 4500.0
    assert rows[1]["roce"] == 28.0


def test_an_unrecognised_company_header_falls_back_to_the_link():
    """The next rename must not cost the channel again.

    The company column is found by its /company/<ticker>/ anchor when no
    header matches — that anchor is where the ticker comes from anyway, so it
    cannot be renamed away without breaking the page itself.
    """
    renamed_again = _PEERS_HTML_RENAMED.replace(
        "<th>Company</th>", "<th>Organisation</th>"
    )
    rows = parse_peer_table(renamed_again)

    assert [r["ticker"] for r in rows] == ["HAL", "BEL"]
    # The numeric columns still come from the headers, which are unchanged.
    assert rows[0]["sales_qtr"] == 5515.17


def test_the_old_name_header_still_works():
    """Screener may serve either; neither spelling may regress the other."""
    rows = parse_peer_table(_PEERS_HTML)
    assert [r["ticker"] for r in rows] == ["RIVAL", "TRACKED"]


def test_parse_peer_table_handles_garbage():
    assert parse_peer_table("") == []
    assert parse_peer_table("<div>no table here</div>") == []
    assert parse_peer_table("<table><tr><td>headerless</td></tr></table>") == []


# ---------------------------------------------------------------------------
# Broadened headline discovery (verb pattern)
# ---------------------------------------------------------------------------

_WATCHLIST = {
    "sector": [{"ticker": "TATAPOWER", "name": "Tata Power"}],
}


def test_verb_pattern_catches_suffixless_names():
    brief = {"sector": [{"title": "Dixon wins Rs 250 crore BEL order"}]}
    emerging = detect_emerging_players(brief, _WATCHLIST)
    assert "Dixon" in emerging.get("sector", [])


def test_suffix_pattern_still_works():
    brief = {"sector": [{"title": "Kaynes Technologies bags new contract"}]}
    emerging = detect_emerging_players(brief, _WATCHLIST)
    assert any("Kaynes" in name for name in emerging.get("sector", []))


def test_government_actors_ignored():
    brief = {
        "sector": [
            {"title": "Centre unveils new PLI scheme"},
            {"title": "Cabinet expands solar incentives"},
            {"title": "SEBI launches new framework"},
        ]
    }
    assert detect_emerging_players(brief, _WATCHLIST) == {}


def test_watchlist_names_not_rediscovered():
    brief = {"sector": [{"title": "Tata Power wins grid contract"}]}
    emerging = detect_emerging_players(brief, _WATCHLIST)
    assert emerging.get("sector", []) == []


def test_honorifics_not_detected_as_companies():
    brief = {
        "sector": [
            {"title": "Shri Amit Shah launches cyber security drive"},
            {"title": "PM Modi unveils semiconductor mission"},
        ]
    }
    assert detect_emerging_players(brief, _WATCHLIST) == {}


def test_industries_suffix_catches_solar_industries_and_ignores_generic_prefixes():
    brief = {
        "sector": [
            {
                "title": (
                    "Defence stocks set for fresh rally? BEL, Solar Industries, HAL "
                    "- Motilal Oswal names 3 shares to buy"
                )
            },
            {"title": "Heavy Industries ministry issues fresh capital goods update"},
        ]
    }
    emerging = detect_emerging_players(brief, _WATCHLIST)
    assert emerging.get("sector") == ["Solar Industries"]


def test_parse_inline_peers_handles_tooltips_rowspan_and_unlinked_self_row():
    html = """
    <section id="peers">
      <table>
        <tr>
          <th>Defence aerospace electronics</th>
          <th>Order Book</th>
          <th>CMP</th>
          <th>P/E <span>Price to Earning</span></th>
          <th>Rs.Cr. Mar Cap <span>Market Capitalization</span></th>
          <th>Rs.Cr. NP Qtr <span>Net Profit latest quarter</span></th>
          <th>Qtr Profit Var <span>YOY Quarterly profit growth</span></th>
          <th>Rs.Cr. Sales Qtr <span>Sales latest quarter</span></th>
          <th>Qtr Sales Var <span>YOY Quarterly sales growth</span></th>
          <th>ROCE <span>Return on capital employed</span></th>
        </tr>
        <tr>
          <td>
            <a href="/company/HAL/consolidated/">Hind.Aeronautics</a>
            <span class="tooltip">Huge OEM</span>
          </td>
          <td>2,54,538</td><td>5,562</td><td>38.8</td><td>3,71,939</td>
          <td>1,936</td><td>16%</td><td>7,613</td><td>15%</td><td>32%</td>
        </tr>
        <tr>
          <td>
            Bharat Electron
            <span class="tooltip"><a href="https://bseindia.com/doc.pdf">Source</a></span>
          </td>
          <td>68,717</td><td>419</td><td>47.9</td><td>3,06,426</td>
          <td>1,540</td><td>20%</td><td>7,328</td><td>27%</td><td>36%</td>
        </tr>
        <tr>
          <td><a href="/company/MAZDOCK/consolidated/">Mazagon Dock</a></td>
          <td rowspan="2">Other similar companies</td>
          <td>1,850</td><td>30.4</td><td>74,625</td>
          <td>346</td><td>-54%</td><td>2,446</td><td>-16%</td><td>36%</td>
        </tr>
        <tr>
          <td><a href="/company/APOLLO/consolidated/">Apollo Micro Sys</a></td>
          <td>420</td><td>112.5</td><td>15,592</td>
          <td>46</td><td>56%</td><td>388</td><td>72%</td><td>15%</td>
        </tr>
        <tr>
          <td>Median: 4 Co.</td><td></td><td>1,850</td><td>47.9</td><td>74,625</td>
          <td>346</td><td>16%</td><td>2,446</td><td>15%</td><td>32%</td>
        </tr>
      </table>
    </section>
    """
    rows = parse_peer_table(html, self_ticker="BEL")
    by_ticker = {r["ticker"]: r for r in rows}
    assert set(by_ticker) == {"HAL", "BEL", "MAZDOCK", "APOLLO"}
    assert by_ticker["BEL"]["name"] == "Bharat Electron"
    assert by_ticker["BEL"]["sales_qtr"] == 7328.0
    assert by_ticker["BEL"]["sales_var_pct"] == 27.0
    assert by_ticker["MAZDOCK"]["market_cap"] == 74625.0
    assert by_ticker["APOLLO"]["market_cap"] == 15592.0
    assert by_ticker["APOLLO"]["sales_qtr"] == 388.0
    assert by_ticker["APOLLO"]["sales_var_pct"] == 72.0


# ---------------------------------------------------------------------------
# industry-wide market share (full Screener peer-table denominator)
# ---------------------------------------------------------------------------

from analysis.market_share import (  # noqa: E402
    compute_industry_share,
    snapshot_prior_industry_shares,
)

_IND_WATCHLIST = {
    "clean_energy": [
        {"ticker": "TATAPOWER", "name": "Tata Power"},
        {"ticker": "SUZLON", "name": "Suzlon Energy"},
    ]
}

# One entry per industry scanned, not per sector — a sector routinely spans
# several Screener industries.
_INDUSTRY_TABLES = [
    {
        "sector": "clean_energy",
        "via_ticker": "TATAPOWER",
        "rows": [
            {"ticker": "TATAPOWER", "name": "Tata Power", "sales_qtr": 600.0},
            {"ticker": "SUZLON", "name": "Suzlon Energy", "sales_qtr": 200.0},
            {"ticker": "RIVAL1", "name": "Rival One", "sales_qtr": 800.0},
            {"ticker": "RIVAL2", "name": "Rival Two", "sales_qtr": 400.0},
        ],
    }
]


def test_industry_share_uses_full_peer_denominator():
    import copy

    wl = copy.deepcopy(_IND_WATCHLIST)
    rollup = compute_industry_share(wl, _INDUSTRY_TABLES)
    rows = {r["ticker"]: r for r in rollup["clean_energy"]}
    # denominator = 2000 across 4 companies, not just the 2 watchlist stocks
    assert rows["TATAPOWER"]["share_pct"] == 30.0
    assert rows["SUZLON"]["share_pct"] == 10.0
    assert rows["TATAPOWER"]["peer_count"] == 4
    sc = wl["clean_energy"][0]["screener"]
    assert sc["industry_share_pct"] == 30.0
    assert "industry_share_change_pp" not in sc  # no prior yet


def test_industry_share_change_vs_prior_run():
    import copy

    wl = copy.deepcopy(_IND_WATCHLIST)
    rollup = compute_industry_share(wl, _INDUSTRY_TABLES, {"TATAPOWER": 32.5})
    rows = {r["ticker"]: r for r in rollup["clean_energy"]}
    assert rows["TATAPOWER"]["change_pp"] == -2.5
    assert wl["clean_energy"][0]["screener"]["industry_share_change_pp"] == -2.5


def test_industry_share_skips_bad_data():
    wl = {"sec": [{"ticker": "AAA", "name": "AAA"}]}
    tables = [
        {
            "sector": "sec",
            "via_ticker": "AAA",
            "rows": [
                {"ticker": "AAA", "sales_qtr": 0},
                {"ticker": "B", "sales_qtr": -5},
            ],
        }
    ]
    assert compute_industry_share(wl, tables) == {}
    assert compute_industry_share(wl, []) == {}
    assert compute_industry_share(wl, None) == {}
    assert compute_industry_share(wl, [None, "junk", {}]) == {}


def test_snapshot_prior_industry_shares():
    wl = {
        "sec": [
            {"ticker": "AAA", "screener": {"industry_share_pct": 12.5}},
            {"ticker": "BBB", "screener": {}},
        ]
    }
    assert snapshot_prior_industry_shares(wl) == {"AAA": 12.5}


def test_industry_share_drives_market_share_signal():
    wl = {
        "sec": [
            {
                "ticker": "AAA",
                "name": "AAA Ltd",
                "screener": {
                    "industry_share_pct": 28.0,
                    "industry_share_change_pp": -1.5,
                    "industry_peer_count": 12,
                },
            }
        ]
    }
    warnings = [
        w for w in generate_early_warnings({}, wl) if w["category"] == "Market Share"
    ]
    assert len(warnings) == 1
    assert warnings[0]["direction"] == "risk"
    assert "12-company industry group" in warnings[0]["signal"]
    assert "29.5% → 28.0%" in warnings[0]["signal"]


# ---------------------------------------------------------------------------
# Per-industry peer discovery (providers/screener.py)
# ---------------------------------------------------------------------------


def _row(ticker, sales):
    return {"ticker": ticker, "name": ticker, "sales_qtr": sales}


def test_assemble_stamps_share_within_each_industry_not_across_the_sector():
    """A sector spanning two industries must not share one denominator.

    clean_energy holds a utility and a turbine maker, which Screener files in
    different industries. Pooling both tables would measure each holding
    against companies it does not compete with and understate everyone.
    """
    tables = [
        ("TATAPOWER", [_row("TATAPOWER", 600.0), _row("UTILRIVAL", 400.0)]),
        ("SUZLON", [_row("SUZLON", 200.0), _row("WINDRIVAL", 300.0)]),
    ]
    sectors = {"TATAPOWER": "clean_energy", "SUZLON": "clean_energy"}
    peers, industry_tables = _assemble_peer_views(
        tables, sectors, {"TATAPOWER", "SUZLON"}
    )

    by_ticker = {r["ticker"]: r for t in industry_tables for r in t["rows"]}
    # 600/1000 and 200/500 — each against its own industry.
    assert by_ticker["TATAPOWER"]["industry_share_pct"] == 60.0
    assert by_ticker["SUZLON"]["industry_share_pct"] == 40.0
    assert len(industry_tables) == 2

    # Challengers from both industries merge into the one sector radar.
    assert sorted(r["ticker"] for r in peers["clean_energy"]) == [
        "UTILRIVAL",
        "WINDRIVAL",
    ]
    assert by_ticker["WINDRIVAL"]["via_ticker"] == "SUZLON"


def test_assemble_excludes_holdings_from_the_challenger_radar():
    tables = [("HELD", [_row("HELD", 100.0), _row("OTHER", 100.0)])]
    peers, _ = _assemble_peer_views(tables, {"HELD": "sec"}, {"HELD"})
    assert [r["ticker"] for r in peers["sec"]] == ["OTHER"]


def test_fetch_skips_holdings_already_covered_by_a_fetched_table():
    """One request per industry, not per holding.

    A holding appearing inside an already-fetched table shares that industry,
    so its own table would be near-identical.
    """
    import asyncio

    fetched = []

    import providers.screener as _sc

    async def fake_peers(session, ticker, warehouse_id):
        fetched.append(ticker)
        # A and B are industry peers; C sits in a different industry.
        if ticker == "A":
            rows = [_row("A", 1.0), _row("B", 1.0)]
        else:
            rows = [_row(ticker, 1.0)]
        return _sc.PeerFetch(ticker, rows, _sc.OUTCOME_OK, "")

    async def passthrough(coro):
        return await coro

    import providers.screener as sc

    original = sc.fetch_peers_async
    sc.fetch_peers_async = fake_peers
    try:
        holdings = [("A", 1), ("B", 2), ("C", 3)]
        tables = asyncio.run(_fetch_industry_tables(holdings, passthrough, None))
    finally:
        sc.fetch_peers_async = original

    assert fetched == ["A", "C"], "B shares A's industry and must be skipped"
    assert [t for t, _ in tables] == ["A", "C"]


def test_fetch_stops_once_the_channel_is_clearly_down():
    """A dead channel must not cost one request per holding, every day.

    On 13 Sep every one of 66 peer requests returned a page with no usable
    table. The loop asked all 66 anyway — 75 seconds, and six 429s drawn from
    a service already telling us to back off, to learn something the first
    handful had established.
    """
    import asyncio

    import providers.screener as sc

    fetched = []

    async def always_empty(session, ticker, warehouse_id):
        fetched.append(ticker)
        return sc.PeerFetch(ticker, [], sc.OUTCOME_NO_ROWS, "0 bytes, table=no")

    async def passthrough(coro):
        return await coro

    holdings = [(f"T{i}", i) for i in range(40)]
    original = sc.fetch_peers_async
    sc.fetch_peers_async = always_empty
    try:
        tables = asyncio.run(sc._fetch_industry_tables(holdings, passthrough, None))
    finally:
        sc.fetch_peers_async = original

    assert tables == []
    assert len(fetched) == sc._PEERS_ABORT_AFTER_EMPTY, (
        f"should stop after {sc._PEERS_ABORT_AFTER_EMPTY} empty holdings, "
        f"issued {len(fetched)}"
    )


def test_fetch_industry_tables_prefers_inline_peers_over_peers_api():
    import asyncio

    import providers.screener as sc

    http_calls = []

    async def fail_if_called(session, ticker, warehouse_id):
        http_calls.append(ticker)
        return sc.PeerFetch(ticker, [], sc.OUTCOME_HTTP, "HTTP 405")

    async def passthrough(coro):
        return await coro

    inline = {
        "BEL": [
            {"ticker": "BEL", "name": "Bharat Electron", "sales_qtr": 7328.0},
            {"ticker": "HAL", "name": "Hind.Aeronautics", "sales_qtr": 7613.0},
        ]
    }
    original = sc.fetch_peers_async
    sc.fetch_peers_async = fail_if_called
    try:
        tables = asyncio.run(
            sc._fetch_industry_tables(
                [("BEL", "1"), ("HAL", "2")], passthrough, None, inline_peers=inline
            )
        )
    finally:
        sc.fetch_peers_async = original

    assert http_calls == []
    assert len(tables) == 1 and tables[0][0] == "BEL"
    assert {r["ticker"] for r in tables[0][1]} == {"BEL", "HAL"}


def test_a_run_of_empties_does_not_abort_a_channel_that_is_working():
    """The counter resets on success, so scattered peerless companies — which
    are normal — never trip the abort."""
    import asyncio

    import providers.screener as sc

    fetched = []

    async def mostly_empty(session, ticker, warehouse_id):
        fetched.append(ticker)
        # Every 5th holding answers; the rest are genuinely peerless.
        if int(ticker[1:]) % 5 == 0:
            return sc.PeerFetch(ticker, [_row(ticker, 1.0)], sc.OUTCOME_OK, "")
        return sc.PeerFetch(ticker, [], sc.OUTCOME_NO_ROWS, "")

    async def passthrough(coro):
        return await coro

    holdings = [(f"T{i}", i) for i in range(30)]
    original = sc.fetch_peers_async
    sc.fetch_peers_async = mostly_empty
    try:
        tables = asyncio.run(sc._fetch_industry_tables(holdings, passthrough, None))
    finally:
        sc.fetch_peers_async = original

    assert len(fetched) == 30, "a working channel must not be cut short"
    assert len(tables) == 6


class TestPeersRetry:
    """The 08 Aug run lost seven holdings' peer tables to a single 429.

    fetch_peers_async issued one request and returned empty on any non-200,
    while the company-page path retried the identical rate-limit response and
    recovered on its first backoff. These requests run sequentially behind the
    pacer, so the retry budget stays tighter than the company page's.
    """

    URL = "https://www.screener.in/api/company/1/peers/"

    class _Response:
        def __init__(self, status, text="", headers=None):
            self.status = status
            self._text = text
            # Real aiohttp responses always carry headers, and the 429 path now
            # reads Retry-After off them. A double without headers would make
            # this test pass against code that crashes in production.
            self.headers = headers or {}

        async def text(self):
            return self._text

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class _Session:
        """Replays a queue of statuses, one per request."""

        def __init__(self, statuses, body="", response_headers=None):
            self.statuses = list(statuses)
            self.body = body
            self.response_headers = response_headers or {}
            self.calls = 0

        def get(self, url, headers=None, timeout=None):
            self.calls += 1
            status = self.statuses.pop(0) if self.statuses else 200
            return TestPeersRetry._Response(status, self.body, self.response_headers)

    @staticmethod
    def _run(session, monkeypatch):
        import asyncio

        import providers.screener as sc

        # The decorator backs off with asyncio.sleep between attempts; the
        # behaviour under test is the retry, not the wait. Patched on the
        # asyncio module the decorator imported, or the suite spends six real
        # seconds proving a branch it already took.
        async def _no_wait(_delay):
            return None

        monkeypatch.setattr(asyncio, "sleep", _no_wait)
        return asyncio.run(sc.fetch_peers_async(session, "HAL", 1))

    def test_a_rate_limit_is_retried_not_abandoned(self, monkeypatch):
        import providers.screener as sc

        body = "<table><thead><tr><th>Name</th></tr></thead><tbody></tbody></table>"
        session = self._Session([429, 200], body)
        monkeypatch.setattr(sc, "parse_peer_table", lambda _t: [{"ticker": "PEER"}])

        result = self._run(session, monkeypatch)

        assert session.calls == 2, "the 429 should have been retried"
        assert result.ticker == "HAL"
        assert result.rows == [{"ticker": "PEER"}]
        assert result.outcome == sc.OUTCOME_OK

    def test_it_gives_up_after_the_budget_and_degrades_to_empty(self, monkeypatch):
        import providers.screener as sc

        session = self._Session([429, 429, 429, 429, 429])
        result = self._run(session, monkeypatch)

        assert result.rows == [], "enhancement data must never fail the run"
        assert session.calls == sc._PEERS_MAX_RETRIES + 1
        assert result.outcome == sc.OUTCOME_UNREACHABLE

    def test_the_budget_stays_tighter_than_the_company_pages(self, monkeypatch):
        """These run sequentially behind the pacer, so every retry costs
        wall-clock directly — which is what the original no-retry rule
        protected."""
        import providers.screener as sc

        assert sc._PEERS_MAX_RETRIES < 3

    # -- the three empty results are not the same empty result --------------
    #
    # This is the distinction whose absence let the whole channel return
    # nothing on three consecutive runs while the log said only "0 industry
    # table(s)". Each mode now leaves a different trace.

    def test_a_200_that_parses_to_nothing_is_not_a_network_failure(self, monkeypatch):
        import providers.screener as sc

        session = self._Session([200], "<html><body>Please log in</body></html>")
        result = self._run(session, monkeypatch)

        assert session.calls == 1, "a 200 is an answer; retrying it is pointless"
        assert result.rows == []
        assert result.outcome == sc.OUTCOME_NO_ROWS
        # And it carries the evidence needed to fix the parser without having
        # to reach Screener by hand.
        assert "table=no" in result.detail
        assert "log in" in result.detail

    def test_retry_after_is_honoured_over_our_own_backoff(self, monkeypatch):
        """A 429 is the service saying how long to wait. Guessing shorter is
        what earns the next one."""
        import asyncio

        import providers.screener as sc

        slept = []

        async def _record(delay):
            slept.append(delay)

        monkeypatch.setattr(asyncio, "sleep", _record)
        monkeypatch.setattr(sc, "parse_peer_table", lambda _t: [{"ticker": "P"}])
        session = self._Session([429, 200], "x", response_headers={"Retry-After": "7"})

        asyncio.run(sc.fetch_peers_async(session, "HAL", 1))

        assert slept, "the retry should have waited"
        assert slept[0] == 7.0, f"expected Screener's 7s, waited {slept[0]}s"

    def test_an_absurd_retry_after_cannot_stall_the_run(self, monkeypatch):
        import asyncio

        import providers.screener as sc
        import utils

        slept = []

        async def _record(delay):
            slept.append(delay)

        monkeypatch.setattr(asyncio, "sleep", _record)
        monkeypatch.setattr(sc, "parse_peer_table", lambda _t: [{"ticker": "P"}])
        session = self._Session(
            [429, 200], "x", response_headers={"Retry-After": "86400"}
        )

        asyncio.run(sc.fetch_peers_async(session, "HAL", 1))

        assert slept[0] == utils.MAX_RETRY_AFTER_S

    def test_a_404_is_an_answer_and_is_not_retried(self, monkeypatch):
        """This company has no peer table. Re-asking spends the budget on a
        question already answered — and it is reported as an HTTP error rather
        than as an industry that happens to be empty."""
        import providers.screener as sc

        session = self._Session([404, 200])
        result = self._run(session, monkeypatch)

        assert session.calls == 1
        assert result.rows == []
        assert result.outcome == sc.OUTCOME_HTTP
        assert result.detail == "HTTP 404"

    def test_a_clean_response_makes_one_request(self, monkeypatch):
        import providers.screener as sc

        monkeypatch.setattr(sc, "parse_peer_table", lambda _t: [])
        session = self._Session([200])
        self._run(session, monkeypatch)
        assert session.calls == 1
