"""ICT / SMC / price-action building blocks.

Everything here is written for the LONG side on a price frame. Short-side
versions come for free by running the same code on the chart turned upside
down (indicators.mirror): sell-side liquidity becomes buy-side liquidity, a
bullish FVG becomes a bearish FVG, and so on.

Timing rule for every array returned here: the value at bar t uses only
information available at the CLOSE of bar t. "Level" arrays used to detect a
sweep during bar t are shifted so that they only contain levels known before
bar t opened.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import indicators as I
from .config import PIP
from .structure import swing_flags

SESSION_HOURS = {"asia": (20, 24), "london": (2, 5), "ny_am": (7, 10), "ny_pm": (13, 16)}


def _arrays(F: pd.DataFrame):
    return tuple(F[k].to_numpy(float) for k in ("open", "high", "low", "close"))


def _atr_prev(F: pd.DataFrame, n=14) -> np.ndarray:
    """ATR known before the current bar (used to judge whether the current candle is a displacement)."""
    a = I.atr(F, n).to_numpy(float)
    return np.concatenate([[np.nan], a[:-1]])


# ------------------------------------------------------------------ liquidity
def liquidity_levels(F: pd.DataFrame, spec: dict):
    """Sell-side liquidity (a price below the market) for each bar, known BEFORE the bar opens.

    Returns (level, level_id). A level can only be swept once per id.
      swing         most recent confirmed swing low
      equal_levels  two consecutive swing lows within `tolerance_pips` (equal lows)
      prev_day      previous trading day's low (17:00 NY rollover)
      prev_week     previous trading week's low
      asia          low of the most recent completed Asia session (20:00-24:00 NY)
      session       low of the most recent completed named session (london, ny_am, ny_pm, asia)
    """
    level, ids = _raw_levels(F, spec)
    # shift: a level must be known before the bar that sweeps it
    level = np.concatenate([[np.nan], level[:-1]])
    ids = np.concatenate([[-1], ids[:-1]])
    return level, ids


def _raw_levels(F: pd.DataFrame, spec: dict):
    """Liquidity level known at the CLOSE of each bar (liquidity_levels shifts it by one bar)."""
    kind = spec["type"]
    if spec.get("tf") and kind in ("swing", "equal_levels"):
        from . import mtf
        h = I.htf_bars(F, spec["tf"])
        lv, idv = _raw_levels(h, {k: v for k, v in spec.items() if k != "tf"})
        level = mtf.to_base(lv, h, spec["tf"], F)
        ids = mtf.to_base(idv.astype(float), h, spec["tf"], F)
        return level, np.where(np.isfinite(ids), ids, -1).astype(np.int64)
    O, H, L, C = _arrays(F)
    n_bars = len(F)
    level = np.full(n_bars, np.nan)
    ids = np.full(n_bars, -1, dtype=np.int64)
    step = I.base_step(F)
    if kind in ("swing", "equal_levels"):
        n = int(spec.get("swing_n", 3))
        _, sl = swing_flags(H, L, n)
        piv = np.flatnonzero(sl)
        confirm = piv + n                       # known at the close of this bar
        if kind == "equal_levels":
            tol = float(spec.get("tolerance_pips", 2.0)) * PIP
            keep = np.flatnonzero(np.abs(L[piv][1:] - L[piv][:-1]) <= tol) + 1
            lv = np.minimum(L[piv][keep], L[piv][keep - 1])
            piv, confirm = piv[keep], confirm[keep]
        else:
            lv = L[piv]
        pos = np.searchsorted(confirm, np.arange(n_bars), side="right") - 1   # confirmed by close of t
        ok = pos >= 0
        level[ok], ids[ok] = lv[pos[ok]], piv[pos[ok]]
    elif kind in ("prev_day", "prev_week"):
        tf = "1D" if kind == "prev_day" else "1W"
        h = I.htf_bars(F, tf)
        pos = I.closed_pos(h.index + pd.Timedelta(I._TF[tf]), F.index, step)
        ok = pos >= 0
        level[ok], ids[ok] = h["low"].to_numpy()[pos[ok]], pos[ok]
    elif kind in ("asia", "session"):
        name = "asia" if kind == "asia" else spec.get("session", "london")
        lo, ids_ = session_range(F, name)[1:]
        level, ids = lo, ids_
    else:
        raise ValueError(kind)
    return level, ids


def session_range(F: pd.DataFrame, name: str):
    """(high, low, id) of the most recent COMPLETED session, for each bar (known at the bar's close)."""
    start, end = SESSION_HOURS[name]
    wall = I._wall(F.index)
    hours = wall.hour.to_numpy()
    inside = (hours >= start) & (hours < end)
    day = wall.normalize()
    sess_start = day + pd.Timedelta(hours=start)
    g = pd.DataFrame({"high": F["high"].to_numpy()[inside], "low": F["low"].to_numpy()[inside]},
                     index=sess_start[inside]).groupby(level=0).agg({"high": "max", "low": "min"})
    closes = g.index + pd.Timedelta(hours=end - start)
    pos = I.closed_pos(closes, F.index, I.base_step(F))
    hi, lo = np.full(len(F), np.nan), np.full(len(F), np.nan)
    ok = pos >= 0
    hi[ok], lo[ok] = g["high"].to_numpy()[pos[ok]], g["low"].to_numpy()[pos[ok]]
    return hi, lo, np.where(ok, pos, -1)


def midnight_open(F: pd.DataFrame) -> np.ndarray:
    """Open price of the 00:00 New York candle, valid for the rest of that day."""
    wall = I._wall(F.index)
    is_mid = (wall.hour == 0) & (wall.minute == 0)
    s = pd.Series(np.where(is_mid, F["open"].to_numpy(), np.nan))
    return s.ffill().to_numpy()


# ------------------------------------------------------------------ structure
def structure(F: pd.DataFrame, swing_n=3):
    """Market structure from confirmed swings.

    Returns dict of arrays:
      trend      +1 after a close above the last swing high, -1 after a close below the last swing low
      bos        1 on the bar that closes above the last confirmed swing high (bullish break of structure)
      choch      1 on a bullish BOS that flips the trend from -1 to +1 (change of character / MSS)
      range_pos  where the close sits inside the dealing range (last swing low = 0, last swing high = 1);
                 < 0.5 is discount, > 0.5 is premium
    """
    O, H, L, C = _arrays(F)
    n = swing_n
    sh, sl = swing_flags(H, L, n)
    N = len(F)
    trend, bos, choch = np.zeros(N), np.zeros(N), np.zeros(N)
    rpos = np.full(N, np.nan)
    last_h = last_l = None
    broken_h = broken_l = None
    state = 0
    for t in range(N):
        i = t - 1 - n
        if i >= n:
            if sh[i]:
                last_h = (i, H[i])
            if sl[i]:
                last_l = (i, L[i])
        if last_h is not None and C[t] > last_h[1] and broken_h != last_h[0]:
            broken_h = last_h[0]
            bos[t] = 1
            if state == -1:
                choch[t] = 1
            state = 1
        if last_l is not None and C[t] < last_l[1] and broken_l != last_l[0]:
            broken_l = last_l[0]
            state = -1
        trend[t] = state
        if last_h is not None and last_l is not None and last_h[1] > last_l[1]:
            rpos[t] = (C[t] - last_l[1]) / (last_h[1] - last_l[1])
    return {"trend": trend, "bos": bos, "choch": choch, "range_pos": rpos}


# ------------------------------------------------------------------ zones
def zones(F: pd.DataFrame, min_gap_pips=1.0, disp_mult=1.5, max_age=288):
    """Tap events for bullish PD arrays (support zones), first touch only.

      fvg_tap      price trades back into an unfilled bullish fair value gap
      ifvg_tap     price trades back into a bearish FVG that was inverted (closed through) to the upside
      ob_tap       price trades back into a bullish order block: the last down-close candle before a
                   displacement candle (body >= disp_mult x ATR) that closes above that candle's high
      breaker_tap  price trades back into a bearish order block that was broken to the upside
    A zone is removed after its first tap, when price closes through it, or after `max_age` bars.
    Each event array also has a matching *_level array (the zone top = the first touch price).
    """
    O, H, L, C = _arrays(F)
    atr = _atr_prev(F)
    N = len(F)
    ev = {k: np.zeros(N) for k in ("fvg_tap", "ifvg_tap", "ob_tap", "breaker_tap")}
    lvl = {k: np.full(N, np.nan) for k in ev}
    act = {k: [] for k in ev}          # active support zones: [created, bottom, top]
    bear_fvg, bear_ob = [], []         # resistance zones that may invert into support
    gap = min_gap_pips * PIP
    for t in range(N):
        # 1) taps / invalidations on zones that existed before this bar
        for k in ev:
            keep = []
            for z in act[k]:
                if t - z[0] > max_age or C[t] < z[1]:
                    continue                       # expired or closed through
                if L[t] <= z[2]:
                    ev[k][t], lvl[k][t] = 1, z[2]  # first touch
                    continue
                keep.append(z)
            act[k] = keep
        nb = []
        for z in bear_fvg:
            if t - z[0] > max_age:
                continue
            if C[t] > z[2]:
                act["ifvg_tap"].append([t, z[1], z[2]])   # inverted -> support from next bar
                continue
            nb.append(z)
        bear_fvg = nb
        nb = []
        for z in bear_ob:
            if t - z[0] > max_age:
                continue
            if C[t] > z[2]:
                act["breaker_tap"].append([t, z[1], z[2]])
                continue
            nb.append(z)
        bear_ob = nb
        # 2) zones created by the close of this bar (usable from the next bar)
        if t >= 2:
            if L[t] - H[t - 2] >= gap:
                act["fvg_tap"].append([t, H[t - 2], L[t]])
            if L[t - 2] - H[t] >= gap:
                bear_fvg.append([t, H[t], L[t - 2]])
        body = C[t] - O[t]
        if np.isfinite(atr[t]) and abs(body) >= disp_mult * atr[t]:
            for k in range(t - 1, max(t - 6, -1), -1):
                if body > 0 and C[k] < O[k]:
                    if C[t] > H[k]:
                        act["ob_tap"].append([t, L[k], H[k]])
                    break
                if body < 0 and C[k] > O[k]:
                    if C[t] < L[k]:
                        bear_ob.append([t, L[k], H[k]])
                    break
    out = dict(ev)
    out.update({k.replace("_tap", "_level"): v for k, v in lvl.items()})
    return out


# ------------------------------------------------------------------ price action
def patterns(F: pd.DataFrame, disp_mult=1.5):
    """Bullish candlestick patterns (1 on the bar that completes the pattern)."""
    O, H, L, C = _arrays(F)
    pO, pH, pL, pC = (np.concatenate([[np.nan], x[:-1]]) for x in (O, H, L, C))
    rng = H - L
    body = np.abs(C - O)
    lower_wick = np.minimum(O, C) - L
    with np.errstate(invalid="ignore", divide="ignore"):
        engulf = (C > O) & (pC < pO) & (C >= pO) & (O <= pC)
        pin = (rng > 0) & (lower_wick >= 2 * body) & (lower_wick >= 0.6 * rng) & ((C - L) >= 0.6 * rng)
        inside = (H < pH) & (L > pL)
        disp = (C > O) & ((C - O) >= disp_mult * _atr_prev(F))
    return {"engulfing": engulf.astype(float), "pin_bar": pin.astype(float),
            "inside_bar": inside.astype(float), "displacement": disp.astype(float)}


def sweep_events(F: pd.DataFrame, liq: dict):
    """1 when a bar trades below a liquidity level and CLOSES back above it (turtle soup / stop hunt)."""
    level, ids = liquidity_levels(F, liq)
    L, C = F["low"].to_numpy(float), F["close"].to_numpy(float)
    out = np.zeros(len(F))
    used = set()
    for t in np.flatnonzero(np.isfinite(level) & (L < level)):
        if ids[t] in used:
            continue
        used.add(ids[t])
        if C[t] > level[t]:
            out[t] = 1
    return out


# ------------------------------------------------------------------ feature access for rule-based entries
FEATURES = {
    # name: (group, output key)
    "fvg_tap": ("zones", "fvg_tap"), "ifvg_tap": ("zones", "ifvg_tap"),
    "ob_tap": ("zones", "ob_tap"), "breaker_tap": ("zones", "breaker_tap"),
    "trend": ("structure", "trend"), "bos": ("structure", "bos"), "choch": ("structure", "choch"),
    "range_pos": ("structure", "range_pos"),
    "engulfing": ("patterns", "engulfing"), "pin_bar": ("patterns", "pin_bar"),
    "inside_bar": ("patterns", "inside_bar"), "displacement": ("patterns", "displacement"),
    "sweep": ("sweep", None), "midnight_open": ("midnight", None),
    "asia_high": ("asia", 0), "asia_low": ("asia", 1),
    "prev_week_high": ("week", "high"), "prev_week_low": ("week", "low"),
}


def feature(F: pd.DataFrame, ind: dict, cache: dict) -> np.ndarray:
    """ICT feature on frame F. Optional "tf": computed on that timeframe's candles and used once they have
    closed. Optional "within": N -> 1 if the event happened on any of the last N base candles."""
    if ind.get("within"):
        k = int(ind["within"])
        base = feature(F, {a: b for a, b in ind.items() if a != "within"}, cache)
        return pd.Series(np.nan_to_num(base)).rolling(k, min_periods=1).max().to_numpy()
    if ind.get("tf"):
        ck = (id(F), "tf", tuple(sorted((a, str(b)) for a, b in ind.items())))
        if ck not in cache:
            from . import mtf
            h = mtf.htf(F, ind["tf"], cache)
            cache[ck] = mtf.to_base(feature(h, {a: b for a, b in ind.items() if a != "tf"}, cache), h, ind["tf"], F)
        return cache[ck]
    group, key = FEATURES[ind["ind"]]
    params = {k: v for k, v in ind.items() if k not in ("ind",)}
    ck = (id(F), group, tuple(sorted((k, str(v)) for k, v in params.items())))
    if ck not in cache:
        if group == "zones":
            cache[ck] = zones(F, ind.get("min_gap_pips", 1.0), ind.get("atr_mult", 1.5), ind.get("max_age", 288))
        elif group == "structure":
            cache[ck] = structure(F, ind.get("swing_n", 3))
        elif group == "patterns":
            cache[ck] = patterns(F, ind.get("atr_mult", 1.5))
        elif group == "sweep":
            cache[ck] = sweep_events(F, {"type": ind.get("of", "swing"), "swing_n": ind.get("swing_n", 3),
                                         "session": ind.get("session", "london"),
                                         "tolerance_pips": ind.get("tolerance_pips", 2.0)})
        elif group == "midnight":
            cache[ck] = midnight_open(F)
        elif group == "asia":
            cache[ck] = session_range(F, "asia")
        elif group == "week":
            h = I.htf_bars(F, "1W")
            cache[ck] = {c: I.to_base(h[c], "1W", F.index, I.base_step(F)) for c in ("high", "low")}
    res = cache[ck]
    return res if key is None else res[key]


# ------------------------------------------------------------------ the general ICT sequence
def sequence_setups(F: pd.DataFrame, kz: np.ndarray, entry: dict, target: dict, p, direction: int, stats=None):
    """Generalised ICT model on the long-side frame F:

      1. LIQUIDITY  a sell-side level (see liquidity_levels) is traded through, inside a session if any
      2. CONFIRM    within `within_bars`:
                      mss          a candle closes above the most recent confirmed swing high
                      displacement a bullish candle with body >= atr_mult x ATR closes above the sweep candle's high
      3. ZONE       limit order at the entry zone formed between the sweep and the confirmation:
                      fvg          latest bullish fair value gap (>= min_fvg_pips)
                      order_block  last down-close candle before the confirmation
                      ote          62-79% retracement of the sweep-low -> high leg
                    entry "ce" = middle of the zone (70.5% for OTE), "edge" = first touch (62% for OTE)
      4. RISK       stop beyond the sweep extreme (+ stop_buffer_pips); target in R or at opposite liquidity
    """
    O, H, L, C = _arrays(F)
    N = len(F)
    n = int(entry["swing_n"])
    sh, _ = swing_flags(H, L, n)
    liq = dict(entry["liquidity"])
    liq.setdefault("swing_n", n)
    level, ids = liquidity_levels(F, liq)
    conf, zone = entry["confirmation"], entry["zone"]
    window = int(conf.get("within_bars", 24))
    atr = _atr_prev(F)
    buf = float(entry.get("stop_buffer_pips", 1.0)) * PIP
    min_gap = float(zone.get("min_fvg_pips", 1.0)) * PIP
    tgt_level = None
    if target["type"] == "liquidity":
        hi, _ = liquidity_levels(mirror_frame(F), {"type": target.get("level", "prev_day"), "swing_n": n,
                                                   "session": target.get("session", "london")})
        tgt_level = -np.concatenate([hi[1:], [np.nan]])      # known at the close of bar t
    from . import mtf
    conf_tf = conf.get("tf") if conf["type"] == "mss" else None
    htf_trig = None
    if conf_tf:   # MSS judged against the swing highs of a higher timeframe
        lv_h = mtf.swing_high_levels(F, conf_tf, n)
        htf_trig = np.concatenate([[np.nan], lv_h[:-1]])   # known before bar t opens
    zone_tf = zone.get("tf") if zone["type"] in ("fvg", "order_block") else None
    zctx = None
    if zone_tf:   # entry zone drawn on higher-timeframe candles that closed between the sweep and the MSS
        h = I.htf_bars(F, zone_tf)
        zctx = (tuple(h[k].to_numpy(float) for k in ("open", "high", "low", "close")), mtf.closed_htf_pos(F, h, zone_tf))
    use_kz = p.use_killzones
    st = stats if stats is not None else {}
    for k in ("sweeps", "confirmed", "zone_found", "risk_ok", "target_ok"):
        st.setdefault(k, 0)
    bump = lambda k: st.__setitem__(k, st.get(k, 0) + 1)
    setups, used = [], set()
    last_sh, pending = None, None
    waiting = None   # HTF entry zone: confirmed setup waiting for the higher-timeframe FVG/OB candle to close
    for t in range(N):
        if waiting is not None:
            w, deadline = waiting
            w["extreme"] = min(w["extreme"], L[t])
            if zctx[1][t] != zctx[1][t - 1]:               # a new HTF candle closed at this bar
                s = _order(O, H, L, C, w, t, zone, buf, min_gap, target, tgt_level, p, zctx, bump)
                if s is not None:
                    s.update(direction=direction, killzone=kz[w["sweep_idx"]], signal_idx=t, mss_idx=w["mss_idx"])
                    setups.append(s)
                    waiting = None
            if waiting is not None and (t >= deadline or C[t] < w["extreme"]):
                waiting = None                                # zone never formed, or the low was taken again
        i = t - 1 - n
        if htf_trig is not None:
            v = htf_trig[t]
            if np.isfinite(v) and (last_sh is None or v != last_sh[1]):
                last_sh = (t, v)
                if pending is not None and v < pending["trigger"]:
                    pending["trigger"] = v
        elif i >= n and sh[i]:
            last_sh = (i, H[i])
            if pending is not None and conf["type"] == "mss" and H[i] < pending["trigger"] \
                    and i >= pending["sweep_idx"] - n:
                pending["trigger"] = H[i]
        if pending is not None:
            pending["extreme"] = min(pending["extreme"], L[t])
            ok = False
            if conf["type"] == "mss":
                ok = C[t] > pending["trigger"]
            elif t > pending["sweep_idx"]:
                ok = (C[t] > O[t]) and np.isfinite(atr[t]) and (C[t] - O[t]) >= conf.get("atr_mult", 1.5) * atr[t] \
                     and C[t] > H[pending["sweep_idx"]]
            if ok:
                bump("confirmed")
                s = _order(O, H, L, C, pending, t, zone, buf, min_gap, target, tgt_level, p, zctx, bump)
                if s is not None:
                    s.update(direction=direction, killzone=kz[pending["sweep_idx"]], signal_idx=t, mss_idx=t)
                    setups.append(s)
                elif zctx is not None and waiting is None:
                    # the higher-timeframe zone is usually left by the displacement itself: wait for its candle to close
                    waiting = (dict(pending, mss_idx=t), t + window)
                pending = None
                continue
            if t - pending["sweep_idx"] >= window:
                pending = None
        lv = level[t]
        if np.isfinite(lv) and L[t] < lv and ids[t] not in used:
            used.add(ids[t])
            in_kz = (kz[t] != "") or not use_kz
            if pending is None and in_kz:
                bump("sweeps")
                if conf["type"] == "mss":
                    if last_sh is not None and last_sh[1] > lv:
                        pending = {"sweep_idx": t, "swept_level": lv, "extreme": L[t], "trigger": last_sh[1]}
                else:
                    pending = {"sweep_idx": t, "swept_level": lv, "extreme": L[t], "trigger": np.nan}
    return setups


def mirror_frame(F):
    return I.mirror(F)


def _order(O, H, L, C, pending, u, zone, buf, min_gap, target, tgt_level, p, zctx=None, bump=lambda k: None):
    s0 = pending["sweep_idx"]
    ztype, mode = zone["type"], zone.get("entry", "ce")
    z = None
    if zctx is not None:
        from . import mtf
        arrays, hpos = zctx
        # HTF candles that opened after the sweep's HTF candle and have closed by the confirmation
        found = mtf.htf_entry_zone(arrays, hpos[max(s0 - 1, 0)] + 1, hpos[u], ztype, min_gap)
        if found is not None:
            z = (u, found[0], found[1])
    elif ztype == "fvg":
        for k in range(u, s0, -1):
            if k >= 2 and L[k] - H[k - 2] >= min_gap:
                z = (k, H[k - 2], L[k])
                break
    elif ztype == "order_block":
        for k in range(u - 1, s0 - 1, -1):
            if C[k] < O[k]:
                z = (k, L[k], H[k])
                break
    elif ztype == "ote":
        hi = H[s0:u + 1].max()
        lo = pending["extreme"]
        z = (u, hi - 0.79 * (hi - lo), hi - 0.62 * (hi - lo))
        entry = hi - 0.705 * (hi - lo) if mode == "ce" else z[2]
    if z is None:
        return None
    bump("zone_found")
    if ztype != "ote":
        entry = (z[1] + z[2]) / 2 if mode == "ce" else z[2]
    stop = pending["extreme"] - buf
    risk_pips = (entry - stop) / PIP
    if not (p.min_risk_pips <= risk_pips <= p.max_risk_pips):
        return None
    bump("risk_ok")
    if target["type"] == "rr":
        tgt = entry + target["value"] * (entry - stop)
    else:
        tgt = tgt_level[u]
        if not np.isfinite(tgt) or (tgt - entry) < target.get("min_rr", 1.0) * (entry - stop):
            return None
    bump("target_ok")
    return {"sweep_idx": s0, "zone_idx": z[0], "zone_type": ztype, "zone_bottom": z[1], "zone_top": z[2],
            "fvg_idx": z[0], "fvg_bottom": z[1], "fvg_top": z[2],
            "swept_level": pending["swept_level"], "entry": entry, "stop": stop, "target": tgt,
            "risk_pips": risk_pips}
