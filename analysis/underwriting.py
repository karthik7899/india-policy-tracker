"""Human-owned qualitative underwriting & Cut-Bait review (Phase 2).

Pairs the automated Phase 1 signals (Munger Zero Gate veto + 25% Buried-Bodies
haircut + Gross Margin Proxy) with human-authored qualitative notes committed
in ``underwriting.json``:

  * ``decision_type``: ``compounder`` (single-decision hold) vs ``tactical``
  * ``contract_incentive``: ``fixed_price_product``, ``ip_platform``,
    ``cost_plus_psu``, ``epc_l1``, ``regulated_utility``, ``consumer_brand``,
    ``services_tm``
  * ``integration_depth``: ``end_to_end_oem``, ``subassembly_specialist``,
    ``assembler_only``, ``asset_light_platform``
  * Optional 1-10 ``triad`` (business, management, valuation), ``employees``
    headcount, ``buried_bodies``, ``kill_criteria``, and ``hard_tech`` notes.

Missing fields are never invented; corrupt/absent files return ``{}`` safely.
"""

import json
import os
from typing import Any, Dict, List, Optional

from logger import log
from utils import to_float

UNDERWRITING_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "underwriting.json"
)

DECISION_TYPES = ("compounder", "tactical")
CONTRACT_INCENTIVES = (
    "fixed_price_product",
    "ip_platform",
    "cost_plus_psu",
    "epc_l1",
    "regulated_utility",
    "consumer_brand",
    "services_tm",
)
INTEGRATION_DEPTHS = (
    "end_to_end_oem",
    "subassembly_specialist",
    "assembler_only",
    "asset_light_platform",
)


def _clean_enum(value: Any, allowed: tuple) -> Optional[str]:
    if not isinstance(value, str):
        return None
    val = value.strip().lower()
    return val if val in allowed else None


def _clean_triad(raw: Any) -> Optional[Dict[str, int]]:
    if not isinstance(raw, dict):
        return None
    out: Dict[str, int] = {}
    for key in ("business", "management", "valuation"):
        v = raw.get(key)
        if isinstance(v, bool) or v is None:
            continue
        try:
            iv = int(v)
        except (TypeError, ValueError):
            continue
        if 1 <= iv <= 10:
            out[key] = iv
    return out or None


def _clean_hard_tech(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    out: Dict[str, Any] = {}
    bom = str(raw.get("bom_bottleneck") or "").strip()
    if bom:
        out["bom_bottleneck"] = bom[:200]
    cd = to_float(raw.get("cost_down_target_pct"))
    if cd is not None:
        out["cost_down_target_pct"] = round(cd, 1)
    dt = str(raw.get("channel_check_date") or "").strip()[:10]
    if dt:
        out["channel_check_date"] = dt
    return out or None


def _normalize_entry(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    entry: Dict[str, Any] = {}

    dt = _clean_enum(raw.get("decision_type"), DECISION_TYPES)
    if dt:
        entry["decision_type"] = dt
    ci = _clean_enum(raw.get("contract_incentive"), CONTRACT_INCENTIVES)
    if ci:
        entry["contract_incentive"] = ci
    depth = _clean_enum(raw.get("integration_depth"), INTEGRATION_DEPTHS)
    if depth:
        entry["integration_depth"] = depth

    triad = _clean_triad(raw.get("triad"))
    if triad:
        entry["triad"] = triad

    emp = raw.get("employees")
    if not isinstance(emp, bool) and emp is not None:
        try:
            emp_i = int(emp)
            if emp_i > 0:
                entry["employees"] = emp_i
        except (TypeError, ValueError):
            pass

    for field in ("buried_bodies", "kill_criteria"):
        txt = str(raw.get(field) or "").strip()
        if txt:
            entry[field] = txt[:400]

    ht = _clean_hard_tech(raw.get("hard_tech"))
    if ht:
        entry["hard_tech"] = ht

    return entry or None


def load_underwriting(path: str = UNDERWRITING_PATH) -> Dict[str, Dict[str, Any]]:
    """Load and validate ``underwriting.json`` keyed by uppercase ticker."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        return {}
    except Exception as e:  # noqa: BLE001 - optional sidecar must never break a run
        log.warning(f"Could not load underwriting.json: {e}")
        return {}

    if not isinstance(raw, dict):
        return {}
    holdings = raw.get("holdings") if "holdings" in raw else raw
    if not isinstance(holdings, dict):
        return {}

    out: Dict[str, Dict[str, Any]] = {}
    for ticker, item in holdings.items():
        if not isinstance(ticker, str) or ticker.startswith("_"):
            continue
        cleaned = _normalize_entry(item)
        if cleaned:
            out[ticker.strip().upper()] = cleaned
    return out


def enrich_watchlist_underwriting(
    watchlist: Dict[str, Any], underwriting: Dict[str, Dict[str, Any]]
) -> int:
    """Attach validated underwriting notes & employee efficiency ratios in-place.

    Revenue/profit per employee are computed only when ``employees`` is
    explicitly supplied in ``underwriting.json`` — never fabricated.
    """
    if not isinstance(watchlist, dict) or not isinstance(underwriting, dict):
        return 0
    matched = 0
    for sector, stocks in watchlist.items():
        if sector == "macro_indicators" or not isinstance(stocks, list):
            continue
        for stock in stocks:
            if not isinstance(stock, dict):
                continue
            tk = str(stock.get("ticker") or "").upper()
            uw = underwriting.get(tk)
            if not uw:
                continue
            attached = dict(uw)
            emp = attached.get("employees")
            if emp and emp > 0:
                sc = stock.get("screener") or {}
                annual_sales = sc.get("annual_sales_trend") or []
                latest_sales = (
                    to_float(annual_sales[-1])
                    if isinstance(annual_sales, list) and annual_sales
                    else None
                )
                if latest_sales is not None and latest_sales > 0:
                    # Values in Screener tables are ₹ Cr; convert to ₹ lakh/employee.
                    attached["revenue_per_employee_lakh"] = round(
                        latest_sales * 100.0 / emp, 2
                    )
                oe = to_float(sc.get("owner_earnings"))
                if oe is not None:
                    attached["owner_earnings_per_employee_lakh"] = round(
                        oe * 100.0 / emp, 2
                    )
            stock["underwriting"] = attached
            matched += 1
    return matched


def build_cut_bait_review(
    watchlist: Dict[str, Any],
    brief: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Assemble prioritized Cut-Bait / review candidates (Broken thesis or Zero Flag).

    Sorting order puts the sharpest compound errors first:
      1. ``critical``: BOTH ``thesis_health == "Broken"`` AND ``zero_gate == "zero_flag"``
      2. ``broken``:   ``Broken`` thesis only
      3. ``zero_flag``: active Zero Gate flaw only (review prompt, e.g. heavy capex OE)
    """
    brief = brief or {}
    thesis_map = brief.get("thesis_health") or {}
    if not isinstance(thesis_map, dict):
        thesis_map = {}

    items: List[Dict[str, Any]] = []
    for sector, stocks in (watchlist or {}).items():
        if sector == "macro_indicators" or not isinstance(stocks, list):
            continue
        for stock in stocks:
            if not isinstance(stock, dict) or not stock.get("ticker"):
                continue
            tk = str(stock["ticker"]).upper()
            score = stock.get("score") or {}
            zero_flag = score.get("zero_gate_status") == "zero_flag"
            zero_reasons = list(score.get("zero_gate_reasons") or [])
            th = thesis_map.get(tk) or {}
            broken = th.get("status") == "Broken"
            thesis_reasons = list(th.get("reasons") or [])
            if not broken and not zero_flag:
                continue

            if broken and zero_flag:
                tier = "critical"
                rank = 0
            elif broken:
                tier = "broken"
                rank = 1
            else:
                tier = "zero_flag"
                rank = 2

            uw = stock.get("underwriting") or {}
            items.append(
                {
                    "ticker": tk,
                    "name": str(stock.get("name") or tk),
                    "sector": sector,
                    "tier": tier,
                    "_rank": rank,
                    "broken_runs": int(stock.get("thesis_broken_runs") or 0),
                    "overall_score": score.get("overall_score"),
                    "buried_bodies_yield_pct": to_float(
                        score.get("buried_bodies_yield_pct")
                    ),
                    "thesis_reasons": thesis_reasons[:2],
                    "zero_gate_reasons": zero_reasons[:2],
                    **(
                        {"decision_type": uw["decision_type"]}
                        if uw.get("decision_type")
                        else {}
                    ),
                    **(
                        {"contract_incentive": uw["contract_incentive"]}
                        if uw.get("contract_incentive")
                        else {}
                    ),
                    **(
                        {"integration_depth": uw["integration_depth"]}
                        if uw.get("integration_depth")
                        else {}
                    ),
                    **(
                        {"kill_criteria": uw["kill_criteria"]}
                        if uw.get("kill_criteria")
                        else {}
                    ),
                }
            )

    items.sort(
        key=lambda x: (
            x["_rank"],
            -x["broken_runs"],
            -(len(x["zero_gate_reasons"]) + len(x["thesis_reasons"])),
            x["ticker"],
        )
    )
    for it in items:
        it.pop("_rank", None)

    return {
        "count": len(items),
        "critical_count": sum(1 for x in items if x["tier"] == "critical"),
        "broken_count": sum(1 for x in items if x["tier"] in ("critical", "broken")),
        "zero_flag_count": sum(
            1 for x in items if x["tier"] in ("critical", "zero_flag")
        ),
        "items": items,
    }
