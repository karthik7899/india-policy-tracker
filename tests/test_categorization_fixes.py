"""Regression & unit tests for categorization fixes, Early Moat, and Policy Outcomes."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest  # noqa: E402

from analysis.company_digest import build_company_digest  # noqa: E402
from analysis.coverage import build_coverage  # noqa: E402
from analysis.early_moat import build_early_moat  # noqa: E402
from analysis.entity_graph import record_supply_chain_proposals  # noqa: E402
from analysis.event_engine import refresh_merged_events  # noqa: E402
from analysis.feed_filters import (  # noqa: E402
    is_non_policy_headline,
    is_non_policy_state_noise,
    is_off_topic_article,
    is_off_topic_sector_news,
    is_sebi_fund_filing,
    revalidate_company_feed,
)
from analysis.headline_text import classify, is_filing_noise  # noqa: E402
from analysis.parsing import title_matches_company  # noqa: E402
from analysis.policy_impact import policy_impacts, prune_state_policy  # noqa: E402
from analysis.policy_outcomes import build_policy_outcomes  # noqa: E402
from analysis.portfolio import build_portfolios  # noqa: E402
from analysis.read_through import compute_read_throughs  # noqa: E402
from dashboard.sector_blocks import _build_news  # noqa: E402
from emails.sections import (  # noqa: E402
    build_early_moat_html,
    build_policy_outcomes_html,
    build_read_through_html,
)


@pytest.mark.parametrize(
    "ticker,name,headline",
    [
        (
            "APOLLO",
            "Apollo Micro Systems",
            "Tata Steel's ₹16,756 crore open offer for APL Apollo: Check dates, price and other key details",
        ),
        (
            "APOLLO",
            "Apollo Micro Systems",
            "Apollo’s Grewal Cautions Credit Investors on AI Concentration",
        ),
        (
            "BBOX",
            "Black Box",
            "Tritax Big Box REIT plc (LSE:BBOX) Eases as Data Centre Funding and Rental Reversion Shape Outlook",
        ),
        (
            "NH",
            "Narayana Hrudayalaya",
            "Author Unveils Book On NH 4,000-Foot Mountain Peaks",
        ),
        (
            "CAMPUS",
            "Campus Activewear",
            "Prime Video unveils first-look ‘Off Campus’ S2, sets April 2027 premiere",
        ),
        (
            "DIXON",
            "Dixon Technologies",
            "BEVA launches travel awards programme following donation by Paddy Dixon",
        ),
        (
            "RELIANCE",
            "Reliance Industries",
            "India's Defence Strength Powering National Security through Self-Reliance",
        ),
        (
            "CHALET",
            "Chalet Hotels",
            'Happy Socks unveils its festive "The Happy Chalet" collection',
        ),
        (
            "LODHA",
            "Lodha Developers",
            "House of Abhinandan Lodha to deploy over ₹2,000 cr to acquire land",
        ),
        (
            "ARVIND",
            "Arvind Ltd",
            "Nizamabad MP Arvind inaugurates ₹9-crore Jankampet goods shed",
        ),
    ],
)
def test_live_namesake_and_prefix_collisions_rejected(ticker, name, headline):
    assert title_matches_company(headline, ticker, name) is False


@pytest.mark.parametrize(
    "ticker,name,headline",
    [
        (
            "TATAPOWER",
            "Tata Power Company",
            "Tata Power Secures 330 MW Pumped Hydro Storage Project From SJVN",
        ),
        (
            "BBOX",
            "Black Box",
            "Black Box (NSEI:BBOX) reports strong quarterly backlog",
        ),
        (
            "SUZLON",
            "Suzlon Energy",
            "Tamil Nadu CM Lays Foundation For Suzlon’s Third Smart Blade Factory Of 1 GW",
        ),
        (
            "ZETWERK",
            "Zetwerk Manufacturing Businesses",
            "[SMM ESS Flash] India's Zetwerk to Acquire Battery Maker OGO Energy in Full",
        ),
    ],
)
def test_legit_company_headlines_preserved(ticker, name, headline):
    assert title_matches_company(headline, ticker, name) is True


def test_persisted_llm_misattribution_pruned_by_event_and_coverage():
    watchlist = {
        "aerospace_defence": [
            {"ticker": "APOLLO", "name": "Apollo Micro Systems"},
            {"ticker": "BEL", "name": "Bharat Electronics"},
        ]
    }
    stale_llm = [
        {
            "headline": "Tata Steel's ₹16,756 crore open offer for APL Apollo: Check dates",
            "event_type": "acquisition",
            "actors": ["APOLLO"],
            "date": "2026-12-08",
            "reader": "llm",
        }
    ]
    assert refresh_merged_events(stale_llm, watchlist, today="2026-12-13") == []

    # Even if an unrefreshed market_event slipped into coverage, build_coverage
    # drops non-exchange news failing title_matches_company while keeping NSE filings.
    cov = build_coverage(
        {
            "market_events": stale_llm
            + [
                {
                    "headline": "Bagging/Receiving of orders/contracts",
                    "actors": ["BEL"],
                    "date": "2026-12-12",
                    "source": "NSE",
                    "link": "https://nsearchives.nseindia.com/corporate/BEL_order.pdf",
                }
            ]
        },
        watchlist,
    )
    assert "APOLLO" not in cov
    assert len(cov["BEL"]) == 1


def test_routine_chart_scans_and_retail_calls_filtered():
    assert (
        classify("Coforge among 9 stocks showing White Marubozu pattern") == "routine"
    )
    assert (
        classify("Dixon Technologies among 6 stocks showing RSI trending up")
        == "routine"
    )
    assert is_filing_noise("Notice of Postal Ballot")
    assert is_filing_noise(
        "Shifting of the Corporate Office of the Registrar and Share Transfer Agent (RTA)"
    )
    assert is_filing_noise("Outcome")

    digest = build_company_digest(
        {"midcap_it": [{"ticker": "TCS", "name": "Tata Consultancy Services"}]},
        {},
        {
            "thesis_check": {
                "holdings": {
                    "TCS": {
                        "supported": [
                            {
                                "date": "2026-12-10",
                                "headline": "Best stocks to buy: TCS, Axis Bank by Sumeet Bagadia | Target, stop-loss",
                                "call": {
                                    "call": "Buy",
                                    "brokerage": "Sumeet Bagadia",
                                    "reasons": [],
                                },
                            }
                        ]
                    }
                }
            }
        },
        today="2026-12-13",
    )
    assert "calls" not in digest["companies"][0]


def test_feed_filters_and_sector_block_gating():
    assert is_off_topic_article("BlogDescription")
    assert is_off_topic_article("Dubai In December: Where to Eat, Drink & Go Out")
    assert (
        is_sebi_fund_filing(
            "Careers", "Sat, 23 Dec 2017 06:45:52 GMT", today="2026-12-13"
        )
        is False
    )
    assert (
        is_sebi_fund_filing(
            "Kotak Nifty India Defence ETF SID",
            "Wed, 02 Dec 2026 05:07:10 GMT",
            today="2026-12-13",
        )
        is True
    )
    assert is_non_policy_state_noise(
        "UP School Holiday December 14: Why are schools closed"
    )
    assert is_off_topic_sector_news(
        "data_center_support",
        "Cabinet approves National Policy for Heritage Public-Private Partnerships",
    )
    assert not is_off_topic_sector_news(
        "hospitality_travel",
        "Cabinet approves National Policy for Heritage Public-Private Partnerships",
    )
    assert is_non_policy_headline(
        "Aurobindo Pharma Limited has informed the Exchange about Completion of US FDA Inspection"
    )
    rows = _build_news(
        "data_center_support",
        {
            "data_center_support": [
                {
                    "title": "National Policy for Heritage Public-Private Partnerships",
                    "link": "u1",
                },
                {"title": "Anant Raj boosts data centre capacity", "link": "u2"},
            ]
        },
        set(),
    )
    assert [r["headline"] for r in rows] == ["Anant Raj boosts data centre capacity"]

    reval = revalidate_company_feed(
        [
            {
                "company": "Apollo Micro Systems",
                "title": "Tata Steel's open offer for APL Apollo",
            },
            {
                "company": "Apollo Micro Systems",
                "title": "Apollo Micro Systems wins order",
            },
        ],
        {"aerospace_defence": [{"ticker": "APOLLO", "name": "Apollo Micro Systems"}]},
        text_field="title",
        drop_unknown=True,
    )
    assert len(reval) == 1 and reval[0]["company"] == "Apollo Micro Systems"

    state_kept = prune_state_policy(
        [
            {"title": "UP School Holiday December 14", "date": "2026-12-12"},
            {
                "title": "Maharashtra approves AI data centre subsidy",
                "date": "2026-12-12",
            },
        ],
        today="2026-12-13",
    )
    assert len(state_kept) == 1
    imp = policy_impacts(
        {
            "Aurobindo Pharma Limited has informed the Exchange about US FDA Inspection": {
                "policy_measure": "approval",
                "policy_status": "approved",
                "sector_effects": [
                    {
                        "sector": "healthcare_hospitals",
                        "direction": "tailwind",
                        "because": "US FDA",
                    }
                ],
            }
        },
        today="2026-12-13",
    )
    assert imp == []


def test_rotated_out_position_resolves_historical_sector():
    out = build_portfolios(
        {"aerospace_defence": [{"ticker": "BEL", "name": "BEL", "price": "400"}]},
        {"HAL": [["2026-12-11", 4000.0]], "BEL": [["2026-12-11", 400.0]]},
        books=[
            {
                "id": "t",
                "name": "T",
                "benchmark": "NIFTY50",
                "positions": [
                    {"ticker": "HAL", "quantity": 1000, "avg_cost": 3500.0},
                    {"ticker": "BEL", "quantity": 1000, "avg_cost": 350.0},
                ],
            }
        ],
        groups={},
        fetch=lambda _: {},
    )
    by_tk = {p["ticker"]: p for p in out["books"][0]["positions"]}
    assert by_tk["HAL"]["sector"] == "aerospace_defence"


def test_read_through_exclusions_dedupe_and_email_balance():
    watchlist = {
        "data_center_support": [
            {
                "ticker": "ANANTRAJ",
                "name": "Anant Raj",
                "yahoo_industry": "Real Estate - Development",
            },
            {
                "ticker": "STLTECH",
                "name": "Sterlite Technologies",
                "capabilities": ["optical_fiber"],
            },
        ],
        "surveillance_security": [
            {
                "ticker": "AEQUS",
                "name": "Aequs",
                "yahoo_industry": "Aerospace & Defense",
                "business_keywords": [],
            },
            {
                "ticker": "CPPLUS",
                "name": "Aditya Infotech",
                "yahoo_industry": "Electronics & Computer Distribution",
                "business_keywords": ["surveillance"],
            },
        ],
        "manufacturing_electronics": [
            {
                "ticker": "DIXON",
                "name": "Dixon Technologies",
                "yahoo_industry": "Electronic Components",
            },
        ],
    }
    graph = {
        "edges": [
            {
                "src": "memory",
                "dst": "data_center_support",
                "type": "input_cost",
                "evidence": "curated",
                "exclude_capabilities": ["optical_fiber"],
                "exclude_industries": ["Real Estate - Development"],
            },
            {
                "src": "chip",
                "dst": "surveillance_security",
                "type": "input_cost",
                "evidence": "curated",
                "exclude_industries": ["Aerospace & Defense"],
                "unless_keywords": ["surveillance"],
            },
            {
                "src": "Micron",
                "dst": "manufacturing_electronics",
                "type": "anchor_demand",
                "evidence": "curated",
            },
            {
                "src": "memory",
                "dst": "manufacturing_electronics",
                "type": "input_cost",
                "evidence": "curated",
            },
        ]
    }
    events = [
        {
            "headline": "Micron sees memory shortage lasting through 2028",
            "event_type": "supply_disruption",
            "direction": "risk",
            "external": ["Micron"],
            "actors": [],
            "date": "2026-12-11",
        }
    ]
    flags = compute_read_throughs(
        events,
        graph,
        watchlist,
        headlines=["Chip shortage hits cameras and electronics"],
        today="2026-12-13",
    )
    assert all(
        "ANANTRAJ" not in f["tickers"] and "STLTECH" not in f["tickers"] for f in flags
    )
    assert all("AEQUS" not in f["tickers"] for f in flags)
    assert any("CPPLUS" in f["tickers"] for f in flags)
    # Same Micron trigger hitting manufacturing_electronics is deduplicated to 1 row
    me_flags = [f for f in flags if f["sector"] == "manufacturing_electronics"]
    assert len(me_flags) == 1

    # Email read-through builder reserves slot for opportunity when risks dominate
    html = build_read_through_html(
        [
            {
                "direction": "risk",
                "sector": "s1",
                "trigger": f"R{i}",
                "tickers": ["A"],
                "chain": ["x"],
                "weight": 1.0,
            }
            for i in range(6)
        ]
        + [
            {
                "direction": "opportunity",
                "sector": "s2",
                "trigger": "Big Opportunity",
                "tickers": ["B"],
                "chain": ["y"],
                "weight": 0.9,
            }
        ],
        limit=4,
    )
    assert "Big Opportunity" in html


def test_supply_chain_proposals_reject_rivals_and_brokerages(tmp_path):
    prop_file = tmp_path / "proposals.json"
    prop_file.write_text(
        '{"proposals": [{"holding": "APOLLO", "counterparty": "Tata Steel", "proposed_as": "Tata Steel", "status": "pending", "evidence": [{"headline": "Tata Steel open offer for APL Apollo"}]}]}',
        encoding="utf-8",
    )
    wl = {"aerospace_defence": [{"ticker": "APOLLO", "name": "Apollo Micro Systems"}]}
    graph = {"edges": []}
    events = [
        {
            "headline": "Airbus lands $24bn order as it takes on US rival Boeing",
            "event_type": "order_win",
            "certainty": "completed",
            "external": ["Boeing"],
            "actors": [],
            "phrase": "lands order",
            "date": "2026-12-13",
        }
    ]
    res = record_supply_chain_proposals(
        events, graph, watchlist=wl, path=str(prop_file), today="2026-12-13"
    )
    assert res["pending"] == 0


def test_early_moat_and_policy_outcomes_end_to_end():
    wl = {
        "clean_energy": [
            {
                "ticker": "EMMVEE",
                "name": "Emmvee Photovoltaic Power",
                "price": "260.0",
                "capabilities": ["solar_pv"],
                "business_keywords": ["solar"],
                "screener": {
                    "pe_ratio": 12.7,
                    "roce": 44.6,
                    "roe": 50.8,
                    "capex": 315.0,
                    "market_cap": 18000.0,
                    "pct_above_low": 12.0,
                    "moat_status": "Strong (Wide Moat)",
                    "opm_expansion": -1.0,
                },
            }
        ],
        "aerospace_defence": [
            {
                "ticker": "BEL",
                "name": "Bharat Electronics",
                "price": "420.0",
                "capabilities": ["defence_electronics"],
                "business_keywords": ["defence"],
                "screener": {"pe_ratio": 48.0, "roce": 36.4},
            }
        ],
    }
    brief = {
        "sector_valuation": [
            {"sector": "clean_energy", "median_pe": 25.0},
            {"sector": "aerospace_defence", "median_pe": 80.0},
        ],
        "policy_balance": {"clean_energy": {"net": 1.0}},
        "policy_impacts": [
            {
                "headline": "Budget 2027: Textile & Solar manufacturing scheme likely to get extension",
                "measure": "incentive_scheme",
                "status": "proposed",
                "strength": "proposed",
                "date": "2026-12-12",
                "effects": [{"sector": "clean_energy", "direction": "tailwind"}],
            },
            {
                "headline": "Apollo Micro, HAL gain up to 6% after DAC clears Rs 2.12 lakh crore",
                "measure": "procurement",
                "status": "approved",
                "strength": "hard",
                "date": "2026-12-12",
                "effects": [{"sector": "aerospace_defence", "direction": "tailwind"}],
            },
        ],
        "company_digest": {
            "companies": [
                {
                    "ticker": "EMMVEE",
                    "activity": [
                        {
                            "kind": "capacity",
                            "text": "Emmvee to set up captive solar plant",
                        }
                    ],
                    "prices": [["2026-11-10", 255.0], ["2026-12-12", 260.0]],
                }
            ]
        },
    }
    em = build_early_moat(wl, brief, today="2026-12-13")
    assert em["count"] >= 1
    assert em["candidates"][0]["ticker"] == "EMMVEE"
    assert em["candidates"][0]["stage"] == "Pre-scale buildout"

    po = build_policy_outcomes(brief, wl, today="2026-12-13")
    assert po["count"] == 1
    assert po["already_reacted_filtered"] == 1
    assert po["scenarios"][0]["beneficiaries"][0]["ticker"] == "EMMVEE"
    assert po["scenarios"][0]["beneficiaries"][0]["reaction_status"] == "Unpriced"

    assert "Early Moat" in build_early_moat_html(em)
    assert "Policy Pipeline" in build_policy_outcomes_html(po)
