// Companies — every holding on one page: what it did lately, and which
// policies cut its way.
//
// The other views are organised by kind of data (flow by feed, risk by
// grade, holdings by liquidity), which is right for those questions and
// wrong for "what has Suzlon done lately, and is policy behind it?" — that
// answer was spread over the agreements, filings and launches streams, the
// sector blocks and the policy list. The digest (analysis/company_digest.py)
// regroups the same data by company; this renders it as one card each.
//
// Loaded from its sidecar only when this view opens, so the payload every
// visitor downloads does not grow.

import { el, mount, disclosure } from "../core/dom.js";
import { shortDate, thesisStatus, callLine, LLM_MARK } from "../core/format.js";
import { href } from "../core/router.js";
import { resolve, safeUrl } from "../core/data.js";
import * as filters from "../core/filters.js";
import { panel, tickerLink, catalystTag } from "./table.js";
import { isHighConviction } from "../core/catalyst.js";
import { sparkline, seriesChange } from "../core/sparkline.js";
import { filterBar, filteredEmpty } from "./filterbar.js";
import { earningsBadge, resultsBadge, todayISO } from "../core/calendar.js";
import { completeness, describeCompleteness, fieldStates, STATES } from "../core/completeness.js";

const SORTS = [
  ["recent", "Latest activity"],
  ["support", "Policy tailwinds"],
  ["pressure", "Policy headwinds"],
];
const ARROW = { tailwind: "▲", headwind: "▼", mixed: "◆" };

export function label(sector, labels) {
  return labels?.[sector]?.label || String(sector || "").replace(/_/g, " ");
}

/**
 * Pure data assembler for the sector landing view (`#/companies?sector=<slug>`).
 * Combines every company in the sector with sector headlines, directed policy
 * actions, pre-reaction policy outcomes, and second-order read-throughs so a
 * click from the email immediately answers "which companies in this sector
 * benefit (or face pressure) from these headlines?".
 */
export function sectorBriefingData(
  slug,
  {
    sectors = {},
    watchlist = {},
    sectorBlocks = [],
    policyImpacts = [],
    policyOutcomes = null,
    readThroughs = [],
    policyBalance = {},
  } = {},
) {
  const key = String(slug || "").trim();
  const meta = sectors?.[key] || {};
  const list = Array.isArray(watchlist?.[key]) ? watchlist[key] : [];
  const holdings = list
    .filter((s) => s && typeof s === "object" && s.ticker)
    .map((s) => ({ ticker: String(s.ticker).toUpperCase(), name: String(s.name || s.ticker) }))
    .sort((a, b) => a.ticker.localeCompare(b.ticker));
  const heldSet = new Set(holdings.map((h) => h.ticker));

  const blockList = Array.isArray(sectorBlocks) ? sectorBlocks : sectorBlocks?.blocks || [];
  const block = blockList.find((b) => b && b.id === key) || null;
  const headlines = (block?.news || []).map((n) => ({
    headline: String(n?.headline || ""),
    url: n?.url || "",
    source: n?.source || "",
    date: n?.date || "",
    policy: n?.policy || null,
    affected_tickers: [...new Set((n?.affected_tickers || []).map((t) => String(t).toUpperCase()).filter(Boolean))],
  }));

  const impactsList = Array.isArray(policyImpacts) ? policyImpacts : [];
  const policies = [];
  for (const row of impactsList) {
    if (!row || typeof row !== "object") continue;
    const eff = (row.effects || []).find((e) => e && e.sector === key);
    if (!eff) continue;
    const hlLow = String(row.headline || "").toLowerCase();
    const matched = holdings
      .filter((h) => {
        const tkLow = h.ticker.toLowerCase();
        const shortName = h.name.replace(/\s*\(.*?\)\s*/g, "").trim().toLowerCase();
        return (
          (tkLow.length >= 3 && new RegExp(`\\b${tkLow.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`).test(hlLow)) ||
          (shortName.length >= 4 && hlLow.includes(shortName))
        );
      })
      .map((h) => h.ticker);
    policies.push({
      headline: String(row.headline || ""),
      link: row.link || "",
      date: row.date || "",
      state: row.state || "",
      status: row.status || "",
      strength: row.strength || "",
      direction: eff.direction || "",
      because: eff.because || "",
      matched_tickers: matched,
    });
  }

  const scenarios = Array.isArray(policyOutcomes?.scenarios) ? policyOutcomes.scenarios : [];
  const outcomes = scenarios
    .filter((s) => s && Array.isArray(s.sectors) && s.sectors.includes(key))
    .map((s) => {
      const po = s.possible_outcomes || {};
      const benefs = (s.beneficiaries || []).filter((b) => b && b.ticker);
      return {
        headline: String(s.headline || ""),
        link: s.link || "",
        date: s.date || "",
        pipeline_stage: s.pipeline_stage || "Proposed",
        government: s.government || "Centre",
        direction: s.direction || "",
        upside_path: po.upside_path || "",
        confirmation_trigger: po.confirmation_trigger || "",
        beneficiaries: benefs.slice(0, 6).map((b) => ({
          ticker: String(b.ticker).toUpperCase(),
          hop: b.hop || "",
          reaction_status: b.reaction_status || "",
          in_sector: heldSet.has(String(b.ticker).toUpperCase()),
        })),
      };
    });

  const rtList = Array.isArray(readThroughs) ? readThroughs : [];
  const matchedRt = rtList
    .filter((r) => r && (r.sector === key || (Array.isArray(r.sectors) && r.sectors.includes(key))))
    .map((r) => ({
      trigger: String(r.trigger || ""),
      link: r.link || r.url || "",
      date: r.date || "",
      direction: r.direction || "",
      transmission: r.transmission || "",
      mechanism: r.mechanism || "",
      chain: Array.isArray(r.chain) ? r.chain : [],
      tickers: (r.tickers || []).map((t) => String(t).toUpperCase()).filter(Boolean),
    }));

  const bal = policyBalance?.[key] || {};
  return {
    slug: key,
    label: meta.label || key.replace(/_/g, " "),
    icon: meta.icon || "",
    desc: meta.desc || "",
    holdings,
    balance: {
      tailwind: Number(bal.tailwind || 0),
      headwind: Number(bal.headwind || 0),
      mixed: Number(bal.mixed || 0),
      net: Number(bal.net || 0),
    },
    headlines,
    policies,
    outcomes,
    readThroughs: matchedRt,
  };
}

function directionTag(dir) {
  if (!dir) return null;
  const cls =
    dir === "headwind" || dir === "risk"
      ? "tag-risk"
      : dir === "tailwind" || dir === "opportunity"
        ? "tag-opp"
        : "";
  const mark =
    dir === "headwind" || dir === "risk"
      ? "▼"
      : dir === "tailwind" || dir === "opportunity"
        ? "▲"
        : "◆";
  return el("span", { class: `tag ${cls}` }, `${mark} ${dir}`);
}

function sectorBriefingPanel(data, params) {
  const { tailwind, headwind } = data.balance;
  const balText = tailwind || headwind ? `30d policy: ▲${tailwind} / ▼${headwind}` : "";
  const backParams = { ...params };
  delete backParams.sector;

  const tickersBar = data.holdings.length
    ? el(
        "div",
        { class: "sector-chip-row", "aria-label": "Companies in this sector" },
        data.holdings.map((h) =>
          el(
            "a",
            { class: "sector-ticker-chip", href: href("company", { focus: h.ticker }), title: h.name },
            el("strong", {}, h.ticker),
            el("span", { class: "sector-chip-name" }, h.name),
          ),
        ),
      )
    : el("p", { class: "company-empty" }, "No holdings listed in this sector yet.");

  const headlinesList = data.headlines.length
    ? el(
        "ul",
        { class: "evidence" },
        data.headlines.slice(0, 8).map((n) => {
          const safe = safeUrl(n.url);
          const pol = n.policy?.direction ? directionTag(n.policy.direction) : null;
          return el(
            "li",
            {},
            pol,
            safe
              ? el("a", { href: safe, target: "_blank", rel: "noopener noreferrer" }, n.headline)
              : n.headline,
            n.affected_tickers.length
              ? el(
                  "span",
                  { class: "sector-benef-row" },
                  "Affects / benefits: ",
                  n.affected_tickers.map((tk, i) => [i ? " · " : "", tickerLink(tk)]),
                )
              : null,
            el("span", { class: "evidence-meta" }, [n.source, shortDate(n.date)].filter(Boolean).join(" · ")),
          );
        }),
      )
    : el("p", { class: "company-empty" }, "No sector headlines captured in the latest run.");

  const policyList = data.policies.length
    ? el(
        "ul",
        { class: "evidence" },
        data.policies.slice(0, 8).map((p) => {
          const safe = safeUrl(p.link);
          return el(
            "li",
            {},
            directionTag(p.direction),
            safe
              ? el("a", { href: safe, target: "_blank", rel: "noopener noreferrer" }, p.headline)
              : p.headline,
            p.matched_tickers.length
              ? el(
                  "span",
                  { class: "sector-benef-row" },
                  "Named: ",
                  p.matched_tickers.map((tk, i) => [i ? " · " : "", tickerLink(tk)]),
                )
              : el("span", { class: "sector-benef-row sector-benef-all" }, "Applies across sector holdings"),
            el(
              "span",
              { class: "evidence-meta" },
              [
                p.state ? `${p.state} government` : "Centre",
                String(p.status || "").replace(/_/g, " "),
                p.because ? `“${p.because}”` : "",
                shortDate(p.date),
                LLM_MARK,
              ]
                .filter(Boolean)
                .join(" · "),
            ),
          );
        }),
      )
    : null;

  const outcomeList = data.outcomes.length
    ? el(
        "div",
        { class: "sector-outcomes-list" },
        data.outcomes.slice(0, 5).map((o) => {
          const safe = safeUrl(o.link);
          return el(
            "article",
            { class: `sector-subcard ${o.direction === "headwind" ? "is-risk" : "is-opp"}` },
            el(
              "div",
              { class: "sector-subcard-meta" },
              directionTag(o.direction),
              el("span", {}, `${o.pipeline_stage} · ${o.government}${o.date ? ` · ${shortDate(o.date)}` : ""}`),
            ),
            el(
              "p",
              { class: "sector-subcard-head" },
              safe
                ? el("a", { href: safe, target: "_blank", rel: "noopener noreferrer" }, o.headline)
                : o.headline,
            ),
            o.upside_path ? el("p", { class: "sector-subcard-body" }, `Possible outcome: ${o.upside_path}`) : null,
            o.beneficiaries.length
              ? el(
                  "div",
                  { class: "sector-benef-row" },
                  "Beneficiaries / exposed: ",
                  o.beneficiaries.map((b, i) => [
                    i ? " · " : "",
                    tickerLink(b.ticker),
                    b.reaction_status ? el("span", { class: "evidence-meta" }, ` (${b.reaction_status})`) : null,
                  ]),
                )
              : null,
          );
        }),
      )
    : null;

  const rtList = data.readThroughs.length
    ? el(
        "div",
        { class: "sector-outcomes-list" },
        data.readThroughs.slice(0, 5).map((r) => {
          const safe = safeUrl(r.link);
          return el(
            "article",
            { class: `sector-subcard ${r.direction === "risk" ? "is-risk" : "is-opp"}` },
            el(
              "div",
              { class: "sector-subcard-meta" },
              directionTag(r.direction),
              el("span", {}, [r.transmission, r.mechanism].filter(Boolean).map((x) => x.replace(/_/g, " ")).join(" · ")),
            ),
            el(
              "p",
              { class: "sector-subcard-head" },
              safe
                ? el("a", { href: safe, target: "_blank", rel: "noopener noreferrer" }, r.trigger)
                : r.trigger,
            ),
            r.chain.length
              ? el("ol", { class: "rt-chain" }, r.chain.map((step) => el("li", {}, step)))
              : null,
            r.tickers.length
              ? el(
                  "div",
                  { class: "sector-benef-row" },
                  "Affected holdings: ",
                  r.tickers.slice(0, 8).map((tk, i) => [i ? " · " : "", tickerLink(tk)]),
                )
              : null,
          );
        }),
      )
    : null;

  return el(
    "section",
    { class: "panel sector-briefing" },
    el(
      "div",
      { class: "sector-briefing-head" },
      el(
        "div",
        {},
        el("h3", { class: "sector-briefing-title" }, `${data.icon ? `${data.icon} ` : ""}${data.label}`),
        data.desc ? el("p", { class: "sector-briefing-desc" }, data.desc) : null,
      ),
      el(
        "div",
        { class: "sector-briefing-badges" },
        el("span", { class: "pill pill-neutral" }, `${data.holdings.length} holding${data.holdings.length === 1 ? "" : "s"}`),
        balText
          ? el("span", { class: `pill ${data.balance.net > 0 ? "pill-positive" : data.balance.net < 0 ? "pill-critical" : "pill-neutral"}` }, balText)
          : null,
        el("a", { class: "more-link", href: href("companies", backParams) }, "← All sectors"),
      ),
    ),
    el("h4", { class: "sub-head" }, "Companies in this sector"),
    tickersBar,
    el(
      "div",
      { class: "sector-briefing-grid" },
      el("div", {}, el("h4", { class: "sub-head" }, "Sector headlines & affected companies"), headlinesList),
      policyList ? el("div", {}, el("h4", { class: "sub-head" }, "Policy tailwinds & headwinds"), policyList) : null,
    ),
    outcomeList ? el("div", {}, el("h4", { class: "sub-head" }, "Pre-reaction policy pipeline & beneficiaries"), outcomeList) : null,
    rtList ? el("div", {}, el("h4", { class: "sub-head" }, "Second-order read-throughs"), rtList) : null,
  );
}

const count = (c, dir) => (c.policies || []).filter((p) => p.direction === dir).length;

/**
 * The cards to show, filtered and ordered. Pure, so the ordering rules are
 * testable without a DOM:
 *   recent    newest activity first (the digest's own order)
 *   support   most tailwinds touching the company first
 *   pressure  most headwinds first — the ones to read before the rest
 * A company with nothing in the window is "quiet" and listed apart.
 */
export function companyRows(digest, active = {}, sort = "recent", thesisByTicker = {}) {
  const all = (digest?.companies || []).filter((c) =>
    filters.matchesHolding(c, active, { thesisByTicker }),
  );
  const busy = all.filter((c) => c.activity_count || c.policy_count);
  const quiet = all.filter((c) => !c.activity_count && !c.policy_count);
  if (sort === "support") {
    busy.sort((a, b) => count(b, "tailwind") - count(a, "tailwind"));
  } else if (sort === "pressure") {
    busy.sort((a, b) => count(b, "headwind") - count(a, "headwind"));
  }
  return { busy, quiet, total: all.length };
}

/** One policy's meta line: whose measure, how far along, when, and who read it. */
export function policyMeta(p) {
  return [
    p.names_company ? "names this company" : "",
    p.state ? `${p.state} government` : "central",
    String(p.status || "").replace(/_/g, " "),
    p.outlets > 1 ? `${p.outlets} outlets` : "",
    shortDate(p.date),
    LLM_MARK,
  ]
    .filter(Boolean)
    .join(" · ");
}

export function statusPill(status) {
  if (!status) return null;
  const mark = { Broken: "✕", Weakening: "!", Intact: "✓" }[status] || "?";
  return el(
    "span",
    { class: `pill pill-${thesisStatus(status)}` },
    el("span", { class: "pill-mark", "aria-hidden": "true" }, mark),
    status,
  );
}

function link(url, text) {
  return url ? el("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, text) : text;
}

/**
 * The summary line of the inspector: the percentage, then how many fields
 * are cached and missing, or that every one is live. Pure.
 */
export function inspectorSummary(c) {
  const counts = [
    c.kept.length ? `${c.kept.length} LKG cached` : "",
    c.missing.length ? `${c.missing.length} missing` : "",
  ].filter(Boolean);
  return `Data ${c.pct}% · ${counts.join(" · ") || "all live"}`;
}

/**
 * The holding's data, field by field (src/core/completeness.js), in three
 * states: Live (fetched this run), LKG cached (the source failed and the
 * last known good value stands in, with its source and the day it was
 * fetched) and Missing. On a card it appears only when something is cached
 * or missing; on the company page (``always``) it is there to inspect even
 * when every field is live.
 */
export function dataInspector(stock, { always = false } = {}) {
  if (!stock) return null;
  const c = completeness(stock);
  if (!always && !c.missing.length && !c.kept.length) return null;
  return el(
    "details",
    { class: "data-inspect" },
    el(
      "summary",
      { class: `pill data-inspect-summary${c.missing.length ? " pill-warning" : ""}`, title: describeCompleteness(c, shortDate) },
      inspectorSummary(c),
    ),
    el(
      "div",
      { class: "data-inspect-body" },
      fieldStates(c, shortDate)
        .filter((g) => g.fields.length)
        .map((g) =>
          el(
            "p",
            { class: "data-state" },
            el("span", { class: `pill pill-${g.role} data-state-pill`, title: g.means }, g.label),
            " ",
            g.fields.map((f) => f.text).join(", "),
          ),
        ),
      c.kept.length ? el("p", { class: "evidence-meta" }, STATES.kept.means) : null,
      c.notApplicable.length
        ? el(
            "p",
            { class: "evidence-meta" },
            `Not applicable: ${c.notApplicable.map((f) => `${f.label}, ${f.why}`).join("; ")}`,
          )
        : null,
    ),
  );
}

/**
 * Results due within ten days, and the latest results while they are new
 * (src/core/calendar.js). Beside the thesis grade, which says what the
 * evidence means for the case; the badge only states the figures.
 */
export function calendarBadges(calendar, results, ticker) {
  return calendarBadgeSpecs(calendar, results, ticker).map((b) =>
    el("span", { class: b.className, title: b.title }, b.text),
  );
}

/**
 * The badges' text and titles, without a DOM. The count ("today", "T-3d")
 * and the date in the title both come from the reader's own calendar
 * (src/core/calendar.js, src/core/format.js), so they agree in every
 * timezone: the date was once read as midnight UTC and shown a day early
 * west of Greenwich.
 */
export function calendarBadgeSpecs(calendar, results, ticker, asOf = todayISO()) {
  const due = earningsBadge(calendar, ticker, { asOf });
  const latest = resultsBadge(results, ticker, { asOf });
  return [
    due && { className: "pill pill-earnings", text: due.text, title: `Results due ${shortDate(due.date)}` },
    latest && { className: "pill pill-results", text: latest.text, title: latest.title },
  ].filter(Boolean);
}

/** Markers for the price line: the card's own news and policies. */
export function markers(c) {
  return [
    ...(c.activity || []).map((a) => ({ date: a.date, kind: "activity", label: a.text })),
    ...(c.policies || [])
      .filter((p) => p.direction)
      .map((p) => ({ date: p.date, kind: p.direction, label: p.headline })),
  ];
}

export function priceLine(c) {
  const svg = sparkline(c.prices, markers(c));
  if (!svg) return null;
  const change = seriesChange(c.prices);
  return el(
    "div",
    { class: "company-spark" },
    el("div", { html: svg }),
    el(
      "span",
      { class: "evidence-meta" },
      `${c.prices.length} weeks ${change >= 0 ? "+" : ""}${change.toFixed(1)}% \u00b7 ` +
        "dots: news (blue), policy \u25b2 green / \u25bc red \u2014 hover for the headline",
    ),
  );
}

/**
 * The holding's own news in the window, and the namesakes set aside from it.
 * ``highOnly`` keeps the confirmed order wins (src/core/catalyst.js).
 */
export function activitySection(c, windowDays, { highOnly = false } = {}) {
  const rows = (c.activity || []).filter((a) => !highOnly || isHighConviction(a));
  return el(
    "section",
    {},
    el("h4", {}, `Recent activity${c.activity_count > (c.activity || []).length ? ` (${c.activity_count})` : ""}`),
    rows.length
      ? el(
          "ul",
          { class: "evidence" },
          rows.map((a) =>
            el(
              "li",
              {},
              el("span", { class: `tag${a.kind === "adverse" ? " tag-risk" : ""}` }, a.kind),
              catalystTag(a),
              a.group
                ? el("span", { class: "tag", title: `News about its global group, read as bearing on it ${LLM_MARK}` }, "group")
                : null,
              link(a.link, a.text),
              el(
                "span",
                { class: "evidence-meta" },
                [shortDate(a.date), a.source].filter(Boolean).join(" · "),
              ),
            ),
          ),
        )
      : el(
          "p",
          { class: "company-empty" },
          highOnly && c.activity?.length
            ? `No confirmed order win in ${windowDays} days.`
            : `No news attributed to it in ${windowDays} days.`,
        ),
    // Headlines the thesis check read as being about a namesake (a
    // foreign parent, a person): kept for inspection, not shown as news.
    c.namesakes?.length
      ? disclosure(
          `${c.namesakes.length} set aside \u2014 likely about another company or person ${LLM_MARK}`,
          el(
            "ul",
            { class: "evidence" },
            c.namesakes.map((a) => el("li", {}, link(a.link, a.text))),
          ),
        )
      : null,
  );
}

/**
 * Brokerages' calls on the holding that the thesis check read as supporting
 * or challenging its thesis, each with the reasons its story gives
 * (analysis/brokerage_reasons.py). Nothing when there is none.
 */
export function callsSection(c) {
  if (!c.calls?.length) return null;
  return el(
    "section",
    {},
    el("h4", {}, "Brokerage calls"),
    el(
      "ul",
      { class: "evidence" },
      c.calls.map((k) =>
        el(
          "li",
          {},
          el("span", { class: `tag tag-${k.stance === "challenges" ? "risk" : "opp"}` }, k.stance),
          " ",
          link(k.link, k.headline),
          el("span", { class: "evidence-meta" }, callLine(k)),
          el("span", { class: "evidence-meta" }, shortDate(k.date)),
        ),
      ),
    ),
  );
}

/**
 * The policies touching the holding or its sector, with their direction and
 * how binding each is. ``highOnly`` keeps the hard ones.
 */
export function policySection(c, sectorName, windowDays, { highOnly = false } = {}) {
  const rows = (c.policies || []).filter((p) => !highOnly || isHighConviction(p));
  return el(
    "section",
    {},
    el("h4", {}, "Policy"),
    rows.length
      ? el(
          "ul",
          { class: "evidence" },
          rows.map((p) =>
            el(
              "li",
              {},
              p.direction
                ? el(
                    "span",
                    { class: `tag ${p.direction === "headwind" ? "tag-risk" : p.direction === "tailwind" ? "tag-opp" : ""}` },
                    `${ARROW[p.direction] || ""} ${p.direction}`,
                  )
                : null,
              catalystTag(p),
              link(p.link, p.headline),
              el("span", { class: "evidence-meta" }, policyMeta(p)),
            ),
          ),
        )
      : el(
          "p",
          { class: "company-empty" },
          highOnly && c.policies?.length
            ? `No hard policy touching ${sectorName} in ${windowDays} days.`
            : `No policy touching ${sectorName} in ${windowDays} days.`,
        ),
  );
}

function card(c, labels, windowDays, dates = {}) {
  const sectorName = label(c.sector, labels);
  return el(
    "article",
    { class: "company-card", id: `company-${c.ticker}` },
    el(
      "header",
      { class: "company-head" },
      tickerLink(c.ticker),
      el("span", { class: "company-name" }, c.name || ""),
      statusPill(c.thesis_status),
      c.challenges?.length
        ? el("span", { class: "tag tag-risk", title: c.challenges[0].headline }, "thesis challenged")
        : null,
      calendarBadges(dates.calendar, dates.results, c.ticker),
      dataInspector(dates.stocks?.[String(c.ticker).toUpperCase()]),
    ),
    el("p", { class: "company-sector" }, sectorName),
    // Folded on a phone, open elsewhere. Fifty-odd full cards made this
    // view 29,500px tall on a phone; folded, each is its latest headline and
    // two counts, and opening one shows the rest.
    el(
      "details",
      { class: "company-more", open: compactCards() ? null : "" },
      el("summary", { class: "company-more-summary" }, cardSummary(c)),
      priceLine(c),
      callsSection(c),
      el(
        "div",
        { class: "company-cols" },
        activitySection(c, windowDays),
        policySection(c, sectorName, windowDays),
      ),
    ),
  );
}

/** A card's one-line account, shown when it is folded. */
export function cardSummary(c) {
  const latest = (c.activity || [])[0];
  const news = c.activity_count || 0;
  const policies = c.policy_count || 0;
  return [
    latest ? latest.text : "No news in the window",
    `${news} news \u00b7 ${policies} polic${policies === 1 ? "y" : "ies"}`,
  ].join(" \u2014 ");
}

function compactCards() {
  return typeof window !== "undefined" && Boolean(window.matchMedia?.("(max-width: 640px)").matches);
}

export async function render(container, { payload, route }) {
  const b = payload?.briefing || {};
  const params = (route && route.params) || {};
  const active = filters.read(route);
  const sort = SORTS.some(([k]) => k === params.sort) ? params.sort : "recent";
  const [digest, calendar, results, sectorBlocks, policyImpacts, policyOutcomes] = await Promise.all([
    resolve(b, "company_digest"),
    resolve(b, "event_calendar"),
    resolve(b, "results"),
    active.sector ? resolve(b, "sector_blocks") : Promise.resolve(null),
    active.sector ? resolve(b, "policy_impacts") : Promise.resolve(null),
    active.sector ? resolve(b, "policy_outcomes") : Promise.resolve(null),
  ]);
  // The watchlist record behind each card, for the data inspector.
  const stocks = {};
  for (const [sector, list] of Object.entries(payload?.watchlist || {})) {
    if (sector === "macro_indicators" || !Array.isArray(list)) continue;
    for (const s of list) if (s?.ticker) stocks[String(s.ticker).toUpperCase()] = s;
  }
  const dates = { calendar, results, stocks };
  const labels = payload?.sectors || {};
  const sectors = Object.keys(payload?.watchlist || {})
    .filter((s) => s !== "macro_indicators")
    .sort();

  if (!digest?.companies) {
    mount(
      container,
      el("header", { class: "view-head" }, el("h2", { class: "view-title" }, "Companies")),
      panel(null, "The company digest has not been built yet; it appears after the next daily run."),
    );
    return;
  }

  const { busy, quiet } = companyRows(digest, active, sort, filters.thesisIndex(b));
  const windowDays = digest.window_days || 30;
  const anyFilter = filters.activeCount(active) > 0;
  const sectorView = active.sector
    ? sectorBriefingData(active.sector, {
        sectors: labels,
        watchlist: payload?.watchlist || {},
        sectorBlocks,
        policyImpacts,
        policyOutcomes,
        readThroughs: b.read_throughs || [],
        policyBalance: b.policy_balance || {},
      })
    : null;

  mount(
    container,
    el(
      "header",
      { class: "view-head" },
      el(
        "h2",
        { class: "view-title" },
        sectorView ? `${sectorView.icon ? `${sectorView.icon} ` : ""}${sectorView.label}` : "Companies",
      ),
      el(
        "p",
        { class: "view-sub" },
        sectorView
          ? `All ${sectorView.holdings.length} companies, sector headlines, and beneficiaries · last ${windowDays} days`
          : `Each holding's news and the policies touching it, last ${windowDays} days · ${busy.length} with something new, ${quiet.length} quiet`,
      ),
    ),
    filterBar({
      view: "companies",
      route,
      filters: active,
      fields: ["q", "sector", "thesis"],
      sectors,
      summary: anyFilter ? `${busy.length + quiet.length} of ${digest.companies.length} holdings` : "",
    }),
    sectorView ? sectorBriefingPanel(sectorView, params) : null,
    el(
      "nav",
      { class: "lens-nav" },
      SORTS.map(([key, text]) =>
        el(
          "a",
          { class: `lens${key === sort ? " lens-active" : ""}`, href: href("companies", { ...params, sort: key }) },
          text,
        ),
      ),
    ),
    busy.length
      ? el("div", { class: "company-grid" }, busy.map((c) => card(c, labels, windowDays, dates)))
      : panel(null, null, anyFilter ? filteredEmpty("companies", params, "holdings") : "Nothing new for any holding."),
    quiet.length
      ? el(
          "details",
          { class: "disclosure", open: sectorView ? "" : null },
          el("summary", {}, `${quiet.length} quiet — no attributed news or policy in ${windowDays} days`),
          el(
            "p",
            { class: "company-quiet" },
            quiet.map((c, i) => {
              // Quiet in the news can still be days from its results.
              const due = earningsBadge(calendar, c.ticker);
              return [i ? ", " : "", tickerLink(c.ticker), due ? el("span", { class: "evidence-meta" }, ` (${due.text})`) : null];
            }),
          ),
        )
      : null,
  );

  if (route?.focus) {
    document.getElementById(`company-${route.focus}`)?.scrollIntoView({ block: "start" });
  }
}
