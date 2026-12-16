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

async function fetchWithProgress(url) {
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
           text: `Downloading market data… ${(got / 1e6).toFixed(1)}${total ? " / " + (total / 1e6).toFixed(1) : ""} MB` });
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

const dataReady = engineReady.then(async () => {
  const buf = await fetchWithProgress("data/eurusd_m1.bin.gz");
  post({ type: "status", key: "data", state: "loading", text: "Preparing 12 years of EURUSD candles…" });
  const info = JSON.parse(runner.load_data(buf));
  post({ type: "status", key: "data", state: "ready", text: `EURUSD ${info.start} → ${info.end}`, info });
});
engineReady.catch(e => post({ type: "status", key: "engine", state: "error", text: "Engine failed to load: " + e }));
dataReady.catch(e => post({ type: "status", key: "data", state: "error", text: "Market data failed to load: " + e }));

self.onmessage = async ({ data }) => {
  const { id, cmd, spec } = data;
  try {
    if (cmd === "check") {
      await engineReady;
      post({ id, ok: true, result: JSON.parse(runner.check(JSON.stringify(spec))) });
    } else if (cmd === "run") {
      await dataReady;
      const progress = (m) => post({ type: "progress", text: String(m) });
      const out = runner.run(JSON.stringify(spec), progress);
      post({ id, ok: true, result: JSON.parse(out) });
    }
  } catch (e) {
    post({ id, ok: false, error: String(e && e.message ? e.message : e).split("\n").slice(-3).join(" ") });
  }
};
