"""Tests for clickable sector deep-links in daily and weekly briefing emails."""

from config import DASHBOARD_URL, SECTOR_METADATA
from emails.mailer import build_html_email, sector_link
from emails.sections import build_policy_outcomes_html, build_read_through_html


def test_sector_link_targets_companies_sector_route():
    html = sector_link("pharma_cdmo_apis", "Pharma, CDMO &amp; MedTech")
    assert f"{DASHBOARD_URL}#/companies?sector=pharma_cdmo_apis" in html
    assert "Pharma, CDMO &amp; MedTech" in html
    assert sector_link("macro_indicators", "Macro") == "Macro"


def test_daily_and_weekly_emails_link_sectors_to_sector_page():
    wl = {
        sec: [{"ticker": f"T{i}", "name": f"Co {i}"}]
        for i, sec in enumerate(
            [k for k in SECTOR_METADATA if k != "macro_indicators"][:14]
        )
    }
    data = {
        "sector_blocks": [
            {
                "id": sec,
                "label": SECTOR_METADATA[sec]["label"],
                "icon": SECTOR_METADATA[sec]["icon"],
                "news": [{"headline": f"{sec} update", "date": "2026-12-20"}],
            }
            for sec in wl
        ],
        "policy_impacts": [
            {
                "headline": "Pharma PLI approved",
                "status": "approved",
                "strength": "hard",
                "date": "2026-12-20",
                "effects": [
                    {
                        "sector": "pharma_cdmo_apis",
                        "direction": "tailwind",
                        "because": "Pharma PLI",
                    }
                ],
            }
        ],
        "policy_partnerships": [
            {
                "headline": "Karnataka signs MoU for power grid",
                "government": "Karnataka",
                "date": "2026-12-20",
                "sectors": ["power_grid_transmission"],
                "tickers": ["POWERGRID"],
            }
        ],
        "policy_outcomes": {
            "scenarios": [
                {
                    "headline": "Draft grid tariff rule",
                    "date": "2026-12-20",
                    "pipeline_stage": "Draft / Proposed",
                    "direction": "tailwind",
                    "government": "Centre",
                    "sectors": ["power_grid_transmission"],
                    "possible_outcomes": {"upside_path": "Faster TBCB awards"},
                    "beneficiaries": [
                        {"ticker": "POWERGRID", "reaction_status": "Unpriced"}
                    ],
                }
            ]
        },
        "read_throughs": [
            {
                "trigger": "EV magnet demand rises",
                "date": "2026-12-20",
                "direction": "opportunity",
                "sector": "rare_earth_critical_minerals",
                "tickers": ["GMDCLTD", "MIDHANI"],
                "chain": ["EV output up", "Rare-earth magnet demand rises"],
            }
        ],
    }

    daily = build_html_email(data, wl, weekly=False)
    weekly = build_html_email(data, wl, weekly=True)

    for html in (daily, weekly):
        assert "#/companies?sector=pharma_cdmo_apis" in html
        assert "#/companies?sector=power_grid_transmission" in html
        assert "#/companies?sector=rare_earth_critical_minerals" in html
        assert len(html.encode("utf-8")) < 102 * 1024


def test_sections_emit_sector_links_when_dashboard_url_given():
    rt_html = build_read_through_html(
        [
            {
                "trigger": "Cable shortage",
                "direction": "risk",
                "sector": "power_grid_transmission",
                "tickers": ["APARINDS"],
                "chain": ["cables tight"],
            }
        ],
        dashboard_url=DASHBOARD_URL,
    )
    assert f"{DASHBOARD_URL}#/companies?sector=power_grid_transmission" in rt_html

    po_html = build_policy_outcomes_html(
        {
            "scenarios": [
                {
                    "headline": "API draft incentive",
                    "pipeline_stage": "Draft / Proposed",
                    "sectors": ["pharma_cdmo_apis"],
                    "possible_outcomes": {"upside_path": "More local APIs"},
                    "beneficiaries": [],
                }
            ]
        },
        dashboard_url=DASHBOARD_URL,
    )
    assert f"{DASHBOARD_URL}#/companies?sector=pharma_cdmo_apis" in po_html
