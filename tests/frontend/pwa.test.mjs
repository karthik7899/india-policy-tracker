import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const ROOT = path.resolve(import.meta.dirname, "../..");
const SCOPE = "https://karthik7899.github.io/india-policy-tracker/";
const ORIGIN = "https://karthik7899.github.io";

function loadServiceWorker() {
  const code = fs.readFileSync(path.join(ROOT, "sw.js"), "utf8");
  const listeners = new Map();
  const store = new Map();

  const makeCache = (name) => {
    if (!store.has(name)) store.set(name, new Map());
    const map = store.get(name);
    return {
      async match(req) {
        const key = typeof req === "string" ? req : req.url;
        return map.get(key) || undefined;
      },
      async put(req, res) {
        const key = typeof req === "string" ? req : req.url;
        map.set(key, res);
      },
      async add(url) {
        map.set(url, { ok: true, status: 200, url, clone() { return this; } });
      },
    };
  };

  let fetchImpl = async () => ({
    ok: true,
    status: 200,
    source: "network",
    clone() {
      return { ...this };
    },
  });

  const context = {
    URL,
    Set,
    Map,
    Promise,
    Response: class FakeResponse {
      constructor(body, init = {}) {
        this.body = body;
        this.status = init.status || 200;
        this.statusText = init.statusText || "";
        this.ok = this.status >= 200 && this.status < 300;
      }
    },
    caches: {
      async open(name) {
        return makeCache(name);
      },
      async keys() {
        return Array.from(store.keys());
      },
      async delete(name) {
        return store.delete(name);
      },
    },
    fetch: (req) => fetchImpl(req),
    self: {
      location: { origin: ORIGIN, href: `${SCOPE}sw.js` },
      registration: { scope: SCOPE },
      clients: { claim: async () => {} },
      skipWaiting: async () => {},
      addEventListener(type, fn) {
        listeners.set(type, fn);
      },
    },
  };
  vm.createContext(context);
  vm.runInContext(`${code}\nthis.__exports = { SHELL_ASSETS, classifyRequest, networkFirst, staleWhileRevalidate };`, context);
  return {
    ...context.__exports,
    listeners,
    store,
    setFetch(fn) {
      fetchImpl = fn;
    },
  };
}

function listJsFiles(dir, base = ROOT) {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...listJsFiles(full, base));
    else if (entry.name.endsWith(".js")) out.push(path.relative(base, full).replace(/\\/g, "/"));
  }
  return out;
}

test("manifest.webmanifest is valid and all referenced icons exist", () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(ROOT, "manifest.webmanifest"), "utf8"));
  assert.equal(manifest.name, "India Policy Tracker");
  assert.equal(manifest.display, "standalone");
  assert.equal(manifest.start_url, "./");
  assert.equal(manifest.scope, "./");
  assert.equal(manifest.id, "./");

  const purposes = new Set(manifest.icons.map((i) => `${i.sizes}:${i.purpose}`));
  for (const needed of ["192x192:any", "512x512:any", "192x192:maskable", "512x512:maskable"]) {
    assert.ok(purposes.has(needed), `missing icon ${needed}`);
  }
  for (const icon of manifest.icons) {
    assert.ok(fs.existsSync(path.join(ROOT, icon.src)), `missing file ${icon.src}`);
  }
  for (const sc of manifest.shortcuts || []) {
    assert.ok(sc.url.startsWith("./#/"), `shortcut should be relative hash URL: ${sc.url}`);
    for (const icon of sc.icons || []) {
      assert.ok(fs.existsSync(path.join(ROOT, icon.src)), `missing shortcut icon ${icon.src}`);
    }
  }
});

test("sw.js SHELL_ASSETS exist on disk and include every src/*.js module", () => {
  const { SHELL_ASSETS } = loadServiceWorker();
  for (const asset of SHELL_ASSETS) {
    const target = asset === "./" ? "index.html" : asset;
    assert.ok(fs.existsSync(path.join(ROOT, target)), `missing SHELL_ASSET: ${asset}`);
  }
  const srcFiles = listJsFiles(path.join(ROOT, "src"));
  for (const file of srcFiles) {
    assert.ok(SHELL_ASSETS.includes(file), `src file not pre-cached in sw.js: ${file}`);
  }
});

test("sw.js classifies data, navigate, shell, and ignored requests accurately", () => {
  const { classifyRequest } = loadServiceWorker();
  const req = (url, opts = {}) => ({ url, method: opts.method || "GET", mode: opts.mode || "cors" });

  assert.equal(classifyRequest(req(`${SCOPE}dashboard_data.json`), SCOPE, ORIGIN), "data");
  assert.equal(classifyRequest(req(`${SCOPE}data/peer_competitors.json`), SCOPE, ORIGIN), "data");
  assert.equal(classifyRequest(req(`${SCOPE}news/HAL.json?v=1`), SCOPE, ORIGIN), "data");
  assert.equal(classifyRequest(req(`${SCOPE}entity_graph.json`), SCOPE, ORIGIN), "data");
  assert.equal(classifyRequest(req(`${SCOPE}entity_graph_proposals.json`), SCOPE, ORIGIN), "data");

  assert.equal(classifyRequest(req(`${SCOPE}`, { mode: "navigate" }), SCOPE, ORIGIN), "navigate");
  assert.equal(classifyRequest(req(`${SCOPE}index.html`, { mode: "navigate" }), SCOPE, ORIGIN), "navigate");

  assert.equal(classifyRequest(req(`${SCOPE}styles.css`), SCOPE, ORIGIN), "shell");
  assert.equal(classifyRequest(req(`${SCOPE}src/main.js`), SCOPE, ORIGIN), "shell");
  assert.equal(classifyRequest(req(`${SCOPE}vendor/chart.umd.js`), SCOPE, ORIGIN), "shell");
  assert.equal(classifyRequest(req(`${SCOPE}icons/icon-192.png`), SCOPE, ORIGIN), "shell");
  assert.equal(classifyRequest(req(`${SCOPE}manifest.webmanifest`), SCOPE, ORIGIN), "shell");

  assert.equal(classifyRequest(req("https://api.github.com/repos/x/y/issues"), SCOPE, ORIGIN), "ignore");
  assert.equal(classifyRequest(req(`${ORIGIN}/other-repo/index.html`), SCOPE, ORIGIN), "ignore");
  assert.equal(classifyRequest(req(`${SCOPE}dashboard_data.json`, { method: "POST" }), SCOPE, ORIGIN), "ignore");
});

test("sw.js caches data network-first and serves offline fallback when network fails", async () => {
  const sw = loadServiceWorker();
  const req = { url: `${SCOPE}dashboard_data.json`, method: "GET" };

  sw.setFetch(async () => ({
    ok: true,
    status: 200,
    body: "fresh",
    clone() {
      return { ok: true, status: 200, body: "cached-fresh" };
    },
  }));
  const live = await sw.networkFirst(req, "ipt-data-v1");
  assert.equal(live.body, "fresh");

  sw.setFetch(async () => {
    throw new Error("offline");
  });
  const fallback = await sw.networkFirst(req, "ipt-data-v1");
  assert.equal(fallback.body, "cached-fresh");
});

test("sw.js serves stale shell immediately while revalidating in background", async () => {
  const sw = loadServiceWorker();
  const req = { url: `${SCOPE}styles.css`, method: "GET" };

  const cache = sw.store.get("ipt-shell-v1") || new Map();
  cache.set(req.url, { ok: true, status: 200, body: "old-css" });
  sw.store.set("ipt-shell-v1", cache);

  sw.setFetch(async () => ({
    ok: true,
    status: 200,
    body: "new-css",
    clone() {
      return { ok: true, status: 200, body: "new-css" };
    },
  }));
  const immediate = await sw.staleWhileRevalidate(req, "ipt-shell-v1");
  assert.equal(immediate.body, "old-css");

  await new Promise((r) => setTimeout(r, 10));
  assert.equal(sw.store.get("ipt-shell-v1").get(req.url).body, "new-css");
});

test("sw.js activate removes obsolete ipt-* caches only", async () => {
  const sw = loadServiceWorker();
  sw.store.set("ipt-shell-v0", new Map());
  sw.store.set("ipt-data-v0", new Map());
  sw.store.set("ipt-shell-v1", new Map());
  sw.store.set("other-app-cache", new Map());

  let pending;
  sw.listeners.get("activate")({
    waitUntil(p) {
      pending = p;
    },
  });
  await pending;
  assert.ok(!sw.store.has("ipt-shell-v0"));
  assert.ok(!sw.store.has("ipt-data-v0"));
  assert.ok(sw.store.has("ipt-shell-v1"));
  assert.ok(sw.store.has("other-app-cache"));
});

test("index.html wires manifest, icons, safe-area viewport, offline banner, and SW registration", () => {
  const html = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");
  assert.match(html, /viewport-fit=cover/);
  assert.match(html, /rel="manifest" href="manifest\.webmanifest"/);
  assert.match(html, /rel="apple-touch-icon" href="icons\/apple-touch-icon\.png"/);
  assert.match(html, /name="theme-color"/);
  assert.match(html, /id="offline-banner"/);
  assert.match(html, /serviceWorker\.register\("\.\/sw\.js"\)/);
});
