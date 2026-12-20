"""The closing sections of the briefing: what changed, what is extreme, what
the run could not see, and where to go next.

These sit after the sector blocks because they answer questions the reader
only has once they have read the day's findings: did the watchlist itself
move, which valuations are at the edges, and how much of this should be
trusted given what the run failed to fetch.

The last of those is the reason this module exists separately. A briefing
that reports only what it found reads identically on a day when everything
worked and a day when half the fetches failed. Suppressions and gaps are
stated here rather than omitted, and nothing in this file invents a value to
fill a hole: a missing number renders as "Not available", and a deliberately
withheld one as "Suppressed" with the reason attached.
"""

import html as html_lib
import urllib.parse
from typing import Any, Dict, List

# Rows per closing section. These are the last thing in the document, so they
# are the first thing the size ladder should be willing to shed.
MAX_CHANGES = 6
MAX_EXTREMES = 5
MAX_SUPPRESSED = 8

# Where every "open the dashboard" link in the briefing lands. The reader
# arrives wanting to see the holdings the email just talked about, grouped the
# way the email grouped them; the default Dashboard tab is a chart summary and
# made them navigate before they could look anything up.
LANDING_FRAGMENT = "#/holdings"


def with_fragment(base: str, fragment: str) -> str:
    """Join a dashboard URL to a #fragment without eating the trailing slash.

    ``rstrip("/")`` turned ".../india-policy-tracker/" into
    ".../india-policy-tracker#holdings", which only works because GitHub Pages
    redirects to the directory and browsers carry the fragment across the
    redirect. Relying on that costs a round trip on every click and breaks the
    moment the site moves somewhere less forgiving.
    """
    base = base or ""
    fragment = fragment or ""
    if fragment and not fragment.startswith("#"):
        fragment = "#" + fragment
    if base and not base.endswith("/"):
        base += "/"
    return f"{base}{fragment}"


_ACTION_LABEL = {
    "added": ("Added", "#34d399", "#065f46"),
    "rotated_in": ("Rotated in", "#34d399", "#065f46"),
    "rotated_out": ("Rotated out", "#f87171", "#7f1d1d"),
    "removed": ("Removed", "#f87171", "#7f1d1d"),
}

_NOT_AVAILABLE = (
    "<span style='color: #6b7280; font-style: italic;'>Not available</span>"
)


def _esc(value: Any) -> str:
    return html_lib.escape(str(value), quote=True) if value is not None else ""


def _safe_href(url: Any, fallback: str = "#") -> str:
    raw = str(url or "").strip()
    if raw.lower().startswith(("http://", "https://", "#")):
        return _esc(raw)
    return fallback


def _num(value: Any, suffix: str = "", places: int = 1) -> str:
    """A number, or an explicit statement that there is not one."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return _NOT_AVAILABLE
    if value != value:  # NaN compares unequal to itself
        return _NOT_AVAILABLE
    return f"{value:.{places}f}{suffix}"


def _section(title: str, body: str, note: str = "") -> str:
    note_html = (
        f"<p style='font-size: 11px; color: #6b7280; margin: 10px 0 0 0;'>{note}</p>"
        if note
        else ""
    )
    return f"""
    <div class="section-card">
        <h3 style="margin: 0 0 12px 0; color: #93c5fd; font-size: 13px;
                   text-transform: uppercase; letter-spacing: 0.5px;">{title}</h3>
        {body}
        {note_html}
    </div>
    """


def build_watchlist_changes_html(
    changes: List[Dict[str, Any]], limit: int = MAX_CHANGES
) -> str:
    """Holdings that entered or left the watchlist, newest first.

    Returns "" when the pipeline shipped no changes feed at all. That is not
    the same as a run where the watchlist held steady, and the two must not
    render identically -- an empty list says "nothing moved", a missing key
    says "we did not look".
    """
    if not isinstance(changes, list):
        return ""
    rows = [c for c in changes if isinstance(c, dict)]
    if not rows:
        return _section(
            "Watchlist Changes",
            "<p style='font-size: 13px; color: #94a3b8; margin: 0;'>"
            "No additions or exits this cycle.</p>",
        )

    items = ""
    for change in rows[:limit]:
        label, fg, bg = _ACTION_LABEL.get(
            str(change.get("action", "")).lower(),
            (str(change.get("action") or "Changed").title(), "#9ca3af", "#374151"),
        )
        price = change.get("price_at_decision")
        target = change.get("target_at_decision")
        # An unscored decision has no outcome yet, and saying so is the
        # honest render. Reporting a pending decision as a flat return would
        # read as a result the pipeline has not earned.
        outcome = change.get("outcome")
        outcome_html = (
            f"<span style='color: #94a3b8;'>{_esc(outcome)}</span>"
            if outcome
            else "<span style='color: #6b7280; font-style: italic;'>"
            "Not yet scored</span>"
        )
        items += f"""
        <tr>
            <td class="ew-td"><span class="stock-ticker">{_esc(change.get('ticker'))}</span></td>
            <td class="ew-td" style="color: #cbd5e1;">{_esc(change.get('name'))}</td>
            <td class="ew-td">
                <span class="badge" style="background-color: {bg}; color: {fg};">{_esc(label)}</span>
            </td>
            <td class="ew-td" style="color: #94a3b8;">{_esc(change.get('date'))}</td>
            <td class="ew-td" style="color: #94a3b8;">{_num(price, places=1)} &rarr; {_num(target, places=1)}</td>
            <td class="ew-td">{outcome_html}</td>
        </tr>
        """

    overflow = len(rows) - limit
    note = (
        f"+ {overflow} more change(s) in the rotation ledger." if overflow > 0 else ""
    )
    body = f"""
    <table class="stock-table">
        <thead><tr>
            <th>Ticker</th><th>Company</th><th>Action</th>
            <th>Date</th><th>Price &rarr; Target</th><th>Outcome</th>
        </tr></thead>
        <tbody>{items}</tbody>
    </table>
    """
    return _section("Watchlist Changes", body, note)


def build_valuation_extremes_html(
    sector_valuation: List[Dict[str, Any]],
    suppressed: List[Dict[str, str]] = None,
    limit: int = MAX_EXTREMES,
) -> str:
    """The cheapest and dearest names, and the ones deliberately not valued.

    The suppressed list is the point of the section. A valuation table that
    silently omits the holdings it could not value implies the ones shown are
    the whole picture; naming them, with the reason, keeps the omission
    visible.
    """
    rows = [s for s in (sector_valuation or []) if isinstance(s, dict)]
    suppressed = [s for s in (suppressed or []) if isinstance(s, dict)]
    if not rows and not suppressed:
        return ""

    priced = [r for r in rows if isinstance(r.get("median_pe"), (int, float))]
    priced.sort(key=lambda r: r["median_pe"])

    body = ""
    if priced:
        cheap = priced[:limit]
        dear = list(reversed(priced[-limit:]))
        body += "<table class='stock-table'><thead><tr>"
        body += "<th>Sector</th><th>Median P/E</th><th>Cheapest</th>"
        body += "<th>Most expensive</th></tr></thead><tbody>"
        for group, heading in ((cheap, "Lowest median P/E"), (dear, "Highest")):
            body += (
                f"<tr><td class='ew-td' colspan='4' "
                f"style='color: #60a5fa; font-size: 11px; "
                f"text-transform: uppercase;'>{heading}</td></tr>"
            )
            for r in group:
                body += f"""
                <tr>
                    <td class="ew-td" style="color: #cbd5e1;">{_esc(r.get('label') or r.get('sector'))}</td>
                    <td class="ew-td" style="color: #e2e8f0;">{_num(r.get('median_pe'))}</td>
                    <td class="ew-td" style="color: #34d399;">{_esc(r.get('cheapest_ticker')) or _NOT_AVAILABLE} ({_num(r.get('cheapest_pe'))})</td>
                    <td class="ew-td" style="color: #f87171;">{_esc(r.get('most_expensive_ticker')) or _NOT_AVAILABLE} ({_num(r.get('most_expensive_pe'))})</td>
                </tr>
                """
        body += "</tbody></table>"
    elif rows:
        body += (
            "<p style='font-size: 13px; color: #94a3b8; margin: 0;'>"
            "No sector carried a median P/E this run.</p>"
        )

    if suppressed:
        shown = suppressed[:MAX_SUPPRESSED]
        listed = ", ".join(
            f"<strong>{_esc(s.get('ticker'))}</strong> "
            f"(Suppressed &mdash; {_esc(s.get('reason') or 'reason not recorded')})"
            for s in shown
        )
        extra = len(suppressed) - len(shown)
        if extra > 0:
            listed += f", and {extra} more"
        top_border = (
            "padding-top: 12px; border-top: 1px dashed #374151; margin: 14px 0 0 0;"
            if priced or rows
            else "margin: 0;"
        )
        body += f"""
        <p style="font-size: 12px; color: #94a3b8; {top_border}">
            <span style="color: #fbbf24;">Not valued this run:</span> {listed}.
        </p>
        """

    return _section(
        "Valuation Extremes" if priced or rows else "Unvalued Holdings", body
    )


def build_data_quality_html(
    brief_data: Dict[str, Any], watchlist: Dict[str, Any] = None
) -> str:
    """What the run could not see.

    Every number above this section is only as good as the fetches behind it,
    and three separate bugs this cycle produced confident output from broken
    inputs. Stating the gaps costs a few lines and makes the rest falsifiable.
    """
    brief_data = brief_data or {}
    notes = []

    freshness = (brief_data.get("freshness") or {}).get("live_prices") or {}
    updated, total = freshness.get("updated"), freshness.get("total")
    if isinstance(updated, int) and isinstance(total, int) and total:
        pct = updated / total * 100
        colour = "#34d399" if pct >= 95 else ("#fbbf24" if pct >= 80 else "#f87171")
        notes.append(
            f"<span style='color: {colour};'>Live prices:</span> "
            f"{updated}/{total} holdings refreshed ({pct:.0f}%)."
        )
    else:
        notes.append(
            "<span style='color: #6b7280;'>Live prices:</span> "
            "refresh status not recorded this run."
        )

    coverage = brief_data.get("coverage_count")
    if isinstance(coverage, dict):
        covered = sum(1 for v in coverage.values() if v)
        notes.append(
            f"<span style='color: #93c5fd;'>News coverage:</span> "
            f"{covered} of {len(coverage)} holdings had attributable items."
        )

    held = sum(
        len(v or [])
        for k, v in (watchlist or {}).items()
        if k != "macro_indicators" and isinstance(v, list)
    )
    if held:
        no_estimate = sum(
            1
            for k, v in (watchlist or {}).items()
            if k != "macro_indicators" and isinstance(v, list)
            for s in v
            if isinstance(s, dict) and s.get("estimate_method") == "No Estimate"
        )
        if no_estimate:
            notes.append(
                f"<span style='color: #fbbf24;'>Estimates suppressed:</span> "
                f"{no_estimate} of {held} holdings carry no target, because "
                f"neither analyst coverage nor a usable fundamental base was "
                f"available."
            )

        # Screener omits the pledge row for companies with no pledge and for
        # a page the parser could not match, so this count is the only way to
        # tell a clean watchlist from a blind one.
        pledge_known = sum(
            1
            for k, v in (watchlist or {}).items()
            if k != "macro_indicators" and isinstance(v, list)
            for s in v
            if isinstance(s, dict)
            and (s.get("screener") or {}).get("pledged_pct") is not None
        )
        notes.append(
            f"<span style='color: #93c5fd;'>Promoter pledging:</span> "
            f"{pledge_known} of {held} holdings disclosed a pledge figure; "
            f"the rest are unread, not confirmed unpledged."
        )

    # Commodity and FX inputs. Reported whenever the key exists, including
    # when nothing priced: a run that could not reach the price source must
    # not read the same as a calm month in the commodity complex.
    shock = brief_data.get("input_cost_shock")
    if isinstance(shock, dict):
        priced = len(shock.get("inputs") or {})
        unmeasured = shock.get("unmeasured") or []
        shocked = sum(
            1
            for row in (shock.get("sectors") or {}).values()
            if isinstance(row, dict) and row.get("band") in ("material", "severe")
        )
        if priced:
            notes.append(
                f"<span style='color: #93c5fd;'>Input costs:</span> {priced} "
                f"input(s) priced; {shocked} sector(s) carrying a material move."
            )
        if unmeasured:
            named = ", ".join(
                _esc(u.get("label") or u.get("input")) for u in unmeasured[:4]
            )
            more = len(unmeasured) - 4
            notes.append(
                f"<span style='color: #f87171;'>Inputs not priced:</span> {named}"
                f"{f', and {more} more' if more > 0 else ''} &mdash; "
                f"treated as unmeasured, not as unchanged."
            )

    warnings = brief_data.get("early_warnings")
    if isinstance(warnings, list):
        sized = sum(
            1
            for w in warnings
            if isinstance(w, dict) and w.get("materiality_pct") is not None
        )
        if sized:
            notes.append(
                f"<span style='color: #93c5fd;'>Order sizing:</span> {sized} "
                f"alert(s) measured against trailing revenue; the rest carried "
                f"no attributable figure."
            )

    if not notes:
        return ""

    body = (
        "<ul style='margin: 0; padding-left: 18px; font-size: 12px; color: #94a3b8;'>"
    )
    body += "".join(f"<li style='margin-bottom: 6px;'>{n}</li>" for n in notes)
    body += "</ul>"
    return _section("Data Quality", body)


MAX_READ_THROUGHS = 6

# A partner's news or constrained supplier pressure can cut either way.
_DIRECTION_STYLE = {
    "risk": ("#f87171", "▼"),
    "mixed": ("#fbbf24", "◆"),
    "opportunity": ("#4ade80", "▲"),
}
_DIR_PRIORITY = {"risk": 0, "mixed": 1, "opportunity": 2}
_MAX_EMAIL_TICKERS = 8


def _more_headlines(row: Dict[str, Any]) -> str:
    """ " (+1 more headline)" when other headlines told the same story: one row
    stands for them (read_through._dedupe), and says so."""
    try:
        more = int(row.get("headline_count") or 1) - 1
    except (TypeError, ValueError):
        return ""
    if more < 1:
        return ""
    return (
        f" <span style='color: #6b7280;'>(+{more} more "
        f"headline{'s' if more > 1 else ''})</span>"
    )


def _group_read_throughs(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Consolidate rows sharing the same trigger, mechanism, and direction.

    Dynamic capability matching can emit multiple cross-sector / per-holding
    rows for one catalyst; merging them keeps each email slot distinct without
    dropping any affected holding or sector.
    """
    buckets: Dict[tuple, List[Dict[str, Any]]] = {}
    order: List[tuple] = []
    for r in rows:
        key = (
            str(r.get("trigger") or "").strip().lower(),
            str(r.get("mechanism") or "").strip().lower(),
            str(r.get("direction") or "").strip().lower(),
        )
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(r)

    grouped: List[Dict[str, Any]] = []
    for key in order:
        grp = buckets[key]
        if len(grp) == 1:
            row = dict(grp[0])
            row["_sectors"] = (
                [str(row.get("sector") or "").strip()] if row.get("sector") else []
            )
            grouped.append(row)
            continue

        rep = max(grp, key=lambda x: float(x.get("weight") or 0.0))
        sectors = list(
            dict.fromkeys(
                str(x.get("sector") or "").strip() for x in grp if x.get("sector")
            )
        )
        tickers = sorted(
            {
                str(t).strip().upper()
                for x in grp
                for t in (x.get("tickers") or [])
                if str(t).strip()
            }
        )
        chains = [list(x.get("chain") or []) for x in grp]
        if len({tuple(c) for c in chains}) == 1:
            merged_chain = chains[0]
        else:
            prefix: List[str] = []
            for steps in zip(*chains):
                if len(set(steps)) == 1:
                    prefix.append(steps[0])
                else:
                    break
            sec_words = ", ".join(s.replace("_", " ") for s in sectors[:4])
            merged_chain = prefix + [
                f"Reaches {len(tickers)} matched holding(s) across "
                f"{sec_words or 'multiple sectors'}"
            ]

        strength_note = ""
        for cand in grp:
            if cand.get("strength_note"):
                strength_note = str(cand["strength_note"])
                break

        merged = dict(rep)
        merged["tickers"] = tickers
        merged["chain"] = merged_chain
        merged["weight"] = max(float(x.get("weight") or 0.0) for x in grp)
        merged["headline_count"] = max(int(x.get("headline_count") or 1) for x in grp)
        if strength_note:
            merged["strength_note"] = strength_note
        merged["_sectors"] = sectors
        grouped.append(merged)

    # Second pass (display-only): collapse rows targeting the exact same
    # sector + ticker set + direction (e.g. 4 separate memory/PCB triggers all
    # hitting CGPOWER, DIXON, KAYNES, PGEL, SYRMA) into one card with extra
    # triggers listed compactly beneath the primary driver.
    final: List[Dict[str, Any]] = []
    by_target: Dict[tuple, Dict[str, Any]] = {}
    for row in grouped:
        tset = tuple(sorted(str(t).upper() for t in (row.get("tickers") or []) if t))
        secs = tuple(
            row.get("_sectors")
            or ([str(row.get("sector") or "").strip()] if row.get("sector") else [])
        )
        tkey = (secs, tset, str(row.get("direction") or "").lower())
        if not tset:
            final.append(row)
            continue
        if tkey not in by_target:
            by_target[tkey] = dict(row, _extra_triggers=[])
            final.append(by_target[tkey])
        else:
            existing = by_target[tkey]
            trig = str(row.get("trigger") or "").strip()
            if (
                trig
                and trig.lower() != str(existing.get("trigger") or "").strip().lower()
                and trig not in existing["_extra_triggers"]
            ):
                existing["_extra_triggers"].append(trig)
            existing["weight"] = max(
                float(existing.get("weight") or 0.0),
                float(row.get("weight") or 0.0),
            )
    return final


def _sector_link(
    sector: Any, text_html: str, dashboard_url: str = "", style: str = ""
) -> str:
    raw = html_lib.unescape(str(sector or "").strip())
    if not dashboard_url or not raw or raw == "macro_indicators":
        return text_html
    base = _safe_href(dashboard_url)
    if not base:
        return text_html
    slug = urllib.parse.quote(raw, safe="")
    css = style or "color:inherit;text-decoration:underline;"
    return (
        f"<a href='{with_fragment(base, f'#/companies?sector={slug}')}' target='_blank' "
        f"style='{css}'>{text_html}</a>"
    )


def build_read_through_html(
    read_throughs: Any, limit: int = MAX_READ_THROUGHS, dashboard_url: str = ""
) -> str:
    """Second-order flags, with the chain that produced them.

    The chain travels into the email rather than being left on the dashboard.
    A line that says "manufacturing electronics at risk" and nothing else is
    an instruction; the same line with "RAM is scarcer, and our EMS holdings
    buy RAM" underneath it is an argument, and an argument can be rejected
    over breakfast without opening a browser.

    Sorted by direction priority (risk -> mixed -> opportunity) and signal
    weight, with same-trigger cross-sector hits consolidated so distinct
    catalysts stay visible inside a compact digest.
    """
    raw = [r for r in (read_throughs or []) if isinstance(r, dict)]
    if not raw:
        return ""

    rows = _group_read_throughs(raw)
    risks = sorted(
        [r for r in rows if str(r.get("direction") or "").lower() == "risk"],
        key=lambda r: (-float(r.get("weight") or 0.0), -len(r.get("tickers") or [])),
    )
    others = sorted(
        [r for r in rows if str(r.get("direction") or "").lower() != "risk"],
        key=lambda r: (
            _DIR_PRIORITY.get(str(r.get("direction") or "").lower(), 2),
            -float(r.get("weight") or 0.0),
            -len(r.get("tickers") or []),
        ),
    )
    # Keep risks first while reserving room for opportunities/mixed flags when present
    # so one flood of risk headlines cannot hide every positive read-through.
    if others and limit >= 3:
        opp_slots = min(len(others), max(1, limit // 3))
        risk_slots = max(1, limit - opp_slots)
        picked = risks[:risk_slots] + others[:opp_slots]
        if len(picked) < limit:
            used = {id(x) for x in picked}
            remainder = [x for x in risks + others if id(x) not in used]
            picked.extend(remainder[: limit - len(picked)])
        rows = picked
    else:
        rows = (risks + others)[:limit]
    blocks = []
    for row in rows:
        colour, mark = _DIRECTION_STYLE.get(row.get("direction"), ("#4ade80", "▲"))
        sectors = row.get("_sectors") or (
            [str(row.get("sector") or "").strip()] if row.get("sector") else []
        )
        if len(sectors) > 1:
            heading = _esc(f"Cross-Sector ({len(sectors)} sectors)")
            sector_detail = ", ".join(
                _sector_link(
                    s,
                    _esc(s.replace("_", " ").title()),
                    dashboard_url=dashboard_url,
                    style="color:#93c5fd;text-decoration:underline;",
                )
                for s in sectors[:4]
            )
            if len(sectors) > 4:
                sector_detail += f" +{len(sectors) - 4} more"
        else:
            sec_key = sectors[0] if sectors else str(row.get("sector", ""))
            sec_label = _esc(sec_key.replace("_", " ")).title()
            heading = _sector_link(
                sec_key,
                sec_label,
                dashboard_url=dashboard_url,
                style="color:#e5e7eb;text-decoration:underline;",
            )
            sector_detail = ""
        all_tickers = [str(t) for t in (row.get("tickers") or []) if t]
        tickers = ", ".join(_esc(t) for t in all_tickers[:_MAX_EMAIL_TICKERS])
        if len(all_tickers) > _MAX_EMAIL_TICKERS:
            tickers += f" (+{len(all_tickers) - _MAX_EMAIL_TICKERS} more)"
        if sector_detail and tickers:
            tickers_html = (
                f"{tickers} <span style='color:#6b7280;'>({sector_detail})</span>"
            )
        else:
            tickers_html = tickers
        chain = "".join(
            f"<li style='margin-bottom:2px;'>{_esc(step)}</li>"
            for step in (row.get("chain") or [])
        )
        how = " · ".join(
            _esc(str(v).replace("_", " "))
            for v in (row.get("transmission"), row.get("mechanism"))
            if v
        )
        unsure = str(row.get("strength_note") or "")
        unsure = (
            f"""
                <span style="color: #fbbf24; font-size: 11px;">
                    &mdash; {_esc(unsure)}</span>"""
            if unsure
            else ""
        )
        extra_trigs = row.get("_extra_triggers") or []
        extra_html = ""
        if extra_trigs:
            extra_li = "".join(
                f"<li style='margin-bottom:2px;'>{_esc(t)}</li>"
                for t in extra_trigs[:3]
            )
            if len(extra_trigs) > 3:
                extra_li += (
                    f"<li style='color:#6b7280;'>+{len(extra_trigs) - 3} more "
                    f"trigger(s) affecting the same holdings</li>"
                )
            extra_html = (
                "<ul style='font-size: 11px; color: #9ca3af; margin: 4px 0 6px 0; "
                f"padding-left: 16px;'>{extra_li}</ul>"
            )
        blocks.append(f"""
        <div style="border-left: 3px solid {colour}; padding: 4px 0 4px 10px;
                    margin-bottom: 14px;">
            <div style="font-size: 13px; color: #e5e7eb;">
                <span style="color: {colour};">{mark}</span>
                <strong>{heading}</strong>
                <span style="color: #6b7280; font-size: 11px; text-transform: uppercase;">
                    {how}</span>{unsure}
            </div>
            <p style="font-size: 12px; color: #9ca3af; margin: 4px 0 6px 0;">
                {_esc(row.get('trigger', ''))}{_more_headlines(row)}</p>
            <ol style="font-size: 12px; color: #d1d5db; margin: 0 0 6px 0;
                       padding-left: 18px;">{chain}</ol>
            {extra_html}
            <p style="font-size: 12px; color: #93c5fd; margin: 0;">{tickers_html}</p>
        </div>""")

    return _section(
        "Read-throughs",
        "".join(blocks),
        "Events naming nothing we hold, and what they imply for holdings "
        "downstream of them. Hypotheses with their reasoning attached — they "
        "do not feed scoring or thesis health.",
    )


def build_policy_outcomes_html(
    policy_outcomes: Any, limit: int = 4, dashboard_url: str = ""
) -> str:
    """Compact summary of pre-enactment policy pipelines & unpriced beneficiaries."""
    if not isinstance(policy_outcomes, dict):
        return ""
    scenarios = [
        s for s in (policy_outcomes.get("scenarios") or []) if isinstance(s, dict)
    ]
    if not scenarios:
        return ""

    blocks = []
    for s in scenarios[:limit]:
        stage = _esc(s.get("pipeline_stage") or "Proposed")
        date_str = _esc(str(s.get("date") or "")[:10])
        colour = "#f87171" if s.get("direction") == "headwind" else "#38bdf8"
        meta_parts = [stage, _esc(s.get("government") or "Centre")]
        if date_str:
            meta_parts.append(date_str)
        sec_links = [
            _sector_link(
                sec,
                _esc(str(sec).replace("_", " ").title()),
                dashboard_url=dashboard_url,
                style=f"color:{colour};text-decoration:underline;",
            )
            for sec in (s.get("sectors") or [])[:2]
            if sec
        ]
        if sec_links:
            meta_parts.append(", ".join(sec_links))
        meta_line = " &middot; ".join(meta_parts)
        headline = _esc(s.get("headline") or "")
        link = _safe_href(s.get("link"))
        hl_html = (
            f"<a href='{link}' target='_blank' style='color:#f3f4f6;text-decoration:none;font-weight:600;'>{headline}</a>"
            if s.get("link")
            else f"<strong style='color:#f3f4f6;'>{headline}</strong>"
        )
        po = s.get("possible_outcomes") or {}
        upside = _esc(po.get("upside_path") or "")
        trigger = _esc(po.get("confirmation_trigger") or "")
        benefs = [
            f"{_esc(b.get('ticker'))} ({_esc(b.get('reaction_status'))})"
            for b in (s.get("beneficiaries") or [])[:4]
            if b.get("ticker")
        ]
        b_line = ", ".join(benefs) if benefs else "Watchlist sector exposure"
        blocks.append(f"""
        <div style="border-left: 3px solid {colour}; padding: 4px 0 4px 10px; margin-bottom: 12px;">
            <div style="font-size: 11px; color: {colour}; text-transform: uppercase; letter-spacing: 0.4px; margin-bottom: 2px;">
                {meta_line}
            </div>
            <div style="font-size: 13px; margin-bottom: 4px;">{hl_html}</div>
            <div style="font-size: 12px; color: #d1d5db; margin-bottom: 3px;"><strong>Possible outcome:</strong> {upside}</div>
            <div style="font-size: 11.5px; color: #9ca3af; margin-bottom: 2px;"><strong>Watch for:</strong> {trigger}</div>
            <div style="font-size: 12px; color: #93c5fd;">{b_line}</div>
        </div>""")

    return _section(
        "Policy Pipeline · Pre-Reaction Bets",
        "".join(blocks),
        "Draft rules, budget proposals, AoN clearances and state MoUs tracked before "
        "orders are awarded and market prices react.",
    )


def build_early_moat_html(early_moat: Any, limit: int = 4) -> str:
    """Compact digest of low-valuation future-moat builders ahead of scale."""
    if not isinstance(early_moat, dict):
        return ""
    cands = [c for c in (early_moat.get("candidates") or []) if isinstance(c, dict)]
    if not cands:
        return ""

    blocks = []
    for c in cands[:limit]:
        tk = _esc(c.get("ticker"))
        name = _esc(c.get("name"))
        stage = _esc(c.get("stage") or "Pre-scale")
        why = _esc(c.get("why_early") or "")
        pillars = "; ".join(_esc(p) for p in (c.get("moat_pillars") or [])[:2])
        trig = _esc(c.get("watch_trigger") or "")
        caut = ", ".join(_esc(x) for x in (c.get("caution_flags") or []))
        caut_html = (
            f" <span style='color:#fbbf24;font-size:11px;'>(Caution: {caut})</span>"
            if caut
            else ""
        )
        uw_parts = []
        if c.get("buried_bodies_yield_pct") is not None:
            uw_parts.append(
                f"Stressed OE yield {float(c['buried_bodies_yield_pct']):.2f}% (-25% haircut)"
            )
        if c.get("gross_margin_proxy_pct") is not None:
            gm_txt = f"Gross {float(c['gross_margin_proxy_pct']):.0f}%"
            if c.get("opm_to_gross_margin_pct") is not None:
                gm_txt += f" ({float(c['opm_to_gross_margin_pct']):.0f}% kept as OPM)"
            uw_parts.append(gm_txt)
        if c.get("employee_cost_pct") is not None:
            uw_parts.append(f"Emp cost {float(c['employee_cost_pct']):.0f}%")
        uw_html = (
            f"<div style='font-size: 11px; color: #cbd5e1; margin-top: 2px;'>"
            f"<strong>Underwriting:</strong> {_esc(' · '.join(uw_parts))}</div>"
            if uw_parts
            else ""
        )
        blocks.append(f"""
        <div style="border-left: 3px solid #a78bfa; padding: 4px 0 4px 10px; margin-bottom: 12px;">
            <div style="font-size: 13px; color: #f3f4f6;">
                <strong>{tk}</strong> &mdash; {name}
                <span style="color:#c4b5fd;font-size:11px;text-transform:uppercase;">&nbsp;{stage}</span>{caut_html}
            </div>
            <div style="font-size: 12px; color: #cbd5e1; margin-top: 2px;">{why}</div>
            <div style="font-size: 11.5px; color: #9ca3af; margin-top: 2px;"><strong>Moat:</strong> {pillars}</div>
            {uw_html}
            <div style="font-size: 11.5px; color: #93c5fd; margin-top: 2px;"><strong>Trigger:</strong> {trig}</div>
        </div>""")

    return _section(
        "Early Moat · Low Valuation",
        "".join(blocks),
        "Holdings trading at sector P/E discounts or near 52-week lows while "
        "building future moats ahead of full commercial scale.",
    )


def build_cut_bait_review_html(
    cut_bait: Any, limit: int = 6, *, urgent_only: bool = False
) -> str:
    """Compact Cut-Bait Review card for Broken theses & Munger Zero Gate flags.

    On weekday Daily emails (``urgent_only=True``), only double-tripped
    ``Broken + Zero Gate`` holdings surface so routine capex-phase flags stay
    quiet until the Saturday Weekly Digest.
    """
    if not isinstance(cut_bait, dict):
        return ""
    items = [x for x in (cut_bait.get("items") or []) if isinstance(x, dict)]
    if urgent_only:
        items = [x for x in items if x.get("tier") == "critical"]
    if not items:
        return ""

    blocks = []
    badge_map = {
        "critical": ("#f87171", "Broken + Zero"),
        "broken": ("#f87171", "Thesis Broken"),
        "zero_flag": ("#fbbf24", "Zero Gate Review"),
    }
    for it in items[:limit]:
        colour, label = badge_map.get(str(it.get("tier")), ("#fbbf24", "Review"))
        tk = _esc(it.get("ticker"))
        name = _esc(it.get("name") or tk)
        meta = []
        if it.get("decision_type"):
            meta.append(_esc(str(it["decision_type"]).title()))
        if it.get("contract_incentive"):
            meta.append(_esc(str(it["contract_incentive"]).replace("_", " ")))
        if it.get("buried_bodies_yield_pct") is not None:
            meta.append(
                f"Stressed OE yield {float(it['buried_bodies_yield_pct']):.2f}%"
            )
        meta_line = (
            f" <span style='color:#94a3b8;font-size:11px;'>({_esc(' · '.join(meta))})</span>"
            if meta
            else ""
        )
        reasons = [
            _esc(r)
            for r in (
                list(it.get("thesis_reasons") or [])[:1]
                + list(it.get("zero_gate_reasons") or [])[:2]
            )
            if r
        ]
        reason_html = " · ".join(reasons) if reasons else "Review active risk signals"
        kill = _esc(it.get("kill_criteria") or "")
        kill_html = (
            f"<div style='font-size:11px;color:#93c5fd;margin-top:2px;'><strong>Kill criteria:</strong> {kill}</div>"
            if kill
            else ""
        )
        blocks.append(f"""
        <div style="border-left: 3px solid {colour}; padding: 4px 0 4px 10px; margin-bottom: 10px;">
            <div style="font-size: 13px; color: #f3f4f6;">
                <strong>{tk}</strong> &mdash; {name}
                <span style="color:{colour};font-size:10.5px;text-transform:uppercase;font-weight:600;">&nbsp;{label}</span>{meta_line}
            </div>
            <div style="font-size: 11.5px; color: #cbd5e1; margin-top: 2px;">{reason_html}</div>
            {kill_html}
        </div>""")

    extra = len(items) - limit
    if extra > 0:
        blocks.append(
            f"<div style='font-size:11px;color:#6b7280;'>+ {extra} more flagged holding(s) on the Dashboard.</div>"
        )

    return _section(
        "Cut-Bait Review · Broken / Zero Gate",
        "".join(blocks),
        "Holdings that tripped a Broken thesis or a Munger Zero Gate floor. "
        "Review prompt — negative owner earnings during heavy capex still needs human judgment.",
    )


def build_cta_html(dashboard_url: str) -> str:
    """One primary action, three secondary. Never more.

    A briefing that ends in a wall of equally-weighted links asks the reader
    to choose, which is the one thing the digest exists to save them from.
    """
    base = dashboard_url or ""
    # Every fragment here must name a real dashboard view. The router reads
    # #/<view>, so a wrong one is a link that visibly does nothing rather than
    # one the page quietly ignored -- "#overview" was exactly that until the
    # router started reading fragments at all.
    #
    # These moved when sixteen tabs became seven views: Early Warning folded
    # into Risk, and the per-sector Policy Logs into Flow. A stale fragment
    # here is a dead link in every briefing, so test_email_sections.py reads
    # the view list out of src/main.js rather than keeping a copy.
    secondary = (
        ("Alerts", with_fragment(base, "#/risk")),
        ("Sectors", with_fragment(base, "#/flow")),
        ("System health", with_fragment(base, "#/system")),
    )
    links = " &nbsp;·&nbsp; ".join(
        f"<a href='{_safe_href(url)}' style='color: #60a5fa; text-decoration: none;' "
        f"target='_blank'>{_esc(label)}</a>"
        for label, url in secondary
    )
    return f"""
    <div class="section-card" style="text-align: center;">
        <a href="{_safe_href(with_fragment(base, LANDING_FRAGMENT))}" class="cta-button"
           target="_blank" style="margin-top: 0;">Review today's changes</a>
        <p style="font-size: 12px; color: #6b7280; margin: 14px 0 0 0;">{links}</p>
    </div>
    """
