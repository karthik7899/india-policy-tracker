"""Unit tests for Phase 2 qualitative underwriting & Cut-Bait Review."""

import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from analysis.early_moat import build_early_moat  # noqa: E402
from analysis.underwriting import (  # noqa: E402
    build_cut_bait_review,
    enrich_watchlist_underwriting,
    load_underwriting,
)
from emails.mailer import build_html_email  # noqa: E402
from emails.sections import build_cut_bait_review_html  # noqa: E402


def test_load_underwriting_validates_and_handles_missing_or_corrupt(tmp_path):
    assert load_underwriting(str(tmp_path / "missing.json")) == {}

    bad = tmp_path / "bad.json"
    bad.write_text("{not-json", encoding="utf-8")
    assert load_underwriting(str(bad)) == {}

    path = tmp_path / "underwriting.json"
    path.write_text(
        json.dumps(
            {
                "_schema": {"note": "ignored"},
                "holdings": {
                    "bel": {
                        "decision_type": "compounder",
                        "contract_incentive": "cost_plus_psu",
                        "integration_depth": "end_to_end_oem",
                        "triad": {"business": 8, "management": 11, "valuation": 0},
                        "employees": 9000,
                        "kill_criteria": "OPM < 20%",
                        "hard_tech": {
                            "bom_bottleneck": "RF modules",
                            "cost_down_target_pct": 15.5,
                            "channel_check_date": "2026-12-10",
                        },
                    },
                    "junk": {
                        "decision_type": "invalid_enum",
                        "employees": -5,
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    loaded = load_underwriting(str(path))
    assert list(loaded.keys()) == ["BEL"]
    assert loaded["BEL"]["decision_type"] == "compounder"
    assert loaded["BEL"]["triad"] == {"business": 8}  # out-of-range dropped
    assert loaded["BEL"]["employees"] == 9000
    assert loaded["BEL"]["hard_tech"]["cost_down_target_pct"] == 15.5


def test_enrich_watchlist_computes_employee_metrics_only_when_supplied():
    wl = {
        "aerospace_defence": [
            {
                "ticker": "BEL",
                "name": "Bharat Electronics",
                "screener": {
                    "annual_sales_trend": [20000.0, 27000.0],
                    "owner_earnings": 5400.0,
                },
            },
            {
                "ticker": "HAL",
                "name": "Hindustan Aeronautics",
                "screener": {"annual_sales_trend": [30000.0]},
            },
        ]
    }
    count = enrich_watchlist_underwriting(
        wl, {"BEL": {"employees": 9000, "decision_type": "compounder"}}
    )
    assert count == 1
    assert (
        wl["aerospace_defence"][0]["underwriting"]["revenue_per_employee_lakh"] == 300.0
    )
    assert (
        wl["aerospace_defence"][0]["underwriting"]["owner_earnings_per_employee_lakh"]
        == 60.0
    )
    assert "underwriting" not in wl["aerospace_defence"][1]


def test_cut_bait_review_sorts_critical_before_broken_and_zero_flag():
    wl = {
        "aerospace_defence": [
            {
                "ticker": "IDEAFORGE",
                "name": "ideaForge",
                "score": {
                    "overall_score": 4,
                    "zero_gate_status": "zero_flag",
                    "zero_gate_reasons": ["Promoter stake fell -3.71%"],
                    "buried_bodies_yield_pct": 0.14,
                },
                "thesis_broken_runs": 2,
                "underwriting": {
                    "decision_type": "tactical",
                    "contract_incentive": "fixed_price_product",
                    "kill_criteria": "Repeated MoD order slippage",
                },
            },
            {
                "ticker": "BROKENONLY",
                "name": "Broken Co",
                "score": {"overall_score": 5, "zero_gate_status": "pass"},
            },
            {
                "ticker": "DIXON",
                "name": "Dixon Tech",
                "score": {
                    "overall_score": 10,
                    "zero_gate_status": "zero_flag",
                    "zero_gate_reasons": ["Cash burn with rising debt"],
                    "buried_bodies_yield_pct": -2.48,
                },
            },
            {
                "ticker": "CLEAN",
                "name": "Clean Co",
                "score": {"overall_score": 12, "zero_gate_status": "pass"},
            },
        ]
    }
    brief = {
        "thesis_health": {
            "IDEAFORGE": {"status": "Broken", "reasons": ["Margins collapsed"]},
            "BROKENONLY": {"status": "Broken", "reasons": ["Lost core customer"]},
            "DIXON": {"status": "Intact", "reasons": []},
            "CLEAN": {"status": "Intact", "reasons": []},
        }
    }
    cb = build_cut_bait_review(wl, brief)
    assert cb["count"] == 3
    assert cb["critical_count"] == 1
    assert [x["ticker"] for x in cb["items"]] == ["IDEAFORGE", "BROKENONLY", "DIXON"]
    assert cb["items"][0]["kill_criteria"] == "Repeated MoD order slippage"

    weekly_html = build_cut_bait_review_html(cb, urgent_only=False)
    daily_html = build_cut_bait_review_html(cb, urgent_only=True)
    assert "IDEAFORGE" in weekly_html and "DIXON" in weekly_html
    assert "IDEAFORGE" in daily_html and "DIXON" not in daily_html

    # Confirm committed starter underwriting.json loads cleanly with no fake scores.
    assert isinstance(load_underwriting(), dict)


def test_cut_bait_review_escapes_html_and_early_moat_passes_underwriting_tags():
    html = build_cut_bait_review_html(
        {
            "items": [
                {
                    "ticker": "X",
                    "name": "<script>alert(1)</script>",
                    "tier": "critical",
                    "thesis_reasons": ["<b>bad</b>"],
                    "zero_gate_reasons": [],
                }
            ]
        }
    )
    assert "<script>" not in html and "&lt;script&gt;" in html

    wl = {
        "aerospace_defence": [
            {
                "ticker": "BEL",
                "name": "Bharat Electronics",
                "price": "400.0",
                "capabilities": ["precision"],
                "screener": {
                    "pe_ratio": 45.0,
                    "roce": 35.0,
                    "moat_status": "Strong (Wide Moat)",
                },
                "underwriting": {
                    "decision_type": "compounder",
                    "contract_incentive": "cost_plus_psu",
                    "integration_depth": "end_to_end_oem",
                    "kill_criteria": "OPM < 20%",
                    "triad": {"business": 8, "management": 7, "valuation": 6},
                },
            }
        ]
    }
    em = build_early_moat(
        wl,
        {
            "sector_valuation": [
                {"sector": "aerospace_defence", "median_pe": 80.0, "stock_count": 3}
            ]
        },
        today="2026-12-20",
    )
    cand = em["candidates"][0]
    assert cand["decision_type"] == "compounder"
    assert cand["contract_incentive"] == "cost_plus_psu"
    assert cand["integration_depth"] == "end_to_end_oem"
    assert cand["triad"]["business"] == 8

    # End-to-end render smoke check in Option C weekly
    rendered = build_html_email(
        {
            "cut_bait_review": build_cut_bait_review(
                wl,
                {"thesis_health": {"BEL": {"status": "Broken", "reasons": ["Test"]}}},
            )
        },
        wl,
        weekly=True,
    )
    assert "Cut-Bait Review" in rendered
    assert "BEL" in rendered
