import test from "node:test";
import assert from "node:assert/strict";
import { sectorBriefingData } from "../../src/views/companies.js";

test("sectorBriefingData collects all companies, headlines, policy effects, outcomes, and read-throughs", () => {
  const result = sectorBriefingData("pharma_cdmo_apis", {
    sectors: {
      pharma_cdmo_apis: { label: "Pharma, CDMO & MedTech", icon: "💊", desc: "APIs and CDMOs." },
    },
    watchlist: {
      pharma_cdmo_apis: [
        { ticker: "SUNPHARMA", name: "Sun Pharmaceutical Industries" },
        { ticker: "DIVISLAB", name: "Divi's Laboratories" },
      ],
    },
    sectorBlocks: [
      {
        id: "pharma_cdmo_apis",
        news: [
          {
            headline: "Divi's Laboratories expands API plant",
            url: "https://example.com/1",
            source: "Mint",
            date: "2026-12-20",
            policy: { direction: "tailwind" },
            affected_tickers: ["divislab", "DIVISLAB"],
          },
        ],
      },
    ],
    policyImpacts: [
      {
        headline: "Karnataka approves pharma park near DIVISLAB unit",
        state: "Karnataka",
        status: "approved",
        date: "2026-12-20",
        effects: [{ sector: "pharma_cdmo_apis", direction: "tailwind", because: "pharma park" }],
      },
      {
        headline: "Unrelated textile duty",
        effects: [{ sector: "textiles_apparel", direction: "tailwind", because: "textile" }],
      },
    ],
    policyOutcomes: {
      scenarios: [
        {
          headline: "Bulk Drugs PLI tranche 2 draft",
          pipeline_stage: "Draft / Proposed",
          direction: "tailwind",
          government: "Centre",
          sectors: ["pharma_cdmo_apis"],
          possible_outcomes: { upside_path: "Domestic API capex rises" },
          beneficiaries: [{ ticker: "DIVISLAB", hop: "Direct beneficiary", reaction_status: "Unpriced" }],
        },
      ],
    },
    readThroughs: [
      {
        trigger: "China API curb",
        direction: "opportunity",
        sector: "pharma_cdmo_apis",
        chain: ["supply tighter", "Indian APIs gain share"],
        tickers: ["DIVISLAB", "SUNPHARMA"],
      },
    ],
    policyBalance: { pharma_cdmo_apis: { tailwind: 2, headwind: 0, mixed: 0, net: 2 } },
  });

  assert.equal(result.label, "Pharma, CDMO & MedTech");
  assert.deepEqual(result.holdings.map((h) => h.ticker), ["DIVISLAB", "SUNPHARMA"]);
  assert.deepEqual(result.headlines[0].affected_tickers, ["DIVISLAB"]);
  assert.equal(result.policies.length, 1);
  assert.deepEqual(result.policies[0].matched_tickers, ["DIVISLAB"]);
  assert.equal(result.outcomes.length, 1);
  assert.equal(result.outcomes[0].beneficiaries[0].in_sector, true);
  assert.equal(result.readThroughs.length, 1);
  assert.equal(result.balance.tailwind, 2);
});
