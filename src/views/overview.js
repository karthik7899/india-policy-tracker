// Overview — what changed, and what the reader should look at first.
//
// Two charts, each answering a question a table made the reader compute:
// which sectors are growing, and how much of the book has an intact thesis.

import { el, mount } from "../core/dom.js";
import { num, pct, crore, thesisStatus, LLM_MARK } from "../core/format.js";
import { href } from "../core/router.js";
import * as charts from "../charts/charts.js";
import { dataTable, panel, chartFrame, tickerLink } from "./table.js";
import { resolve } from "../core/data.js";
import { within, kindLabel } from "../core/calendar.js";

/** A headline number. The form heuristic's answer to a one-bar bar chart. */
function statTile(label, value, detail, tone) {
  return el(
    "div",
    { class: `stat-tile${tone ? ` tone-${tone}` : ""}` },
    el("div", { class: "stat-label" }, label),
    el("div", { class: "stat-value" }, value),
    detail ? el("div", { class: "stat-detail" }, detail) : null,
  );
}

/**
 * The track-record line (analysis/track_record.py): how many picks old enough
 * to judge beat the Nifty 50 since the day they were made. Exits count — the
 * summary says how many — because dropping them is what flattered the old
 * target-based hit rate.
 */
/** A difference of two returns: percentage points, not percent. */
function pts(v) {
  return pct(v).replace("%", " pts");
}

export function trackSummary(record) {
  const s = record?.summary || {};
  const minAge = record?.min_age_days ?? 30;
  if (!record?.decisions?.length) return "";
  if (!s.n) {
    return `No pick is ${minAge} days old yet (${s.too_recent || 0} younger).`;
  }
  const signed = (v) => `${v > 0 ? "+" : ""}${Number(v).toFixed(1)}`;
  return [
    `${s.beat_nifty} of ${s.n}${s.stocks && s.stocks !== s.n ? ` (${s.stocks} stocks)` : ""} beat the Nifty 50`,
    `median ${signed(s.median_vs_nifty_pct)} pts`,
    s.exited ? `${s.exited} since exited, still counted` : "",
    s.with_index ? `${s.beat_index} of ${s.with_index} ahead of their sector index` : "",
    s.index_unmeasured ? `sector index unavailable for ${s.index_unmeasured}` : "",
  ]
    .filter(Boolean)
    .join(" \u00b7 ");
}

const CHANGE_GROUPS = [
  ["watchlist", "Watchlist"],
  ["thesis", "Thesis"],
  ["events", "Company events"],
  ["policy", "New policy"],
  ["warnings", "New or escalated alerts"],
  ["portfolio", "Portfolio limits"],
  ["results", "Results & dates"],
];

/**
 * The non-empty groups of what changed since the last run
 * (analysis/changes.py), in reading order, each with its full count — the
 * payload keeps at most eight items per group, so "12 new" must come from
 * the count rather than the list.
 */
export function changeGroups(changes) {
  if (!changes || changes.first_run) return [];
  return CHANGE_GROUPS.map(([key, label]) => ({
    key,
    label,
    count: changes.counts?.[key] || 0,
    items: changes.items?.[key] || [],
  })).filter((g) => g.count);
}

/** Sectors by policy balance, net tailwind first, sectors with nothing left out. */
export function policyRows(balance, labels = {}) {
  return Object.entries(balance || {})
    .map(([sector, b]) => ({
      sector,
      label: labels[sector]?.label || sector.replace(/_/g, " "),
      tailwind: b.tailwind || 0,
      headwind: b.headwind || 0,
      mixed: b.mixed || 0,
      net: b.net ?? (b.tailwind || 0) - (b.headwind || 0),
    }))
    .filter((r) => r.tailwind || r.headwind || r.mixed)
    .sort((a, c) => c.net - a.net || c.tailwind - a.tailwind);
}

/** The week ahead: results dates, ex-dates and market dates, in date order. */
function comingUpPanel(calendar) {
  if (!calendar) return null;
  const soon = within(calendar, 7);
  return panel(
    "Coming up this week",
    soon.length ? null : "Nothing dated for a holding in the next seven days.",
    soon.length
      ? el(
          "ul",
          { class: "evidence" },
          soon.slice(0, 8).map((e) =>
            el(
              "li",
              {},
              el("strong", {}, new Date(`${e.date}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "2-digit", month: "short" })),
              " ",
              e.ticker ? [tickerLink(e.ticker), " "] : null,
              `${kindLabel(e.kind)}: ${e.title}`,
            ),
          ),
        )
      : null,
    el("p", { class: "section-note" }, el("a", { href: href("calendar") }, soon.length > 8 ? `+ ${soon.length - 8} more, and the rest of the calendar →` : "The calendar and the latest results →")),
  );
}

function changesPanel(changes) {
  if (!changes) return null;
  if (changes.first_run) {
    return panel("Since the last run", "Nothing to compare against yet; this fills in from the next run.");
  }
  const groups = changeGroups(changes);
  if (!groups.length) return panel("Since the last run", "Nothing new since the last run.");
  return panel(
    "Since the last run",
    "Only what is new: everything else on this page is standing state.",
    el(
      "div",
      { class: "changes-grid" },
      groups.map((g) =>
        el(
          "section",
          {},
          el("h4", {}, `${g.label} (${g.count})`),
          el(
            "ul",
            { class: "evidence" },
            g.items.map((i) =>
              el(
                "li",
                {},
                i.ticker ? [tickerLink(i.ticker), " "] : null,
                i.link
                  ? el("a", { href: i.link, target: "_blank", rel: "noopener noreferrer" }, i.text)
                  : i.text,
                i.detail ? el("span", { class: "evidence-meta" }, i.detail) : null,
              ),
            ),
          ),
          g.count > g.items.length
            ? el("p", { class: "section-note" }, `+ ${g.count - g.items.length} more`)
            : null,
        ),
      ),
    ),
  );
}

const BENCHMARK_ORDER = [
  "Nifty 50",
  "Nifty Next 50",
  "Nifty 500",
  "NIFTY Midcap 100",
  "NIFTY Smallcap 100",
];

function _fmtNum(value, digits = 2) {
  const n = num(value);
  if (n === null) return "—";
  return n.toLocaleString("en-IN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function _signedPct(value) {
  const n = num(value);
  if (n === null) return "—";
  return `${n > 0 ? "+" : ""}${n.toFixed(1)}%`;
}

/** Major NSE benchmarks in reading order, skipping malformed entries. */
export function benchmarkRows(marketContext) {
  const benchmarks = marketContext?.benchmarks;
  if (!benchmarks || typeof benchmarks !== "object") return [];
  const rank = (name) => {
    const idx = BENCHMARK_ORDER.indexOf(name);
    return idx === -1 ? BENCHMARK_ORDER.length : idx;
  };
  return Object.entries(benchmarks)
    .map(([name, vals]) => ({
      name,
      close: num(vals?.close),
      change_pct: num(vals?.change_pct),
    }))
    .filter((r) => r.close !== null)
    .sort((a, b) => rank(a.name) - rank(b.name) || a.name.localeCompare(b.name));
}

/** Compact per-index rows from NSE MCP's daily index snapshot. */
export function marketIndexRows(marketContext) {
  const rows = marketContext?.indices;
  if (!Array.isArray(rows)) return [];
  return rows
    .map((r) => ({
      name: String(r?.name || "").trim(),
      close: num(r?.close),
      pct_change: num(r?.pct_change),
      pe: num(r?.pe),
      pb: num(r?.pb),
      div_yield: num(r?.div_yield),
      turnover_cr: num(r?.turnover_cr),
    }))
    .filter((r) => r.name && r.close !== null);
}

/** Four headline stat tiles summarizing NSE MCP market backdrop. */
export function marketContextTiles(marketContext) {
  if (!marketContext || typeof marketContext !== "object") return [];
  const tiles = [];
  const nifty = marketContext.benchmarks?.["Nifty 50"];
  if (nifty && num(nifty.close) !== null) {
    tiles.push({
      label: "Nifty 50",
      value: num(nifty.close).toLocaleString("en-IN", { maximumFractionDigits: 0 }),
      detail: nifty.change_pct !== undefined && nifty.change_pct !== null ? `${_signedPct(nifty.change_pct)} 1D` : "",
      tone: null,
    });
  }
  const val = marketContext.nifty50_valuation;
  if (val?.pe && num(val.pe.current) !== null) {
    const parts = [];
    if (num(val.pe.percentile) !== null) parts.push(`${num(val.pe.percentile).toFixed(1)} pctile (1Y)`);
    if (num(val.pb?.current) !== null) parts.push(`P/B ${num(val.pb.current).toFixed(2)}`);
    if (num(val.div_yield_pct?.current) !== null) parts.push(`DY ${num(val.div_yield_pct.current).toFixed(2)}%`);
    tiles.push({
      label: "Nifty 50 P/E",
      value: num(val.pe.current).toFixed(2),
      detail: parts.join(" \u00b7 "),
      tone: null,
    });
  }
  const vix = marketContext.india_vix;
  if (vix && num(vix.level) !== null) {
    const parts = [];
    if (num(vix.change_1d_pct) !== null) parts.push(`${_signedPct(vix.change_1d_pct)} 1D`);
    if (num(vix.range?.percentile) !== null) parts.push(`${num(vix.range.percentile).toFixed(1)} pctile (1Y)`);
    tiles.push({
      label: "India VIX",
      value: num(vix.level).toFixed(2),
      detail: parts.join(" \u00b7 "),
      tone: null,
    });
  }
  const mb = marketContext.market_breadth;
  const sb = marketContext.stock_breadth;
  if (mb && num(mb.ad_ratio) !== null) {
    const up = num(mb.advances);
    const down = num(mb.declines);
    const parts = [];
    if (up !== null && down !== null) {
      parts.push(`${up.toLocaleString("en-IN")} up \u00b7 ${down.toLocaleString("en-IN")} down`);
    }
    if (sb?.reading) parts.push(sb.reading);
    tiles.push({
      label: "Market breadth",
      value: `A/D ${num(mb.ad_ratio).toFixed(2)}`,
      detail: parts.join(" \u00b7 "),
      tone: null,
    });
  } else if (sb && num(sb.up_pct) !== null) {
    tiles.push({
      label: "Market breadth",
      value: `${num(sb.up_pct).toFixed(1)}% up`,
      detail: sb.reading || "",
      tone: null,
    });
  }
  return tiles;
}

function marketBackdropPanel(marketContext, route) {
  const tiles = marketContextTiles(marketContext);
  const benchmarks = benchmarkRows(marketContext);
  const allIndices = marketIndexRows(marketContext);
  if (!tiles.length && !benchmarks.length && !allIndices.length) return null;

  const total = num(marketContext.indices_total) || allIndices.length;
  return panel(
    "Market backdrop",
    `NSE end-of-day snapshot${marketContext.as_of ? ` as of ${marketContext.as_of}` : ""}: index valuation, volatility, and advance/decline breadth.`,
    tiles.length
      ? el(
          "div",
          { class: "stat-row" },
          tiles.map((t) => statTile(t.label, t.value, t.detail, t.tone)),
        )
      : null,
    benchmarks.length
      ? dataTable(
          benchmarks,
          [
            { key: "name", label: "Benchmark" },
            { key: "close", label: "Close", numeric: true, render: (r) => _fmtNum(r.close) },
            { key: "change_pct", label: "1D %", numeric: true, render: (r) => _signedPct(r.change_pct) },
          ],
          { view: "overview", route, empty: "" },
        )
      : null,
    allIndices.length
      ? el(
          "details",
          { class: "market-indices-details" },
          el("summary", {}, `All ${total} NSE indices (P/E, P/B, turnover)`),
          dataTable(
            allIndices,
            [
              { key: "name", label: "Index" },
              { key: "close", label: "Close", numeric: true, render: (r) => _fmtNum(r.close) },
              { key: "pct_change", label: "1D %", numeric: true, render: (r) => _signedPct(r.pct_change) },
              { key: "pe", label: "P/E", numeric: true, render: (r) => _fmtNum(r.pe) },
              { key: "pb", label: "P/B", numeric: true, render: (r) => _fmtNum(r.pb) },
              { key: "div_yield", label: "Div %", numeric: true, render: (r) => _fmtNum(r.div_yield) },
              { key: "turnover_cr", label: "Turnover", numeric: true, render: (r) => crore(r.turnover_cr) },
            ],
            {
              view: "overview",
              route,
              sortParam: "idx_sort",
              dirParam: "idx_dir",
              empty: "",
            },
          ),
        )
      : null,
    el(
      "p",
      { class: "section-note" },
      "Source: ",
      marketContext.source_url
        ? el(
            "a",
            { href: marketContext.source_url, target: "_blank", rel: "noopener noreferrer" },
            marketContext.source || "NSE MCP",
          )
        : marketContext.source || "NSE MCP",
      " — informational use only, unadjusted EOD prices.",
    ),
  );
}

export async function render(container, { payload, route }) {
  const b = payload?.briefing || {};
  const health = Object.values(b.thesis_health || {});
  const counts = { Broken: 0, Weakening: 0, Intact: 0 };
  for (const h of health) if (h?.status in counts) counts[h.status] += 1;

  const growth = (b.sector_growth || [])
    .map((s) => ({ ...s, _g: num(s.median_ttm_growth_pct) }))
    .filter((s) => s._g !== null)
    .sort((a, b2) => b2._g - a._g);

  const warnings = b.early_warnings || [];
  const policy = policyRows(b.policy_balance, payload?.sectors);
  const record = b.track_record || {};
  const minAge = record.min_age_days ?? 30;
  const judged = (record.decisions || [])
    .filter((r) => typeof r.vs_nifty_pct === "number" && r.days >= minAge)
    .sort((a, c) => c.vs_nifty_pct - a.vs_nifty_pct);

  mount(
    container,
    el(
      "header",
      { class: "view-head" },
      el("h2", { class: "view-title" }, "Overview"),
      el("p", { class: "view-sub" }, `Updated ${payload?.last_updated || "—"}`),
    ),

    el(
      "div",
      { class: "stat-row" },
      statTile("Holdings", String(health.length || "—"), "with a graded thesis"),
      statTile(
        "Thesis broken",
        String(counts.Broken),
        "evidence contradicts the catalyst",
        counts.Broken ? "critical" : null,
      ),
      statTile(
        "Actionable warnings",
        String(warnings.length),
        "new or escalated this run",
        warnings.length ? "serious" : null,
      ),
      statTile(
        "Sectors ranked",
        String(growth.length),
        growth.length ? `fastest ${growth[0].label ?? growth[0].sector ?? ""}` : "",
      ),
    ),

    marketBackdropPanel(b.market_context, route),
    changesPanel(b.changes),
    comingUpPanel(await resolve(b, "event_calendar")),

    policy.length
      ? panel(
          "Policy by sector",
          "Policy measures read in the last 30 days, by which way they cut for each " +
            "sector (\u25b2 tailwind, \u25bc headwind; a proposal counts half). Open a " +
            `sector to see the companies and the measures behind the count. ${LLM_MARK}`,
          dataTable(
            policy,
            [
              {
                key: "label",
                label: "Sector",
                render: (r) =>
                  el(
                    "a",
                    { href: href("companies", { sector: r.sector, sort: r.net < 0 ? "pressure" : "support" }) },
                    r.label,
                  ),
              },
              { key: "tailwind", label: "\u25b2 Tailwind", numeric: true },
              { key: "headwind", label: "\u25bc Headwind", numeric: true },
              { key: "net", label: "Net", numeric: true, render: (r) => `${r.net > 0 ? "+" : ""}${r.net}` },
            ],
            { view: "overview", route, empty: "" },
          ),
        )
      : null,

    panel(
      "Thesis health",
      "Where each holding stands against the catalyst that put it on the " +
        "list. A thesis is Broken only when this cycle's evidence contradicts " +
        "it — not when the price fell.",
      chartFrame("chart-thesis", 90),
    ),

    panel(
      "Sector growth",
      "Median trailing-year revenue growth across the holdings in each " +
        "sector, fastest first. Only holdings whose growth figure was " +
        "readable count toward a median, so a sector standing on one holding " +
        "ranks beside one standing on five — hover for the number behind it.",
      chartFrame("chart-growth", Math.max(220, growth.length * 22)),
    ),

    record.decisions?.length
      ? panel(
          "Track record",
          `${trackSummary(record)}. Each rotation pick from the day it was made ` +
            "to today, against the Nifty 50 over the same days — equal-weighted, " +
            "adjusted closes. Weeks of data, so no Sharpe ratio.",
          judged.length ? chartFrame("chart-track", Math.max(180, judged.length * 18 + 60)) : null,
          dataTable(
            judged,
            [
              { key: "ticker", label: "Pick", render: (r) => tickerLink(r.ticker) },
              { key: "date", label: "Since" },
              { key: "return_pct", label: "Return", render: (r) => pct(r.return_pct) },
              { key: "nifty_pct", label: "Nifty 50", render: (r) => pct(r.nifty_pct) },
              { key: "vs_nifty_pct", label: "vs Nifty", render: (r) => pts(r.vs_nifty_pct) },
              {
                key: "vs_index_pct",
                label: "vs sector index",
                render: (r) =>
                  typeof r.vs_index_pct === "number"
                    ? `${pts(r.vs_index_pct)} (${r.index})`
                    : r.index_unmeasured
                      ? "unavailable"
                      : "\u2014",
              },
              { key: "still_held", label: "Held", render: (r) => (r.still_held ? "yes" : "exited") },
            ],
            {
              focus: route?.focus,
              view: "overview",
              route,
              sortParam: "track_sort",
              dirParam: "track_dir",
              empty: "No pick is old enough to judge yet.",
            },
          ),
        )
      : null,

    panel(
      "Needs attention",
      warnings.length ? null : "Nothing new or escalated this run.",
      dataTable(
        warnings.slice(0, 12),
        [
          { key: "ticker", label: "Stock", render: (r) => tickerLink(r.ticker) },
          { key: "severity", label: "Severity" },
          { key: "signal", label: "Signal" },
        ],
        { focus: route?.focus, empty: "No actionable warnings." },
      ),
      el(
        "a",
        { class: "more-link", href: href("risk") },
        "All risk signals →",
      ),
    ),
  );

  // Charts after mount: the canvases must be in the document to size.
  charts.statusBand(document.getElementById("chart-thesis"), {
    segments: [
      { label: "Broken", value: counts.Broken, status: thesisStatus("Broken") },
      { label: "Weakening", value: counts.Weakening, status: thesisStatus("Weakening") },
      { label: "Intact", value: counts.Intact, status: thesisStatus("Intact") },
    ],
  });

  if (judged.length) {
    charts.rankedBar(document.getElementById("chart-track"), {
      labels: judged.map((r) => r.ticker),
      values: judged.map((r) => Number(r.vs_nifty_pct.toFixed(1))),
      suffix: " pts",
      horizontal: true,
      axisLabel: "Return minus the Nifty 50 since the pick (percentage points)",
    });
  }

  charts.rankedBar(document.getElementById("chart-growth"), {
    labels: growth.map((s) => s.label || String(s.sector || "").replace(/_/g, " ")),
    values: growth.map((s) => Number(s._g.toFixed(1))),
    suffix: "%",
    horizontal: true,
    axisLabel: "Median trailing-year revenue growth (%)",
    // What the median stands on. The payload already flags a thin sector;
    // without this the chart ranks a one-holding median beside a five-holding
    // one and gives the reader no way to tell.
    meta: growth.map((s) => {
      const n = num(s.stock_count);
      if (n === null) return null;
      return `median of ${n} holding${n === 1 ? "" : "s"}${s.low_confidence ? " — thin" : ""}`;
    }),
  });
}

export { pct };
