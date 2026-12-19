"""Regression tests for Layer 1 bug & noise removal plus collab memory retention."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from analysis.early_moat import build_early_moat  # noqa: E402
from analysis.early_warning import generate_early_warnings  # noqa: E402
from analysis.entity_graph import harvest_partner_edges  # noqa: E402
from analysis.headline_text import classify, is_filing_noise  # noqa: E402
from analysis.policy_outcomes import build_policy_outcomes  # noqa: E402
from analysis.read_through import compute_read_throughs  # noqa: E402
from analysis.sector_valuation import build_sector_valuation  # noqa: E402
from dashboard.sector_blocks import _build_news  # noqa: E402
from emails.mailer import (  # noqa: E402
    _CAP_LADDER,
    _build_partnerships_html,
    _build_policy_direction_html,
    build_html_email,
)
from emails.sections import (  # noqa: E402
    build_policy_outcomes_html,
    build_read_through_html,
    build_valuation_extremes_html,
)
from history.store import HistoryStore  # noqa: E402


def test_competitive_threats_matches_yoy_to_yoy_and_skips_extreme_outliers():
    watchlist = {
        "aerospace_defence": [
            {
                "ticker": "BEL",
                "name": "Bharat Electronics",
                "screener": {"qoq_sales_growth": -5.0, "revenue_yoy_pct": 26.5},
            },
            {
                "ticker": "SLOW",
                "name": "Slow Corp",
                "screener": {"qoq_sales_growth": 30.0, "revenue_yoy_pct": 4.0},
            },
        ]
    }
    data = {
        "peer_competitors": {
            "aerospace_defence": [
                {
                    "name": "Sigma Advanced",
                    "ticker": "SIGMAADV",
                    "sales_var_pct": 2198.0,  # outlier base effect -> ignored
                },
                {
                    "name": "Steady Rival",
                    "ticker": "RIVAL",
                    "sales_var_pct": 42.0,
                },
            ]
        }
    }
    threats = [
        w
        for w in generate_early_warnings(data, watchlist)
        if w["category"] == "Competitive Threat"
    ]
    # BEL has YoY 26.5% (>= 15% bar) despite negative QoQ, so it is NOT flagged.
    # SLOW has YoY 4.0% vs Rival YoY 42.0%, so only SLOW is flagged on YoY basis.
    assert len(threats) == 1
    assert threats[0]["ticker"] == "SLOW"
    assert "YoY" in threats[0]["signal"]
    assert "Sigma Advanced" not in threats[0]["signal"]


def test_competitive_threats_excludes_holding_by_ticker_not_just_name():
    watchlist = {
        "tech": [
            {
                "ticker": "FAST",
                "name": "Fast Technologies India Limited",
                "screener": {"revenue_yoy_pct": 5.0},
            }
        ]
    }
    data = {
        "peer_competitors": {
            "tech": [
                {"name": "Fast Tech", "ticker": "FAST", "sales_var_pct": 45.0},
            ]
        }
    }
    threats = [
        w
        for w in generate_early_warnings(data, watchlist)
        if w["category"] == "Competitive Threat"
    ]
    assert threats == []


def test_policy_direction_and_sector_blocks_sort_newest_first():
    caps = _CAP_LADDER[0][1]
    impacts = [
        {
            "headline": "Old approved policy",
            "status": "approved",
            "strength": "hard",
            "date": "2026-06-27",
            "effects": [{"sector": "clean_energy", "direction": "tailwind"}],
        },
        {
            "headline": "Fresh approved policy",
            "status": "approved",
            "strength": "hard",
            "date": "2026-12-19",
            "effects": [{"sector": "clean_energy", "direction": "tailwind"}],
        },
    ]
    html = _build_policy_direction_html(impacts, caps)
    assert html.index("Fresh approved policy") < html.index("Old approved policy")

    brief = {
        "clean_energy": [
            {"title": "Older note", "date": "10 Dec 2026"},
            {"title": "Newer note", "date": "18 Dec 2026"},
        ]
    }
    news = _build_news("clean_energy", brief, set())
    assert [n["headline"] for n in news] == ["Newer note", "Older note"]


def test_partnerships_display_filters_empty_and_tidies_without_mutating_input():
    caps = _CAP_LADDER[0][1]
    partnerships = [
        {
            "headline": "Tata Motors signs MoU with Gujarat government",
            "date": "2026-12-17",
            "sectors": [],
            "tickers": [],
        },
        {
            "headline": (
                "Mtar Technologies Limited has informed the Exchange regarding "
                'a press release dated December 10, 2026, titled "MOU with Government of Telangana".'
            ),
            "date": "2026-12-10",
            "sectors": [],
            "tickers": ["MTARTECH"],
            "government": "Telangana",
        },
    ]
    html = _build_partnerships_html(partnerships, caps)
    assert "Tata Motors" not in html
    assert "MOU with Government of Telangana" in html
    assert "has informed the Exchange" not in html
    # Input list (representing persisted memory) is completely untouched.
    assert len(partnerships) == 2


def test_emerging_competitors_grouped_by_announcement_and_empty_graham_hidden():
    brief = {
        "emerging_competitors": [
            {
                "name": "Alpha Cell",
                "ticker": "ALPHA",
                "status": "Listed Peer",
                "announcement": "MHI receives 22 bids for 10 GWh ACC",
                "date": "2026-11-12",
            },
            {
                "name": "Beta Cell",
                "ticker": "BETA",
                "status": "Unlisted",
                "announcement": "MHI receives 22 bids for 10 GWh ACC",
                "date": "2026-11-12",
            },
        ],
        "margin_of_safety": [],
        "buffett_valuation": [
            {
                "ticker": "BEL",
                "moat_status": "Strong",
                "owner_earnings": 1200,
                "passed_retained_test": True,
            }
        ],
    }
    html = build_html_email(brief, {"aerospace_defence": []}, weekly=True)
    assert html.count("MHI receives 22 bids for 10 GWh ACC") == 1
    assert "2 applicant(s)/entrant(s): Alpha Cell (ALPHA), Beta Cell (BETA)" in html
    assert "Graham Margin of Safety Pass List" not in html


def test_valuation_extremes_suppressed_only_skips_empty_median_message():
    html = build_valuation_extremes_html(
        [], [{"ticker": "ABC", "reason": "no analyst base"}]
    )
    assert "No sector carried a median P/E" not in html
    assert "ABC" in html
    assert "Unvalued Holdings" in html


def test_policy_outcomes_filters_stale_reacted_explainer_and_dedupes_short_long():
    wl = {
        "manufacturing_electronics": [
            {
                "ticker": "DIXON",
                "name": "Dixon Technologies",
                "screener": {"pe_ratio": 50.0},
            }
        ],
        "aerospace_defence": [
            {
                "ticker": "BEL",
                "name": "Bharat Electronics",
                "screener": {"pe_ratio": 45.0},
            }
        ],
    }
    brief = {
        "policy_impacts": [
            {
                "headline": "Zen jumps 9%, ideaForge hits upper circuit as India eyes Rs 20,000 crore drone buy",
                "status": "proposed",
                "date": "2026-12-18",
                "measure": "procurement",
                "effects": [{"sector": "aerospace_defence", "direction": "tailwind"}],
            },
            {
                "headline": "How India-EU trade deal will impact Bharat Forge stocks - Explained",
                "status": "proposed",
                "date": "2026-12-18",
                "measure": "trade_agreement",
                "effects": [{"sector": "aerospace_defence", "direction": "tailwind"}],
            },
            {
                "headline": "Stale policy draft from June",
                "status": "proposed",
                "date": "2026-06-04",
                "measure": "incentive_scheme",
                "effects": [{"sector": "aerospace_defence", "direction": "tailwind"}],
            },
            {
                "headline": "Dixon-Vivo joint venture inches close to securing final govt approval",
                "status": "proposed",
                "date": "2026-12-18",
                "measure": "incentive_scheme",
                "effects": [
                    {"sector": "manufacturing_electronics", "direction": "tailwind"}
                ],
            },
            {
                "headline": "Dixon Technologies Vivo JV approval draft terms reviewed by ministry",
                "status": "proposed",
                "date": "2026-12-18",
                "measure": "incentive_scheme",
                "effects": [
                    {"sector": "manufacturing_electronics", "direction": "tailwind"}
                ],
            },
        ]
    }
    po = build_policy_outcomes(brief, wl, today="2026-12-19")
    assert po["count"] == 1
    assert "Dixon-Vivo" in po["scenarios"][0]["headline"]
    html = build_policy_outcomes_html(po)
    assert "2026-12-18" in html


def test_read_through_ignores_erased_price_hike_and_collapses_same_target_rows():
    graph = {
        "edges": [
            {
                "src": "chip",
                "dst": "manufacturing_electronics",
                "type": "input_cost",
                "evidence": "test",
            }
        ],
        "aliases": {},
    }
    wl = {
        "manufacturing_electronics": [
            {"ticker": "DIXON", "name": "Dixon"},
            {"ticker": "KAYNES", "name": "Kaynes"},
        ]
    }
    rt = compute_read_throughs(
        [],
        graph,
        wl,
        window_days=14,
        today="2026-12-19",
        headlines=[
            "Amazon's $400-off deal on the MacBook Pro with the M5 Pro chip erases Apple's price hike"
        ],
    )
    assert rt == []

    html = build_read_through_html(
        [
            {
                "sector": "manufacturing_electronics",
                "mechanism": "input_squeeze",
                "transmission": "cost_pressure",
                "direction": "risk",
                "weight": 0.8,
                "trigger": "PCB shortage threatens output",
                "chain": ["step 1"],
                "tickers": ["DIXON", "KAYNES"],
            },
            {
                "sector": "manufacturing_electronics",
                "mechanism": "input_squeeze",
                "transmission": "cost_pressure",
                "direction": "risk",
                "weight": 0.7,
                "trigger": "Memory shortage extends to 2028",
                "chain": ["step 1"],
                "tickers": ["DIXON", "KAYNES"],
            },
        ]
    )
    assert html.count("DIXON, KAYNES") == 1
    assert "PCB shortage threatens output" in html
    assert "Memory shortage extends to 2028" in html


def test_early_moat_skips_solo_sector_median_and_dedupes_catalysts():
    wl = {
        "cybersecurity": [
            {
                "ticker": "TCS",
                "name": "TCS",
                "screener": {"pe_ratio": 16.8, "roce": 50.0, "moat_status": "Strong"},
            }
        ]
    }
    sv = build_sector_valuation(wl)
    assert wl["cybersecurity"][0]["screener"]["pe_vs_peers"] == "Only 1 priced holding"
    brief = {
        "sector_valuation": sv,
        "company_digest": {
            "companies": [
                {
                    "ticker": "TCS",
                    "activity": [
                        {
                            "kind": "launch",
                            "text": "TCS Unveils Agentic AI Tool to Help US Health Insurers Analyze Competing Plans",
                        },
                        {
                            "kind": "launch",
                            "text": "TCS Unveils Agentic AI Tool for US Health Insurers",
                        },
                    ],
                }
            ]
        },
    }
    em = build_early_moat(wl, brief, today="2026-12-19")
    assert em["count"] == 1
    assert em["candidates"][0]["sector_median_pe"] is None
    assert len(em["candidates"][0]["pre_commercial_signals"]) == 1


def test_headline_text_filters_stubs_commentary_and_truncated_envelopes():
    for text in (
        "Acquisition",
        "TCS Stock Forecast 2027",
        "Weekly Recap: Defence Leaders",
        "BEL shares crack 4%",
        "Thulam Sani Palan 2026",
        "ABC Limited has informed the Exchange about",
        "Acme Universal Safezone 9 Share Price, Stock Price Today",
    ):
        assert classify(text) == "routine", text
    assert is_filing_noise("Acquisition")
    assert is_filing_noise("ABC Limited has informed the Exchange about")


def test_older_collaborations_and_deals_stay_in_memory(tmp_path):
    store_path = tmp_path / "history.json"
    store = HistoryStore(str(store_path))
    old_deal = {
        "company": "Alpha Ltd",
        "title": "Alpha Ltd signs JV partnership with Beta Ltd for radar modules",
        "date": "2025-01-15",
    }
    merged = store.deduplicate_and_merge(
        "corporate_agreements", [old_deal], ["company", "title"]
    )
    store.save({"corporate_agreements": merged})

    reloaded = HistoryStore(str(store_path))
    new_deal = {
        "company": "Gamma Ltd",
        "title": "Gamma Ltd signs MoU for radar modules",
        "date": "2026-12-19",
    }
    merged2 = reloaded.deduplicate_and_merge(
        "corporate_agreements", [new_deal], ["company", "title"]
    )
    # Older collab remains retained alongside newer competitor deal.
    assert any(
        r["company"] == "Alpha Ltd" and r["date"] == "2025-01-15" for r in merged2
    )
    assert any(r["company"] == "Gamma Ltd" for r in merged2)

    graph_path = tmp_path / "entity_graph.json"
    graph = {"edges": [], "aliases": {}}
    watchlist = {
        "aerospace_defence": [
            {"ticker": "ALPHA", "name": "Alpha Ltd"},
            {"ticker": "BETA", "name": "Beta Ltd"},
        ]
    }
    added = harvest_partner_edges([old_deal], watchlist, graph, path=str(graph_path))
    assert added == 1
    assert any(
        e["type"] == "partner" and {e["src"], e["dst"]} == {"ALPHA", "BETA"}
        for e in graph["edges"]
    )
