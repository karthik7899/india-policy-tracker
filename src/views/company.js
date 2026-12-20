// Company — everything known about one holding, on one page.
//
// Before this page one company was spread over five views. The Holdings
// drawer had its prices and coverage but not its thesis grade (Syrma, graded
// Broken, showed no sign of it there); Risk had the grade but not the news;
// Companies had the news and policy; Network had its partners. Every ticker
// in the dashboard now opens this page, so what a click shows no longer
// depends on where it was made.
//
// Assembled from the same section builders the other views use, so a fix to
// how coverage or signals render reaches both places.

import { el, disclosure, mount } from "../core/dom.js";
import { resolve, loadCoverage, loadGraph, loadProposals, safeUrl } from "../core/data.js";
import { href, go } from "../core/router.js";
import { panel, convictionToggle, isMissing } from "./table.js";
import {
  factsList,
  holdingSignals,
  signalsSection,
  newsSections,
  thesisSection,
  upsideText,
} from "./holdings.js";
import {
  priceLine,
  activitySection,
  policySection,
  statusPill,
  label,
  calendarBadges,
  dataInspector,
} from "./companies.js";
import { pickBook, positionOf } from "../core/portfolio.js";
import { eventsFor, scorecardFor, kindLabel } from "../core/calendar.js";
import { LLM_MARK, moreHeadlines, pct, plain, strengthLabel, transmissionLabel } from "../core/format.js";

const EDGE_LABEL = {
  partner: "partner",
  supplier_customer: "supplier or customer",
  competitor: "competitor",
  anchor_demand: "demand anchor",
  input_cost: "input cost",
};

/** The holding with this ticker, its sector attached; null when not held. */
export function findHolding(watchlist, ticker) {
  const key = String(ticker || "").toUpperCase();
  if (!key) return null;
  for (const [sector, stocks] of Object.entries(watchlist || {})) {
    if (sector === "macro_indicators" || !Array.isArray(stocks)) continue;
    const stock = stocks.find((s) => s && String(s.ticker || "").toUpperCase() === key);
    if (stock) return { ...stock, sector };
  }
  return null;
}

/**
 * The graph edges that name this holding directly, and those that reach it
 * through its sector. Kept apart: "Vivo is Dixon's partner" and "Apple's
 * demand moves every electronics maker" are different strengths of link.
 */
export function companyEdges(edges, ticker, sector) {
  const key = String(ticker || "").toUpperCase();
  const own = [];
  const viaSector = [];
  for (const e of edges || []) {
    const src = String(e.src || "").toUpperCase();
    const dst = String(e.dst || "").toUpperCase();
    if (src === key || dst === key) {
      own.push({ ...e, other: src === key ? e.dst : e.src });
    } else if (sector && String(e.dst || "") === sector) {
      viaSector.push(e);
    }
  }
  return { own, viaSector };
}

/** Read-throughs whose chain ends at this holding. */
export function readThroughsFor(rows, ticker) {
  const key = String(ticker || "").toUpperCase();
  return (rows || []).filter((r) =>
    (r.tickers || []).some((t) => String(t).toUpperCase() === key),
  );
}

/** Holdings whose ticker or name starts like the one asked for. */
export function nearMisses(watchlist, ticker, limit = 5) {
  const q = String(ticker || "").toLowerCase();
  if (!q) return [];
  const out = [];
  for (const [sector, stocks] of Object.entries(watchlist || {})) {
    if (sector === "macro_indicators" || !Array.isArray(stocks)) continue;
    for (const s of stocks) {
      const t = String(s?.ticker || "").toLowerCase();
      const n = String(s?.name || "").toLowerCase();
      if (t.startsWith(q.slice(0, 3)) || n.startsWith(q.slice(0, 3))) out.push(s);
    }
  }
  return out.slice(0, limit);
}

function healthBlock(health) {
  if (!health?.status) return null;
  return el(
    "div",
    { class: "drawer-section" },
    el("h4", {}, "Thesis grade"),
    el("p", {}, statusPill(health.status)),
    health.reasons?.length
      ? el("ul", { class: "evidence" }, health.reasons.map((r) => el("li", {}, r)))
      : el("p", { class: "evidence-meta" }, "Nothing in the evidence counts against it."),
    // Context is shown but does not grade: ownership and valuation flags
    // describe the price, not whether the business case still holds.
    health.context?.length
      ? el(
          "p",
          { class: "evidence-meta" },
          `Context, not graded: ${health.context.join("; ")}`,
        )
      : null,
  );
}

function partnersSection(links, proposals, ticker) {
  const { own, viaSector } = links;
  if (!own.length && !viaSector.length && !proposals.length) return null;
  return panel(
    "Partners and links",
    "From the entity graph. A partner's trouble reaches the holding as a read-through; its own good news does not.",
    own.length
      ? el(
          "ul",
          { class: "evidence" },
          own.map((e) =>
            el(
              "li",
              {},
              el("span", { class: "tag" }, EDGE_LABEL[e.type] || e.type),
              " ",
              String(e.other || ""),
              e.evidence && String(e.evidence).toLowerCase() !== "curated"
                ? el("span", { class: "evidence-meta" }, `“${String(e.evidence).slice(0, 120)}”`)
                : null,
            ),
          ),
        )
      : null,
    viaSector.length
      ? el(
          "p",
          { class: "evidence-meta" },
          `${viaSector.length} sector-wide link(s): `,
          viaSector
            .slice(0, 6)
            .map((e) => `${e.src} (${EDGE_LABEL[e.type] || e.type})`)
            .join(", "),
          viaSector.length > 6 ? "…" : "",
        )
      : null,
    proposals.length
      ? el(
          "p",
          { class: "evidence-meta" },
          `${proposals.length} proposed partner(s) awaiting review: `,
          proposals.map((p) => p.counterparty).join(", "),
        )
      : null,
    el("p", {}, el("a", { href: href("network", { focus: ticker }) }, "See it on the Network view →")),
  );
}

// A partner's news can cut either way (analysis/read_through.py).
const TAG_CLASS = { risk: "risk", opportunity: "opp", mixed: "mixed" };

/** "input shock · reported, not confirmed: <chain>" — how it travels, how
 * binding the news is, then the reasoning. */
export function readThroughMeta(r) {
  const how = [transmissionLabel(r?.transmission), strengthLabel(r)].filter(Boolean).join(" · ");
  const chain = (r?.chain || []).join(" → ");
  return how && chain ? `${how}: ${chain}` : how || chain;
}

function readThroughSection(rows) {
  if (!rows.length) return null;
  return panel(
    `Read-throughs (${rows.length})`,
    "Second-order: news about someone else that may reach this holding. A hypothesis with its reasoning, not evidence.",
    el(
      "ul",
      { class: "evidence" },
      rows.map((r) =>
        el(
          "li",
          {},
          el("span", { class: `tag tag-${TAG_CLASS[r.direction] || "opp"}` }, r.direction || ""),
          " ",
          (r.trigger || "") + moreHeadlines(r),
          el("span", { class: "evidence-meta" }, readThroughMeta(r)),
        ),
      ),
    ),
  );
}

/** The holding's partners in the entity graph (tie-ups accepted into it). */
export function partnerCount(edges, ticker) {
  const key = String(ticker || "").toUpperCase();
  return (edges || []).filter(
    (e) => e?.type === "partner" && [e.src, e.dst].some((n) => String(n).toUpperCase() === key),
  ).length;
}

function allHoldingsList(watchlist) {
  const out = [];
  for (const [sector, stocks] of Object.entries(watchlist || {})) {
    if (sector === "macro_indicators" || !Array.isArray(stocks)) continue;
    for (const s of stocks) {
      if (s?.ticker) out.push({ ...s, sector, _key: String(s.ticker).toUpperCase() });
    }
  }
  return out.sort((a, b) => a._key.localeCompare(b._key));
}

function companySwitcher(holdings, activeKey) {
  if (!holdings.length) return null;
  return el(
    "label",
    { class: "company-switcher-bar" },
    el("span", { class: "switcher-label" }, "Switch holding:"),
    el(
      "select",
      {
        id: "company-switcher",
        name: "company-switcher",
        class: "company-switcher-select",
        "aria-label": "Choose a holding to inspect",
        onchange: (e) => {
          if (e.target.value) go("company", { focus: e.target.value });
        },
      },
      el("option", { value: "" }, activeKey ? `${activeKey} (selected)` : `Select among ${holdings.length} holdings…`),
      holdings.map((h) =>
        el(
          "option",
          { value: h._key, ...(h._key === activeKey ? { selected: true } : {}) },
          `${h._key} — ${h.name || h._key}`,
        ),
      ),
    ),
  );
}

const ENUM_LABEL = {
  compounder: "Compounder",
  tactical: "Tactical",
  fixed_price_product: "Fixed-price Product",
  ip_platform: "IP Platform",
  cost_plus_psu: "Cost-plus PSU",
  epc_l1: "EPC / L1",
  regulated_utility: "Regulated Utility",
  consumer_brand: "Consumer Brand",
  services_tm: "Services (T&M)",
  end_to_end_oem: "End-to-end OEM",
  subassembly_specialist: "Subassembly Specialist",
  assembler_only: "Assembler Only",
  asset_light_platform: "Asset-light Platform",
};

function humanEnum(value) {
  if (!value) return "";
  const k = String(value).trim().toLowerCase();
  return ENUM_LABEL[k] || k.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

/**
 * Pure view-model for the 5-Minute Deal Card (Combs/Buffett/Munger framework).
 * Never fabricates missing numbers: unavailable metrics return null so the
 * template renders an em dash or honest fallback label.
 */
export function dealCardData(stock, health = null) {
  const sc = stock?.screener || {};
  const score = stock?.score || {};
  const uw = stock?.underwriting || {};

  const oe = typeof sc.owner_earnings === "number" ? sc.owner_earnings : null;
  const mcap = typeof sc.market_cap === "number" && sc.market_cap > 0 ? sc.market_cap : null;
  const stressedYield =
    typeof score.buried_bodies_yield_pct === "number"
      ? score.buried_bodies_yield_pct
      : oe !== null && mcap !== null
        ? Math.round(((oe * 0.75) / mcap) * 10000) / 100
        : null;

  const roceTrend = Array.isArray(sc.roce_trend)
    ? sc.roce_trend.filter((v) => typeof v === "number")
    : [];
  const roceRange =
    roceTrend.length >= 2
      ? `${plain(roceTrend[0], 0)}% → ${plain(roceTrend[roceTrend.length - 1], 0)}%`
      : null;

  const gm = typeof sc.gross_margin_proxy_pct === "number" ? sc.gross_margin_proxy_pct : null;
  const opmKeep =
    typeof sc.opm_to_gross_margin_pct === "number" ? sc.opm_to_gross_margin_pct : null;
  const qOpm = typeof sc.q_opm === "number" ? sc.q_opm : null;

  const marginValue =
    gm !== null
      ? `${plain(gm, 0)}% gross${opmKeep !== null ? ` (${plain(opmKeep, 0)}% kept)` : ""}`
      : qOpm !== null
        ? `${plain(qOpm, 1)}% OPM`
        : "—";

  const empCost = typeof sc.employee_cost_pct === "number" ? sc.employee_cost_pct : null;
  const revEmp =
    typeof uw.revenue_per_employee_lakh === "number" ? uw.revenue_per_employee_lakh : null;
  const oeEmp =
    typeof uw.owner_earnings_per_employee_lakh === "number"
      ? uw.owner_earnings_per_employee_lakh
      : null;
  const empValue =
    revEmp !== null
      ? `₹${plain(revEmp, 1)}L rev/emp${oeEmp !== null ? ` · ₹${plain(oeEmp, 1)}L OE` : ""}`
      : empCost !== null
        ? `${plain(empCost, 1)}% emp cost`
        : "—";

  const de = typeof sc.debt_to_equity === "number" ? sc.debt_to_equity : null;
  const cr = typeof sc.current_ratio === "number" ? sc.current_ratio : null;
  const debtParts = [];
  if (de !== null) debtParts.push(`D/E ${plain(de, 2)}`);
  if (cr !== null) debtParts.push(`CR ${plain(cr, 2)}`);
  const debtValue = debtParts.length ? debtParts.join(" · ") : "—";

  const zeroStatus = String(score.zero_gate_status || "unknown").toLowerCase();
  const zeroReasons = Array.isArray(score.zero_gate_reasons)
    ? score.zero_gate_reasons.filter(Boolean)
    : [];

  const triad = uw.triad && typeof uw.triad === "object" ? uw.triad : null;
  const triadParts = triad
    ? [
        triad.business != null ? `B ${triad.business}` : null,
        triad.management != null ? `M ${triad.management}` : null,
        triad.valuation != null ? `V ${triad.valuation}` : null,
      ].filter(Boolean)
    : [];

  const hasHardTech = Boolean(
    uw.hard_tech &&
      (uw.hard_tech.bom_bottleneck ||
        uw.hard_tech.cost_down_target_pct != null ||
        uw.hard_tech.channel_check_date),
  );

  return {
    zeroStatus,
    zeroReasons,
    isCutBait: zeroStatus === "zero_flag" || health?.status === "Broken",
    decisionType: uw.decision_type ? humanEnum(uw.decision_type) : null,
    contractIncentive: uw.contract_incentive ? humanEnum(uw.contract_incentive) : null,
    integrationDepth: uw.integration_depth ? humanEnum(uw.integration_depth) : null,
    triadLabel: triadParts.length ? triadParts.join(" · ") : null,
    buriedBodies: uw.buried_bodies || null,
    killCriteria: uw.kill_criteria || null,
    hardTech: hasHardTech ? uw.hard_tech : null,
    metrics: [
      {
        label: "Stressed OE Yield (-25%)",
        value: stressedYield !== null ? `${plain(stressedYield, 2)}%` : "—",
        tone: stressedYield === null ? null : stressedYield < 0 ? "bad" : stressedYield >= 4 ? "good" : null,
      },
      {
        label: "Owner Earnings",
        value: oe !== null ? `₹${plain(oe, 0)} Cr` : "—",
        tone: oe === null ? null : oe < 0 ? "bad" : null,
      },
      {
        label: "ROCE / ROE",
        value:
          sc.roce != null || sc.roe != null
            ? `${plain(sc.roce, 1)}% / ${plain(sc.roe, 1)}%${roceRange ? ` (${roceRange})` : ""}`
            : "—",
        tone: sc.roce != null ? (sc.roce >= 15 ? "good" : sc.roce < 8 ? "bad" : null) : null,
      },
      { label: "Gross / OPM Conversion", value: marginValue, tone: null },
      { label: "People Efficiency", value: empValue, tone: null },
      { label: "Balance Sheet", value: debtValue, tone: de !== null && de > 1.5 ? "bad" : null },
    ],
  };
}

function dealCardSection(stock, health) {
  const d = dealCardData(stock, health);
  const zeroBadge =
    d.zeroStatus === "zero_flag"
      ? el("span", { class: "pill pill-critical" }, "Zero Gate: Flagged")
      : d.zeroStatus === "pass"
        ? el("span", { class: "pill pill-good" }, "Zero Gate: Pass")
        : el("span", { class: "pill" }, "Zero Gate: Unscored");

  const metaPills = [
    zeroBadge,
    d.decisionType ? el("span", { class: "pill pill-info" }, d.decisionType) : null,
    d.contractIncentive ? el("span", { class: "pill" }, d.contractIncentive) : null,
    d.integrationDepth ? el("span", { class: "pill" }, d.integrationDepth) : null,
    d.triadLabel
      ? el("span", { class: "pill deal-triad-pill", title: "Qualitative 1-10: Business · Management · Valuation" }, d.triadLabel)
      : el("span", { class: "deal-unwritten" }, "Triad not underwritten yet"),
  ].filter(Boolean);

  const htRows = d.hardTech
    ? [
        d.hardTech.bom_bottleneck ? ["BOM bottleneck", d.hardTech.bom_bottleneck] : null,
        d.hardTech.cost_down_target_pct != null
          ? ["Cost-down target", `${plain(d.hardTech.cost_down_target_pct, 1)}%`]
          : null,
        d.hardTech.channel_check_date ? ["Last channel check", d.hardTech.channel_check_date] : null,
      ].filter(Boolean)
    : [];

  return el(
    "article",
    {
      class: `deal-card${d.isCutBait ? " deal-card-flagged" : ""}`,
      "aria-label": "5-Minute Deal Card",
    },
    el(
      "header",
      { class: "deal-card-head" },
      el("h3", {}, "5-Minute Deal Card"),
      el("div", { class: "deal-card-pills" }, metaPills),
    ),
    el(
      "dl",
      { class: "deal-card-grid" },
      d.metrics.map((m) =>
        el(
          "div",
          { class: "deal-card-cell" },
          el("dt", {}, m.label),
          el("dd", { class: m.tone === "good" ? "cell-good" : m.tone === "bad" ? "cell-bad" : "" }, m.value),
        ),
      ),
    ),
    d.zeroReasons.length || d.buriedBodies || d.killCriteria || htRows.length
      ? el(
          "footer",
          { class: "deal-card-foot" },
          d.zeroReasons.length
            ? el(
                "div",
                { class: "deal-card-alert" },
                el("strong", {}, "Zero Gate Flag: "),
                d.zeroReasons.join(" · "),
              )
            : null,
          d.buriedBodies
            ? el("p", { class: "deal-card-note" }, el("strong", {}, "Buried bodies: "), d.buriedBodies)
            : null,
          d.killCriteria
            ? el("p", { class: "deal-card-note" }, el("strong", {}, "Kill criteria: "), d.killCriteria)
            : null,
          htRows.length
            ? disclosure(
                `Hard-tech diligence (${htRows.length})`,
                el(
                  "dl",
                  { class: "deal-ht-list" },
                  htRows.map(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]),
                ),
              )
            : null,
        )
      : null,
  );
}

function aiResearchSection(brief, statusBlock, asOf) {
  if (!brief) {
    const why = statusBlock?.skipped
      ? `skipped (${statusBlock.skipped})`
      : `${statusBlock?.cached || 0} cached, ${statusBlock?.pending || 0} pending across the watchlist`;
    return panel(
      "AI Research Brief",
      `Automated evidence synthesis${asOf ? ` (${asOf})` : ""}.`,
      el("p", { class: "company-empty" }, `No AI research brief was generated for this holding in the current cycle — ${why}.`),
    );
  }
  const fields = [
    ["Business Impact", brief.business_impact],
    ["Market Read-Through", brief.market_readthrough],
    ["Opportunity", brief.opportunity],
    ["Risks", brief.risks],
  ].filter(([, val]) => val);
  const evidence = Array.isArray(brief.evidence) ? brief.evidence : [];

  return panel(
    "AI Research Brief",
    `Grounded synthesis from recent filings and news${asOf ? ` · as of ${asOf}` : ""} · ${LLM_MARK}`,
    fields.length
      ? el(
          "div",
          { class: "ai-brief-grid" },
          fields.map(([heading, body]) =>
            el("div", { class: "ai-brief-card" }, el("h4", {}, heading), el("p", {}, body)),
          ),
        )
      : null,
    brief.thesis_view
      ? el("p", { class: "ai-thesis-callout" }, el("strong", {}, "Thesis view: "), brief.thesis_view)
      : null,
    evidence.length
      ? el(
          "ul",
          { class: "evidence" },
          evidence.map((ev) => {
            const url = safeUrl(ev?.link || ev?.url);
            const labelText = ev?.text || ev?.headline || url || "Source item";
            return el(
              "li",
              {},
              url ? el("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, labelText) : labelText,
              ev?.source ? el("span", { class: "evidence-meta" }, ev.source) : null,
            );
          }),
        )
      : null,
  );
}

function scoreAndPeersSection(stock) {
  const sc = stock?.screener || {};
  const score = stock?.score || {};
  const kv = [
    ["Overall score", score.overall_score != null ? `${score.overall_score} (${score.confidence || "?"} conf)` : null],
    ["Fundamental / Mom.", (score.fundamental_score != null || score.momentum_score != null) ? `${score.fundamental_score ?? "—"} / ${score.momentum_score ?? "—"}` : null],
    ["P/E vs Industry", sc.pe_ratio != null ? `${plain(sc.pe_ratio, 1)} vs ${plain(sc.industry_pe, 1)}${sc.pe_vs_peers != null ? ` (${pct(sc.pe_vs_peers)})` : ""}` : null],
    ["Peer share", sc.peer_share_pct != null ? `${plain(sc.peer_share_pct, 1)}%${sc.peer_share_change_pp != null ? ` (${sc.peer_share_change_pp > 0 ? "+" : ""}${plain(sc.peer_share_change_pp, 1)}pp)` : ""}` : null],
    ["Graham intrinsic", sc.graham_intrinsic_value != null ? `₹${plain(sc.graham_intrinsic_value, 1)}${sc.is_bargain ? " · Bargain" : ""}` : null],
    ["Owner earnings", sc.owner_earnings != null ? `₹${plain(sc.owner_earnings, 1)} Cr` : null],
    ["Buffett moat", sc.moat_status && !isMissing(sc.moat_status) ? sc.moat_status : null],
  ].filter(([, val]) => val !== null);

  if (!kv.length && !(score.reasons?.length) && !(score.risks?.length)) return null;
  const alerts = Array.isArray(sc.valuation_alerts) ? sc.valuation_alerts.filter(Boolean) : [];

  return panel(
    "Score & Valuation Standing",
    "Composite scoring factors, peer multiple comparison, and intrinsic value screen.",
    kv.length
      ? el(
          "dl",
          { class: "peer-kv-grid" },
          kv.map(([k, v]) => el("div", { class: "peer-kv-item" }, el("dt", {}, k), el("dd", {}, v))),
        )
      : null,
    score.reasons?.length
      ? el("p", { class: "cell-good evidence-meta" }, `For: ${score.reasons.slice(0, 3).join("; ")}`)
      : null,
    score.risks?.length
      ? el("p", { class: "cell-bad evidence-meta" }, `Against: ${score.risks.slice(0, 3).join("; ")}`)
      : null,
    alerts.length
      ? el("p", { class: "evidence-meta" }, `Alerts: ${alerts.join(" · ")}`)
      : null,
  );
}

function emptyDirectoryView(container, { payload, ticker }) {
  const holdings = allHoldingsList(payload?.watchlist);
  const b = payload?.briefing || {};
  const labels = payload?.sectors || {};
  const aiMap = b.ai_research?.companies || {};
  const healthMap = b.thesis_health || {};
  const near = nearMisses(payload?.watchlist, ticker);

  const bySector = new Map();
  for (const h of holdings) {
    if (!bySector.has(h.sector)) bySector.set(h.sector, []);
    bySector.get(h.sector).push(h);
  }

  mount(
    container,
    el(
      "header",
      { class: "view-head company-page-head" },
      el("h2", { class: "view-title" }, "Company Insights & Analysis"),
      companySwitcher(holdings, ""),
      el(
        "p",
        { class: "view-sub" },
        ticker
          ? `${ticker} is not on the watchlist. Select any of the ${holdings.length} tracked holdings below.`
          : `Dedicated per-company deep dive for all ${holdings.length} tracked holdings — AI research briefs, valuation standing, thesis checks, filings, and supply partners.`,
      ),
    ),
    near.length
      ? panel(
          "Close matches",
          null,
          el(
            "p",
            {},
            near.map((s, i) => [i ? ", " : "", el("a", { href: href("company", { focus: s.ticker }) }, s.ticker)]),
          ),
        )
      : null,
    el(
      "div",
      { class: "company-dir-grid" },
      [...bySector.entries()].map(([sector, rows]) =>
        panel(
          `${label(sector, labels)} (${rows.length})`,
          null,
          el(
            "div",
            { class: "company-dir-chips" },
            rows.map((h) =>
              el(
                "a",
                {
                  href: href("company", { focus: h._key }),
                  class: "company-dir-chip",
                  title: h.name || h._key,
                },
                el("strong", {}, h._key),
                aiMap[h._key] ? el("span", { class: "pill pill-info" }, "AI") : null,
                healthMap[h._key]?.status === "Broken" ? el("span", { class: "pill pill-critical" }, "Broken") : null,
              ),
            ),
          ),
        ),
      ),
    ),
  );
}

export async function render(container, { payload, route }) {
  const ticker = route?.focus;
  const holdings = allHoldingsList(payload?.watchlist);
  const stock = findHolding(payload?.watchlist, ticker);
  if (!stock) {
    emptyDirectoryView(container, { payload, ticker });
    return;
  }

  const key = String(stock.ticker).toUpperCase();
  const b = payload?.briefing || {};
  const labels = payload?.sectors || {};
  const sectorName = label(stock.sector, labels);
  const [digest, coverage, edges, proposals, portfolio, calendar, results, thesisCheck, sectorBlocks] =
    await Promise.all([
      resolve(b, "company_digest"),
      loadCoverage(key),
      loadGraph(),
      loadProposals(),
      resolve(b, "portfolio"),
      resolve(b, "event_calendar"),
      resolve(b, "results"),
      resolve(b, "thesis_check"),
      resolve(b, "sector_blocks"),
    ]);
  const card = (digest?.companies || []).find((c) => String(c.ticker).toUpperCase() === key);
  const health = b.thesis_health?.[key];
  const check = thesisCheck?.holdings?.[key];
  const aiResearch = b.ai_research || {};
  const aiBrief = aiResearch.companies?.[key] || null;
  const windowDays = digest?.window_days || 30;
  // Hard policies and confirmed wins only, when asked (src/core/catalyst.js).
  const conviction = route?.params?.conviction === "high";

  if (typeof document !== "undefined") document.title = `${key} · India Policy Tracker`;

  mount(
    container,
    el(
      "header",
      { class: "view-head company-page-head" },
      // The trail above (Companies › sector › ticker) is drawn by main.js
      // from the route, as it is on every view.
      el(
        "h2",
        { class: "view-title" },
        el("span", { class: "company-page-ticker" }, key),
        " ",
        stock.name || "",
        " ",
        statusPill(health?.status || card?.thesis_status),
      ),
      companySwitcher(holdings, key),
      // Beside the heading, not in it: a screen reader would read the
      // inspector's whole list as the page's title.
      (() => {
        const badges = [...calendarBadges(calendar, results, key), dataInspector(stock, { always: true })].filter(Boolean);
        return badges.length ? el("div", { class: "company-page-badges" }, badges) : null;
      })(),
      el(
        "p",
        { class: "view-sub" },
        el("a", { href: href("ask", { focus: key }) }, `Ask about ${key} \u2192`),
        " \u00b7 ",
        [
          stock.price ? `Price ${stock.price}` : "",
          stock.target ? `target ${stock.target}` : "",
          stock.growth_pct ? `upside ${upsideText(stock)}` : "",
          // Not "N/A", or the "None" Yahoo's "none" was stored as.
          isMissing(stock.rating) ? "" : stock.rating,
        ]
          .filter(Boolean)
          .join(" · "),
      ),
    ),
    el(
      "div",
      { class: "company-page" },
      el(
        "div",
        { class: "company-page-main" },
        dealCardSection(stock, health),
        aiResearchSection(aiBrief, aiResearch.status, aiResearch.as_of),
        panel(
          "Why you own it",
          null,
          thesisSection(stock.catalyst, check),
          healthBlock(health),
        ),
        card
          ? panel(
              `News and policy, last ${windowDays} days`,
              null,
              convictionToggle("company", route?.params || { focus: key }, conviction),
              el(
                "div",
                { class: "company-cols" },
                activitySection(card, windowDays, { highOnly: conviction }),
                policySection(card, sectorName, windowDays, { highOnly: conviction }),
              ),
            )
          : null,
        panel("Everything written about it", null, newsSections(stock, payload, coverage, sectorBlocks)),
      ),
      el(
        "aside",
        { class: "company-page-side" },
        scoreAndPeersSection(stock),
        panel("Numbers", null, card ? priceLine(card) : null, factsList(stock, { partners: partnerCount(edges, key) })),
        positionSection(pickBook(portfolio), key),
        datesSection(eventsFor(calendar, key), scorecardFor(results, key)),
        (() => {
          const signals = holdingSignals(payload, key);
          return signals.length ? panel(null, null, signalsSection(signals)) : null;
        })(),
        readThroughSection(readThroughsFor(b.read_throughs, key)),
        partnersSection(
          companyEdges(edges, key, stock.sector),
          (proposals || []).filter(
            (p) => p.status === "pending" && String(p.holding).toUpperCase() === key,
          ),
          key,
        ),
      ),
    ),
  );
}

/**
 * The holding as a position in the book (analysis/portfolio.py): its size,
 * how long it would take to sell, any limit it breaks, and any order the
 * rebalance would send. Nothing when the book does not hold it.
 */
export function positionSection(book, ticker) {
  if (!book || book.error) return null;
  const p = positionOf(book, ticker);
  const order = (book.orders?.rows || []).find((o) => o.ticker === ticker);
  if (!p && !order) return null;
  const breaches = (book.breaches || []).filter((b) => b.subject === ticker);
  const n = (v, d = 2, s = "") => (typeof v === "number" ? `${v.toFixed(d)}${s}` : "—");
  const facts = p
    ? [
        ["Weight", `${n(p.weight_pct, 2, "%")} of the book (target ${n(p.target_pct, 2, "%")})`],
        ["Value", `₹${n(p.value_cr, 2)} Cr · ${p.quantity.toLocaleString("en-IN")} shares`],
        typeof p.pnl_pct === "number" ? ["P&L", `${pct(p.pnl_pct, 2)} on cost`] : null,
        typeof p.days_to_exit === "number"
          ? ["To sell", `${n(p.days_to_exit, 1)} days at 20% of daily value traded`]
          : ["To sell", "no traded value on record"],
        typeof p.ownership_pct === "number" ? ["Owned", `${n(p.ownership_pct, 2, "%")} of the company`] : null,
        typeof p.beta === "number" ? ["Beta", `${n(p.beta, 2)} to the ${book.benchmark?.label || "benchmark"}`] : null,
      ].filter(Boolean)
    : [];
  return panel(
    "In the portfolio",
    book.kind === "model" ? `${book.name} — a model, not real holdings.` : book.name,
    facts.length
      ? el("dl", { class: "portfolio-stats" }, facts.map(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]))
      : el("p", { class: "company-empty" }, "Not held yet."),
    breaches.length
      ? el("ul", { class: "portfolio-breaches" }, breaches.map((b) => el("li", {}, b.message)))
      : null,
    order
      ? el(
          "p",
          { class: "portfolio-line" },
          el("strong", { class: order.side === "SELL" ? "order-sell" : "order-buy" }, order.side),
          ` ${order.quantity.toLocaleString("en-IN")} shares (₹${n(order.value_cr, 2)} Cr): ${order.reason}.`,
        )
      : null,
    el("p", { class: "evidence-meta" }, el("a", { href: href("portfolio", { book: book.id }) }, "The whole book \u2192")),
  );
}

/**
 * What the holding has coming up, and what its latest results said
 * (analysis/event_calendar.py). Nothing when there is neither.
 */
export function datesSection(events, card) {
  if (!(events || []).length && !card) return null;
  return panel(
    "Dates and results",
    null,
    (events || []).length
      ? el(
          "ul",
          { class: "evidence" },
          events.slice(0, 5).map((e) =>
            el(
              "li",
              {},
              el("strong", {}, e.date),
              ` ${kindLabel(e.kind)}: `,
              e.link ? el("a", { href: e.link, target: "_blank", rel: "noopener noreferrer" }, e.title) : e.title,
              e.detail ? el("span", { class: "evidence-meta" }, e.detail) : null,
            ),
          ),
        )
      : el("p", { class: "company-empty" }, "No date announced in the next 45 days."),
    card
      ? el(
          "p",
          { class: "portfolio-line" },
          el("strong", {}, `${card.quarter || "Latest"} quarter: `),
          card.summary || "",
          el(
            "span",
            { class: "evidence-meta" },
            `Seen ${card.detected}; set against a year earlier, with no consensus to call it a beat or a miss.`,
          ),
        )
      : null,
    el("p", { class: "evidence-meta" }, el("a", { href: href("calendar") }, "The whole calendar \u2192")),
  );
}
