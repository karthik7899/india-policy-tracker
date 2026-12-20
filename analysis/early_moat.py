"""Early Moat · Low Valuation: surface undervalued future-moat builders early.

Why this exists. Classic screens either find mature high-P/E compounders after
applications have already scaled, or optically cheap cyclicals with no moat.
This module cross-references two independent axes:

  1. Depressed / low current valuation (discount vs sector median P/E, near
     52-week low, low absolute P/E, or discount to plausible intrinsic value)
  2. Future moat & pre-commercialisation assets (high structural ROCE/ROE or
     low debt, heavy capex/R&D buildout, JVs/fabs/capacity/launches/certifications
     not yet reflected in margins/revenue scale, and sector policy alignment).

Nothing invents a composite target price: both valuation headroom and moat
pillars are listed side by side alongside explicit watch triggers and caution flags.
"""

import datetime
import re
from typing import Any, Dict, List, Optional

from analysis.data_quality import (
    INTRINSIC_VALUE_MULTIPLE_BAND,
    classify as dq_classify,
    is_trustworthy,
)
from config import SECTOR_METADATA
from utils import to_float

_PRE_SCALE_EVENT_RE = re.compile(
    r"\b(?:jv|joint\s+venture|fab|osat|semiconductor|pilot|plant|facility|"
    r"capacity|commission|capex|sez|certification|qualif|prototype|r&d|"
    r"proprietary|patent|green\s+hydrogen|recyclable|defence\s+order|cyber\s+defence|"
    r"data\s+cent(?:er|re)|captive\s+solar|green\s+methanol|expansion|unveils)\b",
    re.IGNORECASE,
)

_HIGH_BARRIER_CAPS = {
    "semiconductor_osat",
    "switchgear_grid",
    "optical_fiber",
    "combat_simulation",
    "aerostructures",
    "power_cables",
    "dc_integration",
    "precision",
}

MAX_CANDIDATES = 25


def _sector_medians(
    watchlist: Dict[str, Any], brief: Dict[str, Any]
) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for row in brief.get("sector_valuation") or []:
        if isinstance(row, dict) and row.get("sector") and row.get("median_pe"):
            sc_count = row.get("stock_count")
            if sc_count is not None and int(sc_count) < 2:
                continue
            val = to_float(row.get("median_pe"))
            if val and val > 0:
                out[str(row["sector"])] = val
    for sector, stocks in (watchlist or {}).items():
        if (
            sector == "macro_indicators"
            or sector in out
            or not isinstance(stocks, list)
        ):
            continue
        pes = sorted(
            p
            for s in stocks
            if isinstance(s, dict)
            for p in [to_float((s.get("screener") or {}).get("pe_ratio"))]
            if p and 0 < p < 250
        )
        if len(pes) >= 2:
            mid = len(pes) // 2
            out[sector] = (
                pes[mid] if len(pes) % 2 else round((pes[mid - 1] + pes[mid]) / 2, 1)
            )
    return out


def _warning_index(brief: Dict[str, Any]) -> Dict[str, List[str]]:
    flags: Dict[str, List[str]] = {}
    for w in brief.get("early_warnings") or []:
        if not isinstance(w, dict) or not w.get("ticker"):
            continue
        if w.get("direction") != "risk" or w.get("severity") not in (
            "Critical",
            "High",
        ):
            continue
        tk = str(w["ticker"]).upper()
        cat = str(w.get("category") or "")
        if cat and cat not in flags.setdefault(tk, []):
            flags[tk].append(cat)
    for g in brief.get("warning_summary") or []:
        if not isinstance(g, dict) or g.get("direction") != "risk":
            continue
        if g.get("severity") not in ("Critical", "High"):
            continue
        cat = str(g.get("category") or "")
        for tk in g.get("tickers") or []:
            key = str(tk).upper()
            if cat and cat not in flags.setdefault(key, []):
                flags[key].append(cat)
    return flags


_SIGNAL_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "into",
    "from",
    "its",
    "new",
    "over",
    "india",
    "indian",
    "limited",
    "ltd",
    "nse",
    "bse",
    "subsidiary",
    "signs",
    "sign",
    "executes",
    "agreement",
    "agreements",
    "deal",
    "plans",
    "plan",
    "power",
    "project",
    "projects",
    "unveils",
    "expands",
    "make",
    "source",
    "procure",
    "invest",
    "completes",
    "acquires",
    "stake",
    "joint",
    "venture",
    "equitybulls",
    "share",
    "price",
    "falls",
}


def _signal_tokens(text: str, ticker: str = "") -> set:
    cleaned = re.sub(r"\|.*$", "", text or "")
    words = {
        w
        for w in re.findall(r"[a-z0-9]{3,}", cleaned.lower())
        if w not in _SIGNAL_STOPWORDS
    }
    if ticker:
        words.discard(ticker.lower())
    return words


def _is_duplicate_signal(tokens: set, seen_tokens: List[set]) -> bool:
    if not tokens:
        return False
    for prev in seen_tokens:
        if not prev:
            continue
        inter = len(tokens & prev)
        if not inter:
            continue
        # Collapse rewordings of the same catalyst (e.g. "Emmvee captive solar",
        # "TCS Agentic AI tool", "Kusumgar Certoplast adhesive tapes JV").
        if (
            inter / len(tokens | prev) >= 0.35
            or inter / min(len(tokens), len(prev)) >= 0.5
        ):
            return True
    return False


def _pre_scale_signals(
    ticker: str,
    digest_by_ticker: Dict[str, Dict[str, Any]],
    events_by_ticker: Dict[str, List[Dict[str, Any]]],
) -> List[str]:
    from analysis.headline_text import tidy

    signals: List[str] = []
    seen = set()
    seen_tokens: List[set] = []

    def _try_add(raw_text: str) -> None:
        txt = tidy(str(raw_text or "").strip())
        if not txt:
            return
        low = txt.lower()
        if low in seen:
            return
        toks = _signal_tokens(txt, ticker)
        if _is_duplicate_signal(toks, seen_tokens):
            return
        seen.add(low)
        if toks:
            seen_tokens.append(toks)
        signals.append(txt[:140])

    card = digest_by_ticker.get(ticker) or {}
    for act in card.get("activity") or []:
        if not isinstance(act, dict):
            continue
        txt = str(act.get("text") or "").strip()
        kind = str(act.get("kind") or "")
        if not txt:
            continue
        if kind in (
            "capacity",
            "tie-up",
            "acquisition",
            "launch",
        ) or _PRE_SCALE_EVENT_RE.search(txt):
            _try_add(txt)
    for ev in events_by_ticker.get(ticker) or []:
        if ev.get("reader") == "llm":
            continue
        hl = str(ev.get("headline") or "").strip()
        if hl and (
            ev.get("event_type")
            in ("capacity_add", "tie_up", "acquisition", "product_launch")
            or _PRE_SCALE_EVENT_RE.search(hl)
        ):
            _try_add(hl)
    return signals[:3]


def _watch_trigger(
    stock: Dict[str, Any], signals: List[str], pe_disc: Optional[float]
) -> str:
    caps = {str(c).lower() for c in (stock.get("capabilities") or [])}
    kws = {str(k).lower() for k in (stock.get("business_keywords") or [])}
    if (
        any("jv" in s.lower() or "semicon" in s.lower() for s in signals)
        or "semiconductor_osat" in caps
    ):
        return "Commercial qualification / customer tape-out & initial plant utilization ramp"
    if "data_centre" in kws or "dc_integration" in caps or "switchgear_grid" in caps:
        return "Hyperscale/grid commissioning & backlog-to-revenue conversion"
    if "defence" in kws or "aerospace" in kws or "combat_simulation" in caps:
        return "DAC/MoD RfP conversion into firm execution orders & margin expansion"
    if "renewable" in kws or "solar" in " ".join(signals).lower():
        return "Captive/module capacity commissioning & merchant/utility PPA sign-offs"
    if pe_disc is not None and pe_disc <= -20:
        return "Sequential margin/growth inflection narrowing P/E discount vs sector"
    return "Quarterly capex-to-revenue inflection confirming new application adoption"


def _evaluate_holding(
    sector: str,
    stock: Dict[str, Any],
    sector_median_pe: Optional[float],
    policy_net: float,
    buffett_moat: Optional[str],
    cautions: List[str],
    signals: List[str],
) -> Optional[Dict[str, Any]]:
    sc = stock.get("screener") or {}
    val = stock.get("valuation") or {}
    ticker = str(stock.get("ticker") or "").upper()
    name = str(stock.get("name") or ticker)
    price = to_float(stock.get("price")) or to_float(sc.get("current_price"))
    pe = to_float(sc.get("pe_ratio")) or to_float(val.get("pe_ratio"))
    roce = to_float(sc.get("roce"))
    roe = to_float(sc.get("roe"))
    capex = to_float(sc.get("capex"))
    mcap = to_float(sc.get("market_cap"))
    rd_pct = to_float(sc.get("rd_pct"))
    opm_exp = to_float(sc.get("opm_expansion"))
    gm_proxy = to_float(sc.get("gross_margin_proxy_pct"))
    opm_to_gm = to_float(sc.get("opm_to_gross_margin_pct"))
    emp_cost_pct = to_float(sc.get("employee_cost_pct"))
    oe = to_float(val.get("owner_earnings"))
    if oe is None:
        oe = to_float(sc.get("owner_earnings"))
    stressed_oe_yield = (
        round((oe * 0.75) / mcap * 100.0, 2)
        if (oe is not None and mcap is not None and mcap > 0)
        else None
    )
    score_block = stock.get("score") or {}
    zero_status = str(score_block.get("zero_gate_status") or "pass")
    zero_reasons = list(score_block.get("zero_gate_reasons") or [])
    if score_block.get("buried_bodies_yield_pct") is not None:
        stressed_oe_yield = to_float(score_block.get("buried_bodies_yield_pct"))
    pct_above_low = to_float(sc.get("pct_above_low"))
    g_val = to_float(stock.get("fundamental_value")) or to_float(
        sc.get("graham_intrinsic_value")
    )
    target = to_float(stock.get("target"))
    ttm_growth = to_float(sc.get("revenue_ttm_growth_pct"))
    debt_trend = sc.get("debt_trend") or []
    latest_debt = (
        to_float(debt_trend[-1])
        if isinstance(debt_trend, list) and debt_trend
        else None
    )
    moat_status = str(
        sc.get("moat_status") or buffett_moat or val.get("moat_status") or ""
    )

    pe_disc: Optional[float] = None
    if pe and pe > 0 and sector_median_pe and sector_median_pe > 0:
        pe_disc = round((pe - sector_median_pe) / sector_median_pe * 100.0, 1)

    intrinsic_upside: Optional[float] = None
    if price and price > 0 and g_val and g_val > 0:
        q = dq_classify(g_val / price, band=INTRINSIC_VALUE_MULTIPLE_BAND)
        if is_trustworthy(q):
            intrinsic_upside = round((g_val - price) / price * 100.0, 1)

    target_upside: Optional[float] = None
    if (
        stock.get("estimate_method") == "Analyst Consensus"
        and price
        and price > 0
        and target
        and target > 0
    ):
        target_upside = round((target - price) / price * 100.0, 1)

    # --- Axis 1: Low / Depressed Current Valuation ---
    val_reasons: List[str] = []
    val_points = 0.0
    if pe_disc is not None and pe_disc <= -15.0:
        val_reasons.append(f"P/E {pe:.1f}x ({abs(pe_disc):.0f}% below sector median)")
        val_points += min(3.0, abs(pe_disc) / 15.0)
    elif pe is not None and 0 < pe <= 18.0:
        val_reasons.append(f"Low standalone multiple (P/E {pe:.1f}x)")
        val_points += 1.6

    if pct_above_low is not None and pct_above_low <= 25.0:
        val_reasons.append(f"Near 52w low (+{pct_above_low:.1f}% above trough)")
        val_points += 2.2 if pct_above_low <= 10.0 else 1.5

    if intrinsic_upside is not None and intrinsic_upside >= 15.0:
        val_reasons.append(f"Trading {intrinsic_upside:.0f}% below Graham value")
        val_points += 1.8

    if target_upside is not None and target_upside >= 20.0:
        val_reasons.append(f"Consensus target +{target_upside:.0f}% upside")
        val_points += 1.0

    # Must have at least one genuine low-valuation or near-trough discount signal
    if not val_reasons or val_points < 1.5:
        return None

    # --- Axis 2: Future Moat Pillars & Pre-Commercialisation Asset Build ---
    moat_pillars: List[str] = []
    moat_points = 0.0
    has_asset_or_tech_moat = False

    if "Strong" in moat_status:
        moat_pillars.append("Wide financial moat (high ROCE/ROE & clean balance sheet)")
        moat_points += 2.2
        has_asset_or_tech_moat = True
    elif "Medium" in moat_status:
        moat_pillars.append("Narrow financial moat")
        moat_points += 1.4
        has_asset_or_tech_moat = True

    if (
        roce is not None
        and roce >= 15.0
        and "Wide financial moat" not in " ".join(moat_pillars)
    ):
        moat_pillars.append(f"High capital efficiency (ROCE {roce:.1f}%)")
        moat_points += 1.4
        has_asset_or_tech_moat = True

    capex_pct = (capex / mcap * 100.0) if (capex and mcap and mcap > 0) else None
    if (capex and capex >= 50.0) or (capex_pct is not None and capex_pct >= 2.0):
        detail = f"₹{capex:,.0f} Cr capex" + (
            f" ({capex_pct:.1f}% of m-cap)" if capex_pct else ""
        )
        moat_pillars.append(f"Capacity buildout ahead of scale ({detail})")
        moat_points += 1.6
        has_asset_or_tech_moat = True

    if rd_pct is not None and rd_pct >= 3.0:
        moat_pillars.append(f"High R&D intensity ({rd_pct:.1f}% of sales)")
        moat_points += 1.4
        has_asset_or_tech_moat = True

    if (
        gm_proxy is not None
        and opm_to_gm is not None
        and gm_proxy >= 35.0
        and opm_to_gm >= 45.0
    ):
        moat_pillars.append(
            f"Strong pricing power & cost conversion (Gross {gm_proxy:.0f}% · {opm_to_gm:.0f}% kept as OPM)"
        )
        moat_points += 1.2
        has_asset_or_tech_moat = True

    caps = {str(c).lower() for c in (stock.get("capabilities") or [])}
    matched_caps = sorted(caps & _HIGH_BARRIER_CAPS)
    if matched_caps:
        moat_pillars.append(
            "Specialized barrier capabilities: "
            + ", ".join(c.replace("_", " ") for c in matched_caps[:3])
        )
        moat_points += 1.2
        has_asset_or_tech_moat = True

    if signals:
        moat_pillars.append(f"Pre-scale catalysts ({len(signals)} tracked)")
        moat_points += min(2.4, 0.9 * len(signals))
        has_asset_or_tech_moat = True

    if policy_net > 0:
        moat_pillars.append(f"Sector policy tailwind (net +{policy_net:.1f})")
        moat_points += 0.8

    # Investment-phase compression (negative/flat OPM while spending capex/building capacity)
    pre_commercial_jcurve = (
        opm_exp is not None
        and opm_exp <= 0.0
        and (bool(signals) or (capex or 0) >= 50.0)
    ) or (pct_above_low is not None and pct_above_low <= 20.0 and bool(signals))
    if pre_commercial_jcurve:
        moat_pillars.append(
            "J-curve pre-scale margin/price compression during buildout"
        )
        moat_points += 0.8

    # Require >= 2 distinct moat pillars so plain cheap cyclicals do not pass.
    if not has_asset_or_tech_moat or len(moat_pillars) < 2 or moat_points < 2.2:
        return None

    # Penalize severe balance sheet stress or active governance warnings
    if (
        latest_debt
        and mcap
        and mcap > 0
        and latest_debt > mcap * 0.6
        and (roce or 0) < 12
    ):
        cautions = [*cautions, "High leverage vs equity"]
    if "Promoter Exit" in cautions:
        moat_points -= 2.5
    elif cautions:
        moat_points -= 0.5 * len(cautions)

    if zero_status == "zero_flag":
        cautions = [*cautions, "Zero Gate Flag"]
        moat_points -= 1.0

    if moat_points < 1.5:
        return None

    stage = (
        "Pre-scale buildout"
        if (signals or (capex_pct and capex_pct >= 2.0) or (rd_pct and rd_pct >= 5.0))
        else "Discounted moat"
    )
    why_parts = val_reasons[:2]
    if signals:
        why_parts.append(f"while building out: {signals[0]}")
    elif pre_commercial_jcurve:
        why_parts.append("during capex/buildout before margin expansion")

    uw = stock.get("underwriting") or {}
    return {
        "ticker": ticker,
        "name": name,
        "sector": sector,
        "theme_tag": (SECTOR_METADATA.get(sector) or {}).get("theme_tag", "other"),
        "stage": stage,
        "price": price,
        "pe_ratio": pe,
        "sector_median_pe": sector_median_pe,
        "pe_discount_pct": pe_disc,
        "pct_above_low": pct_above_low,
        "intrinsic_upside_pct": intrinsic_upside,
        "buried_bodies_yield_pct": stressed_oe_yield,
        "gross_margin_proxy_pct": gm_proxy,
        "opm_to_gross_margin_pct": opm_to_gm,
        "employee_cost_pct": emp_cost_pct,
        "zero_gate_status": zero_status,
        "zero_gate_reasons": zero_reasons,
        **({"decision_type": uw["decision_type"]} if uw.get("decision_type") else {}),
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
        **({"kill_criteria": uw["kill_criteria"]} if uw.get("kill_criteria") else {}),
        **({"triad": uw["triad"]} if uw.get("triad") else {}),
        "roce": roce,
        "roe": roe,
        "capex": capex,
        "rd_pct": rd_pct,
        "revenue_ttm_growth_pct": ttm_growth,
        "moat_status": moat_status or "Not rated",
        "valuation_signals": val_reasons,
        "moat_pillars": moat_pillars,
        "pre_commercial_signals": signals,
        "watch_trigger": _watch_trigger(stock, signals, pe_disc),
        "caution_flags": list(dict.fromkeys(cautions)),
        "valuation_score": round(val_points, 2),
        "future_moat_score": round(moat_points, 2),
        "why_early": " · ".join(why_parts),
    }


def build_early_moat(
    watchlist: Dict[str, Any],
    brief: Optional[Dict[str, Any]] = None,
    *,
    today: str = "",
) -> Dict[str, Any]:
    """Identify low-valuation holdings building durable future moats before full scale."""
    brief = brief or {}
    today = today or datetime.date.today().isoformat()
    medians = _sector_medians(watchlist, brief)
    policy_balance = brief.get("policy_balance") or {}
    buffett = {
        str(x.get("ticker") or "").upper(): x.get("moat")
        for x in (brief.get("buffett_valuation") or [])
        if isinstance(x, dict) and x.get("ticker")
    }
    digest = {
        str(c.get("ticker") or "").upper(): c
        for c in ((brief.get("company_digest") or {}).get("companies") or [])
        if isinstance(c, dict) and c.get("ticker")
    }
    events_by_tk: Dict[str, List[Dict[str, Any]]] = {}
    for ev in brief.get("market_events") or []:
        if isinstance(ev, dict):
            for a in ev.get("actors") or []:
                events_by_tk.setdefault(str(a).upper(), []).append(ev)
    caution_map = _warning_index(brief)

    candidates: List[Dict[str, Any]] = []
    for sector, stocks in (watchlist or {}).items():
        if sector == "macro_indicators" or not isinstance(stocks, list):
            continue
        sec_net = float((policy_balance.get(sector) or {}).get("net") or 0.0)
        for stock in stocks:
            if not isinstance(stock, dict) or not stock.get("ticker"):
                continue
            tk = str(stock["ticker"]).upper()
            row = _evaluate_holding(
                sector,
                stock,
                medians.get(sector),
                sec_net,
                buffett.get(tk),
                caution_map.get(tk, []),
                _pre_scale_signals(tk, digest, events_by_tk),
            )
            if row is not None:
                candidates.append(row)

    candidates.sort(
        key=lambda r: (
            r["stage"] != "Pre-scale buildout",
            bool(r["caution_flags"]),
            -(r["valuation_score"] + r["future_moat_score"]),
            r["ticker"],
        )
    )
    return {
        "as_of": today,
        "count": len(candidates[:MAX_CANDIDATES]),
        "total_qualified": len(candidates),
        "candidates": candidates[:MAX_CANDIDATES],
    }
