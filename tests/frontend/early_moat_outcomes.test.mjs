import { test } from "node:test";
import assert from "node:assert/strict";

import { filterPolicyOutcomes } from "../../src/views/flow.js";
import { buildImpactRows } from "../../src/views/impact.js";

test("filterPolicyOutcomes narrows pipeline scenarios by keyword or ticker", () => {
  const scenarios = [
    {
      pipeline_stage: "Budget Proposal",
      headline: "Centre eyes telecom manufacturing zone",
      beneficiaries: [{ ticker: "DIXON", reaction_status: "Unpriced" }],
    },
    {
      pipeline_stage: "Soft Govt MoU",
      headline: "Telangana 1,050 MW Data Centre MoU",
      beneficiaries: [{ ticker: "POWERINDIA", reaction_status: "Unpriced" }],
    },
  ];
  assert.equal(filterPolicyOutcomes(scenarios, "").length, 2);
  assert.equal(filterPolicyOutcomes(scenarios, "dixon").length, 1);
  assert.equal(filterPolicyOutcomes(scenarios, "telangana")[0].pipeline_stage, "Soft Govt MoU");
});

test("buildImpactRows stays resilient with empty or partial payloads", () => {
  const rows = buildImpactRows({ watchlist: { clean_energy: [{ ticker: "EMMVEE", name: "Emmvee", price: "260" }] }, briefing: {} }, {});
  assert.equal(rows.length, 1);
  assert.equal(rows[0].ticker, "EMMVEE");
});
