// Runs the Python backtest engine inside the browser (Pyodide) so the UI never freezes.
importScripts("https://cdn.jsdelivr.net/pyodide/v0.29.3/full/pyodide.js");

let py, runner;
const post = (m) => self.postMessage(m);

const engineReady = (async () => {
  post({ type: "status", key: "engine", state: "loading", text: "Loading Python engine…" });
  py = await loadPyodide();
  await py.loadPackage(["numpy", "pandas", "micropip"]);
  await py.pyimport("micropip").install(["plotly", "tzdata"]);
  const files = await (await fetch("py/manifest.json", { cache: "no-cache" })).json();
  py.FS.mkdirTree("/home/pyodide/smc_lab");
  for (const f of files) {
    py.FS.writeFile("/home/pyodide/" + f, await (await fetch("py/" + f, { cache: "no-cache" })).text());
  }
  py.runPython("import sys; sys.path.insert(0, '/home/pyodide')");
  runner = py.pyimport("smc_lab.web_runner");
  post({ type: "status", key: "engine", state: "ready", text: "Engine ready" });
})();

async function fetchWithProgress(url, label = "market") {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`could not download ${url} (HTTP ${r.status})`);
  const total = +r.headers.get("content-length") || 0;
  const reader = r.body.getReader();
  const chunks = [];
  let got = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    got += value.length;
    post({ type: "status", key: "data", state: "loading",
           text: `Downloading ${label} data… ${(got / 1e6).toFixed(1)}${total ? " / " + (total / 1e6).toFixed(1) : ""} MB` });
  }
  const buf = new Uint8Array(got);
  let o = 0;
  for (const c of chunks) { buf.set(c, o); o += c.length; }
  if (buf[0] === 0x1f && buf[1] === 0x8b) {   // gzip: decompress natively
    const s = new Blob([buf]).stream().pipeThrough(new DecompressionStream("gzip"));
    return new Uint8Array(await new Response(s).arrayBuffer());
  }
  return buf;
}

// One data file per market, downloaded the first time that market is needed.
const marketsReady = fetch("data/markets.json", { cache: "no-cache" }).then(r => r.json());
// Only one market is kept in memory; switching markets reloads (the browser cache makes repeats fast).
const loading = new Map();
function ensureMarket(symbol) {
  symbol = symbol || "EURUSD";
  if (!loading.has(symbol)) {
    loading.clear();
    const p = (async () => {
      const m = (await marketsReady).find(x => x.symbol === symbol);
      if (!m) throw new Error(`no data for ${symbol}`);
      await engineReady;
      const buf = await fetchWithProgress(m.file, symbol);
      post({ type: "status", key: "data", state: "loading", text: `Preparing ${symbol} candles…` });
      const info = JSON.parse(runner.load_data(buf, symbol));
      post({ type: "status", key: "data", state: "ready", text: `${symbol} ${info.start} → ${info.end}`, info });
      return info;
    })();
    p.catch(e => { loading.delete(symbol); post({ type: "status", key: "data", state: "error", text: `${symbol} data failed to load: ` + e }); });
    loading.set(symbol, p);
  }
  return loading.get(symbol);
}
engineReady.catch(e => post({ type: "status", key: "engine", state: "error", text: "Engine failed to load: " + e }));
ensureMarket("EURUSD").catch(() => {});

self.onmessage = async ({ data }) => {
  const { id, cmd, spec, market } = data;
  try {
    if (cmd === "check") {
      await engineReady;
      post({ id, ok: true, result: JSON.parse(runner.check(JSON.stringify(spec))) });
    } else if (cmd === "load") {
      post({ id, ok: true, result: await ensureMarket(market) });
    } else if (cmd === "markets") {
      post({ id, ok: true, result: await marketsReady });
    } else if (cmd === "run") {
      await ensureMarket(spec.market);
      const progress = (m) => post({ type: "progress", text: String(m) });
      const out = runner.run(JSON.stringify(spec), progress);
      post({ id, ok: true, result: JSON.parse(out) });
    }
  } catch (e) {
    post({ id, ok: false, error: String(e && e.message ? e.message : e).split("\n").slice(-3).join(" ") });
  }
};
