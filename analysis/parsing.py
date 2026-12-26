import re
import urllib.parse
import functools
from analysis.company_names import headline_names
from logger import log

# Words that precede a PERSON's given name, never a company mention
# ("IBM CEO Arvind Krishna...", "Mr Arvind said...").
_PERSON_TITLES = {
    "mr",
    "mrs",
    "ms",
    "dr",
    "shri",
    "smt",
    "sri",
    "prof",
    "ceo",
    "cto",
    "cfo",
    "coo",
    "cmd",
    "md",
    "chairman",
    "chairperson",
    "founder",
    "president",
    "director",
    "minister",
    "mp",
    "mla",
    "cm",
    "pm",
    "justice",
    "governor",
}

_FOREIGN_EXCHANGES = {
    "lse",
    "lon",
    "nyse",
    "nasdaq",
    "amex",
    "tsx",
    "tsxv",
    "asx",
    "sgx",
    "hkg",
    "hkex",
    "tyo",
    "swx",
    "six",
    "epa",
    "etr",
    "fra",
    "bit",
    "ams",
    "bru",
    "otc",
    "otcmkts",
    "aim",
    "bmv",
    "jse",
    "krx",
    "twse",
    "sse",
    "szse",
    "klse",
    "idx",
    "set",
}

_HYPHEN_PREFIXES = {
    "self",
    "non",
    "anti",
    "pre",
    "post",
    "pro",
    "sub",
    "un",
    "mid",
    "off",
}

_ROUTE_UNITS = {
    "foot",
    "feet",
    "ft",
    "km",
    "kms",
    "mile",
    "miles",
    "lane",
    "lanes",
    "mountain",
    "peak",
    "peaks",
    "highway",
    "expressway",
    "route",
}

_PRECEDING_CONTEXT_WORDS = {
    "why",
    "how",
    "what",
    "when",
    "where",
    "which",
    "can",
    "could",
    "should",
    "will",
    "buy",
    "sell",
    "hold",
    "add",
    "reduce",
    "accumulate",
    "prefer",
    "prefers",
    "pick",
    "picks",
    "picked",
    "recommend",
    "recommends",
    "recommended",
    "upgrade",
    "upgrades",
    "upgraded",
    "downgrade",
    "downgrades",
    "downgraded",
    "rate",
    "rates",
    "rated",
    "target",
    "targets",
    "advise",
    "advises",
    "advised",
    "back",
    "backs",
    "backed",
    "bet",
    "bets",
    "miss",
    "missed",
    "watch",
    "avoid",
    "like",
    "including",
    "among",
    "between",
    "versus",
    "vs",
    "sees",
    "flags",
    "keeps",
    "cuts",
    "raises",
    "maintains",
    "reiterates",
    "initiates",
    "covers",
    "boosts",
    "lifts",
    "hurts",
    "hits",
    "helps",
    "names",
    "puts",
    "turns",
    "takes",
    "makes",
    "inaugurates",
    "ends",
    "deploy",
    "deploys",
    "gives",
    "india",
    "china",
    "us",
    "global",
    "domestic",
}

# A capitalized word AFTER a company mention that keeps it a company mention.
# Generic corporate/market vocabulary — anything else capitalized following a
# mixed-case single-token match reads as a person's surname ("Arvind Krishna").
_CORP_CONTINUATIONS = {
    "ltd",
    "limited",
    "inc",
    "corp",
    "corporation",
    "india",
    "industries",
    "shares",
    "share",
    "stock",
    "stocks",
    # "Titagarh Board Approves BHEL Joint Venture" and "Dixon JV" name BHEL
    # and Dixon. Without these the guard read them like "ITC Hotels" — a
    # longer company name starting with our token — and the tie-up was filed
    # with no actor at all, so its counterparty could never be recorded.
    "jv",
    "joint",
    "consortium",
    # "Apple CEO Calls Memory Shortage an Absolute Crisis" is about Apple. A
    # title before a name is a person ("CEO Arvind Krishna"); after one, it is
    # the company's own officer.
    "agm",
    "egm",
    "cmd",
    "coo",
    "md",
    "ceo",
    "cfo",
    "chairman",
    "chief",
    "first",
    "second",
    "third",
    "fourth",
    "new",
    "latest",
    "upcoming",
    "smart",
    "green",
    "solar",
    "wind",
    "power",
    "ev",
    "ai",
    "defence",
    "defense",
}

# Title-Case headlines capitalize verbs too ("Suzlon Wins 300MW Order"), so a
# capitalized headline verb after the match must not read as a surname.
_HEADLINE_VERBS = {
    "wins",
    "bags",
    "secures",
    "launches",
    "unveils",
    "announces",
    "reports",
    "posts",
    "zooms",
    "surges",
    "jumps",
    "falls",
    "gains",
    "rallies",
    "acquires",
    "partners",
    "expands",
    "confirms",
    "says",
    "plans",
    "eyes",
    "inks",
    "signs",
    "gets",
    "buys",
    "sells",
    "hits",
    "rises",
    "climbs",
    "slips",
    "drops",
    "soars",
    "delivers",
    "commissions",
    "starts",
    "begins",
    "opens",
    "cross",
    "crosses",
    # The bare form a plural subject takes: "Hystar and BHEL Partner to
    # Manufacture", "Astra Microwave, BEL Sign MoU". Read as the start of a
    # longer name, these left BHEL and BEL off their own tie-ups.
    "partner",
    "sign",
    "form",
    "forge",
}

_TOKEN_RE = re.compile(r"[A-Za-z0-9&.]+(?:['\u2019][A-Za-z]+|['\u2019])?")

# Reporting periods are capitalized but are not part of a company's name:
# "HAL Q1 results" names HAL, not a company called "HAL Q1".
_PERIOD_RE = re.compile(r"^(q[1-4]|h[12]|fy\d{2,4}|cy\d{2,4}|9m|1h|2h)$")

# Title-Case headlines capitalize function words too ("RITES Signs MoU with
# CONCOR For Project Management"), and no company name continues into one, so
# they must not read as the start of a longer name.
_FUNCTION_WORDS = {
    "for",
    "with",
    "and",
    "or",
    "to",
    "in",
    "on",
    "at",
    "of",
    "from",
    "by",
    "as",
    "after",
    "over",
    "amid",
    "into",
    "via",
    "against",
    "under",
    "up",
    "down",
    "the",
    "a",
    "an",
    "its",
    "his",
    "her",
    "their",
}


def _abbreviates(word, own_name_tokens):
    """Is ``word`` a shortening of one of the company's own name words?

    Four letters at least, so "Tech" abbreviates "Technologies" but "Co"
    and "In" abbreviate nothing.
    """
    return len(word) >= 4 and any(
        t != word and t.startswith(word) for t in own_name_tokens
    )


def _clean_token(token):
    # A possessive is the name it ends: "Suzlon's", and a plural's bare
    # apostrophe, "Varun Beverages'", which was never matched to the company.
    norm = token.replace("\u2019", "'").replace("\u2018", "'")
    return norm.lower().rstrip(".").removesuffix("'s").rstrip("'")


@functools.lru_cache(maxsize=1024)
def _parse_title(title):
    matches = [m for m in _TOKEN_RE.finditer(title or "") if _clean_token(m.group(0))]
    tokens = tuple(m.group(0) for m in matches)
    lowered = tuple(_clean_token(t) for t in tokens)
    # Whether each token runs straight into the next with only whitespace
    # between them. "ITC Hotels" is one name; "BEL, Bharat Dynamics" is two
    # companies in a list, and the punctuation is the only thing that says so.
    text = title or ""
    adjacent = tuple(
        text[matches[i].end() : matches[i + 1].start()].strip() == ""
        for i in range(len(matches) - 1)
    )
    return tokens, lowered, adjacent


@functools.lru_cache(maxsize=1024)
def _parse_title_seps(title):
    matches = [m for m in _TOKEN_RE.finditer(title or "") if _clean_token(m.group(0))]
    text = title or ""
    return tuple(
        text[matches[i].end() : matches[i + 1].start()].strip()
        for i in range(len(matches) - 1)
    )


# Parenthetical suffixes that qualify geography or legal form rather than
# naming a brand alias: "Central Depository Services (India)" must not turn
# "India" into a match for the company.
_GENERIC_ALIASES = frozenset(
    {
        "india",
        "indian",
        "international",
        "global",
        "limited",
        "ltd",
        "holdings",
        "holding",
        "group",
        "overseas",
        "exports",
        "imports",
        "corporation",
        "corp",
        "inc",
        "plc",
    }
)


@functools.lru_cache(maxsize=256)
def _parse_company_name(name):
    name_str = name or ""
    own_name_tokens = frozenset(_clean_token(t) for t in _TOKEN_RE.findall(name_str))

    name_core = name_str.split("(")[0]
    core_tokens = tuple(_clean_token(t) for t in _TOKEN_RE.findall(name_core))

    alias_tokens_list = tuple(
        tokens
        for alias in re.findall(r"\(([^)]+)\)", name_str)
        for tokens in (tuple(_clean_token(t) for t in _TOKEN_RE.findall(alias)),)
        if tokens and not all(t in _GENERIC_ALIASES for t in tokens)
    )

    return own_name_tokens, core_tokens, alias_tokens_list


def title_matches_company(title, ticker, name):
    """Does this headline actually mention this company — not a person or a
    different company sharing a token with it?

    Replaces the bare substring matching that attributed "IBM CEO Arvind
    Krishna Confirms Quantum Computer..." to Arvind Ltd (and would let
    ticker LT match any headline containing "Ltd"). Rules:

    - Tokens must match whole-word, never substring.
    - The company name's core (before any parenthetical) matching as a
      consecutive multi-word phrase is accepted outright; a parenthetical
      alias ("(L&T)") is an additional candidate.
    - A single-token match (the ticker, or a one-word alias) is guarded:
      rejected when preceded by a person title (CEO/Mr/Shri/...), or when
      the very next word is capitalized and is not corporate vocabulary,
      part of this company's own name, a headline verb, or a reporting
      period. That shape is either a person ("Arvind Krishna") or a longer
      company name that merely starts with our token ("ITC Hotels", a
      separately listed company whose acquisitions were being recorded as
      ITC's).

      The guard requires the two words to be whitespace-adjacent, which is
      what separates "ITC Hotels" from "BEL, Bharat Dynamics" — a list of
      two companies, where BEL genuinely is mentioned. It applies to
      ALL-CAPS tokens too: they cannot be a person's given name, but they
      can certainly begin a different company's name.
    """
    tokens, lowered, adjacent = _parse_title(title)
    if not tokens:
        return False
    seps = _parse_title_seps(title)

    own_name_tokens, core_tokens, alias_tokens_list = _parse_company_name(name)

    # Whether the headline uses capitals at all. An all-lowercase headline
    # ("iks healthcare set to acquire trubridge") carries no case signal, so
    # the ticker rule below cannot apply to it.
    has_case = any(c.isupper() for c in title or "")

    def _single_token_match(candidate, is_ticker=False):
        candidate = candidate.lower()
        # An empty candidate must never match. The final line of this function
        # calls it with `ticker or ""`, and callers that have no ticker to
        # offer -- match_anchor_edges and the read-through matcher both pass
        # "" -- were relying on that path returning False.
        #
        # It did not. _clean_token can reduce a token to the empty string (a
        # trailing "..." on a truncated headline is the common one, and RSS
        # truncates constantly), so `lowered` contained "" and "" == "" matched
        # it. One ellipsis made every company and every graph entity match a
        # headline naming none of them: 51 of 74 anchor edges fired on a
        # headline about Morgan Stanley and Reliance.
        if not candidate:
            return False
        for i, tok in enumerate(lowered):
            if tok != candidate:
                continue
            if i > 0 and lowered[i - 1] in _PERSON_TITLES:
                continue  # "CEO Arvind ..." — a person, not the company
            # Foreign exchange prefix ("LSE:BBOX", "NYSE:BBOX") names an overseas listing.
            if (
                is_ticker
                and i > 0
                and seps[i - 1] == ":"
                and lowered[i - 1] in _FOREIGN_EXCHANGES
            ):
                continue
            # Hyphenated English compounds ("Self-Reliance").
            if (
                is_ticker
                and i > 0
                and seps[i - 1] in ("-", "–")
                and lowered[i - 1] in _HYPHEN_PREFIXES
            ):
                continue
            # A ticker that is also an ordinary word, written in lower case
            # in a headline that otherwise uses capitals, is the word. "TCC
            # Concept signs MOU for 60 MW data centre campus in Pune" was
            # being attributed to Campus Activewear.
            if is_ticker and has_case and tokens[i].islower():
                continue
            # An ALL-CAPS acronym directly before a mixed-case single token
            # ("APL Apollo" vs ticker APOLLO, "JK Tyre") names a different
            # compound company, not our ticker.
            if (
                is_ticker
                and i > 0
                and adjacent[i - 1]
                and tokens[i - 1].isupper()
                and not tokens[i].isupper()
                and lowered[i - 1] not in _PERSON_TITLES
                and lowered[i - 1] not in _FUNCTION_WORDS
                and not _PERIOD_RE.match(lowered[i - 1])
                and not any(ch.isdigit() for ch in tokens[i - 1])
            ):
                continue
            # Mixed-case given name or unrelated Title-Case modifier immediately
            # before a mixed-case single token ("Paddy Dixon", "Off Campus",
            # "Happy Chalet", "Abhinandan Lodha", "Ren Iks").
            if (
                is_ticker
                and has_case
                and i > 0
                and adjacent[i - 1]
                and not tokens[i].isupper()
                and not tokens[i - 1].isupper()
                and tokens[i - 1][0].isupper()
                and lowered[i - 1] not in _PERSON_TITLES
                and lowered[i - 1] not in _FUNCTION_WORDS
                and lowered[i - 1] not in _HEADLINE_VERBS
                and lowered[i - 1] not in _PRECEDING_CONTEXT_WORDS
                and lowered[i - 1] not in own_name_tokens
                and not _PERIOD_RE.match(lowered[i - 1])
                and not any(ch.isdigit() for ch in tokens[i - 1])
            ):
                continue
            # Highway routes & elevation markers ("NH 4,000-Foot Mountain Peaks", "NH-44").
            if (
                is_ticker
                and len(candidate) <= 3
                and i + 1 < len(tokens)
                and seps[i] in ("", "-", "–")
                and tokens[i + 1][0].isdigit()
                and not _PERIOD_RE.match(lowered[i + 1])
                and not re.fullmatch(r"(?:19|20)\d\d", tokens[i + 1])
                and (
                    seps[i] in ("-", "–")
                    or any(tok in _ROUTE_UNITS for tok in lowered[i + 1 : i + 5])
                    or not any(
                        u in ("cr", "crore", "crores", "lakh", "lakhs", "mw", "gw")
                        for u in lowered[i + 2 : i + 4]
                    )
                )
            ):
                continue
            if i + 1 < len(tokens) and adjacent[i]:
                nxt_clean = lowered[i + 1]
                if (
                    tokens[i + 1][0].isupper()
                    and nxt_clean not in _CORP_CONTINUATIONS
                    and nxt_clean not in own_name_tokens
                    # An abbreviation of our own name: "Dixon Tech" is Dixon
                    # Technologies, not a different company called that.
                    and not _abbreviates(nxt_clean, own_name_tokens)
                    and nxt_clean not in _HEADLINE_VERBS
                    and nxt_clean not in _FUNCTION_WORDS
                    and not _PERIOD_RE.match(nxt_clean)
                    # A model code starts with a letter and contains digits
                    # ("Airbus A320neo", "Nvidia H100").
                    and not (
                        tokens[i + 1][0].isalpha()
                        and any(ch.isdigit() for ch in tokens[i + 1])
                    )
                ):
                    # "Arvind Krishna" (a person) or "ITC Hotels" (a
                    # different listed company that starts with our token).
                    continue
            return True
        return False

    def _phrase_match(phrase_tokens):
        n = len(phrase_tokens)
        if n == 0:
            return False
        if n == 1:
            return _single_token_match(phrase_tokens[0])
        for i in range(len(lowered) - n + 1):
            if lowered[i : i + n] == phrase_tokens:
                return True
        return False

    # Company name core ("Larsen & Toubro" from "Larsen & Toubro (L&T)").
    if _phrase_match(core_tokens):
        return True

    # Parenthetical aliases: "(L&T)", "(PepsiCo)", "(CP PLUS)".
    for alias_tokens in alias_tokens_list:
        if _phrase_match(alias_tokens):
            return True

    # The shorter names headlines use for a long registered name, kept out of
    # the displayed name (headline_names.json): "Kalpataru Projects" for
    # Kalpataru Projects International. Some are ordinary words too ("Indian
    # Hotels"), so in a headline that uses capitals each must be capitalised
    # as it is in the form: "Indian hotels see record demand" is about hotels.
    def _form_match(form):
        written = tuple(_TOKEN_RE.findall(form))
        words = tuple(_clean_token(t) for t in written)
        if len(words) == 1:
            # The ticker rule: a lower-case word in a capitalised headline
            # is the word.
            return _single_token_match(words[0], is_ticker=True)
        for i in range(len(lowered) - len(words) + 1):
            if lowered[i : i + len(words)] == words and (
                not has_case
                or all(
                    not w[0].isupper() or tokens[i + j][0].isupper()
                    for j, w in enumerate(written)
                )
            ):
                return True
        return False

    if any(_form_match(form) for form in headline_names(ticker)):
        return True

    return _single_token_match(ticker or "", is_ticker=True)


def _extract_ticker_from_quotes(quotes, company_name):
    """Extracts ticker from a list of Yahoo Finance quotes, preferring .NS then .BO."""
    for q in quotes:
        symbol = q.get("symbol", "")
        if symbol.endswith(".NS"):
            return (
                symbol.split(".")[0],
                q.get("longname") or q.get("shortname") or company_name,
            )
    for q in quotes:
        symbol = q.get("symbol", "")
        if symbol.endswith(".BO"):
            return (
                symbol.split(".")[0],
                q.get("longname") or q.get("shortname") or company_name,
            )
    return None, None


async def resolve_ticker_from_name_async(company_name, session):
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    url = f"https://query2.finance.yahoo.com/v1/finance/search?q={urllib.parse.quote(company_name)}&quotesCount=5"
    try:
        async with session.get(url, headers=headers, timeout=10) as response:
            if response.status == 200:
                data = await response.json()
                result = _extract_ticker_from_quotes(
                    data.get("quotes", []), company_name
                )
                if result != (None, None):
                    return result
    except Exception as e:
        log.error(f"Error resolving ticker for {company_name}: {e}")
    return None, None


def resolve_ticker_from_name(company_name, session=None):
    import requests

    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    url = f"https://query2.finance.yahoo.com/v1/finance/search?q={urllib.parse.quote(company_name)}&quotesCount=5"
    try:
        if session:
            r = session.get(url, headers=headers, timeout=10)
        else:
            r = requests.get(url, headers=headers, timeout=10)
        if r.status_code == 200:
            data = r.json()
            result = _extract_ticker_from_quotes(data.get("quotes", []), company_name)
            if result != (None, None):
                return result
    except Exception as e:
        log.error(f"Error resolving ticker for {company_name}: {e}")
    return None, None


def extract_row_values(soup, section_id, row_label_pattern):
    """Extracts the numeric cells of a labelled row from a Screener section.

    The label must be matched against the cell's TEXT, not its ``.string``:
    BeautifulSoup's ``string=`` matcher only fires when a tag contains a
    single bare text node, and Screener wraps expandable row labels (Sales,
    Net Profit, Borrowings, Promoters, ...) in a nested <button>, making
    ``.string`` None. That single quirk silently blanked every sales/debt/
    shareholding-derived metric in production while plain-label rows
    (OPM %, EPS) kept working — so this walks first-column cells and
    matches on ``get_text()`` instead.
    """
    sec = soup.find("section", id=section_id)
    if not sec:
        return []
    pattern = re.compile(row_label_pattern)
    for tr in sec.find_all("tr"):
        tds = tr.find_all("td")
        if not tds:
            continue
        label_text = tds[0].get_text(" ", strip=True)
        if not pattern.search(label_text):
            continue
        vals = [
            td.get_text(strip=True).replace(",", "").replace("%", "")
            for td in tds[1:]
            if td.get_text(strip=True)
        ]
        numeric_vals = []
        for v in vals:
            try:
                numeric_vals.append(float(v))
            except ValueError:
                pass
        return numeric_vals
    return []


def extract_row_by_column(soup, section_id, row_label_pattern):
    """``[(column header, value), ...]`` of a labelled row, in column order.

    extract_row_values drops blank cells, which suits a trend but not a
    comparison with a named period: one blank quarter shifts every value
    before it, and "four columns back" is then not the same quarter a year
    earlier. Blank and non-numeric cells are left out here too, but each value
    keeps the header of the column it sits in ("Sep 2026").
    """
    sec = soup.find("section", id=section_id)
    if not sec:
        return []
    headers = []
    for tr in sec.find_all("tr"):
        ths = tr.find_all("th")
        if ths:
            headers = [th.get_text(" ", strip=True) for th in ths]
            break
    pattern = re.compile(row_label_pattern)
    for tr in sec.find_all("tr"):
        tds = tr.find_all("td")
        if not tds or not pattern.search(tds[0].get_text(" ", strip=True)):
            continue
        row = []
        for i, td in enumerate(tds[1:], start=1):
            text = td.get_text(strip=True).replace(",", "").replace("%", "")
            try:
                value = float(text)
            except ValueError:
                continue
            row.append((headers[i] if i < len(headers) else "", value))
        return row
    return []


def calculate_trend(values, periods=4):
    if not values:
        return [0] * periods
    return values[-periods:]


def calculate_growth(val1, val2):
    if not val1 or val1 == 0:
        return 0.0
    return round(((val2 - val1) / abs(val1)) * 100, 2)
