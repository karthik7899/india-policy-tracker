// Workspace navigation grouped by investor workflow.
// Every existing view route remains intact under #/<view> for deep links and
// email CTAs; Option 1 renders flat top-bar workspaces plus a context sub-bar.

export const NAV_GROUPS = [
  {
    id: "daily",
    label: "Today & Policy",
    items: [
      { view: "intelligence", label: "Today Desk" },
      { view: "overview", label: "Macro Overview" },
      { view: "flow", label: "Policy & Flow" },
      { view: "calendar", label: "Calendar" },
    ],
  },
  {
    id: "companies",
    label: "Companies",
    items: [
      { view: "impact", label: "Impact Queue" },
      { view: "peers", label: "Peers" },
      { view: "companies", label: "Directory" },
      { view: "network", label: "Supply Network" },
    ],
  },
  {
    id: "portfolio",
    label: "Portfolio",
    items: [
      { view: "portfolio", label: "Model Book" },
      { view: "holdings", label: "Holdings" },
      { view: "review", label: "Review" },
    ],
  },
  {
    id: "advanced",
    label: "Risk & Tools",
    items: [
      { view: "valuation", label: "Valuation" },
      { view: "risk", label: "Risk & Thesis" },
      { view: "ask", label: "Ask AI" },
      { view: "system", label: "Run Health" },
    ],
  },
];

export function groupForView(view) {
  return NAV_GROUPS.find((group) => group.items.some((item) => item.view === view)) || NAV_GROUPS[0];
}

export function navigationViews() {
  return NAV_GROUPS.flatMap((group) =>
    group.items.map((item) => ({ ...item, groupId: group.id, groupLabel: group.label })),
  );
}
