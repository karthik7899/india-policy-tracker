"""Anticipated Policy Outcomes & Pre-Reaction Beneficiary Tracking.

Why this exists. Once a cabinet approval or single-company order appears in PIB
or financial press, equities often gap up the same morning ("shares jump 4%").
Early positioning comes from reading pipeline policy signals BEFORE enactment:

  * Draft / Proposed central or state rules, Budget outlays, consultation notes
  * Acceptance of Necessity (AoN) / portal launches prior to vendor RfPs
  * Soft government MoUs & infrastructure clearances (state MoUs for 1 GW DC,
    manufacturing zones) that trigger downstream private capex over 6-18 months

For each early pipeline signal this module states the likely possible outcomes,
the confirmation milestone, and the direct + second-order watchlist companies
tagged with whether their stock price looks Unpriced, Early Move, or Priced.
"""

import datetime
import re
from typing import Any, Dict, List, Optional, Tuple

from utils import to_float

MAX_SCENARIOS = 18
MAX_BENEFICIARIES_PER_SCENARIO = 6
MAX_AGE_DAYS = 21

# Signals where the equity reaction has already happened or a firm single-company
# winner is already awarded.
_ALREADY_REACTED_RE = re.compile(
    r"\b(?:shares?\s+(?:jump|surge|rally|soar|gain|fall|slip|drop|crack|climb|rise)s?|"
    r"stocks?\s+(?:jump|surge|rally|rallies|soar|gain|fall|slip|slide|drop|crack|climb)|"
    r"(?:jump|surge|soar|rall|gain|rise|climb)\w*\s+(?:up\s+to\s+|over\s+|nearly\s+)?\d+(?:\.\d+)?%|"
    r"up\s+\d+(?:\.\d+)?%\s+on|"
    r"gains?\s+up\s+to\s+\d+(?:\.\d+)?%|"
    r"hits?\s+(?:upper\s+circuit|lower\s+circuit|day'?s?\s+high|52[-\s]week\s+high|record\s+high|fresh\s+high))",
    re.IGNORECASE,
)

# Media explainers and recap pieces analyse already-announced deals rather than
# flagging an actionable pre-enactment pipeline event.
_EXPLAINER_RE = re.compile(
    r"(?:\s[-–|]\s*explained\b|\bexplained\s*:|\bhow\s+.{3,60}\s+will\s+impact\b.+\bstocks?\b)",
    re.IGNORECASE,
)

_DEDUPE_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "india",
    "indian",
    "govt",
    "government",
    "centre",
    "state",
    "scheme",
    "policy",
    "approval",
    "approves",
    "approved",
    "crore",
    "lakh",
    "india",
    "technologies",
    "technology",
    "limited",
    "ltd",
    "joint",
    "venture",
    "deal",
    "plan",
    "plans",
    "eyes",
    "gets",
    "inches",
    "close",
    "securing",
    "final",
    "buzz",
    "hits",
    "day",
    "high",
    "stocks",
    "stock",
    "shares",
}

_BUDGET_RE = re.compile(
    r"\b(?:budget\s*\d{4}|likely\s+to\s+get|extension\s+likely|eyes\s+₹)\b",
    re.IGNORECASE,
)
_CLEARANCE_PORTAL_RE = re.compile(
    r"\b(?:portal|dac\s+clears|aon|approves\s+outlay|scheme\s+opens|"
    r"invites\s+applications?|set\s+to\s+sign|set\s+to\s+ink)\b",
    re.IGNORECASE,
)
_PRE_STAGE_RE = re.compile(
    r"\b(?:propos(?:e|es|ed)|draft|likely|plans?|considering|committee\s+review|"
    r"explore|talks|consult(?:ation)?|mou|set\s+to|eyes)\b",
    re.IGNORECASE,
)

# Outcome playbooks by policy measure type
_MEASURE_SCENARIOS: Dict[str, Tuple[str, str, str, str]] = {
    "incentive_scheme": (
        "Formal scheme/extension notification locks multi-year PLI/capex subsidies, accelerating domestic capacity additions and import substitution",
        "Delayed disbursement or tighter localization thresholds defer incremental capex returns",
        "Gazette notification & approved beneficiary / outlay allocation list",
        "Near-term (Cabinet / Portal allocation)",
    ),
    "procurement": (
        "Framework clearance translates into RfPs, trial evaluations, and multi-year vendor & sub-system orders across domestic suppliers",
        "Slow tender conversion or L1 split delays initial order booking by 1-2 quarters",
        "Issue of formal RfP / L1 shortlisting & initial defence/PSU order awards",
        "Medium-term (6-18m RfP cycle)",
    ),
    "subsidy_or_funding": (
        "Dedicated central/state outlay subsidizes project capex and power/land economics, improving project IRR for sector operators and equipment suppliers",
        "Budget prioritization or conditional clawbacks restrict allocation to tier-1 winners",
        "Budget grant release & state agency sanction letters",
        "Near-term (Budget / Ministry release)",
    ),
    "duty_or_tariff": (
        "Trade barrier or tariff shift alters landed cost competitiveness vs imports, expanding margins for domestic producers or pressuring export-heavy converters",
        "Carve-outs, bilateral exemptions, or retaliatory tariffs blunt or invert the margin effect",
        "CBIC tariff notification / trade agreement final schedule",
        "Near-term (Trade / Customs order)",
    ),
    "trade_agreement": (
        "Reduced partner import duties widen export TAM for compliant Indian suppliers as global buyers diversify sourcing",
        "Strict rules-of-origin or transition periods stretch export ramp-up",
        "Final FTA/CEPA text signing & tariff phase-out schedule",
        "Medium-term (Ratification & Phase-in)",
    ),
    "regulation": (
        "Regulatory gating raises compliance/review bars, favouring established well-capitalized incumbents while delaying speculative approvals",
        "Extended expert committee review stalls near-term project clearances",
        "Final regulatory SOP / clearance criteria notification",
        "Near-term (Regulatory circular)",
    ),
    "soft_mou": (
        "Once MoU reaches land, power connectivity & FID closure, downstream tenders flow to grid, switchgear, fiber, civil & EMS equipment vendors",
        "Non-binding MoU fails to reach financial close or phases capacity slower than announced",
        "Land allotment, grid connectivity sanction & EPC / equipment LoAs",
        "Medium-to-Long (6-24m project FID)",
    ),
}

_DEFAULT_SCENARIO = (
    "Follow-through notification or vendor selection improves demand visibility across matched value-chain holdings",
    "Stalled implementation leaves economics unchanged",
    "Formal ministry/regulator notification or contract awards",
    "Medium-term (Policy follow-through)",
)


def _weekly_move_4w(prices: Any) -> Optional[float]:
    if not isinstance(prices, list) or len(prices) < 2:
        return None
    base_idx = max(0, len(prices) - 5)
    start = to_float(
        prices[base_idx][1] if isinstance(prices[base_idx], (list, tuple)) else None
    )
    end = to_float(prices[-1][1] if isinstance(prices[-1], (list, tuple)) else None)
    if start and start > 0 and end is not None:
        return round((end / start - 1.0) * 100.0, 1)
    return None


def _reaction_status(
    headline: str,
    change_4w: Optional[float],
    direction: str,
) -> str:
    if direction == "headwind":
        return (
            "Unpriced Risk"
            if (change_4w is None or change_4w > -5.0)
            else "Partly Priced"
        )
    if _ALREADY_REACTED_RE.search(headline):
        return "Likely Priced"
    if change_4w is None:
        return "Unpriced"
    if change_4w >= 18.0:
        return "Likely Priced"
    if change_4w >= 8.0:
        return "Early Move"
    return "Unpriced"


def _pipeline_stage(item: Dict[str, Any], kind: str) -> Optional[str]:
    headline = str(item.get("headline") or item.get("title") or "")
    status = str(item.get("status") or "").lower()
    if _EXPLAINER_RE.search(headline):
        return None
    if kind == "partnership":
        return "Soft Govt MoU"
    if _ALREADY_REACTED_RE.search(headline):
        return None
    if _BUDGET_RE.search(headline):
        return "Budget Proposal"
    if status == "proposed":
        return "Draft / Proposed"
    if (
        _CLEARANCE_PORTAL_RE.search(headline)
        or status == "approved"
        and _PRE_STAGE_RE.search(headline)
    ):
        return "Clearance / Portal (Pre-Award)"
    # Single-company enacted approvals without forward pipeline cues are already priced.
    if kind == "state" and _PRE_STAGE_RE.search(headline):
        return "State Pipeline"
    return None


def _candidate_beneficiaries(
    sectors: List[str],
    direction: str,
    headline: str,
    watchlist: Dict[str, Any],
    graph: Optional[Dict[str, Any]],
    prices_by_ticker: Dict[str, Any],
    sector_medians: Dict[str, float],
) -> List[Dict[str, Any]]:
    from analysis.parsing import title_matches_company
    from analysis.read_through import _matches_selector

    hl_low = headline.lower()
    rows: List[Dict[str, Any]] = []
    seen = set()

    def _add(stock: Dict[str, Any], sec: str, hop: str, why: str) -> None:
        tk = str(stock.get("ticker") or "").upper()
        if not tk or tk in seen:
            return
        seen.add(tk)
        sc = stock.get("screener") or {}
        pe = to_float(sc.get("pe_ratio"))
        med = sector_medians.get(sec)
        pe_disc = round((pe - med) / med * 100.0, 1) if pe and med and med > 0 else None
        ch4w = _weekly_move_4w(prices_by_ticker.get(tk))
        named_directly = title_matches_company(
            headline, tk, str(stock.get("name") or "")
        )
        r_status = _reaction_status(headline, ch4w, direction)
        if named_directly and _ALREADY_REACTED_RE.search(headline):
            r_status = "Likely Priced"
        rows.append(
            {
                "ticker": tk,
                "name": str(stock.get("name") or tk),
                "sector": sec,
                "hop": hop,
                "why": why,
                "price": to_float(stock.get("price")),
                "pe_discount_pct": pe_disc,
                "change_4w_pct": ch4w,
                "reaction_status": r_status,
            }
        )

    # 1. Direct holdings in affected sectors
    for sec in sectors:
        for stock in (watchlist or {}).get(sec) or []:
            if not isinstance(stock, dict) or not stock.get("ticker"):
                continue
            kws = [str(k) for k in (stock.get("business_keywords") or []) if k]
            caps = [
                str(c).replace("_", " ") for c in (stock.get("capabilities") or []) if c
            ]
            kw_hits = [k for k in kws if k.replace("_", " ").lower() in hl_low]
            why = (
                f"Direct exposure matching {', '.join(kw_hits[:2])}"
                if kw_hits
                else (
                    f"Sector exposure ({caps[0]})"
                    if caps
                    else f"Direct {sec.replace('_', ' ')} holding"
                )
            )
            _add(stock, sec, "Direct beneficiary", why)

    # 2. Second-order component/ecosystem beneficiaries via entity_graph selectors
    if graph and direction != "headwind":
        deps = [
            e
            for e in (graph.get("edges") or [])
            if isinstance(e, dict)
            and e.get("type") == "component_dependency"
            and e.get("dst") in sectors
            and isinstance(e.get("selector"), dict)
        ]
        for dep in deps:
            comp = str(dep.get("src") or "component")
            sel = dep["selector"]
            for sec, stocks in (watchlist or {}).items():
                if sec == "macro_indicators" or not isinstance(stocks, list):
                    continue
                for stock in stocks:
                    if not isinstance(stock, dict) or not stock.get("ticker"):
                        continue
                    if _matches_selector(stock, sec, sel):
                        _add(
                            stock,
                            sec,
                            "2nd-order ecosystem",
                            f"Supplies/enables {comp} into {', '.join(s.replace('_', ' ') for s in sectors[:2])}",
                        )

    # Unpriced & Early Move first, then P/E discount, then Direct vs 2nd-order
    priority = {
        "Unpriced": 0,
        "Unpriced Risk": 0,
        "Early Move": 1,
        "Partly Priced": 1,
        "Likely Priced": 2,
    }
    rows.sort(
        key=lambda r: (
            priority.get(r["reaction_status"], 2),
            r["hop"] != "Direct beneficiary",
            r["pe_discount_pct"] if r["pe_discount_pct"] is not None else 999.0,
            r["ticker"],
        )
    )
    return rows[:MAX_BENEFICIARIES_PER_SCENARIO]


def build_policy_outcomes(
    data: Dict[str, Any],
    watchlist: Dict[str, Any],
    graph: Optional[Dict[str, Any]] = None,
    *,
    today: str = "",
) -> Dict[str, Any]:
    """Build forward-looking Policy Outcome scenarios before market reaction sets in."""
    today = today or datetime.date.today().isoformat()
    cutoff = (
        datetime.date.fromisoformat(today) - datetime.timedelta(days=MAX_AGE_DAYS)
    ).isoformat()
    digest = data.get("company_digest") or {}
    prices_by_ticker = {
        str(c.get("ticker") or "").upper(): c.get("prices")
        for c in (digest.get("companies") or [])
        if isinstance(c, dict) and c.get("ticker")
    }
    medians = {
        str(x.get("sector")): float(x["median_pe"])
        for x in (data.get("sector_valuation") or [])
        if isinstance(x, dict)
        and x.get("sector")
        and to_float(x.get("median_pe"))
        and (x.get("stock_count") is None or int(x["stock_count"]) >= 2)
    }

    from analysis.headline_text import classify as classify_headline, tidy

    scenarios: List[Dict[str, Any]] = []
    seen_headlines = set()
    seen_word_sets: List[set] = []
    already_reacted = 0

    def _is_recent(date_str: str) -> bool:
        d = str(date_str or "").strip()[:10]
        if not d:
            return True
        try:
            datetime.date.fromisoformat(d)
        except ValueError:
            return True
        return d >= cutoff

    def _add_scenario(
        *,
        headline: str,
        stage: str,
        measure: str,
        direction: str,
        sectors: List[str],
        date: str,
        government: Optional[str],
        link: str,
        source: str,
    ) -> None:
        if not headline or not sectors or not _is_recent(date):
            return
        clean = tidy(headline)
        if not clean or classify_headline(clean) == "routine":
            return
        if _EXPLAINER_RE.search(clean):
            return
        norm = re.sub(r"[^a-z0-9]+", " ", clean.lower()).strip()
        if norm in seen_headlines:
            return
        words = {w for w in norm.split() if len(w) > 2} - _DEDUPE_STOPWORDS
        # Collapse near-identical stories reported by multiple outlets
        # (including short-vs-long variants such as Dixon-Vivo JV approval pieces).
        if words and any(
            len(words & prev) / len(words | prev) >= 0.4
            or (
                len(words & prev) >= 2
                and len(words & prev) / min(len(words), len(prev)) >= 0.45
            )
            for prev in seen_word_sets
            if prev
        ):
            return
        seen_headlines.add(norm)
        if words:
            seen_word_sets.append(words)
        bull, alt, trigger, horizon = _MEASURE_SCENARIOS.get(measure, _DEFAULT_SCENARIO)
        benefs = _candidate_beneficiaries(
            sectors, direction, clean, watchlist, graph, prices_by_ticker, medians
        )
        unpriced_cnt = sum(1 for b in benefs if "Unpriced" in b["reaction_status"])
        scenarios.append(
            {
                "headline": clean[:200],
                "date": date,
                "pipeline_stage": stage,
                "measure": measure.replace("_", " "),
                "direction": direction,
                "government": government or "Centre",
                "sectors": sectors,
                "possible_outcomes": {
                    "upside_path": bull,
                    "downside_or_delay": alt,
                    "confirmation_trigger": trigger,
                    "expected_horizon": horizon,
                },
                "beneficiaries": benefs,
                "unpriced_count": unpriced_cnt,
                **({"link": link} if link else {}),
                **({"source": source} if source else {}),
            }
        )

    # 1. Proposed policies, budget proposals & framework portals from policy_impacts
    for imp in data.get("policy_impacts") or []:
        if not isinstance(imp, dict):
            continue
        headline = str(imp.get("headline") or "")
        stage = _pipeline_stage(imp, "impact")
        if stage is None:
            if _ALREADY_REACTED_RE.search(headline) or imp.get("strength") == "hard":
                already_reacted += 1
            continue
        effects = imp.get("effects") or []
        secs = [str(e.get("sector")) for e in effects if e.get("sector")]
        dirs = {str(e.get("direction") or "tailwind") for e in effects}
        direction = (
            "tailwind"
            if dirs == {"tailwind"}
            else ("headwind" if dirs == {"headwind"} else "mixed")
        )
        _add_scenario(
            headline=headline,
            stage=stage,
            measure=str(imp.get("measure") or "other"),
            direction=direction,
            sectors=secs,
            date=str(imp.get("date") or today),
            government=imp.get("state") or "Centre",
            link=str(imp.get("link") or ""),
            source=str(imp.get("source") or ""),
        )

    # 2. Soft Government MoUs & Data-Center / Capex Partnerships
    for p in data.get("policy_partnerships") or []:
        if not isinstance(p, dict):
            continue
        headline = str(p.get("headline") or "")
        secs = list(p.get("sectors") or [])
        # Map company's own sector when event domain list wasn't set
        if not secs and p.get("tickers"):
            for tk in p["tickers"]:
                for sec, stocks in (watchlist or {}).items():
                    if any(
                        isinstance(s, dict) and s.get("ticker") == tk
                        for s in (stocks or [])
                    ):
                        if sec not in secs:
                            secs.append(sec)
        _add_scenario(
            headline=headline,
            stage="Soft Govt MoU",
            measure="soft_mou",
            direction="tailwind",
            sectors=secs,
            date=str(p.get("date") or today),
            government=p.get("government") or "State / Govt",
            link=str(p.get("link") or ""),
            source=str(p.get("source") or ""),
        )

    stage_order = {
        "Budget Proposal": 0,
        "Draft / Proposed": 1,
        "Clearance / Portal (Pre-Award)": 2,
        "Soft Govt MoU": 3,
        "State Pipeline": 4,
    }
    scenarios.sort(
        key=lambda s: (
            s["unpriced_count"] == 0,
            stage_order.get(s["pipeline_stage"], 9),
            -s["unpriced_count"],
            -len(s["beneficiaries"]),
        )
    )
    return {
        "as_of": today,
        "count": len(scenarios[:MAX_SCENARIOS]),
        "already_reacted_filtered": already_reacted,
        "scenarios": scenarios[:MAX_SCENARIOS],
    }
