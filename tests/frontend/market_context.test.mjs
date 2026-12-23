// Tests for the NSE MCP market backdrop helpers in src/views/overview.js.

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  benchmarkRows,
  marketContextTiles,
  marketIndexRows,
} from "../../src/views/overview.js";

const SAMPLE_CONTEXT = {
  as_of: "2026-12-23",
  source: "NSE MCP (nse-bhavcopy)",
  source_url: "https://www.nseindia.in/nse-mcp",
  benchmarks: {
    "NIFTY Smallcap 100": { close: 19832.5, change_pct: 1.22 },
    "Nifty 50": { close: 25526.0, change_pct: 0.24 },
    "Nifty 500": { close: 23878.25, change_pct: 0.37 },
  },
  india_vix: {
    level: 13.07,
    change_1d_pct: -2.28,
    range: { percentile: 34.1 },
  },
  nifty50_valuation: {
    pe: { current: 20.79, percentile: 54.5 },
    pb: { current: 3.13 },
    div_yield_pct: { current: 1.34 },
  },
  stock_breadth: { up: 1580, down: 1378, reading: "mixed" },
  market_breadth: { advances: 1620, declines: 1410, ad_ratio: 1.15 },
  indices: [
    {
      name: "Nifty 50",
      close: 25526.0,
      pct_change: 0.24,
      pe: 20.79,
      pb: 3.13,
      div_yield: 1.34,
      turnover_cr: 21656.58,
    },
    { name: "", close: 100 },
  ],
};

test("benchmarkRows orders major benchmarks cleanly and skips invalid rows", () => {
  const rows = benchmarkRows({
    benchmarks: {
      ...SAMPLE_CONTEXT.benchmarks,
      "Custom Index": { close: 1234.5, change_pct: -0.5 },
      Broken: { close: null, change_pct: 0.1 },
    },
  });
  assert.deepEqual(
    rows.map((r) => r.name),
    ["Nifty 50", "Nifty 500", "NIFTY Smallcap 100", "Custom Index"],
  );
  assert.equal(rows[0].close, 25526.0);
  assert.deepEqual(benchmarkRows(null), []);
});

test("marketContextTiles summarizes Nifty 50, P/E, VIX, and breadth", () => {
  const tiles = marketContextTiles(SAMPLE_CONTEXT);
  assert.equal(tiles.length, 4);
  assert.equal(tiles[0].label, "Nifty 50");
  assert.equal(tiles[0].value, "25,526");
  assert.equal(tiles[0].detail, "+0.2% 1D");
  assert.equal(tiles[1].label, "Nifty 50 P/E");
  assert.equal(tiles[1].value, "20.79");
  assert.equal(tiles[1].detail, "54.5 pctile (1Y) · P/B 3.13 · DY 1.34%");
  assert.equal(tiles[2].label, "India VIX");
  assert.equal(tiles[2].value, "13.07");
  assert.equal(tiles[2].detail, "-2.3% 1D · 34.1 pctile (1Y)");
  assert.equal(tiles[3].label, "Market breadth");
  assert.equal(tiles[3].value, "A/D 1.15");
  assert.equal(tiles[3].detail, "1,620 up · 1,410 down · mixed");
  assert.deepEqual(marketContextTiles(null), []);
});

test("marketIndexRows returns valid trimmed index rows only", () => {
  const rows = marketIndexRows(SAMPLE_CONTEXT);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].name, "Nifty 50");
  assert.equal(rows[0].turnover_cr, 21656.58);
  assert.deepEqual(marketIndexRows({}), []);
});
