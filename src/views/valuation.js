// Valuation — one view, four lenses.
//
// Absorbs Sector Valuation, Margin of Safety, Buffett Valuation and Scoring
// Engine. They were four tabs asking one question ("what is this worth, and
// against what?"), which meant answering it required visiting four places and
// holding the numbers in your head.
//
// buffett_valuation is 59 KB and now lives in a sidecar, so it is fetched only
// when its lens is opened — most visits never pay for it.

import { el, mount, emptyState } from "../core/dom.js";
import { num, pct, plain } from "../core/format.js";
import { resolve } from "../core/data.js";
import { href } from "../core/router.js";
import * as filters from "../core/filters.js";
import * as charts from "../charts/charts.js";
import { dataTable, panel, chartFrame, tickerLink } from "./table.js";
import { filterBar, filteredEmpty } from "./filterbar.js";

/**
 * Each sector's P/E against the median of all sectors.
 *
 * sector_valuation carries median_pe per sector and no comparison figure, so
 * the baseline is derived here — the cross-sector median, which is the only
 * peer group this payload actually describes. Naming it "vs all sectors"
 * rather than "vs peers" matters: a sector's true industry peer group is a
 * different thing, and claiming this is that would overstate it.
 */
function sectorPremium(rows) {
  const withPE = (rows || [])
    .map((r) => ({ ...r, _pe: num(r.median_pe) }))
    .filter((r) => r._pe !== null && r._pe > 0);
  if (withPE.length < 2) return [];
  const sorted = [...withPE].map((r) => r._pe).sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  const median =
    sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
  return withPE
    .map((r) => ({ ...r, _v: ((r._pe - median) / median) * 100 }))
    .sort((a, c) => c._v - a._v);
}

const LENSES = [
  ["sector", "Sector P/E"],
  ["graham", "Margin of safety"],
  ["buffett", "Owner earnings"],
  ["early_moat", "Early Moat (Low Val)"],
  ["scoring", "Score"],
];

function lensNav(active, route) {
  const { sort, dir, ...base } = (route && route.params) || {};
  return el(
    "nav",
    { class: "lens-nav" },
    LENSES.map(([key, label]) => {
      const nextParams =
        key === "sector"
          ? { ...base, sector: null, thesis: null, band: null, lens: key }
          : { ...base, lens: key };
      return el(
        "a",
        {
          class: `lens${key === active ? " lens-active" : ""}`,
          href: href("valuation", nextParams),
        },
        label,
      );
    }),
  );
}

export async function render(container, { payload, route }) {
  const b = payload?.briefing || {};
  const lens = route?.params?.lens || "sector";
  const params = (route && route.params) || {};
  const active = filters.read(route);
  const anyFilter = filters.activeCount(active) > 0;
  const thesisByTicker = filters.thesisIndex(b);
  const sectors = Object.keys(payload?.watchlist || {})
    .filter((s) => s !== "macro_indicators")
    .sort();

  // Rows in three of the four lenses are per-ticker but carry no sector or
  // screener block, so they are matched as the holdings they name. A row whose
  // ticker is not in the watchlist at all is kept when only a text search is
  // active and dropped by a structural filter, which cannot be evaluated
  // against a holding we do not have.
  const holdings = {};
  for (const [sector, stocks] of Object.entries(payload?.watchlist || {})) {
    if (sector === "macro_indicators" || !Array.isArray(stocks)) continue;
    for (const s of stocks) {
      if (s?.ticker) holdings[String(s.ticker).toUpperCase()] = { ...s, sector };
    }
  }
  const keepRow = (row) => {
    if (!anyFilter) return true;
    const held = holdings[String(row.ticker || "").toUpperCase()];
    if (held) return filters.matchesHolding(held, active, { thesisByTicker });
    const structural = active.sector || active.thesis || active.band;
    if (structural) return false;
    return String(row.ticker || "").toLowerCase().includes(active.q.toLowerCase());
  };

  const head = el(
    "header",
    { class: "view-head" },
    el("h2", { class: "view-title" }, "Valuation"),
    el("p", { class: "view-sub" }, "What it is worth, and against what."),
  );

  // The sector lens has no tickers, so sector, thesis and liquidity cannot
  // apply to it. Showing them anyway offered a control that produced an
  // active filter and a "Clear 1 filter" link while the chart and table stayed
  // exactly as they were — feedback that something happened when nothing did,
  // which is worse than the control being absent.
  const bar = filterBar({
    view: "valuation",
    route,
    filters: active,
    fields: lens === "sector" ? ["q"] : ["q", "sector", "thesis", "band"],
    sectors,
  });

  let body;

  // The sector lens has no tickers, so the holding filters cannot apply to it.
  // Sector and search still can, and narrowing to one sector is left OUT
  // deliberately: the chart's whole content is the comparison between sectors,
  // and a one-bar comparison is not one. The sector filter highlights instead.
  const sectorRows = () => {
    const rows = sectorPremium(b.sector_valuation);
    if (!active.q) return rows;
    const needle = active.q.toLowerCase();
    return rows.filter((r) =>
      String(r.label || r.sector || "").toLowerCase().replace(/_/g, " ").includes(needle),
    );
  };

  if (lens === "sector") {
    const rows = sectorRows();

    body = panel(
      "Sector P/E against the all-sector median",
      "How far each sector\u2019s median P/E sits from the median of all " +
        "sectors. That is the benchmark this payload carries \u2014 not each " +
        "sector\u2019s true industry peer group \u2014 so a sector of expensive " +
        "businesses reads rich against the book, not against its own industry.",
      rows.length ? chartFrame("chart-val", Math.max(220, rows.length * 24)) : null,
      dataTable(
        rows,
        [
          { key: "sector", label: "Sector", render: (r) => r.label || String(r.sector || "").replace(/_/g, " ") },
          { key: "median_pe", label: "Median P/E", numeric: true, render: (r) => plain(r.median_pe, 1) },
          { key: "_v", label: "vs all sectors", numeric: true, render: (r) => pct(r._v) },
          { key: "stock_count", label: "Holdings", numeric: true },
        ],
        {
          view: "valuation",
          route,
          empty: active.q
            ? filteredEmpty("valuation", params, "sectors")
            : "No sector valuation this run.",
        },
      ),
    );
  } else if (lens === "graham") {
    // margin_of_safety carries price and intrinsic value but no margin — it
    // is derived here rather than assumed to exist. A row missing either
    // input gets null, not zero: unknown and "no margin" are different.
    const rows = (b.margin_of_safety || []).filter(keepRow).map((r) => {
      const price = num(r.price);
      const value = num(r.graham_intrinsic_value);
      return {
        ...r,
        _margin: price && value ? ((value - price) / price) * 100 : null,
      };
    });
    body = panel(
      "Margin of safety",
      "Graham intrinsic value against price. A holding is only here when both " +
        "inputs were readable — an unreadable one is absent, not zero.",
      dataTable(
        rows,
        [
          { key: "ticker", label: "Stock", render: (r) => tickerLink(r.ticker) },
          { key: "price", label: "Price", numeric: true },
          { key: "graham_intrinsic_value", label: "Intrinsic", numeric: true, render: (r) => plain(r.graham_intrinsic_value) },
          { key: "_margin", label: "Margin", numeric: true, render: (r) => pct(r._margin) },
          { key: "is_bargain", label: "Bargain", render: (r) => (r.is_bargain ? "yes" : "—") },
        ],
        {
          focus: route?.focus,
          view: "valuation",
          route,
          empty: anyFilter
            ? filteredEmpty("valuation", params, "holdings")
            : "No holding cleared the margin screen.",
        },
      ),
    );
  } else if (lens === "buffett") {
    const loaded = await resolve(b, "buffett_valuation");
    const rows = Array.isArray(loaded) ? loaded.filter(keepRow) : loaded;
    body = panel(
      "Owner earnings",
      "Fetched on demand — this is 59 KB and most visits never open it.",
      Array.isArray(rows)
        ? dataTable(
            rows,
            [
              { key: "ticker", label: "Stock", render: (r) => tickerLink(r.ticker) },
              { key: "owner_earnings", label: "Owner earnings", numeric: true, render: (r) => plain(r.owner_earnings) },
              { key: "moat_status", label: "Moat" },
            ],
            {
              focus: route?.focus,
              view: "valuation",
              route,
              empty: anyFilter
                ? filteredEmpty("valuation", params, "holdings")
                : "No owner-earnings rows.",
            },
          )
        : emptyState("Owner earnings unavailable.", "The sidecar could not be loaded."),
    );
  } else if (lens === "early_moat") {
    const cands = (b.early_moat?.candidates || []).filter(keepRow);
    body = panel(
      "Early Moat · Low Valuation (Pre-Scale Applications)",
      "Holdings trading at sector P/E discounts or near 52-week lows while building durable future moats (capex, R&D, JVs, barriers to entry) before applications fully scale.",
      cands.length
        ? dataTable(
            cands,
            [
              { key: "ticker", label: "Stock", render: (r) => tickerLink(r.ticker) },
              { key: "stage", label: "Stage" },
              {
                key: "pe_discount_pct",
                label: "P/E vs Sector",
                numeric: true,
                render: (r) => (r.pe_discount_pct != null ? `${r.pe_ratio ?? "—"}x (${pct(r.pe_discount_pct)})` : plain(r.pe_ratio, 1)),
              },
              {
                key: "pct_above_low",
                label: "vs 52w Low",
                numeric: true,
                render: (r) => (r.pct_above_low != null ? `+${Number(r.pct_above_low).toFixed(1)}%` : "—"),
              },
              {
                key: "moat_pillars",
                label: "Future Moat Pillars",
                sortable: false,
                render: (r) => (r.moat_pillars || []).slice(0, 3).join("; ") || "—",
              },
              {
                key: "watch_trigger",
                label: "Trigger & Cautions",
                sortable: false,
                render: (r) => {
                  const caut = (r.caution_flags || []).length ? ` · Caution: ${r.caution_flags.join(", ")}` : "";
                  return `${r.watch_trigger || "—"}${caut}`;
                },
              },
            ],
            {
              focus: route?.focus,
              view: "valuation",
              route,
              empty: anyFilter ? filteredEmpty("valuation", params, "holdings") : "No early-moat candidates matched.",
            },
          )
        : el("p", { class: "company-empty" }, anyFilter ? "No early-moat candidates match current filters." : "No low-valuation future-moat candidates qualified this run."),
    );
  } else {
    const scored = [];
    for (const [sector, stocks] of Object.entries(payload?.watchlist || {})) {
      if (sector === "macro_indicators" || !Array.isArray(stocks)) continue;
      for (const s of stocks) if (s?.score) scored.push({ ...s, sector });
    }
    const rows = filters
      .applyHoldings(scored, active, { thesisByTicker })
      .map((s) => ({ ...s, _score: num(s.score.overall_score) }))
      .sort((a, c) => (c._score ?? -99) - (a._score ?? -99));

    body = panel(
      "Score",
      "Never a single opaque total: the reasons and risks that produced it are " +
        "the row, not a tooltip.",
      dataTable(
        rows,
        [
          { key: "ticker", label: "Stock", render: (r) => tickerLink(r.ticker) },
          { key: "_score", label: "Score", numeric: true },
          {
            key: "confidence",
            label: "Data",
            sortValue: (r) => r.score?.confidence,
            render: (r) => r.score?.confidence ?? "—",
          },
          {
            key: "reasons",
            label: "For",
            sortable: false,
            render: (r) => el("span", { class: "cell-good" }, (r.score?.reasons || []).slice(0, 2).join("; ") || "—"),
          },
          {
            key: "risks",
            label: "Against",
            sortable: false,
            render: (r) => el("span", { class: "cell-bad" }, (r.score?.risks || []).slice(0, 2).join("; ") || "—"),
          },
        ],
        {
          focus: route?.focus,
          view: "valuation",
          route,
          empty: anyFilter ? filteredEmpty("valuation", params, "holdings") : "Nothing scored.",
        },
      ),
    );
  }

  mount(container, head, bar, lensNav(lens, route || { params: {} }), body);

  if (lens === "sector") {
    const rows = sectorRows();
    if (rows.length) {
      charts.divergingBar(document.getElementById("chart-val"), {
        labels: rows.map((r) => r.label || String(r.sector || "").replace(/_/g, " ")),
        values: rows.map((r) => Number(r._v.toFixed(1))),
        suffix: "%",
        axisLabel: "Sector median P/E vs all-sector median (%)",
      });
    }
  }
}
