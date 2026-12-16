"""Strategy specification: the contract between the AI and the engine.

A strategy is plain JSON. The AI's only job is to turn a trader's words into
a spec that passes `validate()`. The engine never executes model-written
code, so every strategy inherits the same tested, look-ahead-free building
blocks.

Example (see strategies/*.json for more):

{
  "name": "EMA trend pullback",
  "direction": "both",                       # long | short | both
  "sessions": ["london", "ny_am"],           # [] = all hours
  "entry": {"type": "conditions",
            "long":  [{"left": {"ind": "close"}, "op": ">", "right": {"ind": "ema", "period": 200}},
                      {"left": {"ind": "rsi", "period": 14}, "op": "crosses_above", "right": 30}]},
  "filters": [{"type": "htf_bias", "tf": "1D", "method": "prev_candle"}],
  "stop":   {"type": "atr", "period": 14, "mult": 1.5},
  "target": {"type": "rr", "value": 2},
  "costs":  {"cost_pips": 1.0}
}
For the "short" side of a conditions entry you may omit "short": the long
rules are mirrored automatically (> becomes <, crosses_above becomes
crosses_below, levels like RSI 30 become 70).
"""
from __future__ import annotations

import copy

SESSIONS = {  # New York local time, [start, end)
    "asia": (19, 24),
    "london": (2, 5),
    "ny_am": (7, 10),
    "ny_lunch": (12, 13),
    "ny_pm": (13, 16),
}
INDICATORS = {"close", "open", "high", "low", "ema", "sma", "rsi", "atr",
              "highest", "lowest", "prev_day_high", "prev_day_low"}
OPS = {">", "<", ">=", "<=", "crosses_above", "crosses_below"}
TIMEFRAMES = {"5min", "15min", "1h", "4h", "1D"}
ENTRY_TYPES = {"smc_sweep_mss_fvg", "conditions"}
STOP_TYPES = {"structure", "pips", "atr", "swing"}
TARGET_TYPES = {"rr", "pips", "atr"}
FILTER_TYPES = {"htf_bias", "weekdays"}

DEFAULTS = {
    "name": "Untitled strategy",
    "market": "EURUSD",
    "timeframe": "5min",
    "direction": "both",
    "sessions": [],
    "filters": [],
    "costs": {"cost_pips": 1.0},
    "risk_limits": {"min_risk_pips": 3.0, "max_risk_pips": 30.0},
    "management": {"entry_window_bars": 12, "max_hold_bars": 96},
}
SMC_DEFAULTS = {"swing_n": 3, "max_bars_to_mss": 24, "min_fvg_pips": 1.0,
                "entry_mode": "ce", "stop_buffer_pips": 1.0}


class SpecError(ValueError):
    def __init__(self, errors):
        super().__init__("; ".join(errors))
        self.errors = errors


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


def _check_operand(x, path, errs):
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return
    if not isinstance(x, dict) or "ind" not in x:
        errs.append(f"{path}: must be a number or an object like {{\"ind\": \"ema\", \"period\": 50}}")
        return
    if x["ind"] not in INDICATORS:
        errs.append(f"{path}.ind: unknown indicator '{x['ind']}'. Allowed: {sorted(INDICATORS)}")
    if x["ind"] in {"ema", "sma", "rsi", "atr", "highest", "lowest"}:
        p = x.get("period")
        if not isinstance(p, int) or not 1 <= p <= 500:
            errs.append(f"{path}.period: integer between 1 and 500 required for {x['ind']}")
    if "tf" in x and x["tf"] not in TIMEFRAMES:
        errs.append(f"{path}.tf: must be one of {sorted(TIMEFRAMES)}")


def _check_rules(rules, path, errs):
    if not isinstance(rules, list) or not rules:
        errs.append(f"{path}: must be a non-empty list of conditions")
        return
    for i, r in enumerate(rules):
        p = f"{path}[{i}]"
        if not isinstance(r, dict) or not {"left", "op", "right"} <= set(r):
            errs.append(f"{p}: needs 'left', 'op', 'right'")
            continue
        if r["op"] not in OPS:
            errs.append(f"{p}.op: must be one of {sorted(OPS)}")
        _check_operand(r["left"], p + ".left", errs)
        _check_operand(r["right"], p + ".right", errs)


def validate(spec: dict) -> dict:
    """Return a normalised copy of `spec` with defaults filled in, or raise SpecError listing every problem."""
    if not isinstance(spec, dict):
        raise SpecError(["spec must be a JSON object"])
    s = _merge(DEFAULTS, spec)
    errs = []
    if s["market"] != "EURUSD":
        errs.append("market: only EURUSD data is available for now")
    if s["timeframe"] != "5min":
        errs.append("timeframe: signals currently run on 5min bars (use 'tf' on indicators for higher timeframes)")
    if s["direction"] not in {"long", "short", "both"}:
        errs.append("direction: long, short or both")
    for x in s["sessions"]:
        if not (x in SESSIONS or (isinstance(x, dict) and {"name", "start", "end"} <= set(x)
                                  and 0 <= x["start"] < x["end"] <= 24)):
            errs.append(f"sessions: '{x}' unknown. Use {sorted(SESSIONS)} or {{\"name\", \"start\", \"end\"}} in NY hours")

    e = s.get("entry")
    if not isinstance(e, dict) or e.get("type") not in ENTRY_TYPES:
        errs.append(f"entry.type: must be one of {sorted(ENTRY_TYPES)}")
    elif e["type"] == "smc_sweep_mss_fvg":
        s["entry"] = e = _merge(SMC_DEFAULTS, e)
        if e["entry_mode"] not in {"ce", "edge"}:
            errs.append("entry.entry_mode: 'ce' (50% of the gap) or 'edge' (first touch)")
        if not 1 <= int(e["swing_n"]) <= 10:
            errs.append("entry.swing_n: 1..10")
        s.setdefault("stop", {"type": "structure"})
    else:
        if s["direction"] in {"long", "both"} or "short" not in e:
            _check_rules(e.get("long"), "entry.long", errs)
        if "short" in e:
            _check_rules(e["short"], "entry.short", errs)

    st = s.setdefault("stop", {"type": "atr", "period": 14, "mult": 1.5})
    if st.get("type") not in STOP_TYPES:
        errs.append(f"stop.type: must be one of {sorted(STOP_TYPES)}")
    elif st["type"] == "structure" and (not isinstance(e, dict) or e.get("type") != "smc_sweep_mss_fvg"):
        errs.append("stop.type 'structure' only works with the smc_sweep_mss_fvg entry")
    elif st["type"] != "structure" and isinstance(e, dict) and e.get("type") == "smc_sweep_mss_fvg":
        errs.append("smc_sweep_mss_fvg always uses a structure stop (beyond the sweep)")
    elif st["type"] == "pips" and not st.get("value", 0) > 0:
        errs.append("stop.value: positive number of pips")
    elif st["type"] == "atr" and not (st.get("mult", 0) > 0 and isinstance(st.get("period", 14), int)):
        errs.append("stop: atr needs positive 'mult' (and optional integer 'period')")
    elif st["type"] == "swing" and not isinstance(st.get("lookback", 0), int):
        errs.append("stop.lookback: integer number of bars")

    tg = s.setdefault("target", {"type": "rr", "value": 2.0})
    if tg.get("type") not in TARGET_TYPES or not tg.get("value", tg.get("mult", 0)) > 0:
        errs.append(f"target: type one of {sorted(TARGET_TYPES)} with a positive 'value' (or 'mult' for atr)")
    if isinstance(e, dict) and e.get("type") == "smc_sweep_mss_fvg" and tg.get("type") != "rr":
        errs.append("smc_sweep_mss_fvg supports target.type 'rr' only")

    for i, f in enumerate(s["filters"]):
        if not isinstance(f, dict) or f.get("type") not in FILTER_TYPES:
            errs.append(f"filters[{i}].type: must be one of {sorted(FILTER_TYPES)}")
        elif f["type"] == "htf_bias":
            if f.get("tf", "1D") not in TIMEFRAMES - {"5min"}:
                errs.append(f"filters[{i}].tf: one of {sorted(TIMEFRAMES - {'5min'})}")
            if f.get("method", "prev_candle") not in {"prev_candle", "ema"}:
                errs.append(f"filters[{i}].method: 'prev_candle' or 'ema'")
        elif f["type"] == "weekdays":
            if not f.get("days") or not set(f["days"]) <= set(range(5)):
                errs.append(f"filters[{i}].days: list of 0..4 (Mon..Fri)")
    if errs:
        raise SpecError(errs)
    return s


# ---------------------------------------------------------------- describe
def _op_txt(o):
    if not isinstance(o, dict):
        return f"{o:g}"
    tf = f" ({o['tf']})" if o.get("tf") else ""
    if o["ind"] in {"ema", "sma", "rsi", "atr"}:
        return f"{o['ind'].upper()}({o['period']}){tf}"
    if o["ind"] in {"highest", "lowest"}:
        return f"{o['ind']} of last {o['period']} bars{tf}"
    return o["ind"].replace("_", " ") + tf


def describe(spec: dict) -> list[str]:
    """Plain-English bullet points the user can confirm before the test runs."""
    s = validate(spec)
    out = [f"Market: EURUSD, signals on 5-minute candles, {s['direction']} trades."]
    out.append("Sessions (New York time): " + (", ".join(
        x if isinstance(x, str) else x["name"] for x in s["sessions"]) or "all hours") + ".")
    e = s["entry"]
    if e["type"] == "smc_sweep_mss_fvg":
        out.append(f"Entry: liquidity sweep of a {e['swing_n']}-bar swing, then a market structure shift within "
                   f"{e['max_bars_to_mss'] * 5} min; limit order at the {'50% of the' if e['entry_mode'] == 'ce' else 'edge of the'} "
                   f"fair value gap (≥{e['min_fvg_pips']} pips). Stop {e['stop_buffer_pips']} pip beyond the sweep.")
    else:
        for side in ("long", "short"):
            if side in e:
                out.append(f"{side.title()} entry when ALL true: " + "; ".join(
                    f"{_op_txt(r['left'])} {r['op'].replace('_', ' ')} {_op_txt(r['right'])}" for r in e[side]) + ".")
        if "short" not in e and s["direction"] != "long":
            out.append("Short entry: mirror image of the long rules.")
    st = s["stop"]
    if st["type"] == "pips":
        out.append(f"Stop: {st['value']} pips.")
    elif st["type"] == "atr":
        out.append(f"Stop: {st['mult']} × ATR({st.get('period', 14)}).")
    elif st["type"] == "swing":
        out.append(f"Stop: beyond the lowest low / highest high of the last {st.get('lookback', 10)} bars.")
    tg = s["target"]
    out.append({"rr": f"Target: {tg.get('value')} × risk (R).", "pips": f"Target: {tg.get('value')} pips.",
                "atr": f"Target: {tg.get('mult', tg.get('value'))} × ATR."}[tg["type"]])
    for f in s["filters"]:
        if f["type"] == "htf_bias":
            how = ("previous candle's direction" if f.get("method", "prev_candle") == "prev_candle"
                   else f"price vs EMA({f.get('period', 20)})")
            out.append(f"Filter: trade only in the direction of the {f.get('tf', '1D')} bias ({how}).")
        else:
            names = ["Mon", "Tue", "Wed", "Thu", "Fri"]
            out.append("Filter: only on " + ", ".join(names[d] for d in f["days"]) + ".")
    m = s["management"]
    out.append(f"Time stop after {m['max_hold_bars'] * 5 // 60} h; costs {s['costs']['cost_pips']} pip per trade.")
    return out
