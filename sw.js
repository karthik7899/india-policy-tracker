// Zero-build service worker for India Policy Tracker (GitHub Pages PWA).
//
// Strategy:
//   - Static app shell (HTML/CSS/JS/icons/vendor): stale-while-revalidate so
//     repeat launches feel instant while repo updates land automatically
//     without requiring content-hashed filenames.
//   - Navigations: network-first, falling back to cached index.html offline.
//   - Data JSON (dashboard_data.json, data/**, news/**, entity_graph*.json):
//     network-first, updating the data cache on HTTP 200 and falling back to
//     the last cached copy when offline.
//   - Cross-origin requests (api.github.com, news links, etc.): untouched.

const SHELL_CACHE = "ipt-shell-v1";
const DATA_CACHE = "ipt-data-v1";

const SHELL_ASSETS = [
  "./",
  "index.html",
  "styles.css",
  "manifest.webmanifest",
  "vendor/chart.umd.js",
  "icons/icon-192.png",
  "icons/icon-512.png",
  "icons/icon-maskable-192.png",
  "icons/icon-maskable-512.png",
  "icons/apple-touch-icon.png",
  "src/main.js",
  "src/charts/charts.js",
  "src/charts/palette.js",
  "src/core/ask.js",
  "src/core/calendar.js",
  "src/core/catalyst.js",
  "src/core/completeness.js",
  "src/core/crumbs.js",
  "src/core/data.js",
  "src/core/dom.js",
  "src/core/filters.js",
  "src/core/format.js",
  "src/core/navigation.js",
  "src/core/portfolio.js",
  "src/core/research.js",
  "src/core/review.js",
  "src/core/router.js",
  "src/core/search.js",
  "src/core/sparkline.js",
  "src/views/ask.js",
  "src/views/calendar.js",
  "src/views/companies.js",
  "src/views/company.js",
  "src/views/filterbar.js",
  "src/views/flow.js",
  "src/views/holdings.js",
  "src/views/impact.js",
  "src/views/intelligence.js",
  "src/views/network.js",
  "src/views/overview.js",
  "src/views/peers.js",
  "src/views/portfolio.js",
  "src/views/review.js",
  "src/views/risk.js",
  "src/views/searchbox.js",
  "src/views/system.js",
  "src/views/table.js",
  "src/views/valuation.js",
];

const ROOT_DATA_FILES = new Set([
  "dashboard_data.json",
  "entity_graph.json",
  "entity_graph_proposals.json",
]);

function relativePath(url, scope) {
  const base = scope.endsWith("/") ? scope : `${scope}/`;
  if (!url.startsWith(base)) return null;
  return url.slice(base.length).split("?")[0].split("#")[0];
}

function isDataPath(rel) {
  if (!rel) return false;
  if (ROOT_DATA_FILES.has(rel)) return true;
  if ((rel.startsWith("data/") || rel.startsWith("news/")) && rel.endsWith(".json")) {
    return true;
  }
  return false;
}

function isShellPath(rel) {
  if (rel === "" || rel === "index.html") return true;
  return /\.(?:js|mjs|css|png|svg|ico|webmanifest)$/.test(rel);
}

function classifyRequest(request, scope, origin) {
  if (!request || request.method !== "GET") return "ignore";
  const url = request.url || "";
  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    return "ignore";
  }
  if (parsed.origin !== origin) return "ignore";
  const rel = relativePath(parsed.href, scope);
  if (rel === null) return "ignore";
  if (isDataPath(rel)) return "data";
  if (request.mode === "navigate") return "navigate";
  if (isShellPath(rel)) return "shell";
  return "ignore";
}

async function networkFirst(request, cacheName, fallbackKeys) {
  const cache = await caches.open(cacheName);
  try {
    const response = await fetch(request);
    if (response && response.ok && response.status === 200) {
      cache.put(request, response.clone());
    }
    return response;
  } catch (err) {
    const cached = await cache.match(request);
    if (cached) return cached;
    for (const key of fallbackKeys || []) {
      const shellCache = await caches.open(SHELL_CACHE);
      const fallback = await shellCache.match(key);
      if (fallback) return fallback;
    }
    throw err;
  }
}

async function staleWhileRevalidate(request, cacheName) {
  const cache = await caches.open(cacheName);
  const cached = await cache.match(request);
  const networkPromise = fetch(request)
    .then((response) => {
      if (response && response.ok && response.status === 200) {
        cache.put(request, response.clone());
      }
      return response;
    })
    .catch(() => null);

  if (cached) return cached;
  const fresh = await networkPromise;
  if (fresh) return fresh;
  return new Response("Offline", { status: 503, statusText: "Offline" });
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(SHELL_CACHE)
      .then((cache) =>
        Promise.allSettled(SHELL_ASSETS.map((asset) => cache.add(asset))),
      )
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  const keep = new Set([SHELL_CACHE, DATA_CACHE]);
  event.waitUntil(
    caches
      .keys()
      .then((names) =>
        Promise.all(
          names
            .filter((name) => name.startsWith("ipt-") && !keep.has(name))
            .map((name) => caches.delete(name)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const scope = self.registration ? self.registration.scope : self.location.href;
  const kind = classifyRequest(event.request, scope, self.location.origin);
  if (kind === "data") {
    event.respondWith(networkFirst(event.request, DATA_CACHE));
  } else if (kind === "navigate") {
    event.respondWith(
      networkFirst(event.request, SHELL_CACHE, ["index.html", "./"]),
    );
  } else if (kind === "shell") {
    event.respondWith(staleWhileRevalidate(event.request, SHELL_CACHE));
  }
});
