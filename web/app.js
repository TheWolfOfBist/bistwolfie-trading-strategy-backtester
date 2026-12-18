// UI: chat with the strategy assistant, confirm rules, run the in-browser backtest.
const $ = (id) => document.getElementById(id);
const MAX_MESSAGES = 40, MAX_RUNS = 6, MAX_REPAIRS = 2;
const FENCE = /```strategy\s*(\{[\s\S]*?\})\s*```/;
const EXAMPLES = [
  "Londra seansında Asya low'u süpürülünce displacement ile yapı kırılırsa OTE'den long, hedef önceki günün high'ı.",
  "NY AM'de PDL sweep olup kapanış tekrar üstünde gelirse ve discount'taysam long, stop son 6 mumun dibi, 2R.",
  "Silver Bullet: 10-11 arası likidite alınıp MSS olunca ilk FVG'den giriş, 2R hedef.",
  "Bullish structure'da order block'a dokunuşta long, sadece daily bias yönünde, 2R.",
];

const history = [];           // [{role, content}] sent to the AI
let spec = null, rawSpec = null, market = "EURUSD", runs = 0, busy = false;

// ---------------------------------------------------------------- worker
const worker = new Worker("worker.js");
const pending = new Map();
let nextId = 1;
worker.onmessage = ({ data }) => {
  if (data.type === "status") return setStatus(data);
  if (data.type === "progress") return showProgress(data.text);
  const p = pending.get(data.id);
  if (!p) return;
  pending.delete(data.id);
  data.ok ? p.resolve(data.result) : p.reject(new Error(data.error));
};
const call = (cmd, payload) => new Promise((resolve, reject) => {
  const id = nextId++;
  pending.set(id, { resolve, reject });
  worker.postMessage({ id, cmd, ...payload });
});

function setStatus({ key, state, text }) {
  const el = $(key === "engine" ? "st-engine" : "st-data");
  el.className = "chip " + state;
  el.querySelector("span").textContent = text;
}

// ---------------------------------------------------------------- chat
function esc(s) { return s.replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
function inline(s) { return esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>"); }
// Small, safe markdown: headings, bullet lists, paragraphs, bold and code (everything is escaped first).
function md(s) {
  const out = []; let list = false;
  for (const raw of s.split("\n")) {
    const line = raw.trimEnd();
    const h = line.match(/^#{2,4}\s+(.*)/), li = line.match(/^\s*[-*•]\s+(.*)/);
    if (!li && list) { out.push("</ul>"); list = false; }
    if (h) out.push(`<h4>${inline(h[1])}</h4>`);
    else if (li) { if (!list) { out.push("<ul>"); list = true; } out.push(`<li>${inline(li[1])}</li>`); }
    else if (line.trim()) out.push(`<p>${inline(line)}</p>`);
  }
  if (list) out.push("</ul>");
  return out.join("");
}

function addMsg(kind, text, html = false) {
  const d = document.createElement("div");
  d.className = "msg " + kind;
  d.innerHTML = html ? text : md(text);
  $("msgs").appendChild(d);
  $("msgs").scrollTop = $("msgs").scrollHeight;
  return d;
}

async function askAI(messages, mode) {
  const r = await fetch("/api/chat", { method: "POST", headers: { "content-type": "application/json" },
                                       body: JSON.stringify(mode ? { messages, mode } : { messages }) });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `AI request failed (HTTP ${r.status})`);
  return data.text || "";
}

async function respond() {
  let convo = [...history];
  let text = await askAI(convo);
  for (let attempt = 0; attempt <= MAX_REPAIRS; attempt++) {
    const m = text.match(FENCE);
    const prose = text.replace(FENCE, "").trim();
    if (!m) return { prose: text.trim(), raw: text };
    let errors;
    try {
      const parsed = JSON.parse(m[1]);
      if (parsed.market) pickMarket(parsed.market, false);
      const check = await call("check", { spec: { ...parsed, market: parsed.market || market } });
      if (check.ok) return { prose, raw: text, spec: check.spec, rules: check.rules, parsed };
      errors = check.errors;
    } catch (e) {
      errors = ["JSON syntax error: " + e.message];
    }
    if (attempt === MAX_REPAIRS) return { prose, raw: text, error: errors.join("; ") };
    convo = [...convo, { role: "assistant", content: text },
             { role: "user", content: "VALIDATION ERRORS:\n- " + errors.join("\n- ") }];
    text = await askAI(convo);
  }
}

async function send(message) {
  if (busy || !message.trim()) return;
  if (history.length >= MAX_MESSAGES) { addMsg("err", "Message limit reached. Refresh the page to start over."); return; }
  busy = true; $("send").disabled = true;
  addMsg("user", message);
  history.push({ role: "user", content: message });
  const typing = document.createElement("div");
  typing.className = "typing"; typing.textContent = "Assistant is thinking…";
  $("msgs").appendChild(typing);
  try {
    const t = await respond();
    typing.remove();
    history.push({ role: "assistant", content: t.raw });
    if (t.prose) addMsg("bot", t.prose);
    if (t.spec) {
      setSpec(t.spec, t.rules, t.parsed);
      addMsg("note", "Your rules are on the right. If they match your idea, press Run backtest. If not, tell me what to change.");
    }
    if (t.error) addMsg("err", "I could not turn this into valid rules yet: " + t.error);
  } catch (e) {
    typing.remove();
    history.pop();
    addMsg("err", e.message);
  } finally {
    busy = false; $("send").disabled = false;
  }
}

function setSpec(s, rules, raw) {
  spec = s;
  if (raw) rawSpec = raw;
  pickMarket(s.market, false);
  $("rules").className = "rules";
  $("rules").innerHTML = "<ul>" + rules.map(r => `<li>${esc(r)}</li>`).join("") + "</ul>" +
    (s.direction === "both" ? '<div class="mirror">Shorts are the mirror image of the long rules.</div>' : "");
  $("json").textContent = JSON.stringify(s, null, 2);
  $("json-box").hidden = false;
  $("run").disabled = false;
  $("run").textContent = "Run backtest";
}

// ---------------------------------------------------------------- backtest
// ---------------------------------------------------------------- live terminal while the engine works
let termT0 = 0;
function termStart(title) {
  termT0 = performance.now();
  const p = $("progress");
  p.hidden = false; p.className = "term running";
  p.innerHTML = `<div class="term-head"><span>${esc(title)}</span><span class="term-clock">0.0s</span></div>
    <ol class="term-log" aria-live="polite"></ol><svg class="term-eq" viewBox="0 0 300 64" preserveAspectRatio="none" hidden>
    <line x1="0" x2="300" class="zero"/><polyline class="eq"/></svg>`;
  clearInterval(termStart.timer);
  termStart.timer = setInterval(() => {
    const c = p.querySelector(".term-clock");
    if (c) c.textContent = ((performance.now() - termT0) / 1000).toFixed(1) + "s";
  }, 100);
}
function termLine(text, kind = "") {
  const log = $("progress").querySelector(".term-log");
  if (!log) return;
  const prev = log.lastElementChild;
  if (prev) prev.classList.add("done");
  const li = document.createElement("li");
  li.className = kind;
  li.innerHTML = `<time>${((performance.now() - termT0) / 1000).toFixed(1).padStart(5, " ")}</time><span></span>`;
  log.appendChild(li);
  const span = li.querySelector("span");
  let i = 0;
  const type = () => { span.textContent = text.slice(0, i += 3); if (i < text.length) requestAnimationFrame(type); };
  matchMedia("(prefers-reduced-motion: reduce)").matches ? (span.textContent = text) : type();
  while (log.children.length > 14) log.firstElementChild.remove();
}
function termEquity(points) {
  const svg = $("progress").querySelector(".term-eq");
  if (!svg || points.length < 2) return;
  svg.hidden = false;
  const lo = Math.min(0, ...points), hi = Math.max(0, ...points), span = hi - lo || 1;
  const y = v => 60 - 56 * (v - lo) / span;
  svg.querySelector(".zero").setAttribute("y1", y(0)); svg.querySelector(".zero").setAttribute("y2", y(0));
  const pts = points.map((v, i) => `${(300 * i / (points.length - 1)).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const pl = svg.querySelector(".eq");
  pl.setAttribute("points", pts);
  pl.classList.toggle("neg", points[points.length - 1] < 0);
  const len = pl.getTotalLength ? pl.getTotalLength() : 1000;
  pl.style.strokeDasharray = len; pl.style.strokeDashoffset = len;
  requestAnimationFrame(() => { pl.style.transition = "stroke-dashoffset 1.6s ease-out"; pl.style.strokeDashoffset = 0; });
}
function termEnd(text, ok) {
  clearInterval(termStart.timer);
  const p = $("progress");
  p.classList.remove("running");
  termLine(text, ok ? "ok" : "bad");
  p.querySelector(".term-log").lastElementChild.classList.add("done");
}
function showProgress(text) {
  if (text.startsWith("EQUITY ")) { try { termEquity(JSON.parse(text.slice(7))); } catch {} return; }
  if (!$("progress").classList.contains("term")) termStart("engine");
  termLine(text.replace(/^\[[^\]]*\]\s*/, ""));
}

const pct = (x) => (100 * x).toFixed(1) + "%";
const ord = (n) => { const v = Math.round(n), t = v % 100; return v + ((t > 10 && t < 14) ? "th" : ({ 1: "st", 2: "nd", 3: "rd" }[v % 10] || "th")); };
const R = (x) => (x >= 0 ? "+" : "") + x.toFixed(3) + "R";

async function runBacktest() {
  if (!spec) return;
  if (runs >= MAX_RUNS) { addMsg("err", "Backtest limit reached for this session. Refresh the page to start over."); return; }
  runs++;
  $("run").disabled = true; $("run").textContent = "Running…";
  $("result").innerHTML = ""; $("report-wrap").hidden = true;
  termStart(`backtest · ${spec.market} · ${spec.timeframe}`);
  termLine(`loading the Python engine and ${spec.market} 1-minute data`);
  const t0 = performance.now();
  try {
    const r = await call("run", { spec });
    if (r.error === "too_few_trades") { tooStrict(r); return; }
    const s = r.summary, b = r.bootstrap, oos = r.oos || {};
    termEnd(`done in ${((performance.now() - t0) / 1000).toFixed(0)} s: ${s.trades} trades, ${R(s.expectancy_r)} per trade`, true);
    $("result").innerHTML = `
      <div class="verdict ${r.verdict}">
        <h3>${r.verdict === "good" ? "Edge detected" : "No reliable edge"}</h3>
        <p>${esc(r.verdict_text)}</p>
      </div>
      <div class="big"><b class="${s.expectancy_r < 0 ? "neg" : ""}">${R(s.expectancy_r)}</b><span>average result per trade, after costs</span></div>
      <div class="kpis">
        <div class="kpi"><div class="k">Trades</div><div class="v">${s.trades.toLocaleString()}</div></div>
        <div class="kpi"><div class="k">Win rate</div><div class="v">${pct(s.win_rate)}</div></div>
        <div class="kpi"><div class="k">95% confidence range</div><div class="v">${R(b.ci_low)} to ${R(b.ci_high)}</div></div>
        <div class="kpi"><div class="k">Against random entries</div><div class="v">${ord(r.random_percentile)} percentile</div></div>
        <div class="kpi"><div class="k">2021 onwards (out-of-sample)</div><div class="v">${oos.trades ? R(oos.expectancy_r) : "–"}</div></div>
        <div class="kpi"><div class="k">Profit factor</div><div class="v">${s.profit_factor === null ? "∞" : s.profit_factor.toFixed(2)}</div></div>
        <div class="kpi"><div class="k">Prop challenge pass rate</div><div class="v">${pct(r.prop_pass)}</div></div>
        <div class="kpi"><div class="k">Worst drawdown</div><div class="v">${s.max_drawdown_r.toFixed(1)}R</div></div>
      </div>`;
    $("result").insertAdjacentHTML("beforeend", '<section class="review" id="review" aria-live="polite"></section>');
    reviewResult(r.facts);
    $("report").srcdoc = r.report_html;
    const url = URL.createObjectURL(new Blob([r.report_html], { type: "text/html" }));
    $("download").href = url; $("download").download = r.report_name;
    $("report-wrap").hidden = false;
  } catch (e) {
    termEnd("stopped: " + e.message, false);
  } finally {
    $("run").disabled = false; $("run").textContent = "Run again";
  }
}

// ---------------------------------------------------------------- rules that almost never trigger
function tooStrict(r) {
  const nt = `${r.trades} trade${r.trades === 1 ? "" : "s"}`;
  termEnd(`only ${nt} in the whole period: too few to judge`, false);
  const log = $("progress").querySelector(".term-log");
  for (const line of r.funnel.split("\n")) {
    const li = document.createElement("li"); li.className = "done funnel";
    li.innerHTML = `<time></time><span>${esc(line)}</span>`;
    log.appendChild(li);
  }
  const d = addMsg("note", `These rules produced only ${nt} in the whole period. The terminal on the right shows ` +
    `where setups were lost, step by step: the biggest drop is the rule to loosen.`);
  const b = document.createElement("button");
  b.type = "button"; b.className = "btn-ask"; b.textContent = "Ask the AI to loosen the strictest rule";
  b.onclick = () => {
    b.disabled = true;
    send((userLanguage() === "tr" ? "Bu kurallar çok az işlem üretti. Kurulumların elendiği yerler:\n" :
          "These rules produced too few trades. Where setups were lost:\n") + r.funnel +
         (userLanguage() === "tr" ? "\nEn çok eleyen kuralı gevşet, gerisini aynı bırak." : "\nLoosen the rule that removes the most, keep the rest."));
  };
  d.appendChild(b);
}

// ---------------------------------------------------------------- AI review of a finished backtest
function userLanguage() {
  const said = history.filter(m => m.role === "user").map(m => m.content).join(" ");
  if (/[çğıöşüÇĞİÖŞÜ]|\b(ve|bir|ile|için|gir|sonra)\b/.test(said)) return "tr";
  if (said.trim()) return "en";
  return (navigator.language || "").toLowerCase().startsWith("tr") ? "tr" : "en";
}

async function reviewResult(facts) {
  const box = $("review");
  if (!box) return;
  box.innerHTML = '<p class="review-wait">AI is reading the report…</p>';
  try {
    const text = await askAI([{ role: "user", content: JSON.stringify({ language: userLanguage(), facts }) }], "review");
    const m = text.match(FENCE);
    box.innerHTML = `<h3>AI review</h3><div class="review-body">${md(text.replace(FENCE, "").trim())}</div>`;
    if (m) {
      let idea;
      try { idea = JSON.parse(m[1]); } catch { return; }
      const b = document.createElement("button");
      b.type = "button"; b.className = "btn btn-idea"; b.textContent = "Test this idea";
      b.onclick = async () => {
        const c = await call("check", { spec: { ...idea, market: idea.market || market } });
        if (!c.ok) { addMsg("err", "The suggested rules need a fix first: " + c.errors.join("; ")); return; }
        setSpec(c.spec, c.rules, idea);
        history.push({ role: "assistant", content: "Suggested improvement:\n```strategy\n" + JSON.stringify(c.spec) + "\n```" });
        addMsg("note", `Loaded the AI's idea "${c.spec.name}". Remember: it is a new hypothesis, judge it mainly on the out-of-sample number.`);
        $("rules").scrollIntoView({ behavior: "smooth", block: "start" });
      };
      box.appendChild(b);
    }
  } catch (e) {
    box.innerHTML = `<p class="review-wait">AI review unavailable: ${esc(e.message)}</p>`;
  }
}

// ---------------------------------------------------------------- markets
let MARKETS = [];
function pickMarket(sym, recheck = true) {
  const m = MARKETS.find(x => x.symbol === String(sym).toUpperCase()) ? String(sym).toUpperCase() : null;
  if (!m) return;
  const changed = m !== market;
  market = m;
  for (const b of $("markets").children) b.setAttribute("aria-checked", String(b.dataset.symbol === market));
  if (changed) call("load", { market }).catch(() => {});   // start downloading this market's data now
  if (changed && recheck && rawSpec) {
    // Costs and stop-size limits follow the market, so drop the old market's values before re-checking.
    const { costs, risk_limits, ...rest } = rawSpec;
    rawSpec = { ...rest, market };
    call("check", { spec: rawSpec }).then(c => {
      if (c.ok) { setSpec(c.spec, c.rules); addMsg("note", `Switched to ${market}. Costs and stop-size limits now use ${market} defaults.`); }
      else addMsg("err", `These rules don't work on ${market}: ` + c.errors.join("; "));
    });
  }
}
call("markets", {}).then(list => {
  MARKETS = list;
  for (const m of list) {
    const b = document.createElement("button");
    b.type = "button"; b.dataset.symbol = m.symbol; b.setAttribute("role", "radio");
    b.setAttribute("aria-checked", String(m.symbol === market));
    b.innerHTML = `<b>${esc(m.symbol)}</b><span>${esc(m.title)}</span>`;
    b.setAttribute("aria-label", `${m.symbol}, ${m.title}`);
    b.title = `1 ${m.unit.replace(/s\b.*/, "")} = ${m.pip} · ${m.mb} MB of 1-minute data`;
    b.onclick = () => { if (!busy) pickMarket(m.symbol); };
    $("markets").appendChild(b);
  }
}).catch(() => {});

// ---------------------------------------------------------------- wiring
for (const ex of EXAMPLES) {
  const b = document.createElement("button");
  b.type = "button"; b.textContent = ex; b.title = ex;
  b.onclick = () => { $("input").value = ex; $("input").focus(); };
  $("examples").appendChild(b);
}
$("composer").onsubmit = (e) => { e.preventDefault(); const v = $("input").value; $("input").value = ""; send(v); };
$("input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("composer").requestSubmit(); }
});
$("run").onclick = runBacktest;

// Ready-made strategies: test the engine without the AI (also works when the AI quota is exhausted)
fetch("strategies/index.json").then(r => r.json()).then(list => {
  for (const s of list) {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = s.name;
    b.onclick = async () => {
      b.disabled = true;
      try {
        const check = await call("check", { spec: { ...s.spec, market } });
        if (check.ok) {
          setSpec(check.spec, check.rules, s.spec);
          addMsg("note", `Loaded "${s.name}". Check the rules on the right and press Run backtest, or ask me to change something.`);
          history.push({ role: "user", content: "I loaded this ready-made strategy:\n```strategy\n" + JSON.stringify(check.spec) + "\n```" });
          history.push({ role: "assistant", content: "Got it. Tell me if you want to change anything." });
        }
      } finally { b.disabled = false; }
    };
    $("presets").appendChild(b);
  }
}).catch(() => {});
