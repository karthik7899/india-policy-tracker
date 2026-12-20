"""Unit tests for Phase 1 Combs/Buffett/Munger framework additions."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from analysis.early_moat import build_early_moat  # noqa: E402
from analysis.scoring import (  # noqa: E402
    calculate_aggregate_score,
    calculate_buried_bodies_yield,
    evaluate_zero_gate,
)
from config import COMBS_THEMES, SECTOR_METADATA  # noqa: E402
from models.core import Company, CompanyFinancials, CompanyValuation  # noqa: E402
from providers.screener import parse_expenses_schedule  # noqa: E402


def test_every_sector_has_a_theme_tag_and_five_core_themes_exist():
    assert set(COMBS_THEMES) == {
        "frontier_tech",
        "defense_tech",
        "re_industrialization",
        "energy",
        "biopharma_chain",
    }
    for sector, meta in SECTOR_METADATA.items():
        assert meta.get("theme_tag"), f"{sector} missing theme_tag"
    assert SECTOR_METADATA["aerospace_defence"]["theme_tag"] == "defense_tech"
    assert SECTOR_METADATA["clean_energy"]["theme_tag"] == "energy"
    assert SECTOR_METADATA["semiconductors_equipment"]["theme_tag"] == "frontier_tech"
    assert SECTOR_METADATA["healthcare_hospitals"]["theme_tag"] == "biopharma_chain"
    assert (
        SECTOR_METADATA["manufacturing_electronics"]["theme_tag"]
        == "re_industrialization"
    )


def test_parse_expenses_schedule_extracts_gross_margin_and_employee_cost():
    bel_payload = {
        "Material Cost %": {
            "Mar 2024": "54%",
            "Mar 2025": "52%",
            "Mar 2026": "51%",
            "TTM": "53%",
            "tooltips": {"TTM": "₹16,119 Cr"},
            "isExpandable": "Company.showSchedule(...)",
        },
        "Employee Cost %": {
            "Mar 2025": "12%",
            "Mar 2026": "11%",
            "TTM": "11%",
        },
    }
    out = parse_expenses_schedule(bel_payload, opm_latest=28.0)
    assert out["material_cost_pct"] == 53.0
    assert out["gross_margin_proxy_pct"] == 47.0
    assert out["gross_margin_trend"] == [46.0, 48.0, 49.0]
    assert out["employee_cost_pct"] == 11.0
    assert out["opm_to_gross_margin_pct"] == round(28.0 / 47.0 * 100.0, 1)

    # Lenders / empty payloads degrade cleanly without inventing numbers.
    assert parse_expenses_schedule({}) == {}
    assert parse_expenses_schedule(None) == {}


def test_evaluate_zero_gate_fires_on_each_independent_fatal_flaw():
    healthy = CompanyFinancials(
        debt_to_equity=0.2,
        current_ratio=2.4,
        promoter_change=0.1,
        roce=24.0,
        roce_trend=[20.0, 22.0, 24.0],
        debt_trend=[100.0, 80.0],
    )
    assert evaluate_zero_gate(healthy, CompanyValuation(owner_earnings=500.0)) == (
        "pass",
        [],
    )

    # Lenders missing D/E & current ratio must not false-flag.
    lender = CompanyFinancials(roce=14.0, promoter_change=0.0)
    assert evaluate_zero_gate(lender, CompanyValuation(owner_earnings=1000.0)) == (
        "pass",
        [],
    )

    # 1. Balance sheet stress
    st, r = evaluate_zero_gate(CompanyFinancials(debt_to_equity=2.5))
    assert st == "zero_flag" and any("Debt/Equity" in x for x in r)

    # 2. Governance / promoter exodus
    st, r = evaluate_zero_gate(CompanyFinancials(promoter_change=-3.5))
    assert st == "zero_flag" and any("Promoter stake" in x for x in r)

    # 3. Cash burn with rising debt
    st, r = evaluate_zero_gate(
        CompanyFinancials(debt_trend=[100.0, 150.0]),
        CompanyValuation(owner_earnings=-80.0),
    )
    assert st == "zero_flag" and any("Cash burn" in x for x in r)

    # 4. Structural ROCE decay
    st, r = evaluate_zero_gate(
        CompanyFinancials(roce=7.0, roce_trend=[22.0, 16.0, 7.0])
    )
    assert st == "zero_flag" and any("ROCE fell" in x for x in r)


def test_scoring_vetoes_buy_rating_when_zero_gate_trips_and_computes_haircut():
    fin = CompanyFinancials(
        market_cap=10000.0,
        q_sales=2000.0,
        sales_trend=[1800.0, 1900.0, 1950.0, 2000.0],
        revenue_ttm_growth_pct=25.0,
        opm_expansion=2.0,
        debt_to_equity=0.1,
        current_ratio=2.5,
        roce=30.0,
        roe=25.0,
        promoter_change=-4.0,  # Zero Gate trigger!
        fii_change=2.0,
        dii_change=1.0,
    )
    val = CompanyValuation(
        owner_earnings=800.0,
        moat_status="Strong (Wide Moat)",
        graham_intrinsic_value=500.0,
    )
    comp = Company(
        ticker="TEST",
        name="Test Co",
        price=300.0,
        screener=fin,
        valuation=val,
        policy_events=[
            {"event_type": "pli", "scheme": "PLI award", "date": "2026-12-19"}
        ],
    )
    assert calculate_buried_bodies_yield(fin, val) == 6.0  # 800 * 0.75 / 10000 * 100
    score = calculate_aggregate_score(comp)
    assert score.zero_gate_status == "zero_flag"
    assert score.buried_bodies_yield_pct == 6.0
    assert score.overall_score >= 10
    assert score.recommendations == ["Hold / Review Zero Flag"]
    assert any("ZERO GATE:" in x for x in score.risks)


def test_early_moat_attaches_combs_unit_economics_and_theme_tag():
    wl = {
        "aerospace_defence": [
            {
                "ticker": "BEL",
                "name": "Bharat Electronics",
                "price": "400.0",
                "capabilities": ["defence_electronics"],
                "screener": {
                    "pe_ratio": 45.0,
                    "roce": 35.0,
                    "market_cap": 200000.0,
                    "owner_earnings": 6000.0,
                    "gross_margin_proxy_pct": 47.0,
                    "opm_to_gross_margin_pct": 59.6,
                    "employee_cost_pct": 11.0,
                    "moat_status": "Strong (Wide Moat)",
                },
                "score": {
                    "zero_gate_status": "pass",
                    "zero_gate_reasons": [],
                },
            }
        ]
    }
    brief = {
        "sector_valuation": [
            {"sector": "aerospace_defence", "median_pe": 80.0, "stock_count": 4}
        ]
    }
    em = build_early_moat(wl, brief, today="2026-12-20")
    assert em["count"] == 1
    cand = em["candidates"][0]
    assert cand["theme_tag"] == "defense_tech"
    assert cand["buried_bodies_yield_pct"] == 2.25  # 6000 * 0.75 / 200000 * 100
    assert cand["gross_margin_proxy_pct"] == 47.0
    assert cand["opm_to_gross_margin_pct"] == 59.6
    assert cand["employee_cost_pct"] == 11.0
    assert cand["zero_gate_status"] == "pass"
    assert any("pricing power" in p.lower() for p in cand["moat_pillars"])
