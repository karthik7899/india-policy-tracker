// Pure unit tests for the Phase 3 5-Minute Deal Card view-model.

import { test } from "node:test";
import assert from "node:assert/strict";

import { dealCardData } from "../../src/views/company.js";

test("dealCardData renders unit economics, triad, and stressed OE yield", () => {
  const stock = {
    ticker: "BEL",
    name: "Bharat Electronics",
    screener: {
      market_cap: 200000,
      owner_earnings: 6000,
      roce: 35.0,
      roe: 28.0,
      roce_trend: [24, 29, 35],
      gross_margin_proxy_pct: 47,
      opm_to_gross_margin_pct: 59.6,
      employee_cost_pct: 11,
      debt_to_equity: 0.0,
      current_ratio: 2.2,
    },
    score: {
      zero_gate_status: "pass",
      zero_gate_reasons: [],
      buried_bodies_yield_pct: 2.25,
    },
    underwriting: {
      decision_type: "compounder",
      contract_incentive: "cost_plus_psu",
      integration_depth: "end_to_end_oem",
      triad: { business: 8, management: 7, valuation: 6 },
      revenue_per_employee_lakh: 300.0,
      owner_earnings_per_employee_lakh: 60.0,
      buried_bodies: "Single-customer MoD receivables concentration",
      kill_criteria: "OPM < 20%",
      hard_tech: { bom_bottleneck: "RF modules", cost_down_target_pct: 15 },
    },
  };

  const d = dealCardData(stock, { status: "Intact" });
  assert.equal(d.zeroStatus, "pass");
  assert.equal(d.isCutBait, false);
  assert.equal(d.decisionType, "Compounder");
  assert.equal(d.contractIncentive, "Cost-plus PSU");
  assert.equal(d.integrationDepth, "End-to-end OEM");
  assert.equal(d.triadLabel, "B 8 · M 7 · V 6");
  assert.equal(d.killCriteria, "OPM < 20%");
  assert.equal(d.buriedBodies, "Single-customer MoD receivables concentration");
  assert.equal(d.metrics[0].value, "2.25%");
  assert.match(d.metrics[2].value, /24% → 35%/);
  assert.equal(d.metrics[3].value, "47% gross (60% kept)");
  assert.match(d.metrics[4].value, /300\.0L rev\/emp/);
  assert.equal(d.metrics[5].value, "D/E 0.00 · CR 2.20");
});

test("dealCardData never fabricates missing fields and flags Zero Gate or Broken thesis", () => {
  const lender = {
    ticker: "HDFCBANK",
    screener: { q_opm: null, employee_cost_pct: 10.7 },
    score: { zero_gate_status: "zero_flag", zero_gate_reasons: ["ROCE fell"] },
  };
  const d = dealCardData(lender, { status: "Broken" });
  assert.equal(d.isCutBait, true);
  assert.equal(d.triadLabel, null);
  assert.equal(d.metrics[0].value, "—");
  assert.equal(d.metrics[1].value, "—");
  assert.equal(d.metrics[3].value, "—");
  assert.equal(d.metrics[4].value, "10.7% emp cost");
  assert.equal(d.metrics[5].value, "—");
  assert.deepEqual(d.zeroReasons, ["ROCE fell"]);
});
