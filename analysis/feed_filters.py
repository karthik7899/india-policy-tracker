"""Deterministic hygiene gates for RSS, PIB, SEBI and state-policy feeds.

Why a single module? Google News queries and persisted history caches leak
the same noise across multiple places (raw feeds, merged sidecars, sector
blocks, and policy tables). Keeping the relevance rules here lets both
collection (scraper.py) and re-validation of stored history (main.py,
dashboard/sector_blocks.py, analysis/policy_impact.py) apply one rule set.
"""

import datetime
import re
from typing import Any, Dict, List, Optional, Tuple

from analysis.event_evidence import article_date
from analysis.headline_text import classify as classify_headline
from analysis.parsing import title_matches_company

SEBI_MAX_AGE_DAYS = 45

_OFF_TOPIC_ARTICLE_RE = re.compile(
    r"(?:^blogdescription$|"
    r"\bshare\s+price(?:\s+today)?$|"
    r"\bshare\s+price\s+(?:live\s+updates?|highlights?|history)\b|"
    r"\bstock\s+price\s+(?:history|highlights?)\b|"
    r"\bwhere\s+to\s+eat,\s+drink|"
    r"\bmurder\s+case\b|\bsanitation\s+worker\b|"
    r"\bnew\s+plant\s+species\b|"
    r"\btrailer\s+unveils\b|\bfirst-look\b.{0,40}\b(?:season\s*\d+|s\d+|premiere)\b|"
    r"\bnobel\s+peace\s+prize\b|"
    r"\bdeepen\s+strategic\s+partnership\s+with\s+sweden\b|"
    r"\bre-?election\b|"
    r"\ball-time\s+battle\s+cry|makes\s+inflation\s+its\s+battle\s+cry\b|"
    r"\bpib\s+backgrounder\b)",
    re.IGNORECASE,
)

_SEBI_NAV_PAGE_RE = re.compile(
    r"^(?:about\s+sebi|careers|circulars|news\s+listing|"
    r"welcome\s+to\s+website\s+of\s+securities\s+and\s+exchange\s+board\s+of\s+india)$|"
    r"\bdemat\s+2\.0\b|\btokenised\s+corporate\s+bonds\b",
    re.IGNORECASE,
)

_SEBI_FUND_RE = re.compile(
    r"\b(?:scheme\s+information\s+document|\bsid\b|mutual\s+fund|\bmf\b|\betf\b|"
    r"index\s+fund|manufacturing\s+fund|defence\s+fund|logistics\s+fund|"
    r"equity\s+fund|fund\s+of\s+funds|open\s+ended|fixed\s+maturity\s+plan)\b",
    re.IGNORECASE,
)

_STATE_NON_POLICY_RE = re.compile(
    r"\b(?:"
    r"school\s+holiday|schools\s+(?:to\s+)?remain\s+closed|"
    r"gurud?wara\s+row|sacrilege|waqf\s+propert|"
    r"mid-?day\s+meals?|alumni\s+day|marksheets?|digilocker|"
    r"third-language\s+marks?|value-based\s+education|"
    r"political\s+rallies|election\s+in-?charge|bharat\s+jodo|"
    r"playing\s+dual\s+politics|panchayat\s+poll\s+rules|"
    r"enough\s+liquor\s+shops|tasmac\s+outlets?|scooty\s+scheme|"
    r"sports\s+competitions\s+for\s+transgender|"
    r"supplementary\s+exam\s+fees?|teachers['’]?\s+body|"
    r"drug\s+menace|murder\s+case"
    r")\b",
    re.IGNORECASE,
)

_DIPLOMATIC_OR_TOURISM_BOILERPLATE = re.compile(
    r"\b(?:"
    r"calls\s+on\s+the\s+president|parliamentary\s+delegation|"
    r"president\s+of\s+the\s+senate|"
    r"move\s+out\s+of\s+poverty|"
    r"lauds\s+carney|india-canada\s+ties|"
    r"mithun\s+bulls|"
    r"pib\s+backgrounder|"
    r"share\s+price\s+today|"
    r"budget\s*&\s*treasury"
    r")\b",
    re.IGNORECASE,
)

# Tourist/heritage/rural-development PIB headlines belong only in hospitality_travel
# (and never in data_center_support, fmcg, manufacturing_electronics, or real_estate).
_TOURISM_HERITAGE_RE = re.compile(
    r"\b(?:heritage\s+(?:public-private|landscape)|best\s+tourism\s+village|"
    r"mice\s+tourism|rural\s+development\s+initiatives)\b",
    re.IGNORECASE,
)

_CORPORATE_FILING_WRAPPER_RE = re.compile(
    r"^.{2,120}?\b(?:limited|ltd\.?)\s+has\s+informed\s+the\s+exchanges?\s+"
    r"(?:regarding|about|that)\b",
    re.IGNORECASE,
)

_NON_POLICY_MARKET_ARTICLE_RE = re.compile(
    r"\b(?:"
    r"(?:best|top)\s+\d*\s*stocks\s+to\s+buy|"
    r"stocks?\s+to\s+watch|"
    r"shares?\s+(?:jump|surge|fall|slip|rally|drop|gain)\s+\d|"
    r"bags?\s+contract|secures?\s+(?:drdo|order)|gets?\s+₹?[\d,.]+\s*(?:cr|crore)\s+.*?\border\b|"
    r"memory\s+giant\s+cxmt\s+bets|"
    r"\bshares?\s+(?:that\s+could\s+face|to\s+watch)\b|"
    r"\bstocks?\s+that\s+could\s+face\b|"
    r"why\s+are\s+indian\s+it\s+stocks\s+skyrocketing|"
    r"1\s+ships\s+chips,\s*3\s+build\s+moats"
    r")\b",
    re.IGNORECASE,
)


def is_off_topic_article(text: str) -> bool:
    """True when an RSS headline is website boilerplate, quote spam, or lifestyle/crime."""
    s = str(text or "").strip()
    if not s:
        return True
    return bool(_OFF_TOPIC_ARTICLE_RE.search(s))


def is_sebi_fund_filing(
    title: str,
    date_str: str = "",
    *,
    today: str = "",
    max_age_days: int = SEBI_MAX_AGE_DAYS,
) -> bool:
    """True when a SEBI item is a recent mutual-fund/ETF/SID disclosure, not static nav."""
    s = str(title or "").strip()
    if not s or _SEBI_NAV_PAGE_RE.search(s):
        return False
    if not _SEBI_FUND_RE.search(s):
        return False
    parsed_date = article_date(date_str)
    if date_str and not parsed_date:
        return False
    if parsed_date:
        ref = today or datetime.date.today().isoformat()
        cutoff = (
            datetime.date.fromisoformat(ref) - datetime.timedelta(days=max_age_days)
        ).isoformat()
        if parsed_date < cutoff:
            return False
    return True


def is_non_policy_state_noise(title: str) -> bool:
    """True when a state headline is routine politics, schools, religion, or local crime."""
    return bool(_STATE_NON_POLICY_RE.search(str(title or "")))


def is_off_topic_sector_news(sector: str, title: str) -> bool:
    """True when a sector feed headline is off-topic PIB diplomacy, tourism, or share spam."""
    s = str(title or "").strip()
    if not s:
        return True
    if _OFF_TOPIC_ARTICLE_RE.search(s) or _DIPLOMATIC_OR_TOURISM_BOILERPLATE.search(s):
        return True
    if _TOURISM_HERITAGE_RE.search(s):
        # Tourism & heritage belong to hospitality_travel (and nowhere else).
        if not (
            sector == "hospitality_travel" and "rural development" not in s.lower()
        ):
            return True
    low = s.lower()
    if sector == "fmcg" and "canada-india" in low and "food" not in low:
        return True
    if sector == "aerospace_defence" and "senate of romania" in low:
        return True
    if sector == "clean_energy" and "new energy, momentum" in low:
        return True
    return False


def is_non_policy_headline(headline: str) -> bool:
    """True when a headline in readings is a corporate filing, tip list, or non-govt move."""
    s = str(headline or "").strip()
    if not s:
        return True
    if _CORPORATE_FILING_WRAPPER_RE.search(s):
        return True
    return bool(_NON_POLICY_MARKET_ARTICLE_RE.search(s))


def holdings_from_watchlist(watchlist: Dict[str, Any]) -> List[Tuple[str, str, str]]:
    """Flat ``[(TICKER, NAME, SECTOR), ...]`` excluding macro_indicators."""
    out: List[Tuple[str, str, str]] = []
    for sector, stocks in (watchlist or {}).items():
        if sector == "macro_indicators" or not isinstance(stocks, list):
            continue
        for s in stocks:
            if isinstance(s, dict) and s.get("ticker"):
                out.append((str(s["ticker"]).upper(), str(s.get("name") or ""), sector))
    return out


def revalidate_company_feed(
    items: List[Dict[str, Any]],
    watchlist: Dict[str, Any],
    *,
    text_field: str,
    drop_unknown: bool = False,
    drop_routine: bool = False,
) -> List[Dict[str, Any]]:
    """Scrub merged feed items against current entity-matching and relevance gates."""
    holdings = holdings_from_watchlist(watchlist)
    by_name = {n.strip().lower(): (t, n, sec) for t, n, sec in holdings if n}
    cleaned: List[Dict[str, Any]] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get(text_field) or item.get("title") or "").strip()
        if is_off_topic_article(text):
            continue
        if drop_routine and classify_headline(text) == "routine":
            continue
        comp = str(item.get("company") or "").strip()
        tk = str(item.get("ticker") or "").upper()
        matched: Optional[Tuple[str, str, str]] = None
        if tk:
            matched = next((h for h in holdings if h[0] == tk), None)
        elif comp and comp.lower() not in ("unknown", "listed company"):
            matched = by_name.get(comp.lower())

        if matched:
            m_tk, m_name, m_sec = matched
            if not title_matches_company(text, m_tk, m_name):
                continue
            row = {**item, "company": m_name, "industry": m_sec}
            if "ticker" in item:
                row["ticker"] = m_tk
            cleaned.append(row)
        else:
            # Re-match held holdings; drop if unknown/non-holding noise when requested.
            found = next(
                (h for h in holdings if title_matches_company(text, h[0], h[1])),
                None,
            )
            if found:
                row = {**item, "company": found[1], "industry": found[2]}
                if "ticker" in item:
                    row["ticker"] = found[0]
                cleaned.append(row)
            elif not drop_unknown and comp not in ("", "Unknown"):
                cleaned.append(item)
    return cleaned
