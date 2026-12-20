import os
import re
import datetime
import html as html_lib
import smtplib
import urllib.parse
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from logger import log
from config import SECTOR_METADATA, DASHBOARD_URL
from analysis.thesis import thesis_health_sorted
from emails.summary import (
    build_summary,
    build_subject,
    build_preheader,
    build_plain_text,
    _sector_label,
)
from emails.sections import (
    build_watchlist_changes_html,
    build_valuation_extremes_html,
    build_data_quality_html,
    build_read_through_html,
    build_early_moat_html,
    build_cut_bait_review_html,
    build_policy_outcomes_html,
    build_cta_html,
    with_fragment,
    LANDING_FRAGMENT,
    MAX_CHANGES,
    MAX_EXTREMES,
)

_SEVERITY_BADGE = {
    "Critical": ("#7f1d1d", "#fca5a5"),
    "High": ("#7c2d12", "#fdba74"),
    "Medium": ("#374151", "#cbd5e1"),
    "Low": ("#1f2937", "#9ca3af"),
}


# Gmail clips messages over ~102 KB. The email renders at full richness
# first; if the result exceeds the budget (news-heavy day, growing research
# sections), it re-renders once with the compact caps — guaranteed delivery
# beats marginal extra rows.
_SIZE_BUDGET_BYTES = 95_000

_CAPS_NORMAL = {
    # Holding cards in "Your Holdings", and rows per source feed in the
    # appendix the per-company view replaced as the main read.
    "companies": 5,
    "feed": 3,
    # Four, not six, since "Your Holdings" carries the company news the
    # sector blocks used to be the only place for; six no longer fit the
    # Gmail budget at full detail.
    "sectors": 4,
    "summary_sectors": 28,
    "stocks": 3,
    "news": 3,
    "warnings": 12,
    "lists": 5,
    "research": 6,
    "curve": 14,
    "emerging": 8,
    "caution": 8,
    "changes": 6,
    "extremes": 5,
    # Limit breaches listed in the Portfolio section.
    "portfolio": 5,
    # Rows in each list of the Calendar section.
    "calendar": 8,
}
_CAPS_COMPACT = {
    # Holding cards in "Your Holdings", and rows per source feed in the
    # appendix the per-company view replaced as the main read.
    "companies": 4,
    "feed": 2,
    "sectors": 3,
    "summary_sectors": 10,
    "stocks": 2,
    "news": 1,
    "warnings": 8,
    "lists": 3,
    "research": 4,
    "curve": 10,
    "emerging": 5,
    "caution": 5,
    "changes": 4,
    "extremes": 3,
    "portfolio": 3,
    "calendar": 5,
}
# The floor. One holding per sector with the overflow link doing the rest —
# enough to say what moved, and small enough that sector growth cannot push
# the briefing past the clip limit.
_CAPS_MINIMAL = {
    # Holding cards in "Your Holdings", and rows per source feed in the
    # appendix the per-company view replaced as the main read.
    "companies": 3,
    "feed": 1,
    "sectors": 2,
    "summary_sectors": 4,
    "stocks": 1,
    "news": 1,
    "warnings": 6,
    "lists": 2,
    "research": 3,
    "curve": 6,
    "emerging": 3,
    "caution": 3,
    "changes": 3,
    "extremes": 2,
    "portfolio": 2,
    "calendar": 3,
}

# Full detail with a little less of what repeats. Going straight from full
# to compact threw away ~16 KB to recover a 1.3 KB overrun (2026-10-06: full
# was 96.3 KB against 95 KB, compact 79.6 KB), so a day that only just
# misses keeps nearly everything; compact is for days that miss by a lot.
_CAPS_TRIMMED = {
    **_CAPS_NORMAL,
    "companies": 4,
    "sectors": 3,
    "summary_sectors": 18,
    "warnings": 10,
    "lists": 4,
    "research": 5,
    "portfolio": 4,
    "calendar": 6,
}

_CAP_LADDER = (
    ("full", _CAPS_NORMAL),
    ("trimmed", _CAPS_TRIMMED),
    ("compact", _CAPS_COMPACT),
    ("minimal", _CAPS_MINIMAL),
)

# An inline style used on at least this many elements moves into the
# stylesheet as a class. Each one is written out in full on every element
# that carries it: on 22 Oct 2026 style attributes were 26 KB of a 104.6 KB
# email, and the full caps had not fitted the budget on any day since at
# least 15 Oct.
_HOIST_MIN_USES = 3
# Gmail ignores a <style> block over 16 KB (8,192 characters by some
# reports), and every hoisted style would go with it.
_STYLE_BUDGET_BYTES = 8_000
_CONTAINER_TAG = '<div class="container">'

_TAG_RE = re.compile(
    r"<([a-zA-Z][\w-]*)"
    r"((?:\s+[^\s=<>\"'/]+(?:\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s\"'=<>`]+))?)*)"
    r"(\s*/?)>"
)
_ATTR_RE = re.compile(
    r"\s+([^\s=<>\"'/]+)(?:\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s\"'=<>`]+))?"
)


def _declarations(style):
    """An inline style as ``prop:value;...``, its spacing dropped; None for
    one that must stay inline: ``!important`` there outranks stylesheet
    rules that a class could not, and a ``;`` inside quotes or ``url()``
    would be split as if it ended a declaration."""
    if "!important" in style or "url(" in style or re.search(r"['\"][^'\"]*;", style):
        return None
    out = []
    for part in style.split(";"):
        prop, sep, value = part.partition(":")
        prop, value = prop.strip().lower(), " ".join(value.split())
        if sep and prop and value:
            out.append(f"{prop}:{value}")
    return ";".join(out) or None


def _minify_css(css):
    return re.sub(r"\s*([{};:,])\s*", r"\1", css).replace(";}", "}").strip()


def _hoist_inline_styles(html):
    """The document with its commonest inline styles moved into classes.

    Each becomes a rule under ``.container``, after the stylesheet's own, so
    it outranks those as the inline style did: (0,2,0) against at most
    (0,2,0), and later. A stylesheet rule marked ``!important`` still wins,
    as it did over the inline style. Only elements inside the container are
    touched. Checked in Chromium on the emails of 15 to 22 Oct 2026, at full
    and compact caps: every computed property and box of every element
    unchanged, at 1024 and 375 px.
    """
    style_open, style_close = html.find("<style>"), html.find("</style>")
    start = html.find(_CONTAINER_TAG)
    if style_open < 0 or style_close < style_open or start < style_close:
        return html
    css = _minify_css(html[style_open + len("<style>") : style_close])
    body_start = start + len(_CONTAINER_TAG)
    body = html[body_start:]

    uses, attr_bytes = {}, {}
    for match in _TAG_RE.finditer(body):
        for attr in _ATTR_RE.finditer(match.group(2)):
            if attr.group(1).lower() == "style" and attr.group(2):
                key = _declarations(attr.group(2)[1:-1])
                if key:
                    uses[key] = uses.get(key, 0) + 1
                    attr_bytes[key] = len(attr.group(0))

    # Bytes saved, net of the rule: the attribute gives way to a class of
    # about ten bytes on each element.
    def net(key):
        return uses[key] * (attr_bytes[key] - 10) - (len(key) + 18)

    room = _STYLE_BUDGET_BYTES - len(css)
    names, rules = {}, []
    for key in sorted(
        (k for k in uses if uses[k] >= _HOIST_MIN_USES and net(k) > 0),
        key=lambda k: (-net(k), k),
    ):
        rule = f".container .s{len(names)}{{{key}}}"
        if len(rule) > room:
            continue
        room -= len(rule)
        names[key] = f"s{len(names)}"
        rules.append(rule)

    def rewrite(match):
        attrs = list(_ATTR_RE.finditer(match.group(2)))
        hoisted = None
        for attr in attrs:
            if attr.group(1).lower() == "style" and attr.group(2):
                hoisted = names.get(_declarations(attr.group(2)[1:-1]) or "")
        if hoisted is None:
            return match.group(0)
        out, classed = [], False
        for attr in attrs:
            name, value = attr.group(1).lower(), attr.group(2)
            if name == "style":
                continue
            if name == "class" and value and value[0] in "\"'":
                out.append(f" class={value[0]}{value[1:-1]} {hoisted}{value[0]}")
                classed = True
            else:
                out.append(attr.group(0))
        if not classed:
            out.append(f' class="{hoisted}"')
        return f"<{match.group(1)}{''.join(out)}{match.group(3)}>"

    if not names:
        body_out = body
    else:
        body_out = _TAG_RE.sub(rewrite, body)
    return (
        html[:style_open]
        + "<style>"
        + css
        + "".join(rules)
        + html[style_close:body_start]
        + body_out
    )


def _safe_href(url, fallback=""):
    """Permit only safe http(s) or internal fragment href values."""
    raw = html_lib.unescape(str(url or "").strip())
    if not raw:
        return fallback
    if raw.lower().startswith(("http://", "https://", "#")):
        return html_lib.escape(raw, quote=True)
    return fallback


def coverage_link(ticker, count, dashboard_url=None):
    """ "Coverage (n)" as a deep link to that holding's company page.

    The email cannot hold the article list — it is already at the size floor —
    but it can hand the reader the exact place the list lives, so a headline
    they want to check is one click rather than a search away.
    """
    base = _safe_href(dashboard_url or DASHBOARD_URL, fallback="#")
    raw_ticker = html_lib.unescape(str(ticker or "").upper())
    ticker = html_lib.escape(raw_ticker, quote=True)
    if not ticker:
        return ""
    return (
        f'<a href="{base}#/company?focus={ticker}" target="_blank" '
        f'style="color:#60a5fa;text-decoration:underline;font-size:11px;">'
        f"Coverage ({int(count or 0)})</a>"
    )


def sector_link(
    sector,
    text_html,
    dashboard_url=None,
    style="color:#e2e8f0;text-decoration:underline;",
):
    """Deep link a sector name to its companies & beneficiary-headlines view."""
    base = _safe_href(dashboard_url or DASHBOARD_URL, fallback="#")
    raw_sector = html_lib.unescape(str(sector or "").strip())
    if not raw_sector or raw_sector == "macro_indicators":
        return text_html
    slug = urllib.parse.quote(raw_sector, safe="")
    return (
        f'<a href="{base}#/companies?sector={slug}" target="_blank" '
        f'style="{style}">{text_html}</a>'
    )


# Review prompts, mirroring app.js. Research tooling: "verify", "confirm",
# "re-check" — never "buy" or "sell".
_REVIEW_NOTE = {
    "Margin Compression": "check input-cost exposure and one-off items",
    "Revenue Contraction": "confirm against the filed result before treating as a trend",
    "Promoter Exit": "verify the shareholding pattern and any pledge disclosure",
    "Promoter Selling": "verify the shareholding pattern and any pledge disclosure",
    "FII Outflow": "check whether the move is index-driven rather than company-specific",
    "FII Selling": "check whether the move is index-driven rather than company-specific",
    "High Leverage": "review the debt schedule and interest cover",
    "Liquidity Stress": "review working-capital cycle and near-term maturities",
    "Valuation Stretch": "re-check the peer set before calling the multiple expensive",
    "Market Share": "confirm the peer group is the right comparison set",
    "Competitive Threat": "verify the competitor claim against a primary source",
    "Policy Catalyst": "confirm scheme eligibility before assuming impact",
    "Institutional Accumulation": "check whether the flow is index-driven",
    "Institutional Buying": "check whether the flow is index-driven",
    "Supply Stress (Forward)": "leading indicator only — not yet in reported margins",
}

_STATE_BADGE = {
    "new": ("#0c2a4d", "#60a5fa", "new"),
    "escalated": ("#4a2a0c", "#fdba74", "escalated"),
}


def _alert_card(w, coverage_counts):
    """One stacked alert card.

    Direction and severity are independent badges. An institutional outflow is
    a Critical *risk*, and rendering severity alone would let it sit in a list
    a reader scans for opportunities.
    """
    sev = w.get("severity", "Low")
    bg, fg = _SEVERITY_BADGE.get(sev, _SEVERITY_BADGE["Low"])
    is_risk = w.get("direction") == "risk"
    dir_bg, dir_fg = ("#7f1d1d", "#fca5a5") if is_risk else ("#064e3b", "#6ee7b7")
    dir_label = "RISK" if is_risk else "OPPORTUNITY"

    state = _STATE_BADGE.get(w.get("status") or "")
    state_html = (
        f"<span class='badge' style='background-color:{state[0]};color:{state[1]};'>"
        f"{state[2]}</span>"
        if state
        else ""
    )
    ticker = w.get("ticker", "")
    cov = coverage_link(ticker, (coverage_counts or {}).get(str(ticker).upper(), 0))
    review = _REVIEW_NOTE.get(w.get("category"))

    return (
        "<div style='padding:12px 0;border-bottom:1px solid #1f2937;'>"
        f"<div style='font-size:14px;font-weight:600;color:#e2e8f0;'>{ticker} "
        f"<span style='font-weight:400;color:#94a3b8;font-size:12px;'>"
        f"{w.get('name', '')}</span></div>"
        f"<div style='margin:5px 0;'>"
        f"<span class='badge' style='background-color:{dir_bg};color:{dir_fg};'>{dir_label}</span> "
        f"<span class='badge' style='background-color:{bg};color:{fg};'>{sev}</span> "
        f"{state_html} "
        f"<span style='font-size:11px;color:#94a3b8;'>{w.get('category', '')}</span></div>"
        f"<div style='font-size:12.5px;color:#cbd5e1;line-height:1.5;'>{w.get('signal', '')}</div>"
        f"<div style='font-size:10.5px;color:#6b7280;margin-top:4px;'>"
        f"{html_lib.escape(html_lib.unescape(str(w.get('confidence') or 'M')), quote=True)} confidence"
        f" &middot; {html_lib.escape(html_lib.unescape(str(w.get('evidence_source') or 'mixed')), quote=True)}"
        f"{' &middot; review: ' + html_lib.escape(review, quote=True) if review else ''}"
        f"{' &middot; ' + cov if cov else ''}</div>"
        "</div>"
    )


def _feed_rows(items, field, watchlist, holdings_only=False):
    """A news feed as the email should show it.

    - Routine disclosure and market commentary are dropped (rules in
      analysis/headline_text.classify): AGM notices, trading windows,
      allotments, junior hires, "stocks to watch".
    - An item the LLM reader judged immaterial is dropped from the email
      too. Demoted, not deleted: the dashboard's Flow tab still lists it.
    - What is printed is the LLM's verbatim gist if there is one, otherwise
      the filing with its "X Limited has informed the Exchange regarding a
      press release dated ..., titled" envelope removed.
    - The same story told twice is printed once.

    Rows keep every original field; the text to print is added as
    ``_shown``. Never raises: on any problem the feed is returned as it was.
    """
    try:
        from analysis.headline_text import classify, display
        from analysis.llm_reader import cached_reading
        from analysis.parsing import title_matches_company

        holdings = [
            (s.get("ticker", ""), s.get("name", ""))
            for key, stocks in (watchlist or {}).items()
            if key != "macro_indicators"
            for s in stocks or []
            if isinstance(s, dict) and s.get("ticker")
        ]
        out, seen = [], set()
        for item in items or []:
            if not isinstance(item, dict):
                continue
            # The email escapes brief_data up front; classification, the
            # cache lookup and the gist all need the text as published, and
            # only what is printed is escaped again.
            raw = html_lib.unescape(str(item.get(field) or item.get("title") or ""))
            if not raw or classify(raw) == "routine":
                continue
            reading = cached_reading(raw)
            if reading and reading.get("material") is False:
                continue
            named = [
                (t, html_lib.unescape(n))
                for t, n in holdings
                if title_matches_company(raw, t, html_lib.unescape(n))
            ]
            if holdings_only and not named:
                continue
            shown = html_lib.escape(display(raw, reading, named), quote=False)
            key = re.sub(r"[^a-z0-9]+", " ", shown.lower()).strip()
            if key in seen:
                continue
            seen.add(key)
            out.append({**item, "_shown": shown})
        return out
    except Exception as e:  # noqa: BLE001 - a display aid must not break the email
        log.warning(f"Feed filtering failed safely: {e!r}")
        return [
            {**i, "_shown": i.get(field) or i.get("title") or ""}
            for i in items or []
            if isinstance(i, dict)
        ]


_POLICY_BADGE = {
    "tailwind": ("badge-positive", "▲ Policy tailwind"),
    "headwind": ("badge-negative", "▼ Policy headwind"),
    "mixed": ("badge-neutral", "◆ Policy: mixed"),
}


def _policy_badge(policy):
    """The item's policy direction for its sector, from the LLM reader.

    Replaces the old sentiment badge. Only policy news gets one, and the
    status travels with it so a proposal is not read as a done deal.
    """
    if not isinstance(policy, dict) or not policy.get("direction"):
        return ""
    cls, label = _POLICY_BADGE.get(policy["direction"], ("badge-neutral", ""))
    status = str(policy.get("status") or "").replace("_", " ")
    extra = (
        f" <span style='font-size:10px;color:#94a3b8;'>({status})</span>"
        if status
        else ""
    )
    return f"<span class='badge {cls}'>{label}</span>{extra} | "


_STRENGTH_LABEL = {"hard": "Hard policy", "proposed": "Proposed"}


def _date_desc_key(date_str):
    """Sort key putting newest ISO dates first and undated rows last."""
    s = str(date_str or "").strip()[:10]
    try:
        return -datetime.date.fromisoformat(s).toordinal()
    except ValueError:
        return 1


def _build_partnerships_html(partnerships, caps):
    """Governments' MoUs and pacts: soft, listed under the measures."""
    from analysis.headline_text import classify as classify_headline, tidy

    # Display-only hygiene: skip MoUs with neither a matched sector nor ticker
    # and strip exchange-filing envelopes. Persistent memory in history.json
    # and entity_graph.json keeps every raw collaboration/MoU intact.
    rows = [
        r
        for r in (partnerships or [])
        if isinstance(r, dict) and (r.get("sectors") or r.get("tickers"))
    ]
    if not rows:
        return ""
    rows.sort(key=lambda r: _date_desc_key(r.get("date")))
    items = ""
    rendered = 0
    limit = max(1, caps.get("lists", 5) - 2)
    for r in rows:
        if rendered >= limit:
            break
        raw_head = html_lib.unescape(str(r.get("headline", "")))
        clean_head = tidy(raw_head)
        if not clean_head or classify_headline(clean_head) == "routine":
            continue
        head = html_lib.escape(clean_head)
        link = _safe_href(r.get("link"))
        title = (
            f"<a href='{link}' target='_blank' style='color:#e2e8f0;'>{head}</a>"
            if link
            else head
        )
        whose = r.get("government")
        meta = " · ".join(
            x
            for x in (
                (
                    f"{whose} government"
                    if whose and whose not in ("Centre", "Government")
                    else whose if whose == "Centre" else ""
                ),
                ", ".join(
                    sector_link(
                        s,
                        html_lib.escape(_sector_label(s)),
                        style="color:#93c5fd;text-decoration:underline;",
                    )
                    for s in r.get("sectors") or []
                ),
                ", ".join(r.get("tickers") or []),
            )
            if x
        )
        items += (
            f"<li style='margin-bottom:6px;'>{title}"
            + (
                f"<br><span style='font-size:11px;color:#94a3b8;'>{meta}</span>"
                if meta
                else ""
            )
            + "</li>"
        )
        rendered += 1
    if not items:
        return ""
    return (
        "<p style='font-size: 12px; color: #94a3b8; margin: 10px 0 4px 0;'>"
        "<strong>Soft partnerships</strong>: MoUs and pacts a government signed. "
        "No measure yet; one may follow, or nothing.</p>"
        "<ul style='font-size: 13px; line-height: 1.5; padding-left: 18px; "
        f"color: #cbd5e1;'>{items}</ul>"
    )


def _build_policy_direction_html(impacts, caps, partnerships=None):
    """This cycle's policy measures and which way they cut, per sector.

    Measures in force or approved come first, labelled hard; proposals
    after. Governments' MoUs and pacts follow as soft partnerships. Labelled
    as the LLM's reading because that is what it is — scored against
    eval/policy_labels.json, not yet reviewed by a person. ``impacts``
    arrive escaped with the rest of brief_data, so only the sector label,
    which comes from config, is escaped here.
    """
    rows = [r for r in (impacts or []) if isinstance(r, dict) and r.get("effects")]
    soft = _build_partnerships_html(partnerships, caps)
    if not rows and not soft:
        return ""
    order = {"in_force": 0, "approved": 1, "proposed": 2}
    rows.sort(
        key=lambda r: (order.get(r.get("status"), 3), _date_desc_key(r.get("date")))
    )
    items = ""
    for r in rows[: caps.get("lists", 5)]:
        effects = ", ".join(
            f"{'▲' if e['direction'] == 'tailwind' else '▼' if e['direction'] == 'headwind' else '◆'} "
            f"{sector_link(e['sector'], html_lib.escape(_sector_label(e['sector'])), style='color:#93c5fd;text-decoration:underline;')}"
            for e in r["effects"]
        )
        head = r["headline"]
        # Whose measure: a state's is named, the Centre's is the default.
        whose = (
            f"<span class='badge badge-neutral'>{r['state']}</span> "
            if r.get("state")
            else ""
        )
        link = _safe_href(r.get("link"))
        title = (
            f"<a href='{link}' target='_blank' style='color:#e2e8f0;'>{head}</a>"
            if link
            else head
        )
        status = str(r.get("status", "")).replace("_", " ")
        strength = _STRENGTH_LABEL.get(r.get("strength"))
        items += (
            f"<li style='margin-bottom:8px;'>{whose}{title}<br>"
            f"<span style='font-size:11px;color:#94a3b8;'>{effects} · "
            + (
                f"{strength}, {status}"
                if strength and strength.lower() != status
                else status
            )
            + f"{' &middot; ' + str(r['outlets']) + ' outlets' if (r.get('outlets') or 0) > 1 else ''}"
            f"</span></li>"
        )
    measures = (
        '<ul style="font-size: 13px; line-height: 1.5; padding-left: 18px; '
        f'color: #cbd5e1;">{items}</ul>'
        if items
        else ""
    )
    return f"""
        <div class="section-card">
            <h3 style="color: #60a5fa; margin-bottom: 6px; font-size: 16px;">Policy Direction</h3>
            <p style="font-size: 11px; color: #6b7280; margin: 0 0 10px 0;">
                Central, state and regulator actions this cycle, and which of our sectors each
                helps (▲) or hurts (▼). A hard policy is approved or in force. Read by the LLM
                from the headline; not verified.
            </p>
            {measures}{soft}
        </div>
        """


def _alert_key(w):
    """Identity of an alert across the summary and the warning list."""
    return (
        str(w.get("ticker", "")),
        str(w.get("category", "")),
        str(w.get("signal", ""))[:120],
    )


def _build_alert_cards_html(summary, coverage_counts=None, caps=_CAPS_NORMAL):
    """Critical alerts and opportunities as separate stacked sections.

    Kept apart because they are answers to different questions. A single
    severity-ranked table mixes "what might break" with "what might pay",
    and the reader has to re-sort it mentally every morning.
    """
    out = ""
    criticals = summary.get("critical") or []
    opportunities = summary.get("opportunities") or []

    if criticals:
        cards = "".join(
            _alert_card(w, coverage_counts) for w in criticals[: caps["warnings"]]
        )
        out += (
            "<div class='section-card'>"
            "<h3 style='color:#f87171;margin:0 0 4px 0;font-size:16px;'>Critical Alerts</h3>"
            f"<p style='font-size:11px;color:#6b7280;margin:0 0 6px 0;'>"
            f"{summary.get('critical_total', 0)} new or escalated risk signal(s) "
            "this cycle.</p>"
            f"{cards}</div>"
        )

    if opportunities:
        cards = "".join(
            _alert_card(w, coverage_counts) for w in opportunities[: caps["warnings"]]
        )
        out += (
            "<div class='section-card'>"
            "<h3 style='color:#34d399;margin:0 0 4px 0;font-size:16px;'>Opportunity Signals</h3>"
            f"<p style='font-size:11px;color:#6b7280;margin:0 0 6px 0;'>"
            f"{summary.get('opportunities_total', 0)} positive signal(s); each needs "
            "validation before it means anything.</p>"
            f"{cards}</div>"
        )
    return out


def _build_exec_summary_html(summary):
    """The first thing in the body: run trustworthiness, then what changed.

    Placed above everything because it is the part that survives clipping.
    The size ladder trims from the bottom, so whatever else is lost, the
    reader still gets the status line and the day's deltas.

    Table-based and inline-styled throughout — Outlook ignores most of the
    stylesheet, and this block above all others has to render there.
    """
    cov = summary["coverage"]
    ok = not summary["degraded"]
    status_colour = "#34d399" if ok else "#f87171"
    status_text = "Healthy" if ok else "DEGRADED"

    header = (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="background:#0f172a;border-bottom:1px solid #1f2937;">'
        '<tr><td style="padding:14px 30px;font-size:12px;color:#94a3b8;'
        'font-family:Arial,Helvetica,sans-serif;">'
        f'Data completeness <strong style="color:#e2e8f0;">{cov["completeness"]}%</strong>'
        f' &nbsp;|&nbsp; Priced <strong style="color:#e2e8f0;">{cov["priced"]}/{cov["total"]}</strong>'
        + (
            f' &nbsp;|&nbsp; Kept from an earlier run <strong style="color:#e2e8f0;">'
            f'{cov["kept"]}</strong>'
            if cov.get("kept")
            else ""
        )
        + f' &nbsp;|&nbsp; Run <strong style="color:{status_colour};">{status_text}</strong>'
        "</td></tr></table>"
    )

    rows = []
    if summary["day_type"] == "degraded":
        rows.append(
            "<strong style='color:#f87171;'>This run is degraded.</strong> "
            f"Only {cov['priced']}/{cov['total']} holdings priced and "
            f"{cov['fundamentals']}/{cov['total']} carry fundamentals. "
            "Treat today's signals as provisional."
        )
    elif summary["day_type"] == "quiet":
        rows.append(
            "<strong>No new or escalated signals this cycle.</strong> "
            f"{summary['ongoing_total']} standing condition(s) across "
            f"{summary['ongoing_groups']} group(s) are unchanged."
        )
    else:
        if summary["critical_total"]:
            names = ", ".join(
                dict.fromkeys(w.get("ticker", "") for w in summary["critical"])
            )
            rows.append(
                f"<strong style='color:#f87171;'>Critical:</strong> "
                f"{summary['critical_total']} risk signal(s) — {names}."
            )
        if summary["escalated"]:
            names = ", ".join(w.get("ticker", "") for w in summary["escalated"][:4])
            rows.append(
                f"<strong style='color:#fdba74;'>Escalated:</strong> "
                f"{len(summary['escalated'])} worsened since the last run — {names}."
            )
        if summary["opportunities_total"]:
            names = ", ".join(
                dict.fromkeys(w.get("ticker", "") for w in summary["opportunities"])
            )
            rows.append(
                f"<strong style='color:#34d399;'>Catalysts:</strong> "
                f"{summary['opportunities_total']} positive signal(s) — {names}."
            )
        if summary["broken_theses"]:
            rows.append(
                f"<strong>Theses:</strong> {summary['broken_theses']} marked broken; "
                "review before acting on any score."
            )
        if summary["hot_sectors"]:
            hot = ", ".join(
                f"{_sector_label(k)} ({n})" for k, n in summary["hot_sectors"]
            )
            rows.append(f"<strong>Sectors moving:</strong> {hot}.")

    # Suppressions are stated rather than left as blanks, so a missing
    # valuation reads as a decision the model made and not as an oversight.
    if summary["suppressed"]:
        tickers = ", ".join(s.get("ticker", "") for s in summary["suppressed"][:5])
        rows.append(
            f"<strong>Estimates suppressed:</strong> {len(summary['suppressed'])} "
            f"holding(s) carry no honest valuation — {tickers}."
        )

    if not rows:
        rows.append("Nothing changed materially this cycle.")

    items = "".join(
        f'<li style="margin-bottom:7px;line-height:1.5;">{r}</li>' for r in rows
    )
    return (
        header
        + '<table role="presentation" width="100%" cellpadding="0" cellspacing="0">'
        '<tr><td style="padding:20px 30px 6px 30px;">'
        '<div style="font-size:11px;letter-spacing:1px;text-transform:uppercase;'
        'color:#60a5fa;margin-bottom:10px;font-family:Arial,Helvetica,sans-serif;">'
        "What changed today</div>"
        '<ul style="margin:0;padding-left:18px;font-size:13.5px;color:#cbd5e1;'
        f'font-family:Arial,Helvetica,sans-serif;">{items}</ul>'
        "</td></tr></table>"
    )


def _build_early_warning_html(warnings, caps=_CAPS_NORMAL, coverage_counts=None):
    """Renders the prioritized Early Warning card. Returns '' when there is nothing to flag."""
    if not warnings:
        return ""

    coverage_counts = coverage_counts or {}

    rows = ""
    for w in warnings[: caps["warnings"]]:
        bg, fg = _SEVERITY_BADGE.get(w.get("severity", "Low"), _SEVERITY_BADGE["Low"])
        is_risk = w.get("direction") == "risk"
        dir_icon = "▼" if is_risk else "▲"
        dir_color = "#f87171" if is_risk else "#34d399"
        sev_badge = (
            f"<span class='badge' style='background-color: {bg}; color: {fg};'>"
            f"{w.get('severity', '')}</span>"
        )
        rows += f"""
        <tr>
            <td class="ew-td">
                <span class="stock-ticker">{w.get('ticker', '')}</span>
                <span style="color: #94a3b8; font-size: 11px;"> · {w.get('sector', '')}</span>
                <br>{coverage_link(w.get('ticker'), coverage_counts.get(str(w.get('ticker', '')).upper(), 0))}
            </td>
            <td class="ew-td">{sev_badge}</td>
            <td class="ew-td" style="color: {dir_color};">{dir_icon} {w.get('category', '')}</td>
            <td class="ew-td" style="font-size: 11px; color: #cbd5e1;">{w.get('signal', '')}</td>
        </tr>
        """

    risk_count = sum(1 for w in warnings if w.get("direction") == "risk")
    opp_count = len(warnings) - risk_count

    return f"""
    <div class="section-card">
        <h3 style="color: #f87171; margin-bottom: 6px; font-size: 16px;">Early Warning System</h3>
        <p style="font-size: 12px; color: #94a3b8; margin: 0 0 12px 0;">
            {risk_count} risk signal(s) and {opp_count} opportunity signal(s) detected across the watchlist,
            ranked by severity.
        </p>
        <table class="stock-table">
            <thead>
                <tr>
                    <th>Stock</th>
                    <th>Severity</th>
                    <th>Signal</th>
                    <th>Detail</th>
                </tr>
            </thead>
            <tbody>{rows}</tbody>
        </table>
    </div>
    """


def _build_sector_valuation_html(rollup):
    """Renders the sector-relative valuation table. Returns '' when empty."""
    if not rollup:
        return ""

    rows = ""
    for r in rollup[:14]:
        rows += f"""
        <tr>
            <td>{r.get('label', '')}</td>
            <td style="color: #e2e8f0; font-weight: 600;">{r.get('median_pe', '—')}</td>
            <td style="color: #34d399; font-size: 11px;">{r.get('cheapest_ticker', '')} ({r.get('cheapest_pe', '')})</td>
            <td style="color: #f87171; font-size: 11px;">{r.get('most_expensive_ticker', '')} ({r.get('most_expensive_pe', '')})</td>
        </tr>
        """

    return f"""
    <div class="section-card">
        <h3 style="color: #38bdf8; margin-bottom: 6px; font-size: 16px;">Sector Valuation (Peer P/E)</h3>
        <p style="font-size: 12px; color: #94a3b8; margin: 0 0 12px 0;">
            Median price-to-earnings across each sector's watchlist peer group, cheapest sectors first.
            Use it to see which themes are richly vs cheaply priced relative to their peers.
        </p>
        <table class="stock-table">
            <thead>
                <tr><th>Sector</th><th>Median P/E</th><th>Cheapest</th><th>Priciest</th></tr>
            </thead>
            <tbody>{rows}</tbody>
        </table>
    </div>
    """


def _pct_or_dash(value):
    """A percentage, or an em dash when the history could not support one."""
    if value is None:
        return "—"
    return f"{'+' if value > 0 else ''}{value}%"


def _build_sector_growth_html(rollup):
    """Sector revenue-growth leaders (median TTM / YoY). '' when empty."""
    if not rollup:
        return ""

    rows = ""
    for r in rollup[:10]:
        ttm = r.get("median_ttm_growth_pct")
        ttm_color = "#34d399" if (ttm or 0) >= 0 else "#f87171"
        thin = (
            " <span style='color:#fbbf24; font-size:10px;'>thin</span>"
            if r.get("low_confidence")
            else ""
        )
        rows += f"""
        <tr>
            <td>{r.get('label', '')}{thin}</td>
            <td style="color: {ttm_color}; font-weight: 600;">{_pct_or_dash(ttm)}</td>
            <td style="color: #e2e8f0;">{_pct_or_dash(r.get('median_yoy_pct'))}</td>
            <td style="color: #94a3b8; font-size: 11px;">{r.get('fastest_ticker', '')} ({_pct_or_dash(r.get('fastest_ttm_growth_pct'))})</td>
        </tr>
        """

    return f"""
    <div class="section-card">
        <h3 style="color: #34d399; margin-bottom: 6px; font-size: 16px;">Sector Growth Leaders (Revenue)</h3>
        <p style="font-size: 12px; color: #94a3b8; margin: 0 0 12px 0;">
            Median revenue growth per sector, ranked by trailing-twelve-month growth — the last
            four quarters against the four before them, so seasonality cancels. "thin" marks a
            sector measured off a single holding.
        </p>
        <table class="stock-table">
            <thead>
                <tr><th>Sector</th><th>TTM Growth</th><th>YoY</th><th>Fastest Grower</th></tr>
            </thead>
            <tbody>{rows}</tbody>
        </table>
    </div>
    """


_THESIS_BADGE = {
    "Broken": ("#7f1d1d", "#fca5a5"),
    "Weakening": ("#7c2d12", "#fdba74"),
    "Intact": ("#065f46", "#34d399"),
}


def _build_track_record_html(record, caps=_CAPS_NORMAL):
    """The rotation engine's picks against the Nifty 50, exits included."""
    if not isinstance(record, dict) or not record.get("decisions"):
        return ""
    s = record.get("summary") or {}
    min_age = record.get("min_age_days", 30)
    if s.get("n"):
        line = (
            f"{s['beat_nifty']} of {s['n']} picks"
            + (
                f" ({s['stocks']} stocks)"
                if s.get("stocks") not in (None, s["n"])
                else ""
            )
            + f" at least {min_age} days old beat the "
            f"Nifty 50 since the day they were made (median {s['median_vs_nifty_pct']:+.1f} "
            f"pts, mean {s['mean_vs_nifty_pct']:+.1f}; picks {s['mean_return_pct']:+.1f}% vs "
            f"Nifty {s['mean_nifty_pct']:+.1f}% on average)."
        )
        if s.get("exited"):
            line += (
                f" {s['exited']} have since left the watchlist and are still counted "
                f"({s['exited_mean_vs_nifty_pct']:+.1f} pts on average)."
            )
        if s.get("with_index"):
            line += (
                f" Against their own sector index: {s['beat_index']} of "
                f"{s['with_index']} ahead."
            )
        if s.get("index_unmeasured"):
            failed = ", ".join(record.get("index_failed") or []) or "see the run log"
            line += (
                f" No sector-index comparison for {s['index_unmeasured']} "
                f"(no data: {failed})."
            )
    else:
        line = (
            f"No pick is {min_age} days old yet ({s.get('too_recent', 0)} younger); "
            "the comparison starts once one is."
        )
    judged = [
        r
        for r in record["decisions"]
        if "vs_nifty_pct" in r and r.get("days", 0) >= min_age
    ]
    judged.sort(key=lambda r: r["vs_nifty_pct"])
    shown = judged[:2] + judged[-2:] if len(judged) > 4 else judged
    rows = ""
    for r in shown:
        color = "#34d399" if r["vs_nifty_pct"] > 0 else "#f87171"
        rows += f"""
            <tr>
                <td class="ew-td"><span class="stock-ticker">{r['ticker']}</span>{'' if r.get('still_held') else ' <span style="font-size:10px;color:#94a3b8;">(exited)</span>'}</td>
                <td class="ew-td" style="font-size: 11px; color: #94a3b8;">{r['date']}</td>
                <td class="ew-td num">{r['return_pct']:+.1f}%</td>
                <td class="ew-td num" style="color: {color}; font-weight: 700;">{r['vs_nifty_pct']:+.1f} pts</td>
            </tr>
            """
    table = (
        f"""
        <table class="stock-table" style="margin-bottom: 15px;">
            <thead><tr><th>Pick</th><th>Since</th><th>Return</th><th>vs Nifty 50</th></tr></thead>
            <tbody>{rows}</tbody>
        </table>
        """
        if rows
        else ""
    )
    return f"""
        <h4 style="margin: 15px 0 6px 0; color: #e2e8f0; font-size: 13px; text-transform: uppercase;">Picks vs the Nifty 50</h4>
        <p style="font-size: 11px; color: #94a3b8; margin: 0 0 10px 0;">{line} Equal-weighted,
            adjusted closes; weeks of data, so no Sharpe ratio or annualised figure.</p>
        {table}
        """


_CHANGE_LABELS = (
    ("watchlist", "Watchlist"),
    ("thesis", "Thesis"),
    ("events", "Company events"),
    ("policy", "New policy"),
    ("warnings", "New or escalated alerts"),
    ("portfolio", "Portfolio limits"),
    ("results", "Results &amp; dates"),
)


def _build_changes_html(changes, per_kind=3):
    """What is new since the previous run (analysis/changes.py), first.

    Everything else in the email is standing state; this is the part a
    reader who opened yesterday's needs. ``changes`` arrives escaped.
    """
    if not isinstance(changes, dict) or changes.get("first_run"):
        return ""
    counts = changes.get("counts") or {}
    items = changes.get("items") or {}
    blocks = ""
    for key, label in _CHANGE_LABELS:
        n = counts.get(key) or 0
        if not n:
            continue
        rows = ""
        for i in (items.get(key) or [])[:per_kind]:
            ticker = (
                f"<span class='stock-ticker'>{i['ticker']}</span> "
                if i.get("ticker")
                else ""
            )
            text = (
                f"<a href='{link}' target='_blank' style='color:#e2e8f0;'>{i['text']}</a>"
                if (link := _safe_href(i.get("link")))
                else i.get("text", "")
            )
            detail = (
                f"<br><span style='font-size:11px;color:#94a3b8;'>{i['detail']}</span>"
                if i.get("detail")
                else ""
            )
            rows += f"<li style='margin-bottom:6px;'>{ticker}{text}{detail}</li>"
        more = (
            f"<li style='color:#94a3b8;'>+ {n - per_kind} more on the dashboard</li>"
            if n > per_kind
            else ""
        )
        blocks += (
            f"<h4 style='margin:10px 0 4px 0;color:#e2e8f0;font-size:12px;"
            f"text-transform:uppercase;'>{label} ({n})</h4>"
            f"<ul style='font-size:12px;line-height:1.5;padding-left:18px;"
            f"color:#cbd5e1;margin:0;'>{rows}{more}</ul>"
        )
    body = blocks or (
        "<p style='font-size:12px;color:#94a3b8;margin:0;'>"
        "Nothing new since the last run.</p>"
    )
    return f"""
        <div class="section-card">
            <h3 style="color: #60a5fa; margin-bottom: 6px; font-size: 16px;">Since the Last Run</h3>
            {body}
        </div>
        """


def _build_policy_balance_html(balance):
    """Per-sector tailwinds and headwinds over 30 days, net first."""
    rows = sorted(
        (
            (sector, b)
            for sector, b in (balance or {}).items()
            if isinstance(b, dict) and (b.get("tailwind") or b.get("headwind"))
        ),
        key=lambda x: (-(x[1].get("net") or 0), x[0]),
    )
    if not rows:
        return ""
    body = "".join(
        f"<tr><td class='ew-td'>{html_lib.escape(_sector_label(sector))}</td>"
        f"<td class='ew-td num' style='color:#34d399;'>&#9650; {b.get('tailwind', 0):g}</td>"
        f"<td class='ew-td num' style='color:#f87171;'>&#9660; {b.get('headwind', 0):g}</td>"
        f"<td class='ew-td num'>{(b.get('net') or 0):+g}</td></tr>"
        for sector, b in rows
    )
    return f"""
        <div class="section-card">
            <h3 style="color: #60a5fa; margin-bottom: 6px; font-size: 16px;">Policy by Sector (30 days)</h3>
            <p style="font-size: 11px; color: #6b7280; margin: 0 0 10px 0;">
                Measures read in the last 30 days, by which way they cut for each sector;
                a proposal counts half. LLM reading.
            </p>
            <table class="stock-table">
                <thead><tr><th>Sector</th><th>Tailwind</th><th>Headwind</th><th>Net</th></tr></thead>
                <tbody>{body}</tbody>
            </table>
        </div>
        """


# A holding gets a card when its news or a policy naming it is this recent.
_COMPANY_RECENT_DAYS = 3
_THESIS_DOT = {"Broken": "#f87171", "Weakening": "#fb923c", "Intact": "#34d399"}


def _call_html(call):
    """A brokerage's call and the reasons its story gives, each quoted, and
    the words of the thesis they bear on (analysis/brokerage_reasons.py).
    ``call`` arrives escaped with the rest of brief_data."""
    reasons = call.get("reasons") or []
    because = (
        " &mdash; " + "; ".join(f"&ldquo;{r}&rdquo;" for r in reasons)
        if reasons
        else " &mdash; the story gives no reason"
    )
    claim = f" &rarr; thesis &ldquo;{call['claim']}&rdquo;" if call.get("claim") else ""
    return f"{call.get('brokerage') or 'A brokerage'}: {call['call']}{because}{claim}"


def _build_companies_html(digest, caps=_CAPS_NORMAL, max_activity=2):
    """Your holdings, one card each: what happened and which policy touches it.

    The rest of the email is organised by where data came from, so one
    company's news was spread over the agreements, filings and launches
    lists, the sector blocks and the policy list. This regroups the
    company digest (analysis/company_digest.py) for the holdings with
    something in the last few days. ``digest`` arrives escaped.
    """
    import datetime

    if not isinstance(digest, dict) or not digest.get("companies"):
        return ""
    try:
        as_of = datetime.date.fromisoformat(str(digest.get("as_of")))
    except ValueError:
        as_of = datetime.date.today()
    since = (as_of - datetime.timedelta(days=_COMPANY_RECENT_DAYS)).isoformat()

    cards = []
    for c in digest["companies"]:
        fresh = [a for a in c.get("activity") or [] if str(a.get("date", "")) >= since]
        named = [
            p
            for p in c.get("policies") or []
            if p.get("names_company") and str(p.get("date", "")) >= since
        ]
        if not fresh and not named:
            continue
        cards.append((c, fresh, named))
    if not cards:
        return ""

    shown = cards[: caps["companies"]]
    blocks = ""
    for c, fresh, named in shown:
        dot = _THESIS_DOT.get(c.get("thesis_status"), "#94a3b8")
        status = c.get("thesis_status") or "ungraded"
        news = "".join(
            f"<li>{a['date'][5:]} &middot; "
            + (
                f"<a href='{href}' target='_blank' style='color:#e2e8f0;'>{a['text']}</a>"
                if (href := _safe_href(a.get("link")))
                else a["text"]
            )
            + f" <span style='color:#64748b;font-size:10px;'>[{a.get('kind', 'news')}"
            + (" &middot; group" if a.get("group") else "")
            + "]</span></li>"
            for a in fresh[:max_activity]
        )
        policies = [p for p in c.get("policies") or [] if p.get("direction")][:1]
        policy = "".join(
            f"<li>{'&#9650;' if p['direction'] == 'tailwind' else '&#9660;' if p['direction'] == 'headwind' else '&#9670;'} "
            + (
                f"<a href='{href}' target='_blank' style='color:#cbd5e1;'>{p['headline']}</a>"
                if (href := _safe_href(p.get("link")))
                else p["headline"]
            )
            + f" <span style='color:#64748b;font-size:10px;'>"
            + (f"{p['state']} &middot; " if p.get("state") else "")
            + f"{str(p.get('status', '')).replace('_', ' ')}</span></li>"
            for p in policies
        )
        challenge = (
            "<div style='font-size:11px;color:#f87171;margin-top:4px;'>Thesis challenged: "
            f"{c['challenges'][0]['headline']}</div>"
            if c.get("challenges")
            else ""
        )
        # A brokerage's call read as support or challenge, and why it made it.
        calls = "".join(
            "<div style='font-size:11px;margin-top:4px;color:"
            + (
                "#f87171;'>&#9660; "
                if k.get("stance") == "challenges"
                else "#34d399;'>&#9650; "
            )
            + f"{_call_html(k)}</div>"
            for k in (c.get("calls") or [])[:2]
        )
        blocks += f"""
            <div style="border-top: 1px solid #1f2937; padding: 10px 0;">
                <div><span class="stock-ticker">{c['ticker']}</span>
                    <span style="color:#e2e8f0;font-weight:600;">{c.get('name', '')}</span>
                    <span style="color:{dot};font-size:11px;margin-left:6px;">&#9679; {status}</span>
                    <span style="color:#64748b;font-size:11px;"> &middot; {_sector_label(c.get('sector', ''))}</span></div>
                <ul style="font-size:12px;line-height:1.5;padding-left:18px;margin:6px 0 0 0;color:#cbd5e1;">{news}</ul>
                {f'<ul style="font-size:12px;line-height:1.5;padding-left:18px;margin:4px 0 0 0;color:#94a3b8;list-style:none;">{policy}</ul>' if policy else ''}
                {challenge}
                {calls}
            </div>
            """
    more = len(cards) - len(shown)
    return f"""
        <div class="section-card">
            <h3 style="color: #60a5fa; margin-bottom: 4px; font-size: 16px;">Your Holdings</h3>
            <p style="font-size: 11px; color: #6b7280; margin: 0 0 6px 0;">
                Holdings with news in the last {_COMPANY_RECENT_DAYS} days: what happened, and the policy
                touching each (&#9650; tailwind, &#9660; headwind; LLM reading).
                {f"+ {more} more on the " if more else "Every holding is on the "}<a href="{DASHBOARD_URL}#/companies" style="color:#60a5fa;" target="_blank">dashboard's Companies view</a>.
            </p>
            {blocks}
        </div>
        """


def _pct(value, digits=1):
    return "&mdash;" if value is None else f"{value:+.{digits}f}%"


def _signed_cr(value):
    """ "+₹1.2 Cr" / "-₹48.7 Cr": the sign before the rupee, where it is read."""
    sign = "+" if value > 0 else "-" if value < 0 else ""
    return f"{sign}₹{abs(value):,.1f} Cr"


def _build_portfolio_html(portfolio, caps=_CAPS_NORMAL):
    """The first book in portfolios.json: its worth, its risk, what breaks a
    limit, and how much trading would restore the targets.

    The full measures and the order list are on the dashboard; this is the
    part to read before deciding whether to open it. ``portfolio`` arrives
    escaped (analysis/portfolio.py).
    """
    books = [
        b for b in (portfolio or {}).get("books") or [] if b and not b.get("error")
    ]
    if not books:
        return ""
    b = books[0]
    s, risk, bench = b["summary"], b.get("risk") or {}, b.get("benchmark") or {}
    label = bench.get("label") or "benchmark"
    rows = [
        (
            "Value",
            f"₹{s['nav_cr']:,.1f} Cr in {s['positions']} positions"
            + (f", {s['cash_pct']:.1f}% cash" if s.get("cash_pct") else ""),
        )
    ]
    if s.get("pnl_cr") is not None:
        rows.append(
            (
                "Unrealised P&amp;L",
                f"{_signed_cr(s['pnl_cr'])} ({_pct(s['pnl_pct'], 2)})"
                + (
                    f"; {label} {_pct(s['benchmark_since_inception_pct'])} "
                    f"since {b['inception']}"
                    if s.get("benchmark_since_inception_pct") is not None
                    and b.get("inception")
                    else ""
                ),
            )
        )
    week = (b.get("returns") or {}).get("week")
    if week:
        rows.append(
            (
                f"Week of {week['week_of']}",
                f"{_pct(week['portfolio_pct'])} vs {label} "
                f"{_pct(week.get('benchmark_pct'))}",
            )
        )
    if risk.get("beta") is not None:
        var = risk.get("var_95") or {}
        rows.append(
            (
                "Risk",
                f"beta {risk['beta']:.2f}, volatility {risk['vol_pct']:.1f}%, "
                f"tracking error {risk['tracking_error_pct']:.1f}% a year"
                + (
                    f"; a 1-in-20 week loses ₹{var['cr']:,.1f} Cr"
                    if var.get("cr") is not None
                    else ""
                ),
            )
        )
    liq = b.get("liquidity") or {}
    sellable = {e["days"]: e["pct"] for e in liq.get("exitable") or []}
    if sellable:
        rows.append(
            (
                "Liquidity",
                f"{sellable.get(1, 0):.0f}% sellable in a day, "
                f"{sellable.get(5, 0):.0f}% in five, at "
                f"{liq.get('participation_pct', 20)}% of daily value traded",
            )
        )
    fall = next(
        (x for x in b.get("scenarios") or [] if x.get("key") == "market_fall"), None
    )
    if fall:
        rows.append((fall["label"], f"{_signed_cr(fall['cr'])} ({_pct(fall['pct'])})"))
    table = "".join(
        f"<tr><td class='ew-td' style='color:#94a3b8;white-space:nowrap;'>{k}</td>"
        f"<td class='ew-td'>{v}</td></tr>"
        for k, v in rows
    )

    breaches = b.get("breaches") or []
    shown = breaches[: caps.get("portfolio", 5)]
    items = "".join(
        f"<li>{x['message']}"
        + (
            " <span class='badge badge-negative' style='font-size:9px;'>new</span>"
            if x.get("new")
            else ""
        )
        + "</li>"
        for x in shown
    )
    if len(breaches) > len(shown):
        items += (
            f"<li style='color:#94a3b8;'>+ {len(breaches) - len(shown)} more on "
            "the dashboard</li>"
        )
    limits = (
        f"<h4 style='margin:12px 0 4px 0;color:#f87171;font-size:12px;"
        f"text-transform:uppercase;'>Limit breaches ({len(breaches)})</h4>"
        f"<ul style='font-size:12px;line-height:1.5;padding-left:18px;"
        f"color:#cbd5e1;margin:0;'>{items}</ul>"
        if breaches
        else "<p style='font-size:12px;color:#34d399;margin:10px 0 0 0;'>"
        "Every limit is met.</p>"
    )
    orders = b.get("orders") or {}
    n = len(orders.get("rows") or [])
    trade = (
        f"<p style='font-size:12px;color:#cbd5e1;margin:10px 0 0 0;'>{n} order(s) "
        f"would restore the targets: ₹{orders['sell_cr']:,.1f} Cr sold, "
        f"₹{orders['buy_cr']:,.1f} Cr bought"
        + (
            f", leaving {len(orders['breaches_after'])} breach(es)"
            if orders.get("breaches_after")
            else ", leaving every limit met"
        )
        + ".</p>"
        if n
        else ""
    )
    note = (
        "An illustrative model book, not real holdings. "
        if b.get("kind") == "model"
        else ""
    )
    return f"""
        <div class="section-card">
            <h3 style="color: #60a5fa; margin-bottom: 4px; font-size: 16px;">Portfolio</h3>
            <p style="font-size: 11px; color: #6b7280; margin: 0 0 6px 0;">
                {b['name']}. {note}Risk from up to a year of weekly closes against the {label};
                positions, orders and the rest on the
                <a href="{with_fragment(DASHBOARD_URL, '#/portfolio')}" style="color:#60a5fa;" target="_blank">dashboard's Portfolio view</a>.
            </p>
            <table class="stock-table" style="margin-top: 6px;"><tbody>{table}</tbody></table>
            {limits}
            {trade}
        </div>
        """


_CALENDAR_DAYS = 7


def _build_calendar_html(calendar, results, caps=_CAPS_NORMAL):
    """Results that came in since the last run, then the week ahead.

    ``calendar`` and ``results`` arrive escaped (analysis/event_calendar.py).
    Nothing is called a beat or a miss: there is no consensus to measure
    against, so each result is set against a year earlier.
    """
    import datetime

    n = caps.get("calendar", 8)
    results = results or {}
    today = set(results.get("reported_today") or [])
    cards = [c for c in results.get("scorecards") or [] if c.get("ticker") in today][:n]
    calendar = calendar or {}
    try:
        as_of = datetime.date.fromisoformat(str(calendar.get("as_of")))
    except ValueError:
        as_of = datetime.date.today()
    until = (as_of + datetime.timedelta(days=_CALENDAR_DAYS)).isoformat()
    soon = [
        e
        for e in (calendar.get("upcoming") or []) + (calendar.get("macro") or [])
        if str(e.get("date", "")) <= until
    ]
    soon.sort(key=lambda e: (e.get("date", ""), e.get("ticker", "")))
    if not cards and not soon:
        return ""

    def day(iso):
        try:
            return datetime.date.fromisoformat(iso).strftime("%a %d %b")
        except ValueError:
            return iso

    reported = "".join(
        f"<li><span class='stock-ticker'>{c['ticker']}</span> "
        f"{c.get('quarter', '')} quarter: {c.get('summary', '')}</li>"
        for c in cards
    )
    ahead = "".join(
        f"<li>{day(e.get('date', ''))} &middot; "
        + (
            f"<span class='stock-ticker'>{e['ticker']}</span> "
            if e.get("ticker")
            else ""
        )
        + f"{e.get('title', '')}</li>"
        for e in soon[:n]
    )
    more = len(soon) - min(len(soon), n)
    if more:
        ahead += f"<li style='color:#94a3b8;'>+ {more} more on the dashboard</li>"
    head = (
        "<h4 style='margin:10px 0 4px 0;color:#e2e8f0;font-size:12px;"
        "text-transform:uppercase;'>"
    )
    listing = (
        "<ul style='font-size:12px;line-height:1.5;padding-left:18px;"
        "color:#cbd5e1;margin:0;'>"
    )
    blocks = ""
    if cards:
        blocks += (
            f"{head}Reported since the last run ({len(today)})</h4>"
            f"{listing}{reported}</ul>"
        )
    if soon:
        blocks += f"{head}The next {_CALENDAR_DAYS} days</h4>{listing}{ahead}</ul>"
    return f"""
        <div class="section-card">
            <h3 style="color: #60a5fa; margin-bottom: 4px; font-size: 16px;">Calendar</h3>
            <p style="font-size: 11px; color: #6b7280; margin: 0 0 6px 0;">
                Results set against a year earlier (no consensus is available, so none is
                called a beat or a miss); dates from NSE's calendars and the companies' own
                filings. The next {calendar.get('ahead_days', 45)} days are on the
                <a href="{with_fragment(DASHBOARD_URL, '#/calendar')}" style="color:#60a5fa;" target="_blank">dashboard's Calendar view</a>.
            </p>
            {blocks}
        </div>
        """


def _build_sector_fit_html(fit):
    """Holdings whose own industry does not fit their sector. A note, not an
    action: moving a holding is the owner's call (analysis/sector_fit.py)."""
    misfits = (fit or {}).get("misfits") or []
    if not misfits:
        return ""
    rows = "".join(
        f"<li><span class='stock-ticker'>{m['ticker']}</span> in "
        f"{_sector_label(m['sector'])}: {m['industry']}"
        + (
            " &mdash; fits " + ", ".join(_sector_label(x) for x in m["suggested"])
            if m.get("suggested")
            else " &mdash; fits none of our sectors"
        )
        + "</li>"
        for m in misfits
    )
    return f"""
        <h4 style="margin: 15px 0 6px 0; color: #e2e8f0; font-size: 13px; text-transform: uppercase;">Sector Placement</h4>
        <p style="font-size: 11px; color: #94a3b8; margin: 0 0 6px 0;">
            Holdings whose own industry (Yahoo Finance) does not fit the sector they sit in.
            Not moved automatically &mdash; their sector index, policy tags and peers follow the sector.
        </p>
        <ul style="font-size: 12px; line-height: 1.5; padding-left: 18px; color: #cbd5e1;">{rows}</ul>
        """


def _build_thesis_check_html(check, caps=_CAPS_NORMAL):
    """Headlines that contradict a holding's written thesis (LLM reading).

    Each challenge quotes both sides — the words of the thesis and the words
    of the headline — so the reader can judge it in one glance. A prompt to
    review, never a verdict: it changes no status above. ``check`` arrives
    escaped with the rest of brief_data.
    """
    if not isinstance(check, dict) or not check.get("holdings"):
        return ""
    holdings = check["holdings"]
    challenged = sorted(
        (r for r in holdings.values() if r.get("challenged")),
        key=lambda r: r["challenged"][0].get("date", ""),
        reverse=True,
    )
    read = sum(r.get("read", 0) for r in holdings.values())
    unread = sum(r.get("unread", 0) for r in holdings.values())
    no_thesis = check.get("no_thesis") or []
    coverage = (
        f"{read} headline(s) about {len(holdings)} holding(s) read against their "
        f"written thesis"
        + (f"; {unread} not yet read" if unread else "")
        + (
            f". {len(no_thesis)} holding(s) have no written thesis "
            f"(rotation placeholder) and are not checked"
            if no_thesis
            else ""
        )
        + "."
    )
    items = ""
    for r in challenged[: caps["research"]]:
        c = r["challenged"][0]
        head = (
            f"<a href='{c['link']}' target='_blank' style='color:#e2e8f0;'>{c['headline']}</a>"
            if c.get("link")
            else c["headline"]
        )
        more = (
            f" <span style='color:#94a3b8;'>(+{len(r['challenged']) - 1} more)</span>"
            if len(r["challenged"]) > 1
            else ""
        )
        # A challenge the second reading has not confirmed yet says so; one it
        # refused never gets here (thesis_check.apply_check).
        pending = (
            " &middot; second reading pending" if c.get("confirmed") is False else ""
        )
        why = (
            f"<br><span style='font-size:11px;color:#94a3b8;'>{_call_html(c['call'])}</span>"
            if c.get("call")
            else ""
        )
        items += (
            f"<li style='margin-bottom:8px;'><span class='stock-ticker'>{r['ticker']}</span> "
            f"{head}{more}<br><span style='font-size:11px;color:#94a3b8;'>"
            f"&ldquo;{c['because']}&rdquo; against the thesis &ldquo;{c['claim']}&rdquo;"
            f"{pending}</span>{why}</li>"
        )
    body = (
        f"<ul style='font-size:12px;line-height:1.5;padding-left:18px;color:#cbd5e1;'>{items}</ul>"
        if items
        else "<p style='font-size:12px;color:#94a3b8;margin:0 0 12px 0;'>"
        "No headline this cycle contradicts a written thesis.</p>"
    )
    return f"""
        <h4 style="margin: 0 0 6px 0; color: #e2e8f0; font-size: 13px; text-transform: uppercase;">Thesis Check</h4>
        <p style="font-size: 11px; color: #94a3b8; margin: 0 0 10px 0;">
            {coverage} A challenge is the LLM's reading of one headline, read again by a
            stronger model before it is shown &mdash; review it; it does not change the
            status above.
        </p>
        {body}
        """


def _build_research_engine_html(brief_data, caps=_CAPS_NORMAL):
    """Renders the research-engine card: thesis health, estimate-revision
    momentum, variant perception, sector curve stage, and the rotation
    engine's own track record. Each sub-section is independently optional —
    every input here is already computed by the pipeline, not fetched fresh,
    so this is purely a synthesis layer. Returns '' when nothing qualifies."""
    thesis_health = brief_data.get("thesis_health") or {}
    revisions = brief_data.get("estimate_revisions") or []
    variant = brief_data.get("variant_perception") or []
    curve_stage = brief_data.get("curve_stage") or {}
    hit_rate = brief_data.get("rotation_hit_rate") or {}
    recent_outcomes = brief_data.get("rotation_recent_outcomes") or []

    if not any(
        [
            thesis_health,
            revisions,
            variant,
            curve_stage,
            recent_outcomes,
            (brief_data.get("track_record") or {}).get("decisions"),
        ]
    ):
        return ""

    sections = ""

    # --- Thesis health -----------------------------------------------
    # thesis_health_sorted owns the reading order (Broken, Weakening, Intact,
    # ticker). Sorting the whole map and filtering after is deliberate: the
    # hand-rolled sort this replaced had no tiebreak, so which stocks survived
    # the caps["research"] truncation depended on dict insertion order.
    flagged = [
        r for r in thesis_health_sorted(thesis_health) if r.get("status") != "Intact"
    ]
    if thesis_health:
        intact_count = len(thesis_health) - len(flagged)
        rows = ""
        for r in flagged[: caps["research"]]:
            bg, fg = _THESIS_BADGE.get(r["status"], _THESIS_BADGE["Weakening"])
            reason = (r.get("reasons") or [""])[0]
            rows += f"""
            <tr>
                <td class="ew-td"><span class="stock-ticker">{r.get('ticker', '')}</span></td>
                <td class="ew-td"><span class="badge" style="background-color: {bg}; color: {fg};">{r['status']}</span></td>
                <td class="ew-td" style="font-size: 11px; color: #cbd5e1;">{reason}</td>
            </tr>
            """
        thesis_block = f"""
        <h4 style="margin: 0 0 6px 0; color: #e2e8f0; font-size: 13px; text-transform: uppercase;">Thesis Health</h4>
        <p style="font-size: 11px; color: #94a3b8; margin: 0 0 10px 0;">
            {intact_count} intact &middot; {len(flagged)} flagged. A thesis moves from Intact only when
            this cycle's evidence contradicts the original catalyst — not on price noise alone.
        </p>
        """
        if rows:
            thesis_block += f"""
            <table class="stock-table" style="margin-bottom: 15px;">
                <thead><tr><th>Stock</th><th>Status</th><th>Why</th></tr></thead>
                <tbody>{rows}</tbody>
            </table>
            """
        sections += thesis_block
    sections += _build_thesis_check_html(brief_data.get("thesis_check"), caps)
    sections += _build_sector_fit_html(brief_data.get("sector_fit"))

    # --- Estimate revision momentum -----------------------------------
    if revisions:
        rows = ""
        for r in revisions[: caps["research"]]:
            up = r["direction"] == "up"
            color = "#34d399" if up else "#f87171"
            arrow = "▲" if up else "▼"
            rows += f"""
            <tr>
                <td class="ew-td"><span class="stock-ticker">{r.get('ticker', '')}</span></td>
                <td class="ew-td num" style="color: {color}; font-weight: 700;">{arrow} {r['target_change_pct']:+.1f}%</td>
                <td class="ew-td" style="font-size: 11px; color: #94a3b8;">{r.get('sector', '')}</td>
            </tr>
            """
        sections += f"""
        <h4 style="margin: 15px 0 6px 0; color: #e2e8f0; font-size: 13px; text-transform: uppercase;">Estimate Revision Momentum</h4>
        <p style="font-size: 11px; color: #94a3b8; margin: 0 0 10px 0;">
            Target-price moves since the last run &mdash; the closest free proxy to analyst revision momentum.
        </p>
        <table class="stock-table" style="margin-bottom: 15px;">
            <thead><tr><th>Stock</th><th>Target &Delta;</th><th>Sector</th></tr></thead>
            <tbody>{rows}</tbody>
        </table>
        """

    # --- Variant perception ---------------------------------------------
    if variant:
        rows = ""
        for r in variant[: caps["research"]]:
            bullish = r["direction"] == "more_bullish"
            color = "#34d399" if bullish else "#f87171"
            rows += f"""
            <tr>
                <td class="ew-td"><span class="stock-ticker">{r.get('ticker', '')}</span></td>
                <td class="ew-td num">₹{r['our_estimate']:.0f}</td>
                <td class="ew-td num">₹{r['consensus_target']:.0f}</td>
                <td class="ew-td num" style="color: {color}; font-weight: 700;">{r['divergence_pct']:+.0f}%</td>
            </tr>
            """
        sections += f"""
        <h4 style="margin: 15px 0 6px 0; color: #e2e8f0; font-size: 13px; text-transform: uppercase;">Variant Perception</h4>
        <p style="font-size: 11px; color: #94a3b8; margin: 0 0 10px 0;">
            Where this pipeline's own Graham estimate diverges most from analyst consensus &mdash;
            the actual bet being made, not just the highest headline upside.
        </p>
        <table class="stock-table" style="margin-bottom: 15px;">
            <thead><tr><th>Stock</th><th>Our Estimate</th><th>Consensus</th><th>Divergence</th></tr></thead>
            <tbody>{rows}</tbody>
        </table>
        """

    # --- Sector curve stage ----------------------------------------------
    if curve_stage:
        rows = ""
        for sector, info in list(curve_stage.items())[: caps["curve"]]:
            rows += f"""
            <tr>
                <td class="ew-td">{sector.replace('_', ' ').title()}</td>
                <td class="ew-td">{info['stage']}</td>
                <td class="ew-td num">{info['median_qoq_growth_pct']:+.1f}%</td>
            </tr>
            """
        sections += f"""
        <h4 style="margin: 15px 0 6px 0; color: #e2e8f0; font-size: 13px; text-transform: uppercase;">Sector Curve Stage</h4>
        <table class="stock-table" style="margin-bottom: 15px;">
            <thead><tr><th>Sector</th><th>Stage</th><th>Median QoQ Growth</th></tr></thead>
            <tbody>{rows}</tbody>
        </table>
        """

    # --- Rotation engine track record -------------------------------------
    if hit_rate.get("total_scored") or recent_outcomes:
        win_rate = hit_rate.get("win_rate_pct")
        summary = (
            f"{hit_rate['wins']}/{hit_rate['total_scored']} decisions "
            f"({win_rate}%) played out within 45+ days of being made."
            if hit_rate.get("total_scored")
            else "No rotation decisions have reached the 45-day scoring window yet."
        )
        rows = ""
        for e in recent_outcomes[: caps["lists"]]:
            win = e.get("outcome") == "Thesis Playing Out"
            color = "#34d399" if win else "#f87171"
            ret_val = e.get("realized_return_pct")
            ret_str = f"{ret_val:+.1f}%" if isinstance(ret_val, (int, float)) else "N/A"
            rows += f"""
            <tr>
                <td class="ew-td"><span class="stock-ticker">{e.get('ticker', '')}</span></td>
                <td class="ew-td" style="color: {color}; font-weight: 700;">{e.get('outcome', '')}</td>
                <td class="ew-td num">{ret_str}</td>
            </tr>
            """
        sections += f"""
        <h4 style="margin: 15px 0 6px 0; color: #e2e8f0; font-size: 13px; text-transform: uppercase;">Rotation Engine Track Record</h4>
        <p style="font-size: 11px; color: #94a3b8; margin: 0 0 10px 0;">{summary}</p>
        """
        if rows:
            sections += f"""
            <table class="stock-table">
                <thead><tr><th>Stock</th><th>Outcome</th><th>Realized Return</th></tr></thead>
                <tbody>{rows}</tbody>
            </table>
            """

    sections += _build_track_record_html(brief_data.get("track_record"), caps)

    if not sections:
        return ""

    return f"""
    <div class="section-card">
        <h3 style="color: #a78bfa; margin-bottom: 4px; font-size: 16px;">Research Engine</h3>
        <p style="font-size: 12px; color: #94a3b8; margin: 0 0 14px 0;">
            Synthesis of this cycle's own signals &mdash; no new data, just sharper questions asked of it.
        </p>
        {sections}
    </div>
    """


def _escape_deep(value):
    """Recursively HTML-escapes every string in a nested structure.

    Feed titles, company names and filing text arrive from external sources
    and routinely contain '&', '<' or quotes; unescaped they corrupt the
    email markup mid-document. Escaping once at the boundary keeps every
    f-string below safe without peppering the template with escape calls."""
    if isinstance(value, str):
        return html_lib.escape(value, quote=True)
    if isinstance(value, dict):
        return {k: _escape_deep(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_escape_deep(v) for v in value]
    return value


# Sector selection.
#
# Every sector rendered every run, which is why sector cards are ~60% of the
# email at every tier — 51 KB of the 85 KB minimal render, against a 95 KB
# budget. The cap ladder trimmed rows *inside* each card and never trimmed the
# number of cards, so a day with two moving sectors still shipped eighteen.
#
# Sixteen of those were telling the reader that nothing had changed, which is
# the same state-not-delta problem the homepage had. Capping by delta makes the
# email smaller and more informative at once.
_SEVERITY_WEIGHT = {"Critical": 4, "High": 3, "Medium": 2, "Low": 1}


def _sector_names(sector_key):
    """Lower-cased slug, label, and escaped label aliases for matching warnings."""
    meta = SECTOR_METADATA.get(sector_key) or {}
    raw = (sector_key, meta.get("label", ""), meta.get("name", ""))
    names = {str(x).lower() for x in raw if x}
    names |= {html_lib.escape(n, quote=True) for n in names}
    return names


def _clip_headline(text, limit=92):
    """Truncate text cleanly at a word boundary when longer than ``limit``."""
    s = str(text or "").strip()
    if len(s) <= limit:
        return s
    cut = s[:limit].rsplit(" ", 1)[0].strip()
    return (cut or s[:limit].rstrip()) + "..."


def _sector_delta(sector_key, brief_data):
    """Severity-weighted count of what changed in this sector this run.

    Warnings carry the sector *label* ("Clean Energy") while the render loop
    keys on the slug ("clean_energy"), so a naive equality check matches
    nothing and the ranking silently degrades to alphabetical order — six
    sectors chosen by first letter, presented as the six that moved most.
    Both unescaped and HTML-escaped forms are accepted here.
    """
    names = _sector_names(sector_key)
    score = 0
    for w in brief_data.get("early_warnings") or []:
        if not isinstance(w, dict):
            continue
        if str(w.get("sector", "")).lower() not in names:
            continue
        if (w.get("status") or "ongoing") not in ("new", "escalated"):
            continue
        score += _SEVERITY_WEIGHT.get(w.get("severity"), 1)
    return score


def _sectors_to_render(brief_data, caps):
    """Ordered sector keys for this render, most-changed first.

    Inclusion: a sector appears only if something changed in it, or it carries
    news this cycle. A sector with neither has nothing to say that the
    dashboard is not already holding.
    """
    blocks = brief_data.get("sector_blocks")
    if isinstance(blocks, list) and blocks:
        # Already ordered and filtered by dashboard/sector_blocks.py. Reusing
        # it is the point: the email and the page must not rank sectors
        # differently from the same corpus.
        return [b["id"] for b in blocks[: caps.get("sectors", 6)]], len(blocks)

    scored = []
    for key in SECTOR_METADATA:
        if key == "macro_indicators":
            continue
        delta = _sector_delta(key, brief_data)
        news = len(brief_data.get(key) or [])
        if not delta and not news:
            continue
        scored.append((delta, news, key))

    # Deterministic: delta, then news volume, then name. Two sectors tying on
    # both must not swap places between runs.
    scored.sort(key=lambda r: (-r[0], -r[1], r[2]))
    return [key for _, _, key in scored[: caps.get("sectors", 6)]], len(scored)


def _sector_block_news_html(block, coverage_counts=None, limit=None):
    """Per-sector news from the shared block.

    Every headline is an external link; where a source URL is missing the row
    says so rather than emitting dead markup. Affected tickers carry the
    Phase-1 coverage link, so a name in a sector card is one click from the
    articles behind it.
    """
    if not block or not block.get("news"):
        return (
            "<p style='font-size:12px;color:#6b7280;margin:0;'>"
            "No news attributed to this sector in the window.</p>"
        )

    counts = coverage_counts or {}
    rows = []
    items = block["news"][:limit] if limit else block["news"]
    for item in items:
        headline = html_lib.escape(str(item.get("headline", "")))
        url = _safe_href(item.get("url"))
        title = (
            f"<a href='{url}' target='_blank' "
            f"rel='noopener noreferrer' class='news-title'>{headline}</a>"
            if url
            else f"<span class='news-title'>{headline}</span> "
            "<span style='font-size:10px;color:#6b7280;'>(source link not available)</span>"
        )
        tag = html_lib.escape(str((item.get("tags") or ["other"])[0]).replace("_", " "))
        tickers = " ".join(
            coverage_link(tk, counts.get(str(tk).upper(), 0))
            for tk in (item.get("affected_tickers") or [])[:3]
        )
        rows.append(
            "<div class='news-item'>"
            f"{title}"
            f"<div class='meta-line'>{_policy_badge(item.get('policy'))}"
            f"{html_lib.escape(str(item.get('source') or 'Source not available'))}"
            f" &middot; {tag}"
            f" &middot; {html_lib.escape(str(item.get('confidence') or 'M'))} confidence"
            f"{' &middot; ' + tickers if tickers else ''}</div></div>"
        )
    return "".join(rows)


def _build_sector_summary_html(brief_data, watchlist, sector_keys, raw_blocks_by_id):
    """Compact cross-sector summary table for the daily email.

    Summarizes every active sector (signals, 30-day policy lean, top catalyst)
    in one scannable card instead of omitting all but two sectors or repeating
    per-sector valuation walls. ``brief_data`` and ``watchlist`` arrive escaped.
    """
    if not sector_keys:
        return ""
    warnings = [
        w for w in (brief_data.get("early_warnings") or []) if isinstance(w, dict)
    ]
    balance = brief_data.get("policy_balance") or {}
    rows_html = ""
    for sector in sector_keys[:8]:
        meta = _escape_deep(SECTOR_METADATA.get(sector) or {})
        label = meta.get("label") or html_lib.escape(_sector_label(sector))
        icon = meta.get("icon") or ""
        names = _sector_names(sector)

        sec_warns = [
            w
            for w in warnings
            if str(w.get("sector", "")).lower() in names
            and (w.get("status") or "ongoing") in ("new", "escalated")
        ]
        risk_n = sum(1 for w in sec_warns if w.get("direction") == "risk")
        opp_n = sum(1 for w in sec_warns if w.get("direction") == "opportunity")
        sig_parts = []
        if risk_n:
            sig_parts.append(f"<span style='color:#f87171;'>&#9660; {risk_n}</span>")
        if opp_n:
            sig_parts.append(f"<span style='color:#34d399;'>&#9650; {opp_n}</span>")
        sig_cell = (
            " ".join(sig_parts)
            if sig_parts
            else "<span style='color:#6b7280;'>&mdash;</span>"
        )

        bal = balance.get(sector) if isinstance(balance, dict) else {}
        if isinstance(bal, dict) and (bal.get("tailwind") or bal.get("headwind")):
            tw = f"{bal.get('tailwind', 0):g}"
            hw = f"{bal.get('headwind', 0):g}"
            pol_cell = (
                f"<span style='color:#34d399;'>&#9650;{tw}</span> / "
                f"<span style='color:#f87171;'>&#9660;{hw}</span>"
            )
        else:
            pol_cell = "<span style='color:#6b7280;'>&mdash;</span>"

        lead_html = ""
        block = raw_blocks_by_id.get(sector)
        if block and block.get("news"):
            first = block["news"][0]
            hl = html_lib.escape(_clip_headline(first.get("headline", ""), 92))
            url = _safe_href(first.get("url"))
            lead_html = (
                f"<a href='{url}' target='_blank' style='color:#e2e8f0;'>{hl}</a>"
                if url
                else hl
            )
        else:
            filtered = _feed_rows(brief_data.get(sector) or [], "title", watchlist)
            if filtered:
                first = filtered[0]
                hl = _clip_headline(html_lib.unescape(str(first.get("_shown", ""))), 92)
                hl = html_lib.escape(hl)
                url = _safe_href(first.get("link"))
                lead_html = (
                    f"<a href='{url}' target='_blank' style='color:#e2e8f0;'>{hl}</a>"
                    if url
                    else hl
                )
            elif sec_warns:
                top_w = max(
                    sec_warns,
                    key=lambda w: (
                        w.get("status") == "escalated",
                        w.get("direction") == "opportunity",
                        _SEVERITY_WEIGHT.get(w.get("severity"), 1),
                    ),
                )
                raw_sig = (
                    top_w.get("signal")
                    or top_w.get("summary")
                    or top_w.get("category")
                    or ""
                )
                summary_txt = html_lib.escape(
                    _clip_headline(html_lib.unescape(str(raw_sig)), 76)
                )
                lead_html = (
                    f"<span class='stock-ticker'>{top_w.get('ticker', '')}</span> "
                    f"<span style='color:#cbd5e1;'>{summary_txt}</span>"
                )

        if not (
            sig_parts
            or pol_cell != "<span style='color:#6b7280;'>&mdash;</span>"
            or lead_html
        ):
            continue
        rows_html += (
            f"<tr><td>{sector_link(sector, f'{icon} {label}', style='color:#f1f5f9;text-decoration:underline;font-weight:700;')}</td>"
            f"<td>{sig_cell}</td>"
            f"<td>{pol_cell}</td>"
            f"<td style='font-size:12px;color:#cbd5e1;'>{lead_html or '&mdash;'}</td></tr>"
        )

    if not rows_html:
        return ""
    return f"""
    <div class="section-card">
        <h3 style="color: #60a5fa; margin-bottom: 6px; font-size: 16px;">Sector Summary</h3>
        <p style="font-size: 11px; color: #6b7280; margin: 0 0 10px 0;">
            Active sectors ranked by change this cycle (signals, 30-day policy lean, top trigger).
        </p>
        <table class="stock-table">
            <thead><tr><th>Sector</th><th>Signals</th><th>Policy</th><th>Top Catalyst</th></tr></thead>
            <tbody>{rows_html}</tbody>
        </table>
    </div>
    """


def _build_kpi_strip_html(raw_brief, watchlist, weekly=True):
    """Compact 4-tile KPI pulse bar for Option C weekly and Option B daily."""
    warns = [w for w in (raw_brief.get("early_warnings") or []) if isinstance(w, dict)]
    risks_n = sum(
        1
        for w in warns
        if w.get("direction") == "risk" and w.get("severity") in ("Critical", "High")
    )
    opps_n = sum(1 for w in warns if w.get("direction") == "opportunity")
    po = raw_brief.get("policy_outcomes")
    po_n = (
        int(po.get("count") or len(po.get("scenarios") or []))
        if isinstance(po, dict)
        else 0
    )
    if weekly:
        em = raw_brief.get("early_moat")
        fourth_val = (
            int(em.get("count") or len(em.get("candidates") or []))
            if isinstance(em, dict)
            else 0
        )
        fourth_lbl = "Early Moat"
        fourth_col = "#a78bfa"
    else:
        fourth_val = sum(1 for w in warns if w.get("category") == "Competitive Threat")
        fourth_lbl = "YoY Rivals"
        fourth_col = "#fbbf24"
    return f"""
    <div style="display:table;width:100%;border-collapse:separate;border-spacing:10px 0;padding:12px 15px;background-color:#0f172a;border-bottom:1px solid #1f2937;box-sizing:border-box;">
        <div style="display:table-cell;width:25%;background-color:#111827;border:1px solid #1f2937;border-radius:8px;padding:10px 12px;">
            <div style="font-size:20px;font-weight:700;color:#f87171;line-height:1.1;">{risks_n}</div>
            <div style="font-size:10px;text-transform:uppercase;color:#94a3b8;letter-spacing:0.4px;margin-top:3px;">Crit/High Risks</div>
        </div>
        <div style="display:table-cell;width:25%;background-color:#111827;border:1px solid #1f2937;border-radius:8px;padding:10px 12px;">
            <div style="font-size:20px;font-weight:700;color:#34d399;line-height:1.1;">{opps_n}</div>
            <div style="font-size:10px;text-transform:uppercase;color:#94a3b8;letter-spacing:0.4px;margin-top:3px;">Opportunities</div>
        </div>
        <div style="display:table-cell;width:25%;background-color:#111827;border:1px solid #1f2937;border-radius:8px;padding:10px 12px;">
            <div style="font-size:20px;font-weight:700;color:#f8fafc;line-height:1.1;">{po_n}</div>
            <div style="font-size:10px;text-transform:uppercase;color:#94a3b8;letter-spacing:0.4px;margin-top:3px;">Pre-Reaction</div>
        </div>
        <div style="display:table-cell;width:25%;background-color:#111827;border:1px solid #1f2937;border-radius:8px;padding:10px 12px;">
            <div style="font-size:20px;font-weight:700;color:{fourth_col};line-height:1.1;">{fourth_val}</div>
            <div style="font-size:10px;text-transform:uppercase;color:#94a3b8;letter-spacing:0.4px;margin-top:3px;">{fourth_lbl}</div>
        </div>
    </div>
    """


def _build_weekly_risk_radar_html(warnings, caps, include_opps=False, max_risks=8):
    """Compact bullet list of Critical/High risk alerts (plus top opportunities on daily)."""
    rows = [w for w in (warnings or []) if isinstance(w, dict)]
    crit_high = [
        w
        for w in rows
        if w.get("direction") == "risk" and w.get("severity") in ("Critical", "High")
    ]
    top_opps = (
        [
            w
            for w in rows
            if w.get("direction") == "opportunity"
            and w.get("severity") in ("Critical", "High")
        ][:2]
        if include_opps
        else []
    )
    ct_count = sum(1 for w in rows if w.get("category") == "Competitive Threat")
    if not crit_high and not top_opps and not ct_count:
        return ""
    limit = max(3, min(caps.get("warnings", 12), max_risks))
    items = ""
    for w in crit_high[:limit]:
        sev = w.get("severity") or "High"
        tk = w.get("ticker") or w.get("sector") or "Sector"
        cat = w.get("category") or "Risk"
        sig = html_lib.escape(
            _clip_headline(html_lib.unescape(str(w.get("signal") or "")), 110)
        )
        items += (
            f"<li style='margin-bottom:5px;'>"
            f"<span class='badge badge-danger-alert' style='font-size:9px;margin-right:4px;'>{sev}</span>"
            f"<span class='stock-ticker'>{tk}</span> "
            f"<strong>{cat}:</strong> {sig}</li>"
        )
    if not items:
        items = "<li>No Critical or High risk alerts this cycle.</li>"
    for w in top_opps:
        sev = w.get("severity") or "High"
        tk = w.get("ticker") or w.get("sector") or "Sector"
        cat = w.get("category") or "Opportunity"
        sig = html_lib.escape(
            _clip_headline(html_lib.unescape(str(w.get("signal") or "")), 110)
        )
        items += (
            f"<li style='margin-bottom:5px;'>"
            f"<span class='badge badge-success-alert' style='font-size:9px;margin-right:4px;'>{sev}</span>"
            f"<span class='stock-ticker'>{tk}</span> "
            f"<strong>{cat}:</strong> {sig}</li>"
        )
    ct_note = (
        f"<p style='font-size:11px;color:#6b7280;margin:8px 0 0 0;'>"
        f"YoY Competitive Threats: <strong>{ct_count}</strong> "
        f"(full list on the Dashboard).</p>"
        if ct_count
        else ""
    )
    return f"""
    <div class="section-card">
        <h3 style="color: #60a5fa; margin: 0 0 8px 0; font-size: 14px; text-transform: uppercase; letter-spacing: 0.4px;">Priority Risk Radar</h3>
        <ul style="margin: 0; padding-left: 18px; font-size: 12px; line-height: 1.5; color: #cbd5e1;">{items}</ul>
        {ct_note}
    </div>
    """


def _build_weekly_sector_table_html(
    brief_data,
    raw_brief,
    watchlist,
    raw_blocks_by_id,
    caps,
    *,
    show_pe=True,
    max_sectors=None,
):
    """Compact multi-sector table for Option C weekly (all 18 + P/E) & Option B daily (top 12)."""
    warnings = [
        w for w in (brief_data.get("early_warnings") or []) if isinstance(w, dict)
    ]
    balance = brief_data.get("policy_balance") or {}
    val_by_sec = {
        str(r.get("sector")): r
        for r in (raw_brief.get("sector_valuation") or [])
        if isinstance(r, dict) and r.get("sector")
    }
    emerging_map = brief_data.get("emerging_players") or {}
    if not isinstance(emerging_map, dict):
        emerging_map = {}

    ranked = []
    radar_mentions = []
    for sector, raw_meta in SECTOR_METADATA.items():
        if sector == "macro_indicators":
            continue
        meta = _escape_deep(raw_meta or {})
        label = meta.get("label") or html_lib.escape(_sector_label(sector))
        icon = meta.get("icon") or ""
        names = _sector_names(sector)

        sw = [w for w in warnings if str(w.get("sector", "")).lower() in names]
        r_n = sum(1 for w in sw if w.get("direction") == "risk")
        o_n = sum(1 for w in sw if w.get("direction") == "opportunity")
        bal = balance.get(sector) if isinstance(balance, dict) else {}
        tw = (bal.get("tailwind", 0) or 0) if isinstance(bal, dict) else 0
        hw = (bal.get("headwind", 0) or 0) if isinstance(bal, dict) else 0

        block = raw_blocks_by_id.get(sector)
        filtered_news = _feed_rows(brief_data.get(sector) or [], "title", watchlist)
        has_news = bool((block and block.get("news")) or filtered_news)

        lead_html = ""
        if block and block.get("news"):
            first = block["news"][0]
            hl = html_lib.escape(_clip_headline(first.get("headline", ""), 76))
            url = _safe_href(first.get("url"))
            lead_html = (
                f"<a href='{url}' target='_blank' style='color:#e2e8f0;text-decoration:none;'>{hl}</a>"
                if url
                else hl
            )
            more_n = len(block["news"]) - 1
            if more_n > 0 and caps.get("news", 1) >= 2:
                lead_html += (
                    f" <span style='color:#6b7280;font-size:10px;'>(+{more_n})</span>"
                )
        elif filtered_news:
            first = filtered_news[0]
            hl = html_lib.escape(
                _clip_headline(html_lib.unescape(str(first.get("_shown", ""))), 76)
            )
            url = _safe_href(first.get("link"))
            lead_html = (
                f"<a href='{url}' target='_blank' style='color:#e2e8f0;text-decoration:none;'>{hl}</a>"
                if url
                else hl
            )
            more_n = len(filtered_news) - 1
            if more_n > 0 and caps.get("news", 1) >= 2:
                lead_html += (
                    f" <span style='color:#6b7280;font-size:10px;'>(+{more_n})</span>"
                )
        elif sw:
            top_w = sw[0]
            raw_sig = f"{top_w.get('ticker', '')} {top_w.get('category', '')}: {top_w.get('signal', '')}"
            lead_html = html_lib.escape(_clip_headline(html_lib.unescape(raw_sig), 76))

        # Preserve resolved news-scanned emerging rivals in one compact footnote.
        for p in emerging_map.get(sector) or []:
            if isinstance(p, dict) and p.get("status") == "Unresolved":
                continue
            if isinstance(p, dict):
                tk_part = f" ({p['ticker']})" if p.get("ticker") else ""
                radar_mentions.append(
                    f"<strong>{p.get('name', '')}</strong>{tk_part} [{p.get('status', 'Scanned')}]"
                )
            elif p:
                radar_mentions.append(f"<strong>{p}</strong>")

        pe_row = val_by_sec.get(sector) or {}
        if pe_row.get("median_pe"):
            sc_cnt = pe_row.get("stock_count")
            solo = (
                " <span style='color:#6b7280;font-size:9px;'>(solo)</span>"
                if sc_cnt is not None and int(sc_cnt) < 2
                else ""
            )
            pe_cell = f"{float(pe_row['median_pe']):.1f}x{solo}"
        else:
            pe_cell = "<span style='color:#6b7280;'>&mdash;</span>"

        score = r_n * 2 + o_n + tw + hw + (2 if has_news else 0)
        ranked.append(
            (score, label, icon, r_n, o_n, tw, hw, pe_cell, lead_html, sector)
        )

    ranked.sort(key=lambda x: (-x[0], x[1]))
    active_ranked = [r for r in ranked if r[0] > 0]
    total_tracked = len(ranked)
    limit = (
        max_sectors
        if max_sectors is not None
        else caps.get("summary_sectors", total_tracked)
    )
    show_all = limit >= total_tracked
    shown = (ranked if show_all else active_ranked)[:limit]
    if not shown:
        return ""

    rows_html = ""
    for _, label, icon, r_n, o_n, tw, hw, pe_cell, lead_html, sector in shown:
        sig_parts = []
        if r_n:
            sig_parts.append(f"<span style='color:#f87171;'>&#9660;{r_n}</span>")
        if o_n:
            sig_parts.append(f"<span style='color:#34d399;'>&#9650;{o_n}</span>")
        sig_cell = (
            " ".join(sig_parts)
            if sig_parts
            else "<span style='color:#6b7280;'>&mdash;</span>"
        )
        pol_cell = (
            f"<span style='color:#34d399;'>&#9650;{tw:g}</span>/"
            f"<span style='color:#f87171;'>&#9660;{hw:g}</span>"
            if (tw or hw)
            else "<span style='color:#6b7280;'>&mdash;</span>"
        )
        pe_td = f"<td style='white-space:nowrap;'>{pe_cell}</td>" if show_pe else ""
        rows_html += (
            f"<tr><td>{sector_link(sector, f'<strong>{icon} {label}</strong>', style='color:#f1f5f9;text-decoration:underline;')}</td>"
            f"<td>{sig_cell}</td>"
            f"<td>{pol_cell}</td>"
            f"{pe_td}"
            f"<td style='font-size:11.5px;'>{lead_html or 'Quiet cycle'}</td></tr>"
        )

    eligible_count = total_tracked if show_all else len(active_ranked)
    hidden = eligible_count - len(shown)
    hidden_note = (
        f"<p style='font-size:11px;color:#6b7280;margin:8px 0 0 0;'>"
        f"Showing the {len(shown)} most-changed of {eligible_count} sectors with activity — see all on the dashboard.</p>"
        if hidden > 0
        else ""
    )
    radar_html = (
        f"<div style='margin-top:10px;padding:8px 10px;background-color:rgba(245,158,11,0.05);"
        f"border-left:3px solid #f59e0b;border-radius:4px;font-size:11px;color:#94a3b8;'>"
        f"<strong style='color:#f59e0b;text-transform:uppercase;font-size:10px;'>"
        f"Emerging Competitor Radar:</strong> {', '.join(radar_mentions[:8])}"
        f"{f' +{len(radar_mentions) - 8} more' if len(radar_mentions) > 8 else ''}</div>"
        if radar_mentions
        else ""
    )
    heading = (
        f"All {total_tracked} Sectors &middot; Signals, Policy Lean &amp; Median P/E"
        if show_pe
        else f"Sector Summary &middot; Active Sectors (Top {len(shown)} of {total_tracked})"
    )
    sub = (
        "Solo-holding sectors marked <code>(solo)</code> instead of reporting a peer median."
        if show_pe
        else "Replaces duplicate full sector cards — scan active sectors in seconds."
    )
    pe_th = "<th>Med P/E</th>" if show_pe else ""
    return f"""
    <div class="section-card">
        <h3 style="color: #60a5fa; margin: 0 0 4px 0; font-size: 14px; text-transform: uppercase; letter-spacing: 0.4px;">{heading}</h3>
        <p style="font-size: 11px; color: #6b7280; margin: 0 0 10px 0;">{sub}</p>
        <table class="stock-table">
            <thead><tr><th>Sector</th><th>Signals</th><th>30d Pol</th>{pe_th}<th>Top Catalyst / Trigger</th></tr></thead>
            <tbody>{rows_html}</tbody>
        </table>
        {hidden_note}
        {radar_html}
    </div>
    """


def _render_email(brief_data, watchlist, caps, weekly=True):
    """Renders the HTML document at the row caps given.

    When ``weekly`` is False (Mon-Fri/Sun), renders the Lean Daily Triage:
    executive summary, policy direction & second-order read-throughs first,
    critical alerts, active holdings & portfolio/calendar pulse, plus top
    sector headlines — keeping daily mail crisp (~35-50 KB) while slow
    reference tables (Graham/Buffett, Peer P/E, Curve Stage, Track Record,
    and appendices) live on the Dashboard and the Saturday Weekly Digest.
    """
    raw_brief = brief_data or {}
    raw_watch = watchlist or {}
    # Preheader and executive summary come from the shared day summary computed
    # on unescaped data, then escaped once for HTML rendering.
    summary = build_summary(raw_brief, raw_watch)
    preheader = html_lib.escape(build_preheader(summary), quote=True)
    escaped_summary = _escape_deep(summary)

    brief_data = _escape_deep(raw_brief)
    watchlist = _escape_deep(raw_watch)
    today_str = datetime.date.today().strftime("%B %d, %Y")
    safe_dash = _safe_href(DASHBOARD_URL, fallback="#")
    safe_landing = _safe_href(
        with_fragment(DASHBOARD_URL, LANDING_FRAGMENT), fallback="#"
    )

    style = """
    <style>
        body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background-color: #0b0f19; color: #cbd5e1; margin: 0; padding: 20px; }
        .preheader { display: none !important; visibility: hidden; opacity: 0; color: transparent; height: 0; width: 0; overflow: hidden; mso-hide: all; }
        .container { max-width: 650px; margin: 0 auto; background-color: #111827; border-radius: 12px; border: 1px solid #1f2937; overflow: hidden; box-shadow: 0 4px 20px rgba(0,0,0,0.5); }
        .header { background: linear-gradient(135deg, #1e3a8a, #0f172a); padding: 32px 30px; text-align: center; border-bottom: 2px solid #3b82f6; }
        .header h1 { margin: 0; font-size: 24px; color: #ffffff; letter-spacing: 0.5px; }
        .header p { margin: 6px 0 0 0; font-size: 14px; color: #94a3b8; }
        .cta-button { display: inline-block; margin-top: 18px; padding: 11px 26px; background: linear-gradient(135deg, #3b82f6, #2563eb); color: #ffffff !important; font-size: 13px; font-weight: 600; text-decoration: none; border-radius: 8px; letter-spacing: 0.3px; box-shadow: 0 2px 8px rgba(37,99,235,0.4); }
        .summary-strip { display: table; width: 100%; border-collapse: collapse; background-color: #0f172a; border-bottom: 1px solid #1f2937; }
        .stat { display: table-cell; padding: 16px 10px; text-align: center; border-right: 1px solid #1f2937; vertical-align: middle; }
        .stat:last-child { border-right: none; }
        .stat-num { font-size: 22px; font-weight: 700; line-height: 1; }
        .stat-label { font-size: 10px; color: #6b7280; text-transform: uppercase; letter-spacing: 0.5px; margin-top: 6px; }
        .method-badge { display: inline-block; margin-left: 6px; padding: 1px 6px; font-size: 8px; font-weight: 600; border-radius: 4px; text-transform: uppercase; letter-spacing: 0.3px; vertical-align: middle; }
        .method-analyst { background-color: #0c2a4d; color: #60a5fa; }
        .method-fundamental { background-color: #2a230c; color: #fbbf24; }
        .section-card { padding: 25px; border-bottom: 1px solid #1f2937; }
        .section-card:last-child { border-bottom: none; }
        .sector-title { display: flex; align-items: center; font-size: 18px; color: #3b82f6; font-weight: bold; margin-bottom: 15px; }
        .sector-icon { margin-right: 8px; font-size: 20px; }
        .news-item { margin-bottom: 15px; padding-bottom: 12px; border-bottom: 1px dashed #374151; }
        .news-item:last-child { border-bottom: none; margin-bottom: 0; padding-bottom: 0; }
        .news-title { font-size: 14px; font-weight: 600; color: #e2e8f0; text-decoration: none; }
        .news-title:hover { color: #60a5fa; }
        .meta-line { font-size: 11px; color: #6b7280; margin-top: 4px; }
        .badge { display: inline-block; padding: 2px 6px; font-size: 10px; font-weight: bold; border-radius: 4px; text-transform: uppercase; }
        .badge-positive { background-color: #065f46; color: #34d399; }
        .badge-neutral { background-color: #374151; color: #9ca3af; }
        .badge-negative { background-color: #7f1d1d; color: #f87171; }
        .badge-success-alert { background-color: #065f46; color: #34d399; font-size: 9px; padding: 2px 6px; border-radius: 4px; display: inline-block; }
        .kpi { margin-left: 6px; font-size: 9px; padding: 2px 6px; border-radius: 4px; font-weight: bold; display: inline-block; }
        .kpi-pos { background-color: #065f46; color: #34d399; }
        .kpi-neg { background-color: #7f1d1d; color: #f87171; }
        .kpi-eps-pos { margin-left: 4px; font-size: 8px; padding: 2px 5px; background-color: #1e1b4b; color: #a78bfa; }
        .kpi-eps-neg { margin-left: 4px; font-size: 8px; padding: 2px 5px; background-color: #2a1215; color: #f87171; }
        .ew-td { padding: 8px; font-size: 12px; border-bottom: 1px solid #1f2937; }
        .stock-table { width: 100%; border-collapse: collapse; margin-top: 15px; background-color: #0f172a; border-radius: 8px; overflow: hidden; border: 1px solid #1f2937; }
        .stock-table th { background-color: #1e293b; color: #94a3b8; font-size: 11px; padding: 8px; text-align: left; text-transform: uppercase; border-bottom: 1px solid #1f2937; }
        .stock-table td { padding: 8px; font-size: 12px; border-bottom: 1px solid #1f2937; color: #cbd5e1; }
        .stock-ticker { font-weight: bold; color: #60a5fa; }
        .stock-growth { font-weight: bold; color: #34d399; }
        .stock-catalyst { font-size: 11px; color: #94a3b8; padding: 6px 8px 8px 8px !important; background-color: #0b0f19; }
        .footer { padding: 20px; background-color: #0f172a; text-align: center; font-size: 11px; color: #4b5563; border-top: 1px solid #1f2937; }
        .footer a { color: #3b82f6; text-decoration: none; }
    </style>
    """

    # Headline counts for the summary strip / preview text (matching deltas).
    warnings = brief_data.get("early_warnings", [])
    risk_count = summary.get("critical_total", 0)
    opp_count = summary.get("opportunities_total", 0)
    sectors_tracked = sum(
        1 for s in (watchlist or {}) if s in SECTOR_METADATA and s != "macro_indicators"
    )

    exec_summary_html = _build_exec_summary_html(escaped_summary)
    alert_cards_html = _build_alert_cards_html(
        escaped_summary, raw_brief.get("coverage_count"), caps
    )
    summary_strip_html = (
        ""
        if not weekly
        else f"""<div class="summary-strip">
                <div class="stat">
                    <div class="stat-num" style="color: #f87171;">{risk_count}</div>
                    <div class="stat-label">New / Escalated Risks</div>
                </div>
                <div class="stat">
                    <div class="stat-num" style="color: #34d399;">{opp_count}</div>
                    <div class="stat-label">Opportunities</div>
                </div>
                <div class="stat">
                    <div class="stat-num" style="color: #60a5fa;">{sectors_tracked}</div>
                    <div class="stat-label">Sectors Tracked</div>
                </div>
            </div>"""
    )

    body_html = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        {style}
    </head>
    <body>
        <span class="preheader">{preheader}</span>
        <div class="container">
            <div class="header">
                <h1>🇮🇳 India Policy &amp; Growth Sector Brief</h1>
                <p>{"Weekly Digest" if weekly else "Daily Intelligence Report"} | {today_str}</p>
                <a href="{safe_landing}" class="cta-button" target="_blank">View Live Dashboard</a>
            </div>
    """

    render_caps = (
        caps
        if weekly
        else {
            **caps,
            "companies": min(caps.get("companies", 5), 4),
            "warnings": min(caps.get("warnings", 12), 6),
            "sectors": min(caps.get("sectors", 4), 2),
            "news": min(caps.get("news", 3), 2),
            "portfolio": min(caps.get("portfolio", 5), 4),
            "calendar": min(caps.get("calendar", 8), 5),
        }
    )

    # Data-freshness banner: warn prominently when the live price refresh
    # largely failed, so stale numbers are never silently presented as current.
    freshness = brief_data.get("freshness", {}).get("live_prices")
    if freshness and freshness.get("total"):
        updated, total = freshness["updated"], freshness["total"]
        if updated < total * 0.8:
            body_html += f"""
            <div style="padding: 10px 25px; background-color: #2a230c; color: #fbbf24; font-size: 12px; border-bottom: 1px solid #1f2937;">
                ⚠ Live price refresh degraded: only {updated}/{total} stocks updated this run.
                Prices for the remainder are from a previous briefing.
            </div>
    """

    raw_blocks_by_id = {
        b.get("id"): b
        for b in (raw_brief.get("sector_blocks") or [])
        if isinstance(b, dict)
    }

    if weekly:
        # Option C — Right-Sized Saturday Weekly Digest: single 18-sector
        # table (with Median P/E & solo flag) instead of duplicate full sector
        # cards, compact risk radar, policy direction, pre-reaction pipeline,
        # early moat, and grouped read-throughs.
        body_html += _build_kpi_strip_html(raw_brief, raw_watch, weekly=True)
        body_html += exec_summary_html
        body_html += _build_weekly_sector_table_html(
            brief_data,
            raw_brief,
            watchlist,
            raw_blocks_by_id,
            render_caps,
            show_pe=True,
        )
        # Disclose any holdings whose fundamental upside estimate was clamped
        # at the pipeline's floor/ceiling bound (matches the old stock table).
        capped_notes = []
        for sec, stocks in watchlist.items():
            if sec == "macro_indicators" or not isinstance(stocks, list):
                continue
            for s in stocks:
                if (
                    isinstance(s, dict)
                    and s.get("upside_capped")
                    and s.get("growth_pct")
                ):
                    bound = "&le;" if s["upside_capped"] == "floor" else "&ge;"
                    capped_notes.append(
                        f"<strong>{s.get('ticker', '')}</strong>: {bound} {s['growth_pct']} (capped)"
                    )
        if capped_notes:
            body_html += (
                "<div style='padding:0 25px 8px 25px;font-size:11px;color:#94a3b8;'>"
                "Estimate bounds: " + ", ".join(capped_notes[:6]) + "</div>"
            )
        body_html += _build_weekly_risk_radar_html(warnings, render_caps)
        body_html += build_cut_bait_review_html(
            raw_brief.get("cut_bait_review"), limit=6, urgent_only=False
        )
        body_html += _build_policy_direction_html(
            brief_data.get("policy_impacts"),
            render_caps,
            brief_data.get("policy_partnerships"),
        )
        body_html += build_policy_outcomes_html(
            raw_brief.get("policy_outcomes"),
            limit=min(caps.get("lists", 5), 5),
            dashboard_url=DASHBOARD_URL,
        )
        body_html += build_early_moat_html(
            raw_brief.get("early_moat"), limit=min(caps.get("lists", 5), 5)
        )
        body_html += build_read_through_html(
            raw_brief.get("read_throughs"),
            limit=min(caps.get("lists", 5), 4),
            dashboard_url=DASHBOARD_URL,
        )
    else:
        # Option B — Lean Daily Triage: KPI pulse bar, top-12 active sectors
        # table (no duplicate full sector cards), priority risk radar, newest
        # policy direction, pre-reaction bets, and grouped read-throughs.
        body_html += _build_kpi_strip_html(raw_brief, raw_watch, weekly=False)
        body_html += exec_summary_html
        body_html += _build_weekly_sector_table_html(
            brief_data,
            raw_brief,
            watchlist,
            raw_blocks_by_id,
            render_caps,
            show_pe=False,
            max_sectors=min(12, render_caps.get("summary_sectors", 12)),
        )
        body_html += _build_weekly_risk_radar_html(
            warnings, render_caps, include_opps=True, max_risks=5
        )
        body_html += build_cut_bait_review_html(
            raw_brief.get("cut_bait_review"), limit=3, urgent_only=True
        )
        body_html += _build_policy_direction_html(
            brief_data.get("policy_impacts"),
            render_caps,
            brief_data.get("policy_partnerships"),
        )
        body_html += build_policy_outcomes_html(
            raw_brief.get("policy_outcomes"),
            limit=3,
            dashboard_url=DASHBOARD_URL,
        )
        body_html += build_read_through_html(
            raw_brief.get("read_throughs"),
            limit=3,
            dashboard_url=DASHBOARD_URL,
        )
    selected_sectors, eligible_total = [], 0
    sectors_candidate = []
    sectors_rendered = []

    for sector in sectors_candidate:
        if not weekly and len(sectors_rendered) >= 3:
            break
        news_items = brief_data.get(sector) or []
        block = raw_blocks_by_id.get(sector)
        meta = _escape_deep(SECTOR_METADATA[sector])
        stocks = watchlist.get(sector, [])

        # Format news HTML. The email carries the top items per sector to
        # stay under Gmail's ~102 KB clip limit; the dashboard has them all.
        news_html = ""
        if block:
            news_html = _sector_block_news_html(
                block,
                raw_brief.get("coverage_count"),
                limit=render_caps.get("news"),
            )
            block_overflow = len(block.get("news") or []) - render_caps.get("news", 3)
            if block_overflow > 0:
                news_html += (
                    f"<p style='font-size: 11px; color: #6b7280; margin: 6px 0 0 0;'>"
                    f"+ {block_overflow} more on the "
                    f"<a href='{safe_dash}' style='color: #60a5fa;' target='_blank'>live dashboard</a>."
                    f"</p>"
                )
        elif news_items:
            # Same rules as the feed sections: no routine disclosure, no
            # items the LLM reader judged immaterial, gist where there is one.
            news_items = _feed_rows(news_items, "title", watchlist)
            for item in news_items[: render_caps["news"]]:
                badge = _policy_badge(item.get("policy"))
                item_href = _safe_href(item.get("link"))
                link_html = (
                    f'<a href="{item_href}" class="news-title" target="_blank">{item["_shown"]}</a>'
                    if item_href
                    else f'<span class="news-title">{item["_shown"]}</span>'
                )
                news_html += f"""
                <div class="news-item">
                    {link_html}
                    <div class="meta-line">
                        {badge}<span>{item.get('source', '')}</span> | <span>{item.get('date', '')}</span>
                    </div>
                </div>
                """
            overflow = len(news_items) - render_caps["news"]
            if overflow > 0:
                news_html += (
                    f"<p style='font-size: 11px; color: #6b7280; margin: 6px 0 0 0;'>"
                    f"+ {overflow} more on the "
                    f"<a href='{safe_dash}' style='color: #60a5fa;' target='_blank'>live dashboard</a>."
                    f"</p>"
                )
        if not news_html:
            if not weekly:
                continue
            news_html = "<p style='font-size: 13px; color: #4b5563; font-style: italic;'>No policy updates tracked in this cycle.</p>"
        sectors_rendered.append(sector)

        # Format stocks HTML table — capped per sector: the email is the
        # digest, the dashboard is the detail (47 full cards alone were
        # ~36 KB, pushing even the compact render against Gmail's clip).
        stock_rows = ""
        shown_stocks = stocks[: caps.get("stocks", len(stocks))]
        for s in shown_stocks:
            rating_text = s.get("rating", "N/A")
            growth_val = s.get("revenue_growth")
            earnings_val = s.get("earnings_growth")
            analyst_count = s.get("analyst_count")

            # Contextual revenue growth badge
            growth_badge = ""
            if growth_val:
                is_negative = growth_val.startswith("-")
                if is_negative:
                    growth_badge = f"<span class='kpi kpi-neg'>{growth_val} YoY</span>"
                else:
                    growth_badge = f"<span class='kpi kpi-pos'>{growth_val} YoY</span>"

            # Contextual earnings growth badge
            earnings_badge = ""
            if earnings_val:
                is_negative = earnings_val.startswith("-")
                if is_negative:
                    earnings_badge = (
                        f"<span class='kpi kpi-eps-neg'>EPS {earnings_val}</span>"
                    )
                else:
                    earnings_badge = (
                        f"<span class='kpi kpi-eps-pos'>EPS {earnings_val}</span>"
                    )

            potential_str = s.get("growth_pct")
            potential_color = "#cbd5e1"
            if potential_str and s.get("upside_capped"):
                # The fundamental estimate was clamped at this bound; the
                # number is the bound, not the estimate (dashboard/builder.py).
                bound = "&le;" if s["upside_capped"] == "floor" else "&ge;"
                potential_str = f"{bound} {potential_str} (capped)"
                potential_color = (
                    "#f87171" if s["upside_capped"] == "floor" else "#34d399"
                )
            elif potential_str:
                if potential_str.startswith("-"):
                    potential_color = "#f87171"  # red
                elif potential_str.startswith("+"):
                    potential_color = "#34d399"  # green
            else:
                potential_str = "—"

            # Disclose how the upside was derived (analyst consensus vs model).
            method = s.get("estimate_method")
            method_badge = ""
            if method == "Analyst Consensus":
                method_badge = "<div><span class='method-badge method-analyst'>Analyst</span></div>"
            elif method == "Fundamental Estimate":
                method_badge = "<div><span class='method-badge method-fundamental'>Model Est.</span></div>"

            target_val = s.get("target")
            target_str = f"₹{target_val}" if target_val else "—"

            # Rating badge with analyst count
            analyst_str = f" ({analyst_count})" if analyst_count else ""
            rating_badge = (
                f"<span class='badge badge-neutral' style='font-size: 8px; margin-left: 6px; background-color: #1e293b; color: #60a5fa;'>{rating_text}{analyst_str}</span>"
                if rating_text and str(rating_text) not in ("N/A", "None")
                else ""
            )

            price_val = s.get("price")
            price_str = f"₹{price_val}" if price_val else "—"

            stock_rows += f"""
            <tr>
                <td class="stock-ticker">{s['ticker']}{rating_badge}</td>
                <td>{s['name']}{growth_badge}{earnings_badge}</td>
                <td>{price_str}</td>
                <td>{target_str}</td>
                <td class="stock-growth" style="color: {potential_color} !important;">{potential_str}{method_badge}</td>
            </tr>
            """
            # The "Catalyst:" line under each stock was dropped: it is a fixed
            # description from config, identical every morning. It stays on
            # the dashboard, where reference text belongs.

        # Format emerging players HTML (from dynamic scanner)
        emerging_html = ""
        if (
            "emerging_players" in brief_data
            and sector in brief_data["emerging_players"]
        ):
            players = brief_data["emerging_players"][sector]
            if players:
                players_list = []
                for p in players:
                    # "Shibpur [Unresolved]" was a college, not a competitor:
                    # a name the scanner could not resolve to a company is
                    # not worth the reader's attention.
                    if isinstance(p, dict) and p.get("status") == "Unresolved":
                        continue
                    if isinstance(p, dict):
                        ticker_str = f" ({p['ticker']})" if p.get("ticker") else ""
                        players_list.append(
                            f"<strong>{p['name']}</strong>{ticker_str} [{p.get('status', 'Scanned')}]"
                        )
                    else:
                        players_list.append(f"<strong>{p}</strong>")

                players_str = ", ".join(players_list)
                emerging_html = (
                    ""
                    if not players_list
                    else f"""
                <div style="margin-top: 15px; padding: 12px; background-color: rgba(245, 158, 11, 0.04); border-left: 3px solid #f59e0b; border-radius: 4px; font-size: 11px; color: #94a3b8; line-height: 1.4;">
                    <strong style="color: #f59e0b; text-transform: uppercase; font-size: 10px; display: block; margin-bottom: 4px;">Emerging Competitor Radar</strong>
                    Spotted news mentions of: {players_str}. Mapped as potential new entrants or disruptive competitors in the {meta['label']} sector.
                </div>
                """
                )

        hidden_stocks = len(stocks) - len(shown_stocks)
        if hidden_stocks > 0:
            stock_rows += (
                f"<tr><td colspan='5' style='font-size: 11px; color: #6b7280;'>"
                f"+ {hidden_stocks} more holding(s) on the "
                f"<a href='{DASHBOARD_URL}' style='color: #60a5fa;' target='_blank'>live dashboard</a>."
                f"</td></tr>"
            )

        if not weekly:
            body_html += f"""
            <div class="section-card">
                <div class="sector-title">
                    <span class="sector-icon">{meta['icon']}</span>
                    <span>{meta['label']}</span>
                </div>
                {news_html}
            </div>
        """
            continue

        body_html += f"""
            <div class="section-card">
                <div class="sector-title">
                    <span class="sector-icon">{meta['icon']}</span>
                    <span>{meta['label']}</span>
                </div>
                <p style="font-size: 13px; color: #94a3b8; margin-top: -10px; margin-bottom: 15px;">{meta['desc']}</p>
                
                <h4 style="margin: 0 0 10px 0; font-size: 13px; text-transform: uppercase; color: #4b5563; letter-spacing: 0.5px;">Latest Bulletins &amp; Policy Signals</h4>
                {news_html}
                
                <h4 style="margin: 15px 0 10px 0; font-size: 13px; text-transform: uppercase; color: #4b5563; letter-spacing: 0.5px;">High-Growth Catalyst Watchlist</h4>
                <table class="stock-table">
                    <thead>
                        <tr>
                            <th>Ticker</th>
                            <th>Company</th>
                            <th>CMP</th>
                            <th>Target</th>
                            <th>Potential</th>
                        </tr>
                    </thead>
                    <tbody>
                        {stock_rows}
                    </tbody>
                </table>
                {emerging_html}
            </div>
        """

    # Append Corporate Agreements & Product Launches (Weekly digest only).
    agreements_html = ""
    raw_agreements = brief_data.get("corporate_agreements", []) if weekly else []
    agreements = _feed_rows(raw_agreements, "title", watchlist) if weekly else []
    if agreements:
        total_retained = len(
            [
                a
                for a in (raw_brief.get("corporate_agreements") or [])
                if isinstance(a, dict)
            ]
        )
        items = "".join(
            [
                f"<li><strong>{a['source']}</strong>: {a['_shown']}</li>"
                for a in agreements[
                    : max(caps["feed"], 5 if caps["feed"] >= 3 else caps["feed"])
                ]
            ]
        )
        retained_note = (
            f"<p style='font-size:11px;color:#6b7280;margin:0 0 8px 0;'>"
            f"All {total_retained} historical agreements stay in memory for competitor-overlap tracking.</p>"
            if total_retained
            else ""
        )
        agreements_html = f"""
        <div class="section-card">
            <h3 style="color: #60a5fa; margin-bottom: 6px; font-size: 16px;">Corporate Agreements &amp; Partnerships</h3>
            {retained_note}
            <ul style="font-size: 13px; line-height: 1.6; padding-left: 20px; color: #cbd5e1;">{items}</ul>
        </div>
        """

    launches_html = ""
    launches = (
        [
            item
            for item in _feed_rows(
                brief_data.get("product_launches", []), "product", watchlist
            )
            # "Unknown (Manufacturing): UNESCO unveils ONE OCEAN installation" —
            # a launch nobody attributed to a company is not ours to report.
            if str(item.get("company") or "").strip().lower() not in ("", "unknown")
        ]
        if weekly
        else []
    )
    if launches:
        items = "".join(
            [
                f"<li><strong>{launch.get('company', 'Unknown')}</strong> ({launch.get('industry', 'Manufacturing')}): {launch['_shown']} <em style='font-size: 11px; color: #94a3b8;'>[{launch.get('source', 'News')}]</em></li>"
                for launch in launches[: caps["feed"]]
            ]
        )
        launches_html = f"""
        <div class="section-card">
            <h3 style="color: #34d399; margin-bottom: 10px; font-size: 16px;">Product Launches &amp; Innovations</h3>
            <ul style="font-size: 13px; line-height: 1.6; padding-left: 20px; color: #cbd5e1;">{items}</ul>
        </div>
        """

    # Global Emerging Competitors from PLI — grouped by announcement so a single
    # scheme update naming 20+ applicants renders once instead of repeating.
    emerging_competitors = brief_data.get("emerging_competitors", []) if weekly else []
    emerging_html_global = ""
    if emerging_competitors:
        grouped = {}
        for c in emerging_competitors:
            if not isinstance(c, dict):
                continue
            ann = str(c.get("announcement") or c.get("scheme") or "PLI Update").strip()
            key = ann.lower()
            if key not in grouped:
                grouped[key] = {
                    "announcement": ann,
                    "scheme": c.get("scheme", ""),
                    "date": c.get("approval_date") or c.get("date") or "",
                    "companies": [],
                    "seen": set(),
                }
            name = str(c.get("name") or "Unknown").strip()
            ticker = str(c.get("ticker") or "").strip()
            status = str(c.get("status") or "").strip()
            ck = (name.lower(), ticker.upper())
            if ck not in grouped[key]["seen"]:
                grouped[key]["seen"].add(ck)
                grouped[key]["companies"].append((name, ticker, status))

        emerging_items = ""
        cap_ann = max(1, min(caps["emerging"], 5))
        groups_sorted = sorted(
            grouped.values(), key=lambda g: _date_desc_key(g.get("date"))
        )
        for g in groups_sorted[:cap_ann]:
            date_tag = (
                f" <span style='font-size:10px;color:#94a3b8;'>({g['date']})</span>"
                if g.get("date")
                else ""
            )
            comps = g["companies"]
            shown = comps[:6]
            comp_str = ", ".join(f"{n} ({t})" if t else n for n, t, _ in shown)
            if len(comps) > len(shown):
                comp_str += f", +{len(comps) - len(shown)} more"
            emerging_items += (
                f"<li style='margin-bottom:8px;'><strong>{g['announcement']}</strong>"
                f"{date_tag}<br>"
                f"<span style='font-size: 11px; color: #94a3b8;'>"
                f"{len(comps)} applicant(s)/entrant(s): {comp_str}</span></li>"
            )
        if len(groups_sorted) > cap_ann:
            emerging_items += (
                f"<li style='color: #6b7280; font-size: 11px;'>"
                f"+ {len(groups_sorted) - cap_ann} more announcement(s) on the dashboard.</li>"
            )

        emerging_html_global = f"""
        <div class="section-card">
            <h3 style="color: #60a5fa; margin-bottom: 10px; font-size: 16px;">Emerging Competitors (PLI Approvals)</h3>
            <ul style="font-size: 13px; padding-left: 20px; color: #cbd5e1;">{emerging_items}</ul>
        </div>
        """

    # Append Institutional Activity & SEBI Filings (Weekly digest only)
    inst_html = ""
    # Only deals in names we hold. Block deals in Pine Labs, Lenskart and
    # Groww are market news, not a flow signal for this watchlist.
    inst_activity = (
        _feed_rows(
            brief_data.get("institutional_activity", []),
            "headline",
            watchlist,
            holdings_only=True,
        )
        if weekly
        else []
    )
    sebi_filings = brief_data.get("sebi_filings", []) if weekly else []
    inst_baseline = brief_data.get("institutional_baseline", []) if weekly else []

    baseline_items = ""
    for b in inst_baseline[: caps["lists"]]:
        trend = b.get("accumulation_trend", "Steady")
        trend_color = (
            "#34d399"
            if trend == "Accelerating"
            else ("#f87171" if trend == "Decelerating" else "#94a3b8")
        )
        r1y = b.get("return_1y")
        r1y_str = f"{'+' if (r1y or 0) > 0 else ''}{r1y}%" if r1y is not None else "—"
        baseline_items += (
            f"<li><strong>{b.get('theme', 'Theme')}</strong>: {b.get('fund_name', 'Scheme')} "
            f"<span style='color: {trend_color}; font-size: 11px;'>(1Y {r1y_str} · {trend})</span></li>"
        )

    if inst_activity or sebi_filings or baseline_items:
        inst_items = "".join(
            [
                f"<li><strong>{i['source']}</strong>: {i['_shown']}</li>"
                for i in inst_activity[: min(4, caps["lists"])]
            ]
        )
        sebi_items = "".join(
            [
                f"<li><strong>{s['theme']}</strong>: {s['fund_name']} <span class='badge badge-neutral' style='font-size: 8px;'>SID Filed</span></li>"
                for s in sebi_filings[: min(4, caps["lists"])]
            ]
        )
        inst_html = f"""
        <div class="section-card">
            <h3 style="color: #a78bfa; margin-bottom: 10px; font-size: 16px;"> Institutional Capital &amp; Fund Flow Tracker</h3>
            {f'<h4 style="margin: 5px 0; color: #94a3b8; font-size: 12px; text-transform: uppercase;">SEBI SID Filings (Leading Indicator):</h4><ul style="font-size: 13px; padding-left: 20px; color: #cbd5e1; margin-bottom: 10px;">{sebi_items}</ul>' if sebi_items else ''}
            {f'<h4 style="margin: 5px 0; color: #94a3b8; font-size: 12px; text-transform: uppercase;">Institutional Activity Feed (Lagging):</h4><ul style="font-size: 13px; padding-left: 20px; color: #cbd5e1;">{inst_items}</ul>' if inst_items else ''}
            {f'<h4 style="margin: 5px 0; color: #94a3b8; font-size: 12px; text-transform: uppercase;">Accumulation Baseline (Historical MF NAV):</h4><ul style="font-size: 13px; padding-left: 20px; color: #cbd5e1;">{baseline_items}</ul>' if baseline_items else ''}
        </div>
        """

    # Append Graham Valuation & Buffett Moat
    valuation_html = ""
    mos_raw = brief_data.get("margin_of_safety", [])
    buffett_raw = brief_data.get("buffett_valuation", [])
    mos = (
        mos_raw.get("results", [])
        if isinstance(mos_raw, dict)
        else (mos_raw if isinstance(mos_raw, list) else [])
    )
    buffett = (
        buffett_raw.get("results", [])
        if isinstance(buffett_raw, dict)
        else (buffett_raw if isinstance(buffett_raw, list) else [])
    )

    if weekly and (mos or buffett):
        # Margin of safety items (Graham value screen)
        passed_mos = [
            m for m in mos if m.get("is_defensive_pass") or m.get("is_bargain")
        ]
        mos_items = ""
        for m in passed_mos[: caps["lists"]]:
            screens = []
            if m.get("is_defensive_pass"):
                screens.append("Defensive")
            if m.get("is_bargain"):
                screens.append("Bargain (NCAV)")
            screens_str = " & ".join(screens)
            mos_items += f"<tr><td class='stock-ticker'>{m['ticker']}</td><td>{m['name']}</td><td>₹{m['price']}</td><td style='color: #34d399;'>{screens_str}</td></tr>"

        buffett_items = "".join(
            [
                f"<tr><td class='stock-ticker'>{b['ticker']}</td><td>{b.get('moat_status', 'Unknown')}</td><td>₹{b.get('owner_earnings', 0)} Cr</td><td style='color: "
                f"{'#34d399' if b.get('passed_retained_test') else '#f87171'};'>{'Pass' if b.get('passed_retained_test') else 'Fail'}</td></tr>"
                for b in buffett[: caps["lists"]]
            ]
        )

        # Valuation Warning / Caution List
        caution_list = []
        for sector, stocks in watchlist.items():
            if sector == "macro_indicators" or not isinstance(stocks, list):
                continue
            for s in stocks:
                sc = s.get("screener", {})
                if not sc:
                    continue
                alerts = sc.get("valuation_alerts", [])
                if alerts:
                    caution_list.append(
                        {
                            "ticker": s["ticker"],
                            "name": s["name"],
                            "price": s.get("price", "N/A"),
                            # Deduplicated in the order the screens ran. A
                            # set's order follows each run's hash seed, so the
                            # same alerts were listed in a new order each day.
                            "alerts": list(dict.fromkeys(alerts)),
                        }
                    )

        caution_items = ""
        if caution_list:
            for c in caution_list[: caps["caution"]]:
                alerts_str = ", ".join(c["alerts"])
                caution_items += f"<tr><td class='stock-ticker'>{c['ticker']}</td><td>{c['name']}</td><td>₹{c['price']}</td><td style='color: #f87171; font-size: 11px;'>{alerts_str}</td></tr>"
        else:
            caution_items = "<tr><td colspan='4' style='text-align: center; color: #cbd5e1;'>All watchlist stocks passed core filters.</td></tr>"

        from analysis.headline_text import classify as _classify_reason

        scoring_list = []
        for sector, stocks in watchlist.items():
            if sector == "macro_indicators" or not isinstance(stocks, list):
                continue
            for s in stocks:
                if "score" in s and s["score"]:
                    clean_reasons = [
                        r
                        for r in (s["score"].get("reasons") or [])
                        if _classify_reason(html_lib.unescape(str(r))) != "routine"
                    ]
                    scoring_list.append(
                        {
                            "ticker": s["ticker"],
                            "score": s["score"]["overall_score"],
                            "confidence": s["score"]["confidence"],
                            "recommendations": "<br>".join(
                                s["score"]["recommendations"] or []
                            ),
                            "reasons": "<br>".join(
                                clean_reasons[:2] or ["See dashboard"]
                            ),
                            "risks": "<br>".join(
                                (s["score"].get("risks") or ["None"])[:2]
                            ),
                        }
                    )

        scoring_list = sorted(scoring_list, key=lambda x: x["score"], reverse=True)
        scoring_items = "".join(
            [
                f"<tr><td class='stock-ticker'>{c['ticker']}</td><td>{c['score']} ({c['confidence']})</td><td style='color: #34d399; font-size: 11px;'>{c['reasons']}</td><td style='color: #f87171; font-size: 11px;'>{c['risks']}</td></tr>"
                for c in scoring_list[: caps["lists"]]
            ]
        )

        mos_block = (
            f"""
            <h4 style="margin: 0 0 8px 0; color: #34d399; font-size: 12px; text-transform: uppercase;">Graham Margin of Safety Pass List</h4>
            <table class="stock-table" style="margin-bottom: 15px;">
                <thead><tr><th>Ticker</th><th>Company</th><th>Price</th><th>Screen Passed</th></tr></thead>
                <tbody>{mos_items}</tbody>
            </table>
            """
            if mos_items
            else ""
        )
        valuation_html = f"""
        <div class="section-card">
            <h3 style="color: #f59e0b; margin-bottom: 15px; font-size: 16px;">Core Value Investing Matrix</h3>
            
            <h4 style="margin: 0 0 8px 0; color: #34d399; font-size: 12px; text-transform: uppercase;">Top Ranked AI Scores</h4>
            <table class="stock-table" style="margin-bottom: 15px;">
                <thead><tr><th>Ticker</th><th>Score</th><th>Tailwinds / Reasons</th><th>Identified Risks</th></tr></thead>
                <tbody>{scoring_items}</tbody>
            </table>
            {mos_block}
            <h4 style="margin: 15px 0 8px 0; color: #a78bfa; font-size: 12px; text-transform: uppercase;">Warren Buffett Allocation &amp; Moat Screens</h4>
            <table class="stock-table" style="margin-bottom: 15px;">
                <thead><tr><th>Ticker</th><th>Moat</th><th>Owner Earnings</th><th>$1 Test</th></tr></thead>
                <tbody>{buffett_items}</tbody>
            </table>
            
            <h4 style="margin: 15px 0 8px 0; color: #f87171; font-size: 12px; text-transform: uppercase;">⚠ Valuation Caution List &amp; Warnings</h4>
            <table class="stock-table">
                <thead><tr><th>Ticker</th><th>Company</th><th>Price</th><th>Warnings / Failed Criteria</th></tr></thead>
                <tbody>{caution_items}</tbody>
            </table>
        </div>
        """

    body_html += (
        (
            emerging_html_global
            + valuation_html
            + agreements_html
            + launches_html
            + inst_html
        )
        if weekly
        else ""
    )

    # Closing sections, in the order the reader needs them: what moved in the
    # watchlist itself, where valuations sit at the edges, what the run could
    # not see, and then a single next action. The data-quality note comes last
    # of the four on purpose -- it qualifies everything above it, so it reads
    # as a caveat rather than as a disclaimer nobody reaches.
    suppressed_raw = [
        {"ticker": s.get("ticker"), "reason": "no analyst or fundamental base"}
        for key, stocks in raw_watch.items()
        if key != "macro_indicators" and isinstance(stocks, list)
        for s in stocks
        if isinstance(s, dict) and s.get("estimate_method") == "No Estimate"
    ]
    closing_html = build_watchlist_changes_html(
        raw_brief.get("watchlist_changes"), caps.get("changes", MAX_CHANGES)
    )
    if weekly:
        # Unvalued holdings footnote only (no empty Valuation Extremes table;
        # read-throughs are already placed above in Option C).
        closing_html += build_valuation_extremes_html(
            [],
            suppressed_raw,
            caps.get("extremes", MAX_EXTREMES),
        )
    closing_html += build_data_quality_html(raw_brief, raw_watch) + build_cta_html(
        DASHBOARD_URL
    )
    body_html += closing_html

    body_html += f"""
            <div class="footer">
                <p>This briefing is an automated policy analysis generated using PIB &amp; public financial indicators.</p>
                {"" if weekly else f'<p>Lean daily view &mdash; Valuation matrices, Peer P/E curves, 30-day policy tallies, and full filings live on the <a href="{safe_dash}" target="_blank">Dashboard</a> and Saturday Weekly Digest.</p>'}
                {f'<p>Data freshness: live prices refreshed for {freshness["updated"]}/{freshness["total"]} stocks.</p>' if freshness and freshness.get("total") else ''}
                <p>To view full interactive charts, visit the <a href="{safe_dash}" target="_blank">Policy Tracker Archive Dashboard</a>.</p>
                <p>&copy; 2026 Policy Tracker. India Growth Investing.</p>
            </div>
        </div>
    </body>
    </html>
    """

    # Gmail clips messages over ~102 KB; indentation alone was ~20% of the
    # document. Whitespace is insignificant in HTML, so compact it.
    compact = "\n".join(line.strip() for line in body_html.split("\n") if line.strip())
    return _hoist_inline_styles(compact)


def build_html_email(brief_data, watchlist, weekly=True):
    """Renders the briefing email, guaranteed under Gmail's clip limit.

    Renders at full richness and steps down the cap ladder until the document
    fits the budget. Pass ``weekly=False`` for the lean weekday triage format.
    """
    last_html = ""
    for tier, caps in _CAP_LADDER:
        last_html = _render_email(brief_data, watchlist, caps, weekly=weekly)
        size = len(last_html.encode("utf-8"))
        if size <= _SIZE_BUDGET_BYTES:
            if tier != "full":
                log.info(f"Briefing email rendered at '{tier}' caps: {size} bytes.")
            return last_html
        log.warning(
            f"Briefing email is {size} bytes (> {_SIZE_BUDGET_BYTES}) at "
            f"'{tier}' caps; stepping down."
        )
    # Past the last rung there is nothing left to trim, so say so loudly
    # rather than let a clipped briefing look like a delivered one.
    log.error(
        f"Briefing email is {len(last_html.encode('utf-8'))} bytes even at the "
        f"tightest caps — it may be clipped by the mail client."
    )
    return last_html


def _render_brief_email(summary, today_str):
    """The short form, for days that do not warrant the full briefing.

    A quiet day used to produce the same 83 KB document as a busy one: every
    sector card, every table, rendered in full to say that nothing had
    happened. That is how a daily email trains its reader to stop opening it.
    A degraded run got the same treatment, which is worse — a normal-looking
    briefing built on data the pipeline itself did not trust.

    Both now get a page that can be read in ten seconds and links out for
    anything more.
    """
    cov = summary["coverage"]
    degraded = summary["day_type"] == "degraded"

    if degraded:
        headline = "Degraded run — signals are provisional"
        colour = "#f87171"
        detail = (
            f"<p style='margin:0 0 10px 0;'>This run completed, but data "
            f"completeness is below threshold.</p>"
            f"<ul style='margin:0 0 14px 0;padding-left:18px;'>"
            f"<li>Priced holdings: <strong>{cov['priced']}/{cov['total']}</strong></li>"
            f"<li>Fundamentals fetched: <strong>{cov['fundamentals']}/{cov['total']}</strong></li>"
            f"<li>Data completeness: <strong>{cov['completeness']}%</strong></li>"
            f"</ul>"
            f"<p style='margin:0;'>Treat today's signals as provisional and "
            f"verify against the source before acting.</p>"
        )
    else:
        headline = "No new or escalated signals"
        colour = "#34d399"
        detail = (
            f"<p style='margin:0 0 10px 0;'>Nothing appeared or worsened in "
            f"this cycle.</p>"
            f"<ul style='margin:0 0 14px 0;padding-left:18px;'>"
            f"<li>Ongoing conditions: <strong>{summary['ongoing_total']}</strong> "
            f"across {summary['ongoing_groups']} group(s)</li>"
            f"<li>Theses marked broken: <strong>{summary['broken_theses']}</strong></li>"
            f"<li>Data completeness: <strong>{cov['completeness']}%</strong></li>"
            f"</ul>"
            f"<p style='margin:0;'>Standing conditions are unchanged and are "
            f"grouped on the dashboard.</p>"
        )

    safe_dash = _safe_href(DASHBOARD_URL, fallback="#")
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0"></head>
<body style="margin:0;padding:20px;background:#0b0f19;
 font-family:Arial,Helvetica,sans-serif;color:#cbd5e1;">
<span style="display:none;visibility:hidden;opacity:0;color:transparent;
 height:0;width:0;overflow:hidden;">{html_lib.escape(build_preheader(summary), quote=True)}</span>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0">
<tr><td align="center">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"
 style="max-width:600px;background:#111827;border:1px solid #1f2937;border-radius:12px;">
  <tr><td style="padding:26px 30px;background:#0f172a;border-bottom:2px solid {colour};">
    <div style="font-size:19px;color:#ffffff;font-weight:bold;">India Policy &amp; Sector Tracker</div>
    <div style="font-size:13px;color:#94a3b8;margin-top:5px;">{today_str}</div>
  </td></tr>
  <tr><td style="padding:24px 30px;">
    <div style="font-size:16px;color:{colour};font-weight:bold;margin-bottom:12px;">{headline}</div>
    <div style="font-size:13.5px;line-height:1.6;">{detail}</div>
  </td></tr>
  <tr><td align="center" style="padding:6px 30px 28px 30px;">
    <a href="{safe_dash}" target="_blank"
       style="display:inline-block;padding:12px 26px;background:#2563eb;color:#ffffff;
              text-decoration:none;border-radius:7px;font-size:14px;font-weight:bold;">
      View Live Dashboard</a>
  </td></tr>
  <tr><td style="padding:16px 30px 22px 30px;border-top:1px solid #1f2937;
                 font-size:10.5px;color:#64748b;line-height:1.5;">
    Sources: PIB, Google News RSS, Screener.in, Yahoo Finance, SEBI filings, AMFI/MF NAV data.
    Generated automatically and may contain data or classification errors.
    Not investment advice; verify filings and fundamentals before acting.
  </td></tr>
</table></td></tr></table></body></html>"""


def build_briefing_email(brief_data, watchlist, weekly=None):
    """The whole message: subject, HTML, and plain-text alternative.

    All three derive from one summary, so the subject cannot promise counts
    the body contradicts. Weekdays send the lean daily triage by default;
    Saturdays (or ``BRIEFING_MODE=weekly``) send the full weekly digest.
    """
    summary = build_summary(brief_data or {}, watchlist or {})
    today = datetime.date.today()

    if weekly is None:
        env_mode = os.environ.get("BRIEFING_MODE", "").strip().lower()
        if env_mode in ("weekly", "daily"):
            is_weekly = env_mode == "weekly"
        else:
            is_weekly = today.weekday() == 5
    else:
        is_weekly = bool(weekly)

    # Days with nothing to report, and days whose data cannot be trusted, get
    # the short form. Sending the full briefing on either is what turns a
    # daily email into something the reader learns to skip.
    if summary["day_type"] in ("quiet", "degraded"):
        html = _render_brief_email(summary, today.strftime("%A, %d %B %Y"))
        log.info(
            f"Briefing rendered in short form ({summary['day_type']} day): "
            f"{len(html.encode('utf-8'))} bytes."
        )
    else:
        html = build_html_email(brief_data, watchlist, weekly=is_weekly)
        log.info(
            f"Briefing rendered in {'weekly digest' if is_weekly else 'lean daily'} mode: "
            f"{len(html.encode('utf-8'))} bytes."
        )

    return {
        "subject": build_subject(summary, today),
        "html": html,
        "text": build_plain_text(summary, DASHBOARD_URL, today),
        "summary": summary,
    }


def send_email(html_content, subject=None, text_content=None):
    """Sends the briefing email using environment variable configurations.

    ``subject`` and ``text_content`` are optional so existing callers keep
    working, but both should be supplied: the default subject is only a date,
    which is the least useful thing a subject line can say, and without a
    plain-text part the message goes out HTML-only — worse for spam scoring
    and for anything that does not render markup.
    """
    raw_emails = os.environ.get("RECEIVER_EMAIL", "")
    receiver_emails = [
        email.strip() for email in raw_emails.split(",") if email.strip()
    ]
    smtp_server = os.environ.get("SMTP_SERVER")
    smtp_port = os.environ.get("SMTP_PORT")
    smtp_username = os.environ.get("SMTP_USERNAME")
    smtp_password = os.environ.get("SMTP_PASSWORD")

    if not all([receiver_emails, smtp_server, smtp_port, smtp_username, smtp_password]):
        log.warning(
            "Email credentials not fully configured. Skipping sending. Writing preview to 'email_preview.html'."
        )
        with open("email_preview.html", "w", encoding="utf-8") as f:
            f.write(html_content)
        return False

    log.info(f"Connecting to SMTP server {smtp_server}:{smtp_port}...")

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject or (
        f"India Policy Tracker | {datetime.date.today().strftime('%d %b %Y')}"
    )
    msg["From"] = smtp_username
    msg["To"] = ", ".join(receiver_emails)

    # Order matters in a multipart/alternative: clients display the *last*
    # part they can render, so plain text must be attached first or the HTML
    # never wins.
    if text_content:
        msg.attach(MIMEText(text_content, "plain", "utf-8"))
    msg.attach(MIMEText(html_content, "html", "utf-8"))

    try:
        port = int(smtp_port)
        if port == 465:
            server = smtplib.SMTP_SSL(smtp_server, port, timeout=30)
        else:
            server = smtplib.SMTP(smtp_server, port, timeout=30)
        with server:
            if port != 465:
                server.starttls()
            server.login(smtp_username, smtp_password)
            server.sendmail(smtp_username, receiver_emails, msg.as_string())
        log.info(f"SUCCESS: Daily briefing email sent to {', '.join(receiver_emails)}!")
        return True
    except (smtplib.SMTPException, OSError, ValueError) as e:
        log.error(f"FAILED: SMTP connection error: {e}")
        return False
