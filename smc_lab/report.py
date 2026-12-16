"""Self-contained HTML research report (Plotly charts)."""
from __future__ import annotations


import html
import json

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from . import instruments

INK, MUTED, ACCENT, GOOD, BAD, GRID = "#000000", "#5c6157", "#2f7d1f", "#3a9d23", "#c2362b", "#e1e6dc"


def _fig_html(fig, first=False):
    fig.update_layout(template="plotly_white", font=dict(family="Instrument Sans, Inter, system-ui, sans-serif", color=INK, size=13),
                      margin=dict(l=50, r=20, t=40, b=40), height=380, legend=dict(orientation="h", y=1.08))
    return fig.to_html(full_html=False, include_plotlyjs="cdn" if first else False,
                       config={"displayModeBar": False})


def _pct(x):
    return f"{x * 100:.1f}%"


def _r(x):
    return f"{x:+.3f} R"


def verdict(res) -> tuple[str, str]:
    s, b = res["summary"], res["bootstrap"]
    beats_random = s["expectancy_r"] > res["random_p95"]
    sig = b["p_value"] < 0.05
    oos_ok = res["best_params"] is not None and res["best_params"]["oos_expectancy"] > 0
    if sig and beats_random and oos_ok:
        return "good", ("The setup shows a statistically significant positive expectancy after costs, beats 95% "
                        "of random-timing simulations, and the parameter set chosen in-sample stayed profitable "
                        "out-of-sample. This is evidence of an edge (not proof): next step is live paper trading.")
    reasons = []
    if not sig:
        reasons.append(f"expectancy is not significantly above zero (p = {b['p_value']:.3f})")
    if not beats_random:
        reasons.append("it does not beat the 95th percentile of random-timing entries with identical risk")
    if not oos_ok:
        reasons.append("the best in-sample parameters did not hold up out-of-sample")
    return "bad", ("No reliable edge detected under these rules: " + "; ".join(reasons) +
                   ". This is a valid research result: it shows the rules as coded do not beat chance after costs.")


def build_report(res: dict, bars: pd.DataFrame, path: str):
    t = res["trades"]
    s, b = res["summary"], res["bootstrap"]
    cost = res["spec"]["costs"]["cost_pips"]
    inst = instruments.get(res["spec"]["market"])
    unit = "points" if inst.unit == "points" else "pips"
    split = pd.Timestamp(res["in_sample_end"], tz=bars.index.tz)
    sections = []

    # 1. equity curve
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=t["fill_time"], y=t["r"].cumsum(), mode="lines", name="Strategy (cumulative R)",
                             line=dict(color=ACCENT, width=2)))
    fig.add_vrect(x0=split, x1=t["fill_time"].max(), fillcolor="#f3f4f6", line_width=0, layer="below",
                  annotation_text="out-of-sample", annotation_position="top left")
    fig.add_hline(y=0, line=dict(color=MUTED, dash="dot"))
    fig.update_layout(title="Equity curve after costs (R-multiples)", yaxis_title="Cumulative R")
    sections.append(("Equity curve", _fig_html(fig, first=True),
                     "Every trade is measured in R (1R = the amount risked). Costs are already deducted."))

    # 2. random baseline
    rb = res["random_means"]
    fig = go.Figure(go.Histogram(x=rb, nbinsx=40, marker_color="#c9cdc5", name="Random-timing expectancy"))
    fig.add_vline(x=s["expectancy_r"], line=dict(color=ACCENT, width=3),
                  annotation_text=f"SMC setup {s['expectancy_r']:+.3f}R", annotation_position="top")
    fig.add_vline(x=res["random_p95"], line=dict(color=MUTED, dash="dash"),
                  annotation_text="95th pct", annotation_position="bottom right")
    fig.update_layout(title=f"Does the setup beat random timing? (percentile: {res['random_percentile']:.0f})",
                      xaxis_title="Average R per trade", yaxis_title="Simulations", showlegend=False)
    sections.append(("Strategy vs. random entries", _fig_html(fig),
                     f"{len(rb)} simulations keep the same number of trades, session, side mix, stop size, "
                     "reward:risk and costs, but enter at random times. If the entry logic matters, the blue line "
                     "should sit far to the right of the grey distribution."))

    # 3. in-sample vs out-of-sample + robustness grid
    g = res["grid"].copy()
    ss = res["split_stats"]
    split_txt = (f"As specified: in-sample {ss['in_sample'].get('expectancy_r', float('nan')):+.3f}R "
                 f"({ss['in_sample'].get('trades', 0)} trades) vs out-of-sample "
                 f"{ss['out_of_sample'].get('expectancy_r', float('nan')):+.3f}R ({ss['out_of_sample'].get('trades', 0)} trades). ")
    grid_html = ""
    if len(g):
        keys = res["grid_keys"]
        lab = g[keys].astype(str).apply(lambda r: " · ".join(f"{k.split('.')[-1]}={v}" for k, v in r.items()), axis=1)
        fig = go.Figure()
        fig.add_trace(go.Bar(x=lab, y=g["is_expectancy"], name="In-sample", marker_color="#c9cdc5"))
        fig.add_trace(go.Bar(x=lab, y=g["oos_expectancy"], name="Out-of-sample", marker_color=ACCENT))
        fig.add_hline(y=0, line=dict(color=MUTED, dash="dot"))
        fig.update_layout(title="Nearby parameter variations: in-sample vs out-of-sample expectancy (R)",
                          barmode="group", xaxis_tickangle=-35, height=460)
        grid_html = _fig_html(fig)
    bp = res["best_params"]
    bp_txt = ("Best in-sample variation: " + ", ".join(f"{k.split('.')[-1]}={bp[k]}" for k in res["grid_keys"]) +
              f" → in-sample {bp['is_expectancy']:+.3f}R ({int(bp['is_trades'])} trades), "
              f"out-of-sample {bp['oos_expectancy']:+.3f}R ({int(bp['oos_trades'])} trades).") if bp else ""
    sections.append(("Overfitting check", grid_html or "<p>No variations to test.</p>",
                     f"Data up to {res['in_sample_end']} is in-sample. " + split_txt +
                     "A real edge survives nearby parameter changes and holds up out-of-sample; curve-fitted noise does not. " + bp_txt))

    # 4. yearly + breakdown
    t2 = t.assign(year=t["fill_time"].dt.year)
    yr = t2.groupby("year")["r"].agg(["sum", "mean", "count"])
    fig = go.Figure(go.Bar(x=yr.index.astype(str), y=yr["sum"],
                           marker_color=[GOOD if v > 0 else BAD for v in yr["sum"]],
                           text=[f"{n} tr" for n in yr["count"]], textposition="outside"))
    fig.update_layout(title="Net R by year", yaxis_title="R")
    br = t.groupby(["killzone", "side"])["r"].agg(trades="count", expectancy="mean",
                                                   win_rate=lambda x: (x > 0).mean()).reset_index()
    br_html = _table(br, {"expectancy": _r, "win_rate": _pct})
    sections.append(("Stability over time", _fig_html(fig) + "<h3>By session and side</h3>" + br_html,
                     "An edge that only exists in one or two years is usually a regime, not a rule."))

    # 5. prop-firm monte carlo
    mc = res["monte_carlo"]
    fig = make_subplots(rows=1, cols=2, subplot_titles=(f"100 simulated years at {res['prop']['risk']}% risk/trade (% of account)",
                                                        "Worst drawdown within one year (%)"))
    for path_ in mc["equity_samples"]:
        fig.add_trace(go.Scatter(y=path_, mode="lines", line=dict(width=1, color="rgba(47,125,31,0.2)"),
                                 showlegend=False), row=1, col=1)
    fig.add_hline(y=res["prop"]["target"], line=dict(color=GOOD, dash="dash"), row=1, col=1)
    fig.add_hline(y=-res["prop"]["max_loss"], line=dict(color=BAD, dash="dash"), row=1, col=1)
    fig.add_trace(go.Histogram(x=mc["max_dd_samples"], nbinsx=50, marker_color="#9fe870", showlegend=False),
                  row=1, col=2)
    sections.append(("Prop-firm reality check", _fig_html(fig),
                     f"Trades are resampled into {len(mc['max_dd_samples']):,} simulated years of ~{res['prop']['horizon']} trades. "
                     f"Probability of reaching +{res['prop']['target']}% before -{res['prop']['max_loss']}%: "
                     f"<b>{_pct(mc['prop_pass_prob'])}</b> (fail first: {_pct(mc['prop_fail_prob'])}). "
                     f"In 1 of 20 years the drawdown is worse than <b>{mc['max_dd_pct_p95']:.1f}%</b>."))

    # 6. example trades
    ex_html = ""
    for _, tr in _pick_examples(t).iterrows():
        ex_html += _fig_html(_trade_chart(bars, tr, inst))
    sections.append(("What the algorithm actually trades", ex_html,
                     "Blue dotted = signal candle; blue = entry, red = stop, green = target. ICT sequence trades also show the swept liquidity (grey dotted) and the entry zone (shaded: FVG, order block or OTE)."))

    kind, text = verdict(res)
    cards = [("Trades", f"{s['trades']:,}"), ("Win rate", _pct(s["win_rate"])),
             ("Expectancy", _r(s["expectancy_r"])), ("95% CI", f"[{b['ci_low']:+.3f}, {b['ci_high']:+.3f}]"),
             ("p-value", f"{b['p_value']:.3f}"), ("Profit factor", f"{s['profit_factor']:.2f}"),
             ("Max DD", f"{s['max_drawdown_r']:.1f} R"), ("Worst streak", f"{s['max_losing_streak']} losses")]
    hyp = res["spec"].get("hypothesis")
    rules = (f"<p><b>Hypothesis.</b> {html.escape(hyp)}</p>" if hyp else "") + "<ul>" + "".join(
        f"<li>{html.escape(x)}</li>" for x in res["rules"]) + "</ul>" + (
        "<details><summary>Exact specification (JSON)</summary><pre>" +
        html.escape(json.dumps({k: v for k, v in res["spec"].items() if k != "hypothesis"}, indent=2)) + "</pre></details>")

    doc = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{html.escape(res['label'])} · ICT/SMC/Price Action Strategies Backtester</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{{font-family:"Instrument Sans",Inter,system-ui,-apple-system,sans-serif;color:{INK};background:#fafafa;margin:0}}
main{{max-width:1080px;margin:0 auto;padding:40px 24px 80px}}
h1{{font-size:30px;margin:0 0 6px}} h2{{font-size:20px;margin:44px 0 6px}} h3{{font-size:15px;margin:22px 0 8px}}
.sub{{color:{MUTED};margin:0 0 24px}} .note{{color:{MUTED};font-size:14px;max-width:820px}}
.verdict{{padding:18px 20px;border-radius:10px;border-left:5px solid;margin:22px 0;line-height:1.5}}
.good{{background:#eaf9df;border-color:{GOOD}}} .bad{{background:#f4f4f2;border-color:#000}}
.cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}}
.card{{background:#fff;border:1px solid {GRID};border-radius:10px;padding:14px 16px}}
.card .k{{font-size:12px;color:{MUTED};text-transform:uppercase;letter-spacing:.04em}} .card .v{{font-size:22px;font-weight:600;margin-top:4px}}
section{{background:#fff;border:1px solid {GRID};border-radius:12px;padding:8px 20px 18px;margin-top:18px}}
pre{{background:#f8fafc;padding:12px;border-radius:8px;overflow:auto;font-size:12px}} li{{margin:4px 0}}
table{{border-collapse:collapse;font-size:14px;width:100%}} td,th{{padding:6px 10px;border-bottom:1px solid {GRID};text-align:left}}
@media(max-width:720px){{.cards{{grid-template-columns:repeat(2,1fr)}}}}
</style></head><body><main>
<h1>Does “{html.escape(res['label'])}” have an edge?</h1>
<p class="sub">{inst.symbol} · {res['start']} → {res['end']} · {res['bars']:,} bars ({res['timeframe']}) · costs {cost} {unit}/trade</p>
<div class="verdict {kind}"><b>Verdict.</b> {text}</div>
<div class="cards">{''.join(f'<div class="card"><div class="k">{k}</div><div class="v">{v}</div></div>' for k, v in cards)}</div>
{''.join(f'<h2>{h}</h2><p class="note">{n}</p><section>{body}</section>' for h, body, n in sections)}
<h2>Rules as tested</h2>
<section>{rules}
<p class="note">Conservative assumptions: when stop and target fall inside the same candle the stop is assumed first;
targets are not counted on the fill candle; limit orders are cancelled if price reaches the target before filling;
one position at a time; indicators, swings and higher-timeframe candles are only used after they have closed (no look-ahead).</p></section>
</main></body></html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)


def _table(df, fmt):
    head = "".join(f"<th>{html.escape(c)}</th>" for c in df.columns)
    rows = ""
    for _, r in df.iterrows():
        rows += "<tr>" + "".join(f"<td>{fmt[c](r[c]) if c in fmt else html.escape(str(r[c]))}</td>" for c in df.columns) + "</tr>"
    return f"<table><tr>{head}</tr>{rows}</table>"


def _pick_examples(t):
    picks = []
    for side in ("long", "short"):
        w = t[(t["side"] == side) & (t["exit_reason"] == "target")]
        if len(w):
            picks.append(w.iloc[len(w) // 2])
    loss = t[t["exit_reason"] == "stop"]
    if len(loss):
        picks.append(loss.iloc[len(loss) // 2])
    return pd.DataFrame(picks)


def _trade_chart(bars, tr, inst=None):
    """Chart one trade in real prices (the engine works in scaled units, see instruments.py)."""
    k = 1.0 / inst.scale if inst is not None else 1.0
    px = lambda v: v * k
    has = lambda key: key in tr and pd.notna(tr[key])
    start = int(tr["sweep_idx"]) if has("sweep_idx") else int(tr["signal_idx"])
    a = max(start - 30, 0)
    z = min(int(tr["exit_idx"]) + 15, len(bars) - 1)
    w = bars.iloc[a:z + 1][["open", "high", "low", "close"]] * k
    fig = go.Figure(go.Candlestick(x=w.index, open=w["open"], high=w["high"], low=w["low"], close=w["close"],
                                   increasing_line_color="#3a9d23", decreasing_line_color="#000000", showlegend=False))
    if has("fvg_idx"):
        f0 = bars.index[int(tr["fvg_idx"]) - 2]
        fig.add_shape(type="rect", x0=f0, x1=tr["exit_time"], y0=px(tr["fvg_bottom"]), y1=px(tr["fvg_top"]),
                      fillcolor="rgba(159,232,112,0.35)", line_width=0)
    if has("swept_level"):
        fig.add_shape(type="line", x0=w.index[0], x1=tr["sweep_time"], y0=px(tr["swept_level"]), y1=px(tr["swept_level"]),
                      line=dict(color=MUTED, dash="dot"))
        fig.add_vline(x=tr["sweep_time"], line=dict(color=MUTED, width=1, dash="dot"))
    for y, col in ((px(tr["entry"]), ACCENT), (px(tr["stop"]), BAD), (px(tr["target"]), GOOD)):
        fig.add_shape(type="line", x0=tr["fill_time"], x1=tr["exit_time"], y0=y, y1=y, line=dict(color=col, width=2))
    fig.add_vline(x=tr["signal_time"], line=dict(color=ACCENT, width=1, dash="dot"))
    fig.update_layout(title=f"{tr['side'].upper()} · {tr['killzone']} · {tr['fill_time']:%Y-%m-%d %H:%M} NY · "
                            f"result {tr['r']:+.2f}R ({tr['exit_reason']})",
                      xaxis_rangeslider_visible=False, height=420)
    fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"])])
    return fig


def results_json(res, path):
    keep = {k: v for k, v in res.items() if k in ("label", "start", "end", "bars", "spec", "rules", "summary", "split_stats", "bootstrap",
                                                  "random_p95", "random_percentile", "best_params", "prop")}
    keep["monte_carlo"] = {k: v for k, v in res["monte_carlo"].items() if not k.endswith("samples")}
    with open(path, "w") as f:
        json.dump(keep, f, indent=2, default=float)
