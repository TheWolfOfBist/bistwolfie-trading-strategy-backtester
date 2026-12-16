"""Web app: describe an ICT / SMC / price-action strategy in words, get an honest backtest.

Run locally:  GEMINI_API_KEY=... python app.py      (MOCK_LLM=1 runs without an API key)
"""
from __future__ import annotations

import html
import json
import os
import tempfile
import threading
import time
import queue

import gradio as gr
import pandas as pd

from smc_lab.assistant import GeminiChat, respond
from smc_lab.config import StudyConfig
from smc_lab.report import verdict
from smc_lab.study import run_study

DATA_DIR = os.environ.get("DATA_DIR", "data")
REPORT_DIR = os.path.join(tempfile.gettempdir(), "reports")
MAX_MESSAGES, MAX_RUNS = 40, 6
GITHUB = "https://github.com/TheWolfOfBist/bistwolfie-trading-strategy-backtester"
APP_CFG = StudyConfig(n_random_sims=200, n_bootstrap=5000, n_monte_carlo=3000)

_data, _data_lock = {}, threading.Lock()


def market_data():
    with _data_lock:
        if not _data:
            _data["bars"] = pd.read_parquet(os.path.join(DATA_DIR, "eurusd_5m.parquet"))
            _data["m1"] = pd.read_parquet(os.path.join(DATA_DIR, "eurusd_1m.parquet"))
    return _data["bars"], _data["m1"]


class MockLLM:
    """Offline stand-in for local testing: asks one question, then returns the Silver Bullet spec."""
    def __call__(self, history):
        last = history[-1]["content"].lower()
        if last.startswith("validation errors"):
            last = "test"
        if "test" not in last and len(history) < 3:
            return "Hangi seansta işlem açıyorsun, hedefin kaç R? (MOCK)"
        with open("strategies/silver_bullet.json") as f:
            spec = json.load(f)
        return "Anladım, Silver Bullet kurulumunu şöyle tanımladım:\n```strategy\n" + json.dumps(spec) + "\n```"


LLM = MockLLM() if os.environ.get("MOCK_LLM") else (GeminiChat() if os.environ.get("GEMINI_API_KEY") else None)

INTRO = f"""
# ICT / SMC / Price Action Strategies Backtester
Describe your setup in plain words (Turkish or English). The AI turns it into exact rules, you confirm them,
and a tested engine runs it on **EURUSD 1-minute data from 2015 to today**, then checks whether it beats
**random entries with the same risk** after costs. No sign-up. [How it works & source code]({GITHUB})
"""
EXAMPLES = [
    "Londra seansında Asya low'u süpürülünce, displacement ile yapı kırılırsa OTE'den long giriyorum, hedef önceki günün high'ı.",
    "NY AM'de PDL sweep olup kapanış tekrar üstünde gelirse discount bölgesindeysem long, stop son 6 mumun dibi, 2R.",
    "Silver Bullet: 10-11 arası likidite alınıp MSS olunca ilk FVG'den giriş, 2R hedef.",
    "Bullish structure'da order block'a dokunuşta long, sadece daily bias yönünde.",
]


def _rules_md(rules):
    return "### Rules to be tested\n" + "\n".join(f"- {r}" for r in rules) + \
        "\n\n*Shorts are the mirror image of the long rules unless stated otherwise.*"


def chat(message, history, state):
    message = (message or "").strip()
    if not message:
        return history, gr.update(), gr.update(), gr.update(), state, ""
    history = history + [{"role": "user", "content": message}]
    state = dict(state or {})
    state["n_msg"] = state.get("n_msg", 0) + 1
    if LLM is None:
        history.append({"role": "assistant", "content": "The AI assistant is not configured (missing GEMINI_API_KEY)."})
        return history, gr.update(), gr.update(), gr.update(), state, ""
    if state["n_msg"] > MAX_MESSAGES:
        history.append({"role": "assistant", "content": "Message limit for this session reached. Refresh the page to start over."})
        return history, gr.update(), gr.update(), gr.update(), state, ""
    llm_history = [{"role": m["role"], "content": m["content"] if isinstance(m["content"], str) else str(m["content"])}
                   for m in history]
    try:
        turn = respond(LLM, llm_history)
    except Exception as e:
        history.append({"role": "assistant", "content": f"AI service error, please try again in a minute. ({e})"})
        return history, gr.update(), gr.update(), gr.update(), state, ""
    reply = turn.reply or ("Kuralları sağdaki panelde özetledim. Doğruysa testi başlat." if turn.spec else "…")
    if turn.error:
        reply += "\n\n⚠️ I could not turn this into valid rules yet: " + turn.error
    history.append({"role": "assistant", "content": reply})
    if turn.spec:
        state["spec"] = turn.spec
        return (history, gr.update(value=_rules_md(turn.rules), visible=True),
                gr.update(value=json.dumps(turn.spec, indent=2), visible=True),
                gr.update(interactive=True, value="▶ Run backtest (≈1 min)"), state, "")
    return history, gr.update(), gr.update(), gr.update(), state, ""


def _summary_md(res):
    s, b, mc = res["summary"], res["bootstrap"], res["monte_carlo"]
    kind, text = verdict(res)
    icon = "🟢" if kind == "good" else "🔴"
    oos = res["split_stats"]["out_of_sample"]
    return f"""### {icon} Verdict
{text}

| Metric | Result |
|---|---|
| Trades | {s['trades']:,} |
| Win rate | {s['win_rate']:.1%} |
| Expectancy after costs | **{s['expectancy_r']:+.3f}R** (95% CI {b['ci_low']:+.3f} to {b['ci_high']:+.3f}) |
| vs random entries | {res['random_percentile']:.0f}th percentile (random average {res['random_means'].mean():+.3f}R) |
| Out-of-sample (2021+) | {oos.get('expectancy_r', float('nan')):+.3f}R over {oos.get('trades', 0)} trades |
| Prop challenge pass rate (1% risk) | {mc['prop_pass_prob']:.1%} |
"""


def run_backtest(state):
    state = dict(state or {})
    spec = state.get("spec")
    if not spec:
        yield "Describe a strategy first.", gr.update(), gr.update(), state
        return
    state["n_run"] = state.get("n_run", 0) + 1
    if state["n_run"] > MAX_RUNS:
        yield "Backtest limit for this session reached. Refresh the page to start over.", gr.update(), gr.update(), state
        return
    q, out = queue.Queue(), {}

    def work():
        try:
            bars, m1 = market_data()
            out["res"] = run_study(bars, spec, out_dir=REPORT_DIR, cfg=APP_CFG, m1=m1, progress=q.put)
        except Exception as e:
            out["err"] = str(e)
        q.put(None)

    threading.Thread(target=work, daemon=True).start()
    steps, t0 = [], time.time()
    yield "⏳ Loading 12 years of EURUSD data…", gr.update(value=""), gr.update(visible=False), state
    while True:
        try:
            m = q.get(timeout=1)
        except queue.Empty:
            yield "⏳ " + (steps[-1] if steps else "Working…") + f"  ({time.time() - t0:.0f}s)", gr.update(), gr.update(), state
            continue
        if m is None:
            break
        steps.append(m)
        yield "⏳ " + m, gr.update(), gr.update(), state
    if "err" in out:
        yield f"❌ {out['err']}", gr.update(value=""), gr.update(), state
        return
    res = out["res"]
    with open(res["report_path"], encoding="utf-8") as f:
        doc = f.read()
    frame = (f'<iframe srcdoc="{html.escape(doc, quote=True)}" '
             f'style="width:100%;height:1400px;border:1px solid #e5e7eb;border-radius:12px;background:#fff"></iframe>')
    yield _summary_md(res), gr.update(value=frame), gr.update(value=res["report_path"], visible=True), state


with gr.Blocks(title="ICT / SMC / Price Action Strategies Backtester") as demo:
    state = gr.State({})
    gr.Markdown(INTRO)
    with gr.Row(equal_height=False):
        with gr.Column(scale=5):
            chatbot = gr.Chatbot(height=520, label="Strategy assistant",
                                 placeholder="Tell me your setup: liquidity, confirmation, entry, stop, target, session.")
            box = gr.Textbox(placeholder="e.g. London killzone, PDL sweep, MSS, enter at FVG 50%, 2R", show_label=False,
                             submit_btn=True)
            gr.Examples(EXAMPLES, inputs=box, label="Try an example")
        with gr.Column(scale=4):
            rules = gr.Markdown("### Rules to be tested\n*Your strategy will appear here once it is clear.*")
            with gr.Accordion("Exact specification (JSON)", open=False):
                spec_json = gr.Code(language="json", visible=False)
            run = gr.Button("Describe a strategy first", variant="primary", interactive=False)
            status = gr.Markdown()
            download = gr.File(label="Download the full report (HTML)", interactive=False, visible=False)
    report = gr.HTML()
    gr.Markdown("Results are research, not investment advice. Data: HistData.com EURUSD 1-minute bid quotes; "
                "1 pip cost per trade; stops win ties inside a minute. "
                f"[Methodology and limitations]({GITHUB}#how-a-strategy-is-judged)")

    box.submit(chat, [box, chatbot, state], [chatbot, rules, spec_json, run, state, box], concurrency_limit=4)
    run.click(run_backtest, [state], [status, report, download, state], concurrency_limit=1)

if __name__ == "__main__":
    os.makedirs(REPORT_DIR, exist_ok=True)
    demo.queue(max_size=20).launch(server_name=os.environ.get("HOST", "0.0.0.0"),
                                   server_port=int(os.environ.get("PORT", 7860)),
                                   theme=gr.themes.Default(primary_hue="blue", font=[gr.themes.GoogleFont("Inter"), "system-ui", "sans-serif"]), allowed_paths=[REPORT_DIR])
