"""Does the news contradict why we own it?

Every holding's ``catalyst`` is a one-line thesis — "Turnaround story,
completely debt-free, dominating wind turbine supply with a record order
book". analysis/thesis.py grades it from the risk signals this run computed,
which catches what those signals can see: a critical warning, a consensus
target cut. It cannot see a headline that quietly removes the reason the
stock is owned — the order the thesis counts on cancelled, the scheme it
relies on withdrawn, the debt it says is gone back on the balance sheet —
because nothing connects a headline to the words of the thesis.

This asks the LLM reader to make that connection. For each headline
attributed to a holding (the coverage audit's counted items), it answers
whether the headline contradicts a specific claim in the thesis, supports
one, or neither, and must quote both sides: the words of the thesis and the
words of the headline. Either quote not found verbatim and the answer is
downgraded to "unrelated" — the model cannot argue from outside knowledge or
paraphrase a claim the thesis does not make.

A contradiction is a prompt to review, not a verdict. It is shown as
"thesis challenged" beside the thesis health, with both quotes and the link,
and changes no score, status or warning: a single headline read by a model
is exactly the kind of evidence this pipeline does not act on unreviewed.
Scored against eval/thesis_labels.json.

Holdings whose catalyst is the rotation engine's boilerplate ("Auto-discovered
via media radar. Catalyst: Policy tailwinds in the X segment.") have no
thesis to check and are listed as such — write one to include them.
"""

import datetime
import hashlib
import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from logger import log

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_PATH = os.path.join(ROOT, "thesis_cache.json")

# Bump when the prompt or schema changes meaning; older readings are re-read.
# 2: results and margins count against a thesis only when it names them;
#    the first live run flagged Mphasis's margin slip against "key
#    beneficiary of cost-takeout deals" and ideaForge's quarterly loss
#    against its whole thesis — both false alarms.
# 3: a one-claim thesis may be quoted whole. Version 2 also refused any
#    claim covering over 80% of the thesis; that refused 9 correct answers
#    on the labels (Adani Green's "30 GW Khavda park" is one claim) while
#    the prompt change alone had already cleared both false alarms.
# 4: also answers whether the headline is about this company at all
#    ("about"). The Companies view showed Siemens AG news under Siemens Ltd,
#    a TV character named Daryl Dixon under Dixon Technologies and an
#    Australian Fortis apartment project under Fortis Healthcare.
# 5: says every holding is listed in India and that a global parent's own
#    news is not its subsidiary's. Version 4 caught the TV character and the
#    Australian Fortis but read all 11 Siemens AG headlines (InnoTrans,
#    FuelCell Energy, Samsung Foundry) as Siemens Ltd's: told to use no
#    outside knowledge, it had nothing to tell the two apart.
# 6: "supports" must concern what the claim names. On the labels version 5
#    read Thermax's 85% profit fall as support for "scaling green hydrogen",
#    TCS's chip-design services for "sovereign cloud" and Varun Beverages'
#    quarterly profit for "scaling dairy/juice products": 7 supports the
#    labels do not have, precision 0.79. Bumped before any live headline was
#    read at version 5 (that run timed out), so it costs no extra re-read.
# 7: a holding's own global group is about it. Version 5 put Siemens AG's and
#    Schneider Electric SE's news outside Siemens Ltd's and Schneider Electric
#    Infrastructure's theses; the owner's review of 24 Oct labelled six such
#    headlines (Samsung Foundry, ÖBB Railjet, Precision Innovations, FuelCell
#    Energy, AMD Helios, Cognite) as bearing on them. Group news is now judged
#    against the thesis like any headline and marked "group", so it is shown
#    as the group's and the group's partners never become the holding's.
#    "about" is false only for a namesake: a person, a character, an
#    unrelated firm that shares the name.
# 8: news of the company's own business or standing bears on its thesis.
#    The owner's review of 19 and 24 Oct labelled results, a credit rating,
#    brokerage calls, an exchange penalty, a promoter pledge and an
#    executive's exit as supporting or contradicting the thesis, where
#    version 2 had made them unrelated unless the thesis named the measure.
#    All 20 dev rows version 7 read wrongly were answered "unrelated".
#    Share-price moves, stock lists, a brokerage preferring a rival and
#    routine appointments stay unrelated, as the review kept them.
# 9: a brokerage's call bears on the thesis whichever way it goes. The owner,
#    on PR #275: a downgrade contradicts and an upgrade supports, even when
#    the headline leads with the share price it moved ("Dixon Tech gains
#    after JM Financial upgrades stock"). Version 8 called a target change
#    reported with a price move unrelated.
PROMPT_VERSION = "9"

STANCES = ("contradicts", "supports", "unrelated")

# Pairs per request and new pairs per run. The first run has the whole
# window unread (~320 pairs); later runs read only what is new.
BATCH_PAIRS = 30
MAX_NEW_PER_RUN = 300
MAX_WORKERS = 3
BATCH_PAUSE_S = 0.25
# Newest attributed headlines checked per holding. A holding in the news
# every day would otherwise take the run's whole budget.
MAX_PER_HOLDING = 15
CACHE_RETENTION_DAYS = 120

_BOILERPLATE = re.compile(r"auto-discovered via media radar", re.IGNORECASE)

_INSTRUCTIONS = """You check business news against an investor's reasons for owning a stock.

Each HOLDING below has a THESIS: why the investor owns it. Under it are
numbered headlines that mention the company. For each numbered headline return:

stance — exactly one of:
  contradicts  the headline reports a development that, if true, weakens the
               case for owning the company:
               - a specific claim in the THESIS no longer holds: an order,
                 programme, approval, plant or plan the thesis relies on is
                 lost, cancelled, delayed or cut; a competitor wins what the
                 thesis expects the company to win; a policy or subsidy the
                 thesis counts on is withdrawn, cut or reversed; the thing
                 the thesis states (debt-free, market leader, asset quality,
                 margins expanding, order book) is reported to be no longer
                 true;
               - or the company's own business or standing got worse: a
                 loss, a fall in profit or margins, results that missed
                 estimates or a preview expecting them to weaken, a
                 credit-rating downgrade, a brokerage downgrading the stock,
                 cutting its target or saying sell, a penalty from a
                 regulator or an exchange, a promoter pledging shares, a
                 senior executive resigning.
  supports     the headline reports a development that, if true, strengthens
               the case:
               - concrete progress on the very thing a specific claim in the
                 THESIS names: the same product, programme, plant, market or
                 measure;
               - or the company's own business or standing improved: revenue
                 or profit growth, a credit-rating upgrade, a brokerage
                 upgrading the stock, raising its target or recommending it
                 (a buy, a top pick, an expected outperformance), a court or
                 regulator ruling in its favour,
                 a new store, campaign or product of the business the thesis
                 describes, or a major deal or partnership of its own.
  unrelated    anything else, including: share-price moves on their own;
               lists of stocks and explainers that make no call on this
               company; a brokerage preferring a rival; routine appointments and filings; a small
               investment outside the business the thesis describes; and
               headlines about a different company or person with a similar
               name.
about   — false only if the headline is about a different company, person or
          thing that merely shares the name: a politician, a fictional
          character, an unrelated firm or place. Otherwise true, including a
          headline about the company among others and one about its own
          global group (below). A false "about" always goes with "unrelated".
group   — true if the headline is about the holding's own global group, its
          parent or a sister company abroad, rather than the company listed in
          India. Every HOLDING is listed in India, and some are the Indian arm
          of a global group that shares their name: Siemens Ltd (Siemens AG),
          Schneider Electric Infrastructure (Schneider Electric), Cummins
          India (Cummins Inc.), Oracle Financial Services (Oracle), Bata India
          (Bata). The group's own deals, acquisitions, products and operations
          abroad are group news: "about" true, "group" true. Group news bears
          on the holding, so judge its stance like any other headline: it
          supports or contradicts only when it bears on what a claim names.
          False when the headline names the Indian company itself or an
          Indian order, plant, customer or market, and for a holding with no
          global parent.
claim   — the words of the THESIS the headline bears on, copied EXACTLY and
          contiguously: for news of the company's own business or standing,
          the words that say what the business is. "" when unrelated.
because — the words of the HEADLINE that bear on the claim, copied EXACTLY and
          contiguously. "" when unrelated.

A falling share price is not evidence against a thesis, and a rising one is
not evidence for it: judge what the headline says happened to the business,
not how the stock moved. A brokerage's call is such news, whichever way it
goes, even when the headline leads with the share price it moved. The claim is the specific phrase the headline bears
on; quote the whole thesis only when it makes a single claim. Judge the
stance only from the thesis and the headline; do not use outside knowledge.
General knowledge of who a company is may be used for "about" and "group",
and for nothing else."""

_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "id": {"type": "INTEGER"},
            "stance": {"type": "STRING", "enum": list(STANCES)},
            "claim": {"type": "STRING"},
            "because": {"type": "STRING"},
            "about": {"type": "BOOLEAN"},
            "group": {"type": "BOOLEAN"},
        },
        "required": ["id", "stance", "claim", "because", "about", "group"],
    },
}


# ---------------------------------------------------------------------------
# A second reading of every challenge
# ---------------------------------------------------------------------------

# A challenge is the one reading that reaches the email as "thesis
# challenged", and on 9 Oct the lite model that reads in bulk raised one on
# "ARVIND: Record revenue, margin expansion, and major US acquisition drive
# strong Q1 FY27 growth", quoting the whole thesis against the whole
# headline. A rule cannot tell that from a real one: "Adani Green cuts Khavda
# renewable park target to 15 GW" is quoted just as whole. So a stronger model
# reads each challenge again with a narrower question, and only a challenge
# both readers make is shown as confirmed; one the second refuses is dropped.
# Challenges are rare (one live on 9 Oct), so this costs a few calls a run.
#
# Bump CHECK_VERSION when the question changes; earlier verdicts are re-asked.
# 2: a challenge from the company's own results, rating, penalties or
#    management (thesis prompt version 8) is a real one. Version 1 confirmed
#    results only against a claim that named the measure, and would have
#    dropped every such challenge the owner's review labelled.
# 3: a brokerage's downgrade, target cut or sell call is one too (thesis
#    prompt version 9), even when reported with the share-price fall it caused.
CHECK_VERSION = "3"
CHECK_BATCH = 10
MAX_CHECKS_PER_RUN = 40
# The second reader leaves out the lite models that made the first reading.
# Models built for other media are in no reader's chain
# (reader_runtime.NOT_FOR_TEXT).
CHECK_EXCLUDE = ("lite",)
# An answer with any other verdict is no answer: the check is asked again.
VERDICTS = ("contradicts", "does_not")

_CHECK_INSTRUCTIONS = """You check flags raised by another reader. For each item below, that reader
said the HEADLINE contradicts the quoted CLAIM from an investor's THESIS.
Confirm only real contradictions.

verdict — "contradicts" only if the headline reports that the case for
          owning the company got weaker:
          - something the claim depends on got worse: an order, programme,
            approval, plant or plan lost, cancelled, delayed or cut; a
            competitor winning what the claim expects the company to win; a
            policy or subsidy the claim counts on withdrawn, cut or
            reversed; or what the claim states (debt-free, market leader,
            margins expanding, order book) reported to be no longer true;
          - or the company's own business or standing got worse: a loss, a
            fall in profit or margins, results that missed estimates or a
            preview expecting them to weaken, a credit-rating downgrade, a
            brokerage downgrading the stock, cutting its target or saying
            sell, a penalty from a regulator or an exchange, a promoter
            pledging shares, a senior executive resigning.
          Otherwise "does_not".
          Good news never contradicts: record results, growth, expansion,
          margin gains, a new order, a deal, an acquisition or a brokerage's
          upgrade. A share-price move on its own is not evidence; a
          brokerage's downgrade is, even when reported with the fall it
          caused.
because — the words of the HEADLINE that show the contradiction, copied
          exactly and contiguously; "" when the verdict is "does_not".

Judge only from the thesis, the claim and the headline."""

_CHECK_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "id": {"type": "INTEGER"},
            "verdict": {"type": "STRING", "enum": list(VERDICTS)},
            "because": {"type": "STRING"},
        },
        "required": ["id", "verdict", "because"],
    },
}


def _check_prompt(batch: List[Tuple[int, Dict[str, Any], Dict[str, Any]]]) -> str:
    lines = []
    for i, pair, reading in batch:
        lines.append(
            f"\n{i}: HOLDING: {pair['name']} ({pair['ticker']}, listed in India)"
        )
        lines.append(f"   THESIS: {pair['thesis']}")
        lines.append(f"   CLAIM: {reading.get('claim', '')}")
        lines.append(f"   HEADLINE: {pair['headline']}")
    return (
        f"{_CHECK_INSTRUCTIONS}\n\nReturn a JSON array, one object per numbered "
        "item.\n" + "\n".join(lines)
    )


def checked(entry: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The entry's second-reading verdict, if one was made with this check."""
    check = (entry or {}).get("check")
    return check if (check or {}).get("v") == CHECK_VERSION else None


def apply_check(
    reading: Dict[str, Any], check: Optional[Dict[str, Any]]
) -> Dict[str, Any]:
    """A reading as served: a challenge confirmed, refused, or still waiting."""
    if reading.get("stance") != "contradicts":
        return reading
    if check is None:
        return {**reading, "confirmed": False}
    if check.get("verdict") == "contradicts":
        return {**reading, "confirmed": True}
    return {
        "stance": "unrelated",
        "claim": "",
        "because": "",
        "downgraded": "contradicts",
        "reason": "not confirmed by a second reading",
        **({"group": True} if reading.get("group") else {}),
    }


def check_verdict(raw: Dict[str, Any], headline: str) -> Tuple[str, str]:
    """``(verdict, quote)`` of a second reading. A "contradicts" must quote
    the headline verbatim, like the first reading; one that does not is a
    refusal, "does_not"."""
    verdict = raw.get("verdict")
    because = re.sub(r"\s+", " ", str(raw.get("because") or "")).strip(" .,;:")
    if verdict == "contradicts" and (
        not _norm(because) or _norm(because) not in _norm(headline)
    ):
        verdict = "does_not"
    return verdict, because if verdict == "contradicts" else ""


def check_challenges(
    items: List[Tuple[str, Dict[str, Any], Dict[str, Any]]],
    entries: Dict[str, Any],
    transport,
    today: str,
    status: Dict[str, Any],
    limit: Optional[int] = None,
) -> bool:
    """Ask the second reader about each ``(key, pair, reading)`` challenge.

    The verdict is stored on the cache entry beside the first reading, so a
    challenge is checked once and the check can be re-asked on its own when
    CHECK_VERSION changes. A "contradicts" verdict must quote the headline
    verbatim, like the first reading; one that does not is a refusal. Never
    raises: a challenge the check could not reach stays unconfirmed and is
    tried again next run. At most ``limit`` (MAX_CHECKS_PER_RUN) are asked.
    """
    from analysis.reader_runtime import ReaderUnavailable, run_batches

    changed = False
    todo = items[: MAX_CHECKS_PER_RUN if limit is None else limit]
    status["checks_pending"] = len(items) - len(todo)
    chunks = [
        todo[start : start + CHECK_BATCH] for start in range(0, len(todo), CHECK_BATCH)
    ]
    concurrent = bool(getattr(transport, "concurrent", False))
    try:
        for chunk, text in run_batches(
            chunks,
            lambda c: transport(
                _check_prompt([(i, p, r) for i, (_, p, r) in enumerate(c)])
            ),
            max_workers=2,
            pause_s=BATCH_PAUSE_S,
            concurrent=concurrent,
            sleep=time.sleep,
        ):
            try:
                answers = json.loads(text)
            except ValueError:
                status["checks_pending"] += len(chunk)
                continue
            if not isinstance(answers, list):
                status["checks_pending"] += len(chunk)
                continue
            by_id = {a.get("id"): a for a in answers if isinstance(a, dict)}
            for i, (key, pair, _reading) in enumerate(chunk):
                raw = by_id.get(i)
                if raw is None or raw.get("verdict") not in VERDICTS:
                    status["checks_pending"] += 1
                    continue
                verdict, because = check_verdict(raw, pair["headline"])
                entries[key]["check"] = {
                    "v": CHECK_VERSION,
                    "verdict": verdict,
                    "because": because,
                    "date": today,
                    **(
                        {"model": transport.model}
                        if getattr(transport, "model", None)
                        else {}
                    ),
                }
                status["confirmed" if verdict == "contradicts" else "refused"] += 1
                changed = True
    except ReaderUnavailable as e:
        status["checks_skipped"] = str(e)
        status["checks_pending"] = sum(
            1 for key, _, _ in items if checked(entries.get(key)) is None
        )
    return changed


def has_thesis(catalyst: Any) -> bool:
    """A written thesis, as opposed to the rotation engine's placeholder."""
    text = str(catalyst or "").strip()
    return bool(text) and not _BOILERPLATE.search(text)


def pair_key(ticker: str, thesis: str, headline: str) -> str:
    """Cache key for one reading. The thesis is part of it, so rewriting a
    thesis re-reads its news against the new words."""
    norm = "|".join(
        re.sub(r"\s+", " ", str(x or "").strip().lower())
        for x in (ticker, thesis, headline)
    )
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16]


def _norm(text: str) -> str:
    """Lower-case, straight quotes and dashes, single spaces, no end
    punctuation — so a faithful quote is not refused over typography."""
    s = str(text or "").lower()
    s = s.translate(str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'}))
    s = re.sub(r"[–—]", "-", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip(" .,;:'\"")


def ground(headline: str, thesis: str, raw: Dict[str, Any]) -> Dict[str, Any]:
    """Keep a stance only when both quotes are verbatim.

    A stance whose ``because`` is not in the headline, or whose ``claim`` is
    not in the thesis, is the model reasoning rather than reading, and is
    downgraded to "unrelated" — the weakest answer. ``downgraded`` records
    what it said and ``reason`` which quote failed, so the eval can tell
    grounding failures from judgement.
    """
    stance = raw.get("stance")
    if stance not in STANCES:
        stance = "unrelated"
    # The holding's own global group: judged like any headline and marked,
    # so it is shown as the group's (summarise). A reading that also says
    # "not about" is taken at the more specific word, the one version 7
    # added for exactly that news.
    group = {"group": True} if raw.get("group") is True else {}
    # A headline about somebody else cannot bear on this thesis. Recorded
    # only when the model says so; absent means "about this company".
    if raw.get("about") is False and not group:
        return {"stance": "unrelated", "claim": "", "because": "", "about": False}
    claim = re.sub(r"\s+", " ", str(raw.get("claim") or "")).strip(" .,;:")
    because = re.sub(r"\s+", " ", str(raw.get("because") or "")).strip(" .,;:")
    out: Dict[str, Any] = {"stance": stance, "claim": "", "because": "", **group}
    if stance == "unrelated":
        return out
    if not _norm(claim) or not _norm(because):
        reason = "no quote given"
    elif _norm(claim) not in _norm(thesis):
        reason = "claim not in the thesis"
    elif _norm(because) not in _norm(headline):
        reason = "quote not in the headline"
    else:
        out.update(claim=claim, because=because)
        return out
    return {
        "stance": "unrelated",
        "claim": "",
        "because": "",
        "downgraded": stance,
        # Why, so a refused answer can be told from a wrong one.
        "reason": reason,
        **group,
    }


def thesis_pairs(
    watchlist: Dict[str, Any], coverage: Dict[str, List[Dict[str, Any]]]
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """``(pairs, no_thesis)``: the headlines to check, and the holdings skipped.

    A pair is one counted coverage item for a holding with a written thesis,
    minus routine disclosure (analysis/headline_text.classify), newest first
    and at most MAX_PER_HOLDING per holding.
    """
    from analysis.event_evidence import article_date
    from analysis.headline_text import classify

    pairs: List[Dict[str, Any]] = []
    no_thesis: List[str] = []
    for sector, stocks in (watchlist or {}).items():
        if sector == "macro_indicators":
            continue
        for stock in stocks or []:
            if not isinstance(stock, dict) or not stock.get("ticker"):
                continue
            ticker = str(stock["ticker"]).upper()
            thesis = str(stock.get("catalyst") or "").strip()
            if not has_thesis(thesis):
                no_thesis.append(ticker)
                continue
            items = [
                i
                for i in (coverage or {}).get(ticker) or []
                if isinstance(i, dict)
                and i.get("status") == "counted"
                and i.get("headline")
                and classify(i["headline"]) != "routine"
            ]
            items.sort(key=lambda i: article_date(i.get("date")) or "", reverse=True)
            for item in items[:MAX_PER_HOLDING]:
                # The article's own address where a publisher's feed carried
                # the story, and its summary: the brokerage reasons reader
                # (analysis/brokerage_reasons.py) reads them.
                link = item.get("article_url") or item.get("source_url")
                pairs.append(
                    {
                        "ticker": ticker,
                        "name": stock.get("name") or ticker,
                        "sector": sector,
                        "thesis": thesis,
                        "headline": item["headline"],
                        "date": article_date(item.get("date")) or "",
                        **({"link": link} if link else {}),
                        **(
                            {"source": item["source_label"]}
                            if item.get("source_label")
                            else {}
                        ),
                        **{
                            k: item[k]
                            for k in ("summary", "article_url")
                            if item.get(k)
                        },
                    }
                )
    return pairs, sorted(set(no_thesis))


def _prompt(batch: List[Tuple[int, Dict[str, Any]]]) -> str:
    lines, current = [], None
    for i, pair in batch:
        # A new heading for a new holding, or for the same holding's other
        # thesis (labels written before it changed), so that no headline is
        # read against a thesis that is not its own.
        if (pair["ticker"], pair["thesis"]) != current:
            current = pair["ticker"], pair["thesis"]
            lines.append(
                f"\nHOLDING: {pair['name']} ({pair['ticker']}, listed in India)"
            )
            lines.append(f"THESIS: {pair['thesis']}")
        lines.append(f"  {i}: {pair['headline']}")
    return (
        f"{_INSTRUCTIONS}\n\nReturn a JSON array, one object per numbered "
        f"headline.\n" + "\n".join(lines)
    )


def _fetch_article(url: str) -> Tuple[str, str, List[str]]:
    from providers.publisher_feeds import fetch_article

    return fetch_article(url)


def _no_article(url: str) -> Tuple[str, str, List[str]]:
    """A caller with its own readers (a test, cache-only scoring) asks no
    publisher for anything."""
    return "waiting", "no article reader given", []


def _reasons_due(
    readings: Dict[str, Dict[str, Any]],
    entries: Dict[str, Any],
    pair_of: Dict[str, Dict[str, Any]],
) -> Tuple[List[Tuple[str, Dict[str, Any]]], int]:
    """``(due, kept)``: the supports and challenges that may be a brokerage's
    call and are still to be read for its reasons, and how many have been."""
    from analysis import brokerage_reasons as reasons

    due, kept = [], 0
    for key, reading in readings.items():
        pair = pair_of.get(key)
        if pair is None or key not in entries or not reasons.wanted(pair, reading):
            continue
        if reasons.record_of(entries[key]) is None:
            due.append((key, pair))
        else:
            kept += 1
    return due, kept


def _with_calls(
    readings: Dict[str, Dict[str, Any]],
    entries: Dict[str, Any],
    pair_of: Dict[str, Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    """Readings as served: a support or challenge that is a brokerage's call
    carries the brokerage's reasons as ``call``. A copy, so the cache's own
    reading is never written to."""
    from analysis import brokerage_reasons as reasons

    out = {}
    for key, reading in readings.items():
        pair = pair_of.get(key)
        call = (
            reasons.served(entries.get(key))
            if pair is not None and reasons.wanted(pair, reading)
            else None
        )
        out[key] = {**reading, "call": call} if call else reading
    return out


def read_pairs(
    pairs: List[Dict[str, Any]],
    transport=None,
    cache_path: str = CACHE_PATH,
    max_new: int = MAX_NEW_PER_RUN,
    today: str = "",
    check_transport=None,
    max_checks: Optional[int] = None,
    reasons_transport=None,
    fetch_article=None,
    max_reasons: Optional[int] = None,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """Readings keyed by pair_key — cached ones free, new ones fetched.

    Same contract as llm_reader.read_headlines: never raises, skips cleanly
    without a key or on an API failure, and says why in ``status``.

    Every challenge is then read a second time (check_challenges) and served
    through apply_check: confirmed, dropped, or marked unconfirmed until the
    second reading can be made. ``check_transport`` is that reader's; the
    default chain leaves out the lite models. ``max_checks`` caps the second
    readings as ``max_new`` caps the first (MAX_CHECKS_PER_RUN by default).

    A support or challenge that is a brokerage's call is read once more for
    the brokerage's reasons (analysis/brokerage_reasons.py), served as the
    reading's ``call``. ``reasons_transport`` is that reader's,
    ``fetch_article`` how it asks for an article (by default
    providers.publisher_feeds.fetch_article), and ``max_reasons`` caps it.
    """
    from analysis.llm_reader import load_cache, save_cache
    from analysis.reader_runtime import (
        ReaderUnavailable,
        default_transport,
        run_batches,
    )

    today = today or datetime.date.today().isoformat()
    status = {
        "cached": 0,
        "read": 0,
        "pending": 0,
        "skipped": "",
        "confirmed": 0,
        "refused": 0,
        "checks_pending": 0,
        "checks_skipped": "",
        "reasons_read": 0,
        "reasons_cached": 0,
        "reasons_pending": 0,
        "reasons_skipped": "",
        "articles": 0,
        "articles_refused": 0,
    }
    readings: Dict[str, Dict[str, Any]] = {}
    entries = load_cache(cache_path)
    if entries is None:
        status["skipped"] = "cache unreadable"
        return readings, status

    todo, seen = [], set()
    pair_of: Dict[str, Dict[str, Any]] = {}
    for pair in pairs or []:
        key = pair_key(pair["ticker"], pair["thesis"], pair["headline"])
        if key in seen:
            continue
        seen.add(key)
        pair_of[key] = pair
        entry = entries.get(key)
        if entry and entry.get("v") == PROMPT_VERSION:
            readings[key] = entry["reading"]
            entry["seen"] = today
            status["cached"] += 1
        else:
            todo.append((key, pair))

    # The real second reader only goes with the real first one: a caller that
    # passes its own transport (a test, cache-only scoring) gets no API call.
    real = transport is None
    if transport is None:
        transport, detail = default_transport(
            _SCHEMA, reader="thesis", tier="fast", thinking="minimal"
        )
        if transport is None:
            status["skipped"] = detail
            status["pending"] = len(todo)
            # Cached readings still go out through their stored checks: a
            # challenge the second reader dropped must not return on a day
            # without a key. So do the brokerages' reasons already read.
            served = {
                key: apply_check(reading, checked(entries.get(key)))
                for key, reading in readings.items()
            }
            due, status["reasons_cached"] = _reasons_due(served, entries, pair_of)
            if due:
                status["reasons_skipped"] = detail
                status["reasons_pending"] = len(due)
            return _with_calls(served, entries, pair_of), status

    changed = False
    batch_todo = todo[:max_new]
    status["pending"] = len(todo) - len(batch_todo)
    chunks = [
        batch_todo[start : start + BATCH_PAIRS]
        for start in range(0, len(batch_todo), BATCH_PAIRS)
    ]
    concurrent = bool(getattr(transport, "concurrent", False))
    try:
        for chunk, text in run_batches(
            chunks,
            lambda c: transport(_prompt([(i, p) for i, (_, p) in enumerate(c)])),
            max_workers=MAX_WORKERS,
            pause_s=BATCH_PAUSE_S,
            concurrent=concurrent,
            sleep=time.sleep,
        ):
            try:
                answers = json.loads(text)
            except ValueError:
                log.warning("Thesis check: a batch returned unparseable JSON.")
                status["pending"] += len(chunk)
                continue
            if not isinstance(answers, list):
                log.warning("Thesis check: a batch returned non-list JSON.")
                status["pending"] += len(chunk)
                continue
            by_id = {a.get("id"): a for a in answers if isinstance(a, dict)}
            for i, (key, pair) in enumerate(chunk):
                raw = by_id.get(i)
                if raw is None:
                    status["pending"] += 1
                    continue
                reading = ground(pair["headline"], pair["thesis"], raw)
                readings[key] = reading
                served_by = getattr(transport, "model", None)
                entries[key] = {
                    "v": PROMPT_VERSION,
                    "ticker": pair["ticker"],
                    "headline": pair["headline"][:200],
                    "reading": reading,
                    "seen": today,
                    **({"model": served_by} if served_by else {}),
                }
                status["read"] += 1
                changed = True
    except ReaderUnavailable as e:
        status["skipped"] = str(e)
        status["pending"] = len(todo) - status["read"]
    if getattr(transport, "model", None):
        status["model"] = transport.model

    # The second reading of every challenge not yet checked.
    challenges = [
        (key, pair_of[key], reading)
        for key, reading in readings.items()
        if reading.get("stance") == "contradicts"
        and key in entries
        and checked(entries[key]) is None
    ]
    if challenges:
        if check_transport is None:
            if real:
                check_transport, detail = default_transport(
                    _CHECK_SCHEMA,
                    exclude=CHECK_EXCLUDE,
                    reader="check",
                    tier="balanced",
                    thinking="low",
                )
            else:
                detail = "no second reader given"
            if check_transport is None:
                status["checks_skipped"] = detail
                status["checks_pending"] = len(challenges)
        if check_transport is not None:
            changed |= check_challenges(
                challenges, entries, check_transport, today, status, max_checks
            )
    readings = {
        key: apply_check(reading, checked(entries.get(key)))
        for key, reading in readings.items()
    }

    # The brokerage's reasons for each call read as support or challenge.
    from analysis import brokerage_reasons as reasons

    calls, status["reasons_cached"] = _reasons_due(readings, entries, pair_of)
    if calls:
        if reasons_transport is None:
            if real:
                reasons_transport, detail = default_transport(
                    reasons._SCHEMA,
                    reader="reasons",
                    tier="fast",
                    thinking="minimal",
                )
            else:
                detail = "no reasons reader given"
            if reasons_transport is None:
                status["reasons_skipped"] = detail
                status["reasons_pending"] = len(calls)
        if reasons_transport is not None:
            if fetch_article is None:
                fetch_article = _fetch_article if real else _no_article
            changed |= reasons.read_reasons(
                calls,
                entries,
                reasons_transport,
                today,
                status,
                fetch_article,
                max_reasons,
            )
    readings = _with_calls(readings, entries, pair_of)

    cutoff = (
        datetime.date.fromisoformat(today)
        - datetime.timedelta(days=CACHE_RETENTION_DAYS)
    ).isoformat()
    stale = [k for k, v in entries.items() if str(v.get("seen", "")) < cutoff]
    for k in stale:
        del entries[k]
    if changed or stale or status["cached"]:
        save_cache(entries, cache_path, PROMPT_VERSION)
    return readings, status


def summarise(
    pairs: List[Dict[str, Any]],
    readings: Dict[str, Dict[str, Any]],
    no_thesis: List[str] = (),
) -> Dict[str, Any]:
    """Per-holding results for the payload, email and dashboard.

    ``{"holdings": {ticker: {...}}, "no_thesis": [...], "challenged": n}``.
    Each holding lists the headlines that challenge or support its thesis,
    with both quotes, and how many of its headlines were read. A holding
    with nothing read is still listed, so "no challenge" and "not checked"
    stay different statements.
    """
    holdings: Dict[str, Dict[str, Any]] = {}
    for pair in pairs or []:
        row = holdings.setdefault(
            pair["ticker"],
            {
                "ticker": pair["ticker"],
                "name": pair["name"],
                "sector": pair["sector"],
                "thesis": pair["thesis"],
                "challenged": [],
                "supported": [],
                "read": 0,
                "unread": 0,
            },
        )
        reading = readings.get(
            pair_key(pair["ticker"], pair["thesis"], pair["headline"])
        )
        if reading is None:
            row["unread"] += 1
            continue
        row["read"] += 1
        if reading.get("about") is False:
            row.setdefault("not_about", []).append(pair["headline"])
            continue
        if reading.get("group"):
            row.setdefault("group_news", []).append(pair["headline"])
        if reading["stance"] == "unrelated":
            continue
        item = {
            "headline": pair["headline"],
            "claim": reading["claim"],
            "because": reading["because"],
            "date": pair.get("date") or "",
            **({"link": pair["link"]} if pair.get("link") else {}),
            **({"source": pair["source"]} if pair.get("source") else {}),
            **({"group": True} if reading.get("group") else {}),
            # The brokerage's reasons, where the headline is its call.
            **({"call": reading["call"]} if reading.get("call") else {}),
            "reader": "llm",
            **(
                {"confirmed": bool(reading.get("confirmed"))}
                if reading["stance"] == "contradicts"
                else {}
            ),
        }
        key = "challenged" if reading["stance"] == "contradicts" else "supported"
        row[key].append(item)
    for row in holdings.values():
        for key in ("challenged", "supported"):
            row[key].sort(key=lambda i: i["date"], reverse=True)
    return {
        "holdings": holdings,
        "no_thesis": list(no_thesis),
        "challenged": sum(1 for r in holdings.values() if r["challenged"]),
    }


def annotate_health(health: Dict[str, Any], result: Dict[str, Any]) -> int:
    """Put the number of challenging headlines on each thesis_health row.

    A count beside the status, never a change to it. Returns how many rows
    were annotated.
    """
    n = 0
    for ticker, row in (result or {}).get("holdings", {}).items():
        target = (health or {}).get(ticker)
        if target is not None and row.get("challenged"):
            target["challenges"] = len(row["challenged"])
            n += 1
    return n


def _headlines_read_as(
    flagged, row_key: str, check: Optional[Dict[str, Any]], cache_path: str
) -> Set[Tuple[str, str]]:
    """``(TICKER, headline)`` pairs whose reading ``flagged`` picks out.

    Collected from this run's result when given, and from every reading still
    in the cache, so a step that runs before today's check (the partner
    proposals) still knows what earlier runs found. Headlines are lower-cased
    and single-spaced; the cache keeps the first 200 characters of each, so
    compare by prefix.
    """
    from analysis.llm_reader import load_cache

    def key(headline: str) -> str:
        return re.sub(r"\s+", " ", str(headline or "").strip().lower())

    pairs: Set[Tuple[str, str]] = set()
    for entry in (load_cache(cache_path) or {}).values():
        if flagged(entry.get("reading") or {}):
            if entry.get("ticker") and entry.get("headline"):
                pairs.add((str(entry["ticker"]).upper(), key(entry["headline"])))
    for ticker, row in ((check or {}).get("holdings") or {}).items():
        for headline in (row or {}).get(row_key) or []:
            pairs.add((str(ticker).upper(), key(headline)))
    return pairs


def namesake_headlines(
    check: Optional[Dict[str, Any]] = None, cache_path: str = CACHE_PATH
) -> Set[Tuple[str, str]]:
    """``(TICKER, headline)`` pairs read as being about somebody else.

    "The Walking Dead: Daryl Dixon" is a television series, not Dixon
    Technologies, and every rule in the pipeline attributes it to DIXON
    because the name matches. This check is the one place that reads it as a
    namesake.
    """
    return _headlines_read_as(
        lambda r: r.get("about") is False, "not_about", check, cache_path
    )


def group_headlines(
    check: Optional[Dict[str, Any]] = None, cache_path: str = CACHE_PATH
) -> Set[Tuple[str, str]]:
    """``(TICKER, headline)`` pairs read as the holding's global group's news.

    "Siemens and FuelCell Energy Partner on Scalable Fuel Cells" is Siemens
    AG's. Since version 7 it may bear on Siemens Ltd's thesis, but the deal
    is still the group's: the partner proposals leave it out, as they leave
    out namesakes (Siemens AG's partners are not Siemens Ltd's), and the
    Companies view marks it as the group's news.
    """
    return _headlines_read_as(
        lambda r: r.get("group") is True, "group_news", check, cache_path
    )


def run_thesis_check(
    watchlist: Dict[str, Any], coverage: Dict[str, List[Dict[str, Any]]]
) -> Dict[str, Any]:
    """The whole pass, for main.py. Never raises."""
    try:
        pairs, no_thesis = thesis_pairs(watchlist, coverage)
        readings, status = read_pairs(pairs)
        result = summarise(pairs, readings, no_thesis)
        result["status"] = status
        log.info(
            f"Thesis check: {len(pairs)} headline(s) for "
            f"{len(result['holdings'])} holding(s) with a written thesis — "
            f"{status['read']} read, {status['cached']} cached, "
            f"{status['pending']} pending"
            + (f" ({status['skipped']})" if status["skipped"] else "")
            + f"; {result['challenged']} holding(s) challenged; "
            f"{len(no_thesis)} holding(s) have no written thesis. "
            f"Second reading of challenges: {status['confirmed']} confirmed, "
            f"{status['refused']} dropped, {status['checks_pending']} waiting"
            + (f" ({status['checks_skipped']})" if status["checks_skipped"] else "")
            + ". Brokerages' reasons: "
            f"{status['reasons_read']} call(s) read, {status['reasons_cached']} "
            f"cached, {status['reasons_pending']} waiting"
            + (f" ({status['reasons_skipped']})" if status["reasons_skipped"] else "")
            + f"; {status['articles']} article(s) read, "
            f"{status['articles_refused']} refused or failed."
        )
        return result
    except Exception as e:  # noqa: BLE001 - an enrichment must never break a run
        log.warning(f"Thesis check failed safely: {e!r}")
        return {"holdings": {}, "no_thesis": [], "challenged": 0}
