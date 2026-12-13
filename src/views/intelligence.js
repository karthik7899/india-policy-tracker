// Today Desk (Option 1 · Aladdin 60/40 Workstation):
// Policy direction & second-order read-throughs prioritized in the 60% main
// column alongside holding news and institutional flow; exception queue,
// portfolio pulse, thesis health, and 7-day calendar live in the 40% rail.

import { el, mount } from "../core/dom.js";
import { resolve, safeUrl } from "../core/data.js";
import { href } from "../core/router.js";
import {
  moreHeadlines,
  pct,
  shortDate,
  strengthLabel,
  thesisStatus,
  transmissionLabel,
} from "../core/format.js";
import { catalystPill } from "../core/catalyst.js";
import { pickBook, limitStatus } from "../core/portfolio.js";
import { panel, dataTable, tickerLink } from "./table.js";
import { statusPill } from "./companies.js";

const severityRank = { critical: 0, high: 1, medium: 2, low: 3 };
const confidenceRank = { high: 0, medium: 1, low: 2 };

export function priorityWarnings(rows = []) {
  return [...rows].sort((a, b) =>
    (severityRank[String(a.severity || "").toLowerCase()] ?? 4) -
      (severityRank[String(b.severity || "").toLowerCase()] ?? 4) ||
    (confidenceRank[String(a.confidence || "").toLowerCase()] ?? 3) -
      (confidenceRank[String(b.confidence || "").toLowerCase()] ?? 3) ||
    String(a.ticker || "").localeCompare(String(b.ticker || "")),
  );
}

export function catalystRows(policy = [], events = []) {
  const rows = [
    ...policy.map((item) => ({ ...item, kind: "policy", title: item.headline || item.title || "", date: item.date || "" })),
    ...events.map((item) => ({ ...item, kind: "event", title: item.headline || item.title || "", date: item.date || "" })),
  ];
  const strengthRank = { hard: 0, win: 0, l1: 1, announced: 2, proposed: 3, soft: 4, reported: 5 };
  return rows.sort((a, b) => {
    const ap = catalystPill(a);
    const bp = catalystPill(b);
    return (strengthRank[ap?.kind] ?? 6) - (strengthRank[bp?.kind] ?? 6) ||
      String(b.date).localeCompare(String(a.date));
  });
}

function stat(label, value, detail) {
  return el(
    "div",
    { class: "stat-tile" },
    el("div", { class: "stat-label" }, label),
    el("div", { class: "stat-value" }, String(value)),
    el("div", { class: "stat-detail" }, detail),
  );
}

function linkedHeadline(item, text) {
  const url = safeUrl(item?.link || item?.url);
  return url
    ? el("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, text)
    : text;
}

function evidenceList(rows, limit = 8) {
  if (!rows.length) return el("p", { class: "company-empty" }, "No items in this feed on the latest run.");
  return el(
    "ul",
    { class: "evidence" },
    rows.slice(0, limit).map((item) =>
      el(
        "li",
        {},
        item.ticker ? [tickerLink(item.ticker), " · "] : null,
        linkedHeadline(item, item.text || item.headline || item.title || "Untitled item"),
        item.detail ? el("span", { class: "evidence-meta" }, item.detail) : null,
        item.date ? el("span", { class: "evidence-meta" }, shortDate(item.date)) : null,
      ),
    ),
  );
}

function policyReadThroughPanel(b, policyFeed, labels) {
  const readThroughs = [...(b.read_throughs || [])].sort(
    (a, c) => (a?.direction !== "risk") - (c?.direction !== "risk"),
  );
  const balance = b.policy_balance || {};
  const activeSectors = Object.entries(balance)
    .filter(([, v]) => v && (v.tailwind || v.headwind || v.mixed))
    .sort((a, c) => Math.abs(c[1].net || 0) - Math.abs(a[1].net || 0));

  const balanceRow = activeSectors.length
    ? el(
        "div",
        { class: "policy-balance-strip" },
        activeSectors.slice(0, 8).map(([slug, val]) => {
          const name = labels?.[slug]?.label || slug.replace(/_/g, " ");
          const tone = (val.net || 0) > 0 ? "pill-positive" : (val.net || 0) < 0 ? "pill-critical" : "pill-neutral";
          const mark = (val.net || 0) > 0 ? "▲" : (val.net || 0) < 0 ? "▼" : "◆";
          return el(
            "a",
            { class: `pill ${tone}`, href: href("companies", { sector: slug }) },
            `${mark} ${name}`,
          );
        }),
      )
    : null;

  const rtList = readThroughs.length
    ? el(
        "div",
        { class: "rt-stack" },
        readThroughs.slice(0, 5).map((r) => {
          const dir =
            r.direction === "risk"
              ? "risk"
              : r.direction === "mixed"
                ? "mixed"
                : "opp";
          const mark =
            r.direction === "risk" ? "▼" : r.direction === "mixed" ? "◆" : "▲";
          const sectorName = labels?.[r.sector]?.label || String(r.sector || "").replace(/_/g, " ");
          const how = [transmissionLabel(r.transmission), r.mechanism?.replace(/_/g, " ")].filter(Boolean).join(" · ");
          const soft = strengthLabel(r);
          return el(
            "article",
            { class: `rt-card rt-${dir}` },
            el(
              "div",
              { class: "rt-head" },
              el("strong", {}, `${mark} ${sectorName}`),
              how ? el("span", { class: "rt-how" }, how) : null,
              soft ? el("span", { class: "pill pill-warning" }, soft) : null,
            ),
            el(
              "p",
              { class: "rt-trigger" },
              linkedHeadline(r, r.trigger || "Unnamed catalyst"),
              moreHeadlines(r),
            ),
            Array.isArray(r.chain) && r.chain.length
              ? el("ol", { class: "rt-chain" }, r.chain.map((step) => el("li", {}, step)))
              : null,
            Array.isArray(r.tickers) && r.tickers.length
              ? el(
                  "div",
                  { class: "rt-tickers" },
                  r.tickers.slice(0, 8).map((tk, idx) => [idx ? " · " : "", tickerLink(tk)]),
                )
              : null,
          );
        }),
      )
    : el("p", { class: "company-empty" }, "No second-order read-through flags fired in this run.");

  const catalysts = policyFeed.length
    ? el(
        "ul",
        { class: "evidence" },
        policyFeed.slice(0, 7).map((item) => {
          const pill = catalystPill(item);
          return el(
            "li",
            {},
            pill ? el("span", { class: "pill pill-catalyst pill-" + pill.kind }, pill.label) : null,
            linkedHeadline(item, item.title || "Untitled catalyst"),
            item.effects?.length
              ? el(
                  "span",
                  { class: "evidence-meta" },
                  item.effects
                    .map((effect) => `${labels?.[effect.sector]?.label || String(effect.sector || "").replace(/_/g, " ")} ${effect.direction}`)
                    .join(" · "),
                )
              : null,
            el(
              "span",
              { class: "evidence-meta" },
              `${item.date ? shortDate(item.date) : "Undated"} · ${item.source || (item.kind === "policy" ? "Policy feed" : "Market event")}`,
            ),
          );
        }),
      )
    : el("p", { class: "company-empty" }, "No primary policy or market catalysts in the latest feeds.");

  return panel(
    "Policy Direction & Second-Order Read-Throughs",
    "Top-down transmission chains affecting portfolio sectors and holdings first, followed by hard policy measures and confirmed catalysts.",
    balanceRow,
    rtList,
    el("h4", { class: "sub-head" }, "Hard Policy & Market Catalysts"),
    catalysts,
    el(
      "div",
      { class: "panel-links" },
      el("a", { class: "more-link", href: href("network") }, "Supply network & all read-throughs →"),
      el("a", { class: "more-link", href: href("flow", { stream: "policy" }) }, "Full policy feed →"),
    ),
  );
}

function holdingsDigestPanel(digest, aiResearch) {
  const companies = [...(digest?.companies || [])]
    .filter((c) => c?.ticker && (c.activity_count || c.challenges?.length || c.policies?.length))
    .sort((a, b) => (b.activity_count || 0) - (a.activity_count || 0))
    .slice(0, 8);

  const aiMap = aiResearch?.companies || {};

  return panel(
    "Active Holding Developments",
    "Holdings with recent filings, orders, or news. Click any ticker to open its dedicated Company Brief (AI research, valuation standing, and full feed).",
    companies.length
      ? el(
          "div",
          { class: "digest-mini-list" },
          companies.map((c) => {
            const key = String(c.ticker).toUpperCase();
            const topAct = (c.activity || [])[0];
            const hasAi = Boolean(aiMap[key]);
            return el(
              "div",
              { class: "digest-mini-row" },
              el(
                "div",
                { class: "digest-mini-head" },
                el("div", { class: "digest-mini-id" }, tickerLink(key), el("span", { class: "muted-name" }, ` ${c.name || ""}`)),
                el(
                  "div",
                  { class: "digest-mini-badges" },
                  hasAi ? el("span", { class: "pill pill-info" }, "AI Brief") : null,
                  statusPill(c.thesis_status),
                ),
              ),
              topAct
                ? el(
                    "p",
                    { class: "digest-mini-text" },
                    linkedHeadline(topAct, topAct.text || topAct.headline || ""),
                    topAct.date ? el("span", { class: "evidence-meta" }, ` · ${shortDate(topAct.date)}`) : null,
                  )
                : null,
            );
          }),
        )
      : el("p", { class: "company-empty" }, "No holding-level news matched in this window."),
    el(
      "div",
      { class: "panel-links" },
      el("a", { class: "more-link", href: href("companies") }, "Browse all holdings →"),
      el("a", { class: "more-link", href: href("company") }, "Open Company Brief switcher →"),
    ),
  );
}

function portfolioPulsePanel(portfolioData) {
  const book = pickBook(portfolioData);
  if (!book || book.error) {
    return panel(
      "Portfolio Pulse",
      "Book NAV, benchmark gap, and concentration limits.",
      el("p", { class: "company-empty" }, book?.error || "Portfolio book unavailable."),
    );
  }
  const s = book.summary || {};
  const week = book.returns?.week;
  const breaches = book.breaches || [];
  const limits = limitStatus(book).filter((l) => l.ok === false);

  return panel(
    "Portfolio Pulse & Limits",
    book.name || "Model book",
    el(
      "div",
      { class: "mini-kpi-grid" },
      el("div", { class: "mini-kpi" }, el("span", { class: "mini-kpi-label" }, "NAV"), el("strong", {}, s.nav_cr != null ? `₹${s.nav_cr} Cr` : "—")),
      el("div", { class: "mini-kpi" }, el("span", { class: "mini-kpi-label" }, "Since Inception"), el("strong", {}, s.pnl_pct != null ? pct(s.pnl_pct) : "—")),
      el("div", { class: "mini-kpi" }, el("span", { class: "mini-kpi-label" }, book.benchmark?.label || "Benchmark"), el("strong", {}, s.benchmark_since_inception_pct != null ? pct(s.benchmark_since_inception_pct) : "—")),
      el("div", { class: "mini-kpi" }, el("span", { class: "mini-kpi-label" }, "Weekly"), el("strong", {}, week?.portfolio_pct != null ? `${pct(week.portfolio_pct)} vs ${pct(week.benchmark_pct)}` : "—")),
    ),
    breaches.length
      ? el(
          "ul",
          { class: "evidence breach-list" },
          breaches.slice(0, 4).map((br) =>
            el(
              "li",
              {},
              el("span", { class: "pill pill-serious" }, br.kind || "limit"),
              " ",
              br.message || `${br.subject} (${br.value} vs ${br.limit})`,
            ),
          ),
        )
      : limits.length
        ? el("p", { class: "evidence-meta" }, `${limits.length} policy limit(s) breached.`)
        : el("p", { class: "evidence-meta" }, "All concentration and liquidity limits within tolerance."),
    el("a", { class: "more-link", href: href("portfolio") }, "Open full Portfolio analytics →"),
  );
}

function thesisPulsePanel(b) {
  const health = Object.values(b.thesis_health || {}).filter(Boolean);
  const broken = health.filter((h) => h.status === "Broken");
  const weakening = health.filter((h) => h.status === "Weakening");
  const intactCount = health.filter((h) => h.status === "Intact").length;

  return panel(
    "Thesis Integrity",
    "Holdings graded against their original investment catalyst.",
    el(
      "div",
      { class: "thesis-pills-row" },
      el("span", { class: `pill pill-${thesisStatus("Broken")}` }, `${broken.length} Broken`),
      el("span", { class: `pill pill-${thesisStatus("Weakening")}` }, `${weakening.length} Weakening`),
      el("span", { class: `pill pill-${thesisStatus("Intact")}` }, `${intactCount} Intact`),
    ),
    broken.length || weakening.length
      ? el(
          "ul",
          { class: "evidence" },
          [...broken, ...weakening].slice(0, 6).map((h) =>
            el(
              "li",
              {},
              tickerLink(h.ticker),
              " ",
              statusPill(h.status),
              h.reasons?.length ? el("span", { class: "evidence-meta" }, h.reasons[0]) : null,
            ),
          ),
        )
      : el("p", { class: "company-empty" }, "No broken or weakening theses flagged this run."),
    el("a", { class: "more-link", href: href("risk") }, "Open Risk & Thesis Health →"),
  );
}

function marketIntelligencePanel(data) {
  if (!data || typeof data !== "object") return null;

  const snapshots = Array.isArray(data.snapshots) ? data.snapshots : [];
  const ranking = Array.isArray(data.opportunity_ranking) ? data.opportunity_ranking : [];
  const availableMtf = snapshots.filter((row) => row.mtf?.status === "available");

  const treeRows = (data.supply_chain_trees || []).slice(0, 4);
  const trees = treeRows.length
    ? el(
        "div",
        { class: "net-grid" },
        treeRows.map((tree) => {
          const direct = (tree.tiers || []).find((t) => t.role === "direct_relationships");
          const directList = [...(direct?.suppliers || []), ...(direct?.customers || [])];
          const components = (tree.tiers || []).find((tier) => tier.role === "components")?.nodes || [];
          return el(
            "section",
            { class: "net-card" },
            el("h4", { class: "net-card-title" }, tree.root),
            directList.length
              ? el(
                  "ul",
                  { class: "evidence" },
                  directList.slice(0, 3).map((d) => el("li", {}, d.ticker ? [tickerLink(d.ticker), " · "] : null, d.name || d.relationship || "")),
                )
              : null,
            components.length
              ? el(
                  "ul",
                  { class: "evidence" },
                  components.slice(0, 3).map((c) => el("li", {}, el("strong", {}, c.component), el("span", { class: "evidence-meta" }, c.relationship || ""))),
                )
              : null,
          );
        }),
      )
    : null;

  return panel(
    "Market Intelligence & MTF Snapshot",
    "Opportunity ranking and exchange MTF disclosures from the latest run.",
    ranking.length
      ? dataTable(
          ranking.slice(0, 8),
          [
            { key: "rank", label: "Rank" },
            { key: "ticker", label: "Company", render: (row) => tickerLink(row.ticker) },
            { key: "business_impact", label: "Business", render: (row) => row.dimensions?.business_impact ?? "—" },
            { key: "market_reaction", label: "Reaction", render: (row) => row.dimensions?.market_reaction ?? "—" },
            { key: "financial_strength", label: "Financials", render: (row) => row.dimensions?.financial_strength ?? "—" },
          ],
          { empty: "No ranked opportunities in this run." },
        )
      : el("p", { class: "company-empty" }, "No opportunity ranking available."),
    availableMtf.length
      ? el(
          "p",
          { class: "evidence-meta" },
          `MTF disclosures matched for ${availableMtf.length} holdings (see Holdings & System views for full book).`,
        )
      : null,
    trees,
  );
}

function upcomingPanel(calendar) {
  const rows = (calendar?.upcoming || []).slice().sort((a, b) => String(a.date).localeCompare(String(b.date))).slice(0, 8);
  return panel(
    "Upcoming Catalysts & Dates",
    "Board meetings, results, and macro events next up.",
    rows.length
      ? el(
          "ul",
          { class: "evidence" },
          rows.map((item) =>
            el(
              "li",
              {},
              el("strong", {}, shortDate(item.date)),
              " · ",
              item.ticker ? [tickerLink(item.ticker), " · "] : null,
              linkedHeadline(item, item.title || "Event"),
              item.source ? el("span", { class: "evidence-meta" }, item.source) : null,
            ),
          ),
        )
      : el("p", { class: "company-empty" }, "No upcoming events are available."),
    el("a", { class: "more-link", href: href("calendar") }, "Open full calendar →"),
  );
}

export async function render(container, { payload }) {
  const b = payload?.briefing || {};
  const labels = payload?.sectors || {};
  const [institutional, marketEvents, policies, globalNews, publisherNews, calendar, digest, portfolioData] =
    await Promise.all([
      resolve(b, "institutional_activity"),
      resolve(b, "market_events"),
      resolve(b, "policy_impacts"),
      resolve(b, "global_market_news"),
      resolve(b, "publisher_news"),
      resolve(b, "event_calendar"),
      resolve(b, "company_digest"),
      resolve(b, "portfolio"),
    ]);

  const warnings = priorityWarnings(b.early_warnings || []);
  const changes = b.changes || {};
  const newCount = Object.values(changes.counts || {}).reduce((sum, count) => sum + (Number(count) || 0), 0);
  const actionRiskCount = warnings.filter((item) => ["high", "critical"].includes(String(item.severity || "").toLowerCase())).length;
  const institutionalRows = Array.isArray(institutional) ? institutional : [];
  const catalystFeed = catalystRows(
    Array.isArray(policies) ? policies : [],
    Array.isArray(marketEvents) ? marketEvents : [],
  );
  const rtCount = (b.read_throughs || []).length;
  const digestCompanies = digest?.companies || [];
  const lp = b.freshness?.live_prices;
  const freshnessText = lp?.total ? `${lp.updated}/${lp.total}` : "—";
  const newsRows = [
    ...(Array.isArray(globalNews) ? globalNews : []),
    ...(Array.isArray(publisherNews) ? publisherNews : []),
  ].sort((a, c) => {
    const ad = Date.parse(a.date || "");
    const bd = Date.parse(c.date || "");
    return (Number.isNaN(bd) ? -Infinity : bd) - (Number.isNaN(ad) ? -Infinity : ad);
  });

  mount(
    container,
    el(
      "header",
      { class: "view-head" },
      el("h2", { class: "view-title" }, "Today Desk · Policy & Portfolio Triage"),
      el(
        "p",
        { class: "view-sub" },
        `Updated ${payload?.last_updated || "—"} · Policy direction and second-order read-throughs prioritized on the left; exceptions, book limits, and dates on the right.`,
      ),
    ),
    el(
      "div",
      { class: "stat-row" },
      stat("High / Critical risks", actionRiskCount, "Early-warning exceptions to inspect"),
      stat("Read-through chains", rtCount, "Cross-sector second-order flags"),
      stat("New developments", newCount, changes.first_run ? "Baseline run" : "Since previous run"),
      stat("Data freshness", freshnessText, "Holdings priced in latest pipeline"),
    ),
    el(
      "div",
      { class: "aladdin-grid" },
      el(
        "div",
        { class: "aladdin-main" },
        policyReadThroughPanel(b, catalystFeed, labels),
        panel(
          "Policy Pipeline · Pre-Reaction Scenarios",
          "Draft policies, Budget proposals, AoN clearances and govt MoUs tracked before vendor awards are priced in.",
          (b.policy_outcomes?.scenarios || []).length
            ? el(
                "div",
                { class: "rt-stack" },
                (b.policy_outcomes.scenarios || []).slice(0, 4).map((sc) =>
                  el(
                    "article",
                    { class: `rt-card rt-${sc.direction === "headwind" ? "risk" : "opp"}` },
                    el(
                      "div",
                      { class: "rt-head" },
                      el("strong", {}, `${sc.pipeline_stage || "Proposed"} · ${sc.government || "Centre"}`),
                      el("span", { class: "rt-how" }, sc.possible_outcomes?.expected_horizon || ""),
                    ),
                    el("p", { class: "rt-trigger" }, linkedHeadline(sc, sc.headline)),
                    el("p", { class: "evidence-meta" }, sc.possible_outcomes?.upside_path || ""),
                    (sc.beneficiaries || []).length
                      ? el(
                          "div",
                          { class: "rt-tickers" },
                          sc.beneficiaries.slice(0, 5).map((bf, idx) => [
                            idx ? " · " : "",
                            tickerLink(bf.ticker),
                            el("span", { class: "evidence-meta" }, ` (${bf.reaction_status})`),
                          ]),
                        )
                      : null,
                  ),
                ),
              )
            : el("p", { class: "company-empty" }, "No pre-reaction policy scenarios flagged in this run."),
          el("a", { class: "more-link", href: href("flow", { stream: "outcomes" }) }, "Explore all policy outcome scenarios →"),
        ),
        holdingsDigestPanel(digest, b.ai_research),
        panel(
          "Institutional & Exchange Flow",
          "Disclosed bulk/block deals and institutional positioning.",
          institutionalRows.length
            ? dataTable(
                institutionalRows.slice(0, 8),
                [
                  { key: "date", label: "Date", render: (item) => shortDate(item.date) },
                  { key: "company", label: "Company", render: (item) => item.ticker ? tickerLink(item.ticker) : (item.company || "—") },
                  { key: "participant", label: "Investor", render: (item) => item.participant || item.buyer || item.seller || "—" },
                  { key: "action", label: "Action" },
                  { key: "headline", label: "Report", render: (item) => linkedHeadline(item, item.headline) },
                ],
                { empty: "No institutional activity reported." },
              )
            : el("p", { class: "company-empty" }, "No institutional activity feed is available."),
          el("a", { class: "more-link", href: href("flow", { stream: "institutional" }) }, "Open institutional feed →"),
        ),
        el(
          "div",
          { class: "two-col" },
          panel(
            "What Changed Since Last Run",
            changes.first_run ? "First run establishing comparison baseline." : "Delta items grouped by pipeline category.",
            changes.first_run
              ? el("p", { class: "company-empty" }, "No prior run baseline yet.")
              : evidenceList(
                  Object.entries(changes.items || {}).flatMap(([group, items]) =>
                    (items || []).map((item) => ({ ...item, detail: [group, item.detail].filter(Boolean).join(" · ") })),
                  ),
                  10,
                ),
            el("a", { class: "more-link", href: href("overview") }, "Open macro overview →"),
          ),
          panel(
            "Recent Market Coverage",
            digestCompanies.length ? `${digestCompanies.length} holdings in activity digest.` : "Global & publisher news.",
            evidenceList(newsRows.map((item) => ({ ...item, detail: item.source || "" })), 8),
            el("a", { class: "more-link", href: href("flow", { stream: "global" }) }, "Open full news stream →"),
          ),
        ),
        marketIntelligencePanel(b.market_intelligence),
      ),
      el(
        "aside",
        { class: "aladdin-rail" },
        panel(
          "Decision & Exception Queue",
          "Critical and High alerts appear first with evidence confidence.",
          warnings.length
            ? dataTable(
                warnings.slice(0, 10),
                [
                  { key: "ticker", label: "Stock", render: (item) => tickerLink(item.ticker) },
                  { key: "severity", label: "Sev" },
                  { key: "category", label: "Signal" },
                  { key: "confidence", label: "Conf" },
                ],
                { empty: "No current warnings." },
              )
            : el("p", { class: "company-empty" }, "No current warning signals."),
          el("a", { class: "more-link", href: href("risk") }, "Review all risk signals →"),
        ),
        portfolioPulsePanel(portfolioData),
        panel(
          "Early Moat · Low Valuation",
          "Holdings discounted vs peers or near 52w lows while building future moats ahead of scale.",
          (b.early_moat?.candidates || []).length
            ? el(
                "ul",
                { class: "evidence" },
                (b.early_moat.candidates || []).slice(0, 5).map((c) =>
                  el(
                    "li",
                    {},
                    tickerLink(c.ticker),
                    " ",
                    el("span", { class: "pill pill-info" }, c.stage || "Pre-scale"),
                    el("span", { class: "evidence-meta" }, c.why_early || ""),
                  ),
                ),
              )
            : el("p", { class: "company-empty" }, "No early-moat candidates qualified this cycle."),
          el("a", { class: "more-link", href: href("valuation", { lens: "early_moat" }) }, "Open full Early Moat screener →"),
        ),
        thesisPulsePanel(b),
        upcomingPanel(calendar),
      ),
    ),
  );
}
