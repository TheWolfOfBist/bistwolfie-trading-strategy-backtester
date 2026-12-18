"""Turns a validated strategy spec into trades using the tested building blocks."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import ict
from . import indicators as I
from . import mtf
from .config import PIP, Params
from .spec import SESSIONS, validate
from .strategy import ExecFeed, execute
from .structure import killzone_labels


def session_table(spec) -> tuple:
    out = []
    for x in spec["sessions"]:
        out.append((x, *SESSIONS[x]) if isinstance(x, str) else (x["name"], x["start"], x["end"]))
    return tuple(out)


def session_labels(index, spec) -> np.ndarray:
    tab = session_table(spec)
    return killzone_labels(index, tab) if tab else np.full(len(index), "all", dtype=object)


def to_params(spec) -> Params:
    """Execution/cost settings shared by every entry type (+ SMC parameters)."""
    e, m, rl = spec["entry"], spec["management"], spec["risk_limits"]
    kw = dict(rr=float(spec["target"].get("value", 2.0)), cost_pips=float(spec["costs"]["cost_pips"]),
              entry_window_bars=int(m["entry_window_bars"]), max_hold_bars=int(m["max_hold_bars"]),
              min_risk_pips=float(rl["min_risk_pips"]), max_risk_pips=float(rl["max_risk_pips"]),
              killzones=session_table(spec) or (("all", 0, 24),), use_killzones=bool(spec["sessions"]))
    if e["type"] == "ict_sequence":
        kw.update(swing_n=int(e["swing_n"]), max_bars_to_mss=int(e["confirmation"].get("within_bars", 24)),
                  min_fvg_pips=float(e["zone"].get("min_fvg_pips", 1.0)), entry_mode=e["zone"].get("entry", "ce"),
                  stop_buffer_pips=float(e.get("stop_buffer_pips", 1.0)))
    return Params(**kw)


def _filter_mask(bars, spec, direction, cache=None) -> np.ndarray:
    """Context filters, true where a trade in `direction` is allowed. Bullish context is computed on the chart
    for longs and on the mirrored chart for shorts (a bullish weekly OB there is a bearish one on the real chart)."""
    cache = {} if cache is None else cache
    ok = np.ones(len(bars), bool)
    F = None
    for f in spec["filters"]:
        if f["type"] in ("zone", "premium_discount", "trend") and F is None:
            key = ("mirror", id(bars), direction)
            F = cache.setdefault(key, bars if direction == 1 else I.mirror(bars))
        if f["type"] == "htf_bias":
            bias = I.htf_bias(bars, f.get("tf", "1D"), f.get("method", "prev_candle"), f.get("period", 20))
            ok &= bias == direction
        elif f["type"] == "weekdays":
            ok &= np.isin(bars.index.weekday, f["days"])
        elif f["type"] == "zone":
            ok &= mtf.zone_touch(F, f["zone"], f["tf"], int(f.get("within_bars", 12)), float(f.get("min_gap_pips", 0.0)),
                                 float(f.get("atr_mult", 1.5)), int(f.get("max_age", 100)), cache)
        elif f["type"] == "premium_discount":
            rp = ict.feature(F, {"ind": "range_pos", "swing_n": int(f.get("swing_n", 3)), "tf": f.get("tf", "4h")}, cache)
            with np.errstate(invalid="ignore"):
                ok &= (rp < 0.5) if f.get("side", "discount") == "discount" else (rp > 0.5)
        elif f["type"] == "trend":
            tr = ict.feature(F, {"ind": "trend", "swing_n": int(f.get("swing_n", 3)), "tf": f.get("tf", "1h")}, cache)
            ok &= tr == 1
    return ok


def _rules_signal(frame, rules, cache) -> np.ndarray:
    sig = np.ones(len(frame), bool)
    for r in rules:
        a = I.evaluate(frame, r["left"], cache)
        b = I.evaluate(frame, r["right"], cache)
        with np.errstate(invalid="ignore"):
            op = r["op"]
            if op in (">", "<", ">=", "<="):
                cur = {">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]
            else:
                pa, pb = np.roll(a, 1), np.roll(b, 1)
                pa[0] = pb[0] = np.nan
                cur = (a > b) & (pa <= pb) if op == "crosses_above" else (a < b) & (pa >= pb)
        sig &= np.nan_to_num(cur, nan=0).astype(bool)
    return sig


def _condition_setups(bars, spec, p: Params, direction, labels, cache, stats=None):
    st = stats if stats is not None else {}
    add = lambda k, n: st.__setitem__(k, st.get(k, 0) + int(n))
    e, st, tg = spec["entry"], spec["stop"], spec["target"]
    F = bars if direction == 1 else I.mirror(bars)
    if direction == -1 and "short" in e:
        sig = _rules_signal(bars, e["short"], cache)      # explicit short rules, written on the normal chart
    else:
        sig = _rules_signal(F, e["long"], cache)          # long rules (mirrored chart for shorts)
    add("signals", sig.sum())
    if spec["sessions"]:
        sig &= labels != ""
        add("in_session", sig.sum())
    sig &= _filter_mask(bars, spec, direction, cache)
    add("passed_filters", sig.sum())
    C, L = F["close"].to_numpy(float), F["low"].to_numpy(float)
    atr_s = I.evaluate(F, {"ind": "atr", "period": int(st.get("period", tg.get("period", 14)))}, cache)
    lookback = int(st.get("lookback", 10))
    swing_low = pd.Series(L).rolling(lookback, min_periods=lookback).min().to_numpy()
    out = []
    for t in np.flatnonzero(sig):
        entry = C[t]
        if st["type"] == "pips":
            stop = entry - st["value"] * PIP
        elif st["type"] == "atr":
            stop = entry - st["mult"] * atr_s[t]
        else:
            stop = swing_low[t] - st.get("buffer_pips", 1.0) * PIP
        risk = entry - stop
        if not np.isfinite(risk) or risk <= 0:
            continue
        risk_pips = risk / PIP
        if not p.min_risk_pips <= risk_pips <= p.max_risk_pips:
            continue
        add("risk_ok", 1)
        if tg["type"] == "rr":
            target = entry + tg["value"] * risk
        elif tg["type"] == "pips":
            target = entry + tg["value"] * PIP
        else:
            target = entry + tg.get("mult", tg.get("value")) * atr_s[t]
        if not np.isfinite(target):
            continue
        out.append({"signal_idx": int(t), "direction": direction, "order": "market", "killzone": labels[t],
                    "entry": entry, "stop": stop, "target": target, "risk_pips": risk_pips})
    return out


FUNNEL = [("sweeps", "liquidity sweeps inside the sessions"), ("confirmed", "confirmed by the MSS / displacement in time"),
          ("zone_found", "with an entry zone formed by the move"), ("risk_ok", "with a stop size inside the limits"),
          ("target_ok", "with a valid target"), ("signals", "candles where all entry rules were true"),
          ("in_session", "inside the sessions"), ("passed_filters", "passing the context filters"),
          ("filled", "orders filled (one trade at a time, daily limit)")]


def funnel_text(stats: dict) -> str:
    """Where setups were lost, as plain lines: helps find the rule that is too strict."""
    return "\n".join(f"{stats[k]:>8,}  {label}" for k, label in FUNNEL if k in stats)


def run_spec(bars: pd.DataFrame, spec: dict, m1: pd.DataFrame | None = None, stats: dict | None = None) -> pd.DataFrame:
    spec = validate(spec)
    p = to_params(spec)
    labels = session_labels(bars.index, spec)
    dirs = {"long": [1], "short": [-1], "both": [1, -1]}[spec["direction"]]
    setups = []
    cache = {}
    if spec["entry"]["type"] == "ict_sequence":
        kz = killzone_labels(bars.index, p.killzones)
        for d in dirs:
            mask = _filter_mask(bars, spec, d, cache)
            F = bars if d == 1 else I.mirror(bars)
            for s in ict.sequence_setups(F, kz, spec["entry"], spec["target"], p, d, stats):
                if mask[s["signal_idx"]]:
                    setups.append(s)
        if stats is not None and spec["filters"]:
            stats["passed_filters"] = len(setups)
    else:
        for d in dirs:
            setups += _condition_setups(bars, spec, p, d, labels, cache, stats)
    trades = pd.DataFrame(execute(setups, ExecFeed(bars, m1), len(bars), p, spec["management"]))
    if stats is not None:
        stats["filled"] = len(trades)
    if trades.empty:
        return trades
    trades["signal_time"] = bars.index[trades["signal_idx"].to_numpy()]
    for col in ("sweep_idx", "mss_idx"):
        if col in trades:
            trades[col.replace("_idx", "_time")] = bars.index[trades[col].to_numpy()]
    trades["side"] = np.where(trades["direction"] == 1, "long", "short")
    trades["killzone"] = trades["killzone"].replace("", "all")
    return trades
