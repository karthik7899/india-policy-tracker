// Entry point and client router for the India Policy Tracker dashboard.
// Option 1 (Aladdin 60/40) workstation shell: flat top-bar workspaces, context
// sub-navigation strip, live header Run Health pill, and generation-guarded
// async rendering so rapid tab switches never leave stale views on screen.

import { el, mount, emptyState } from "./core/dom.js";
import { loadPayload } from "./core/data.js";
import * as router from "./core/router.js";
import { destroyAll } from "./charts/charts.js";

import * as overview from "./views/overview.js";
import * as intelligence from "./views/intelligence.js";
import * as companies from "./views/companies.js";
import * as impact from "./views/impact.js";
import * as peers from "./views/peers.js";
import * as portfolio from "./views/portfolio.js";
import * as calendar from "./views/calendar.js";
import * as company from "./views/company.js";
import * as review from "./views/review.js";
import * as ask from "./views/ask.js";
import * as holdings from "./views/holdings.js";
import * as valuation from "./views/valuation.js";
import * as risk from "./views/risk.js";
import * as flow from "./views/flow.js";
import * as network from "./views/network.js";
import * as system from "./views/system.js";
import { restoreFocus } from "./views/filterbar.js";
import { mountSearch } from "./views/searchbox.js";
import { crumbsFor } from "./core/crumbs.js";
import { NAV_GROUPS, groupForView } from "./core/navigation.js";

const VIEWS = {
  intelligence: { label: "Daily Intelligence", module: intelligence },
  overview: { label: "Overview", module: overview },
  impact: { label: "Company Impact", module: impact },
  peers: { label: "Peer Comparisons", module: peers },
  companies: { label: "Companies", module: companies },
  portfolio: { label: "Portfolio", module: portfolio },
  calendar: { label: "Catalyst Timeline", module: calendar },
  review: { label: "Review", module: review },
  ask: { label: "Ask (public)", module: ask },
  holdings: { label: "Holdings", module: holdings },
  valuation: { label: "Valuation", module: valuation },
  risk: { label: "Risk", module: risk },
  flow: { label: "News & Catalysts", module: flow },
  network: { label: "Network", module: network },
  system: { label: "Run health", module: system },

  company: { label: "Company", module: company, hidden: true, under: "companies" },
  today: { label: "Today Desk", module: intelligence, hidden: true, under: "intelligence" },
};

const GROUP_DEFAULT = {
  daily: "intelligence",
  companies: "companies",
  portfolio: "portfolio",
  advanced: "risk",
};

let payload = null;
let renderSeq = 0;

function runHealthBadge(current) {
  const lp = payload?.briefing?.freshness?.live_prices;
  const healthy = !lp?.total || lp.updated >= lp.total * 0.8;
  const label = lp?.total ? `${lp.updated}/${lp.total} priced` : "Run Health";
  return el(
    "a",
    {
      href: router.href("system"),
      class: `health-pill ${healthy ? "health-ok" : "health-warn"}${current === "system" ? " nav-active" : ""}`,
      title: "Pipeline coverage, AI readers, and sidecar status",
    },
    el("span", { class: "health-dot", "aria-hidden": "true" }),
    el("span", {}, label),
  );
}

function nav(activeView, currentGroupView) {
  const activeGroup = groupForView(currentGroupView);
  const subItems = activeGroup.id === "companies"
    ? [{ view: "company", label: "Company Brief" }, ...activeGroup.items]
    : activeGroup.items;

  return el(
    "div",
    { class: "aladdin-nav-shell" },
    el(
      "div",
      { class: "workstation-bar" },
      el(
        "div",
        { class: "workstation-tabs" },
        NAV_GROUPS.map((group) => {
          const isActive = group.id === activeGroup.id;
          const targetView = GROUP_DEFAULT[group.id] || group.items[0]?.view || "intelligence";
          return el(
            "a",
            {
              href: router.href(targetView),
              class: `workstation-tab${isActive ? " is-active" : ""}`,
            },
            group.label,
          );
        }),
      ),
      runHealthBadge(activeView),
    ),
    el(
      "div",
      { class: "workstation-subnav", "aria-label": `${activeGroup.label} views` },
      subItems.map((item) => {
        const isCurrent = item.view === activeView;
        return el(
          "a",
          {
            href: router.href(item.view),
            class: `subnav-pill${isCurrent ? " is-current" : ""}`,
          },
          item.label,
        );
      }),
    ),
  );
}

function renderCrumbs(route) {
  const host = document.getElementById("crumbs");
  if (!host) return;
  const steps = crumbsFor(route, { views: VIEWS, watchlist: payload?.watchlist, labels: payload?.sectors });
  if (!steps.length) {
    mount(host);
    host.hidden = true;
    return;
  }
  host.hidden = false;
  mount(
    host,
    steps.map((step, i) => [
      i ? el("span", { class: "crumb-sep", "aria-hidden": "true" }, "\u203a") : null,
      step.href
        ? el("a", { class: "crumb", href: step.href }, step.text)
        : el("span", { class: "crumb crumb-here" }, step.text),
    ]),
  );
}

async function renderRoute(route) {
  const token = ++renderSeq;
  const navHost = document.getElementById("nav");
  const viewHost = document.getElementById("view");
  const known = VIEWS[route.view] ? route.view : "intelligence";
  const groupView = VIEWS[known].under || known;

  mount(navHost, nav(known, groupView));
  renderCrumbs({ ...route, view: known });
  if (!VIEWS[known].hidden) document.title = `${VIEWS[known].label} · India Policy Tracker`;

  destroyAll();
  mount(viewHost, el("p", { class: "loading" }, "Loading…"));

  try {
    await VIEWS[known].module.render(viewHost, { payload, route });
    if (token !== renderSeq) return;
    restoreFocus();
  } catch (err) {
    if (token !== renderSeq) return;
    console.error(err);
    mount(
      viewHost,
      emptyState(
        "This view could not be displayed.",
        err?.message || "Check the console or inspect Run Health for payload details.",
      ),
    );
  }
}

function updateOfflineBanner() {
  const banner = document.getElementById("offline-banner");
  if (!banner) return;
  const offline = typeof navigator !== "undefined" && navigator.onLine === false;
  if (!offline) {
    banner.hidden = true;
    banner.textContent = "";
    return;
  }
  const stamp = payload?.last_updated ? ` (last updated ${payload.last_updated})` : "";
  banner.textContent = `Offline — showing cached briefing${stamp}.`;
  banner.hidden = false;
}

async function init() {
  const viewHost = document.getElementById("view");
  updateOfflineBanner();
  window.addEventListener("online", updateOfflineBanner);
  window.addEventListener("offline", updateOfflineBanner);
  try {
    payload = await loadPayload();
    updateOfflineBanner();
  } catch (err) {
    console.error(err);
    mount(
      viewHost,
      emptyState(
        "Dashboard data could not be loaded.",
        err?.message || "Ensure dashboard_data.json is built and served over HTTP.",
      ),
    );
    return;
  }
  mountSearch(document.getElementById("search"), payload);
  router.onChange(renderRoute);
  if (!window.location.hash || window.location.hash === "#" || window.location.hash === "#/") {
    router.go("intelligence", {}, { replace: true });
  }
  router.start();
}

init();
