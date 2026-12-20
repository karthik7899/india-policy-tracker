"""Does a company belong in the sector it is filed under?

The rotation engine gave a candidate the sector of whatever surfaced it:
the news feed whose headline named it, or the holding whose Screener peer
table listed it. Neither says what the company does, and the watchlist
showed it — Godrej Properties under Data Center Support (a real-estate peer
of Anant Raj, which is there for its data-centre pivot), Adani Power, a
thermal generator, under Clean Energy, Oracle Financial Services and
Capillary (banking and loyalty software) under Cybersecurity, a power-cable
maker and a rooftop-solar maker under Semiconductors. A misfiled holding
gets the wrong sector index, the wrong policy tags and the wrong peers.

The company's own Yahoo profile is the check: its industry ("Real Estate -
Development", "Utilities - Independent Power Producers") and a few keyword
groups read from its business summary. Each sector lists the industries
that belong to it; a few thesis-defined sectors also need words the
industry cannot carry (a security product, renewable generation, data
centres). The rotation probe already loads that profile, so the check costs
no request.

Used two ways:

  place()            for a rotation candidate: keep its sector if it fits,
                     move it to the one sector it does fit, or refuse it
  audit_watchlist()  for current holdings: report misfits and a suggested
                     sector each run. Nothing is moved — a holding's sector
                     is the owner's call, and some are there for a thesis
                     the industry label cannot see.

A company whose industry is unknown is never refused for it: the check
says "unverified" and the earlier behaviour stands, so a Yahoo gap cannot
stop the rotation engine.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

# Keyword groups read from a business summary. Kept small and literal: they
# tell sectors apart where industry labels do not, and say nothing else.
KEYWORDS = {
    "security": r"cyber|information security|endpoint|firewall|threat|antivirus|"
    r"identity (?:and|&) access|security (?:software|solutions|products|services)",
    "renewable": r"renewable|solar|wind|hydro|green energy|green hydrogen",
    "thermal": r"thermal power|coal[- ]fired|coal based|coal-based",
    "data_centre": r"data cent(?:er|re)",
    "semiconductor": r"semiconductor|wafer|chip|osat|integrated circuit",
    "defence": r"defen[cs]e|military|missile|radar|naval",
    "surveillance": r"surveillance|cctv|video security|drone|unmanned|safe city|"
    r"smart city|smart cities|command and control",
    "footwear": r"footwear|shoe",
    "critical_minerals": r"rare earth|critical mineral|lithium|cobalt|manganese|"
    r"superalloy|titanium|bauxite|mineral sand|permanent magnet|kabil|"
    r"multi[- ]mineral|copper",
    "pharma_cdmo": r"cdmo|contract research|active pharmaceutical|\bapis?\b|"
    r"medical device|biologics|drug discovery",
    "grid_transmission": r"power transmission|electricity transmission|transformers?|"
    r"switchgear|smart meter\w*|hvdc|conductors?|substation",
    "rail_metro": r"\brail(?:way|road|s)?\b|\bmetro\b|rolling stock|wagons?|"
    r"kavach|signaling|signalling|locomotive|vande bharat|train collision",
    "specialty_chem": r"chemicals?|fluorochemical|fluoropolymer|agro ?chemical|"
    r"electrolyte|refrigerant",
    "capital_markets": r"registrar and transfer|mutual fund|depository|"
    r"stock exchange|clearing|brokerage|wealth management",
    "spacetech": r"\bspace\b|satellite|satcom|launch vehicle|isro|"
    r"transponder|orbital",
}
_KEYWORD_RES = {k: re.compile(v, re.IGNORECASE) for k, v in KEYWORDS.items()}

# Granular value-chain capability roles extracted from Yahoo business summaries.
# Kept separate from sector-fit KEYWORDS so sector-fit auditing stays untouched
# while read_through can resolve cross-sector capabilities as holdings rotate.
CAPABILITIES: Dict[str, str] = {
    "shipbuilding": (
        r"\b(?:shipbuild\w*|warships?|frigates?|corvettes?|destroyers?|"
        r"submarines?|naval\s+vessels?|dockyard|shipyard)\b"
    ),
    "aero_engine": (
        r"\b(?:aero[- ]?engines?|jet\s+engines?|aircraft\s+engines?|"
        r"aerostructures?|airframes?|turboprop|helicopters?|aero\s+propulsion)\b"
    ),
    "avionics_radar": (
        r"\b(?:avionics|electronic\s+warfare|\bew\s+systems?|aesa\s+radar|"
        r"radar\s+systems?|tactical\s+communications?|missile\s+(?:systems?|electronics)|"
        r"rf\s+subsystems?)\b"
    ),
    "combat_simulation": (
        r"\b(?:combat\s+simulat\w*|flight\s+simulat\w*|training\s+simulat\w*|anti-drone)\b"
    ),
    "switchgear_grid": (
        r"\b(?:switchgear|transformers?|substations?|high[- ]voltage|"
        r"transmission\s+grid|hvdc|power\s+distribution)\b"
    ),
    "optical_fiber": (
        r"\b(?:optical\s+fib(?:er|re)|fib(?:er|re)[- ]optic|"
        r"cabling\s+solutions|structured\s+cabling)\b"
    ),
    "power_cables": r"\b(?:power\s+cables?|ehv\s+cables?|conductors?)\b",
    "dc_cooling_power": (
        r"\b(?:cooling\s+solutions|chillers?|hvac|backup\s+power|"
        r"diesel\s+generators?|gensets?|uninterruptible\s+power|\bups\b)\b"
    ),
    "dc_integration": (
        r"\b(?:data\s+cent(?:er|re)\s+(?:connectivity|integration|infrastructure|"
        r"solutions|services)|server\s+racks?)\b"
    ),
    "semiconductor_fab": (
        r"\b(?:wafer|osat|atmp|chip\s+packaging|semiconductor\s+equipment|foundry)\b"
    ),
}
_CAPABILITY_RES = {k: re.compile(v, re.IGNORECASE) for k, v in CAPABILITIES.items()}

# Yahoo industry names, lower-case. A sector's company fits when its industry
# is listed here, or (``also_if``) its summary carries one of the groups —
# and, where given, it carries a ``require`` group and no ``exclude`` group.
SECTOR_FIT: Dict[str, Dict[str, Any]] = {
    "aerospace_defence": {
        "industries": ["aerospace & defense"],
        "also_if": ["defence"],
    },
    "auto_ev_components": {
        "industries": [
            "auto manufacturers",
            "auto parts",
            "recreational vehicles",
        ],
    },
    "banking_financials": {
        "industries": [
            "banks - regional",
            "banks - diversified",
            "credit services",
            "capital markets",
            "asset management",
            "financial conglomerates",
            "mortgage finance",
            "insurance - life",
            "insurance - diversified",
            "insurance - property & casualty",
            "financial data & stock exchanges",
        ],
    },
    "big_cap_industries": {
        "industries": [
            "oil & gas refining & marketing",
            "oil & gas integrated",
            "oil & gas e&p",
            "engineering & construction",
            "conglomerates",
            "infrastructure operations",
            "building materials",
            "steel",
            "utilities - independent power producers",
            "utilities - regulated electric",
            "utilities - diversified",
            "telecom services",
        ],
    },
    "capital_markets_insurance": {
        "industries": [
            "financial data & stock exchanges",
            "capital markets",
            "asset management",
            "insurance - life",
            "insurance - diversified",
            "insurance - property & casualty",
            "insurance brokers",
        ],
        "also_if": ["capital_markets"],
        "also_if_industries": ["information technology services"],
    },
    "clean_energy": {
        "industries": [
            "utilities - renewable",
            "solar",
            "utilities - independent power producers",
            "utilities - regulated electric",
            "utilities - diversified",
            "specialty industrial machinery",
            "electrical equipment & parts",
        ],
        "require": ["renewable"],
        "exclude": ["thermal"],
    },
    "consumer_retail_platforms": {
        "industries": [
            "luxury goods",
            "apparel retail",
            "internet retail",
            "discount stores",
            "specialty retail",
            "department stores",
            "grocery stores",
            "restaurants",
        ],
    },
    "cybersecurity": {
        "industries": [
            "software - infrastructure",
            "software - application",
            "information technology services",
        ],
        "require": ["security"],
    },
    "data_center_support": {
        "industries": [
            "electrical equipment & parts",
            "communication equipment",
            "computer hardware",
            "information technology services",
        ],
        "also_if": ["data_centre"],
    },
    "fmcg": {
        "industries": [
            "beverages - non-alcoholic",
            "beverages - brewers",
            "beverages - wineries & distilleries",
            "packaged foods",
            "confectioners",
            "tobacco",
            "household & personal products",
            "farm products",
            "food distribution",
        ],
    },
    "healthcare_hospitals": {
        "industries": [
            "medical care facilities",
            "diagnostics & research",
            "health information services",
        ],
    },
    "hospitality_travel": {
        "industries": [
            "lodging",
            "resorts & casinos",
            "travel services",
            "airlines",
            "restaurants",
            "leisure",
        ],
    },
    "industrial_manufacturing": {
        "industries": [
            "specialty industrial machinery",
            "farm & heavy construction machinery",
            "tools & accessories",
            "metal fabrication",
            "electrical equipment & parts",
            "diversified industrials",
            # Thermax: Yahoo files the boiler and energy-engineering maker
            # under Conglomerates.
            "conglomerates",
            "pollution & treatment controls",
            "industrial distribution",
        ],
    },
    "logistics_heavy_capital": {
        "industries": [
            "integrated freight & logistics",
            "railroads",
            "trucking",
            "marine shipping",
            "airports & air services",
            "infrastructure operations",
            "specialty industrial machinery",
            "farm & heavy construction machinery",
        ],
    },
    "manufacturing_electronics": {
        "industries": [
            "electronic components",
            "consumer electronics",
            "electrical equipment & parts",
            "computer hardware",
            "communication equipment",
            "scientific & technical instruments",
            "metal fabrication",
        ],
    },
    "midcap_it": {
        "industries": [
            "information technology services",
            "software - application",
            "software - infrastructure",
            "health information services",
        ],
    },
    "pharma_cdmo_apis": {
        "industries": [
            "drug manufacturers - specialty & generic",
            "drug manufacturers - general",
            "biotechnology",
            "medical instruments & supplies",
            "medical devices",
        ],
        "also_if": ["pharma_cdmo"],
        "also_if_industries": ["diagnostics & research"],
    },
    "power_grid_transmission": {
        "industries": [
            "utilities - regulated electric",
            "electrical equipment & parts",
        ],
        "require": ["grid_transmission"],
    },
    "railways_metro_infra": {
        "industries": ["railroads"],
        "also_if": ["rail_metro"],
        "also_if_industries": [
            "engineering & construction",
            "electrical equipment & parts",
            "conglomerates",
        ],
    },
    "rare_earth_critical_minerals": {
        "industries": [
            "other industrial metals & mining",
            "copper",
            "aluminum",
            "other precious metals & mining",
            "uranium",
            "specialty chemicals",
        ],
        # GMDC sits under Thermal Coal and Midhani under Steel on Yahoo; accept
        # them only when the business summary names critical-mineral exposure.
        "also_if": ["critical_minerals"],
        "also_if_industries": ["thermal coal", "steel", "coking coal"],
    },
    # Developers and their services; not REITs, which are units of rented
    # property rather than companies building it.
    "real_estate": {
        "industries": [
            "real estate - development",
            "real estate - diversified",
            "real estate services",
        ],
    },
    "semiconductors_equipment": {
        "industries": [
            "semiconductors",
            "semiconductor equipment & materials",
            "electronic components",
            "scientific & technical instruments",
        ],
        # The keyword route only from engineering and IT services (ASM
        # Technologies' semiconductor design work): summaries also name
        # their customers' industries, and "serves semiconductor makers"
        # put Thermax, a conglomerate, here.
        "also_if": ["semiconductor"],
        "also_if_industries": [
            "information technology services",
            "specialty industrial machinery",
        ],
    },
    "specialty_chemicals": {
        "industries": [
            "specialty chemicals",
            "chemicals",
        ],
        "also_if": ["specialty_chem"],
        "also_if_industries": [
            "conglomerates",
            "agricultural inputs",
        ],
    },
    "specialty_steel_metals": {
        "industries": ["steel"],
    },
    "sports_athleisure": {
        "industries": [
            "footwear & accessories",
            "apparel manufacturing",
            "apparel retail",
            "leisure",
        ],
        # No keyword route: Capillary's summary names footwear clients.
    },
    "surveillance_security": {
        "industries": [
            "security & protection services",
            "communication equipment",
            "electronic components",
            "consumer electronics",
            "aerospace & defense",
            "scientific & technical instruments",
        ],
        "also_if": ["surveillance"],
    },
    "telecom_spacetech": {
        "industries": [
            "telecom services",
            "communication equipment",
        ],
        "also_if": ["spacetech"],
        "also_if_industries": [
            "aerospace & defense",
            "electronic components",
            "scientific & technical instruments",
        ],
    },
    "textiles_apparel": {
        "industries": [
            "textile manufacturing",
            "apparel manufacturing",
            "apparel retail",
        ],
    },
}


def keywords(summary: Any) -> List[str]:
    """The keyword groups a business summary carries."""
    text = str(summary or "")
    return sorted(k for k, rx in _KEYWORD_RES.items() if rx.search(text))


def capabilities(summary: Any) -> List[str]:
    """Granular value-chain capability roles a business summary carries."""
    text = str(summary or "")
    return sorted(k for k, rx in _CAPABILITY_RES.items() if rx.search(text))


def fits(sector: str, industry: Any, groups) -> Optional[bool]:
    """True/False, or None when the company's industry is unknown or the
    sector has no rule (macro indicators)."""
    rule = SECTOR_FIT.get(sector)
    ind = str(industry or "").strip().lower()
    if rule is None or not ind:
        return None
    groups = set(groups or ())
    keyword_route = bool(groups & set(rule.get("also_if", ()))) and (
        "also_if_industries" not in rule or ind in rule["also_if_industries"]
    )
    listed = ind in rule["industries"] or keyword_route
    if not listed:
        return False
    if rule.get("require") and not groups & set(rule["require"]):
        return False
    if groups & set(rule.get("exclude", ())):
        return False
    return True


def fitting_sectors(industry: Any, groups, among=None) -> List[str]:
    """Every sector the company fits, in SECTOR_FIT order."""
    return [
        s
        for s in SECTOR_FIT
        if (among is None or s in among) and fits(s, industry, groups)
    ]


def place(sector: str, industry: Any, groups, among=None) -> Tuple[Optional[str], str]:
    """Where a rotation candidate belongs: ``(sector or None, reason)``.

    Kept where it was found if it fits there (or its industry is unknown);
    moved when it fits exactly one other sector; refused when it fits none,
    or several and not the one it came from — guessing between sectors is
    how this went wrong in the first place.
    """
    verdict = fits(sector, industry, groups)
    if verdict is None:
        return sector, "industry unknown; sector unverified"
    if verdict:
        return sector, f"{industry} fits {sector}"
    others = [s for s in fitting_sectors(industry, groups, among) if s != sector]
    if len(others) == 1:
        return others[0], f"{industry} fits {others[0]}, not {sector}"
    if others:
        return None, f"{industry} fits {', '.join(others)}, not {sector}"
    return None, f"{industry} fits none of our sectors"


def audit_watchlist(watchlist: Dict[str, Any]) -> Dict[str, Any]:
    """Holdings whose recorded industry does not fit their sector.

    Reads ``yahoo_industry`` and ``business_keywords``, which
    providers/yahoo.py records on each holding. Returns ``{checked,
    misfits: [{ticker, name, sector, industry, suggested}], unverified:
    [tickers], confirmed: [tickers]}``. Reports only; moves nothing.

    A holding the owner chose to keep where it is (``sector_confirmed``, set
    from the dashboard's Review view) is not reported again while it stays in
    that sector; moved elsewhere, the confirmation no longer applies.
    """
    checked, misfits, unverified, confirmed = 0, [], [], []
    for sector, stocks in (watchlist or {}).items():
        if sector not in SECTOR_FIT or not isinstance(stocks, list):
            continue
        for s in stocks:
            if not isinstance(s, dict) or not s.get("ticker"):
                continue
            if s.get("sector_confirmed") == sector:
                confirmed.append(s["ticker"])
                continue
            industry = s.get("yahoo_industry")
            groups = s.get("business_keywords") or []
            verdict = fits(sector, industry, groups)
            if verdict is None:
                unverified.append(s["ticker"])
                continue
            checked += 1
            if not verdict:
                misfits.append(
                    {
                        "ticker": s["ticker"],
                        "name": s.get("name") or s["ticker"],
                        "sector": sector,
                        "industry": industry,
                        "suggested": fitting_sectors(industry, groups),
                    }
                )
    return {
        "checked": checked,
        "misfits": misfits,
        "unverified": unverified,
        "confirmed": confirmed,
    }
