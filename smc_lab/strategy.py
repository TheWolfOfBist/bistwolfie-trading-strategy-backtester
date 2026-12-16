"""The ICT 'Sweep -> MSS -> FVG' model as explicit, testable rules.

LONG setup (the short side is the exact mirror image):
  1. SWEEP  : inside a killzone, price trades below the most recent confirmed,
              still-intact swing low (sell-side liquidity is taken).
  2. MSS    : within `max_bars_to_mss` bars, a candle CLOSES above the most
              recent confirmed swing high (market structure shift).
  3. FVG    : the latest bullish fair value gap printed between the sweep and
              the MSS candle (>= min_fvg_pips) is the entry zone.
  4. ORDER  : buy limit at the FVG's 50% (CE) or top edge; stop below the sweep
              extreme (+buffer); target = entry + rr * risk.
  5. MANAGE : order expires after `entry_window_bars`; trade exits at stop,
              target, or the time stop. If stop and target are both touched in
              the same bar we assume the STOP was hit first (conservative).

Implementation trick: the short side is run through the very same code on a
price series multiplied by -1 (highs become lows), so long and short logic
can never drift apart.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import PIP, Params
from .structure import swing_flags, bullish_fvg, killzone_labels


def _mirror(h, l, c, direction):
    return (h, l, c) if direction == 1 else (-l, -h, -c)


def find_setups(h, l, c, kz, p: Params, direction: int):
    """Scan bars once and return candidate orders (no execution yet)."""
    H, L, C = _mirror(h, l, c, direction)
    sh, sl = swing_flags(H, L, p.swing_n)
    n = p.swing_n
    setups = []
    last_sh = None          # (idx, price) most recent confirmed swing high
    live_sl = None          # (idx, price) most recent confirmed swing low not yet swept
    pending = None          # sweep waiting for MSS
    for t in range(len(H)):
        i = t - 1 - n       # newest swing that is fully confirmed by the close of bar t-1
        if i >= n:
            if sh[i]:
                last_sh = (i, H[i])
                if pending is not None and H[i] < pending["mss_level"] and i >= pending["sweep_idx"] - n:
                    pending["mss_level"] = H[i]   # a fresher lower-high becomes the MSS trigger
            if sl[i]:
                live_sl = (i, L[i])

        if pending is not None:
            pending["extreme"] = min(pending["extreme"], L[t])
            if C[t] > pending["mss_level"]:
                s = _build_order(H, L, pending, t, p)
                if s is not None:
                    s.update(direction=direction, killzone=kz[pending["sweep_idx"]])
                    setups.append(s)
                pending = None
                continue
            if t - pending["sweep_idx"] >= p.max_bars_to_mss:
                pending = None

        if live_sl is not None and L[t] < live_sl[1]:
            in_kz = (kz[t] != "") or not p.use_killzones
            if pending is None and in_kz and last_sh is not None and last_sh[1] > live_sl[1]:
                pending = {"sweep_idx": t, "swept_level": live_sl[1],
                           "extreme": L[t], "mss_level": last_sh[1]}
            live_sl = None   # liquidity is gone either way
    return setups


def _build_order(H, L, pending, mss_idx, p: Params):
    s0 = pending["sweep_idx"]
    fvg, fvg_k = None, None
    for k in range(mss_idx, s0, -1):      # latest gap first
        g = bullish_fvg(H, L, k)
        if g is not None and (g[1] - g[0]) >= p.min_fvg_pips * PIP:
            fvg, fvg_k = g, k
            break
    if fvg is None:
        return None
    entry = (fvg[0] + fvg[1]) / 2 if p.entry_mode == "ce" else fvg[1]
    stop = pending["extreme"] - p.stop_buffer_pips * PIP
    risk_pips = (entry - stop) / PIP
    if not (p.min_risk_pips <= risk_pips <= p.max_risk_pips):
        return None
    return {"sweep_idx": s0, "mss_idx": mss_idx, "fvg_idx": fvg_k,
            "fvg_bottom": fvg[0], "fvg_top": fvg[1], "swept_level": pending["swept_level"],
            "entry": entry, "stop": stop, "target": entry + p.rr * (entry - stop),
            "risk_pips": risk_pips}


def simulate_exit(H, L, C, entry, stop, target, start, max_hold):
    """First-touch exit for a long position opened during bar `start`.

    On the fill bar only the stop is checked (we cannot know if the high came
    before the fill). Returns (exit_idx, exit_price, reason).
    """
    end = min(start + max_hold, len(H) - 1)
    hit_stop = L[start:end + 1] <= stop
    hit_tgt = H[start:end + 1] >= target
    hit_tgt[0] = False
    s = np.argmax(hit_stop) if hit_stop.any() else None
    g = np.argmax(hit_tgt) if hit_tgt.any() else None
    if s is not None and (g is None or s <= g):
        return start + s, stop, "stop"
    if g is not None:
        return start + g, target, "target"
    return end, C[end], "time"


class ExecFeed:
    """Price feed used for order fills and exits.

    Signals come from the signal timeframe (e.g. 5m). If 1-minute data is
    supplied, fills and stop/target hits are resolved minute by minute, which
    removes most of the "which came first inside the candle?" ambiguity.
    """
    def __init__(self, bars: pd.DataFrame, m1: pd.DataFrame | None = None):
        src = bars if m1 is None else m1
        self.index = src.index
        self.h, self.l, self.c = (src[k].to_numpy(float) for k in ("high", "low", "close"))
        self.k = 1 if m1 is None else max(int(round((bars.index[1:] - bars.index[:-1]).min() / (m1.index[1:] - m1.index[:-1]).min())), 1)
        self.sig_to_exec = np.searchsorted(self.index, bars.index)              # first exec bar of each signal bar
        self.exec_to_sig = np.searchsorted(bars.index, self.index, side="right") - 1
        self.views = {1: (self.h, self.l, self.c), -1: (-self.l, -self.h, -self.c)}


PRICE_KEYS = ("entry", "stop", "target", "fvg_bottom", "fvg_top", "zone_bottom", "zone_top", "swept_level")


def execute(setups, feed: ExecFeed, n_sig: int, p: Params):
    """Turn setups into trades, one position at a time.

    A setup is either a LIMIT order (SMC model: wait for price to come back to
    the FVG) or a MARKET order (condition-based strategies: enter at the close
    of the signal candle).
    """
    key = lambda s: s.get("signal_idx", s.get("mss_idx"))
    setups = sorted(setups, key=key)
    trades, busy_until = [], -1
    for s in setups:
        sig = key(s)
        if sig <= busy_until or sig + 1 >= n_sig:
            continue
        H, L, C = feed.views[s["direction"]]
        a = feed.sig_to_exec[sig + 1]
        if s.get("order", "limit") == "market":
            fill = a
        else:
            b = min(a + p.entry_window_bars * feed.k - 1, len(H) - 1)
            fill = None
            for v in range(a, b + 1):
                if L[v] <= s["entry"]:
                    fill = v
                    break
                if H[v] >= s["target"]:
                    break             # move happened without us: order cancelled
            if fill is None:
                continue
        x, px, reason = simulate_exit(H, L, C, s["entry"], s["stop"], s["target"], fill, p.max_hold_bars * feed.k)
        gross_pips = (px - s["entry"]) / PIP
        net_r = (gross_pips - p.cost_pips) / s["risk_pips"]
        busy_until = feed.exec_to_sig[x]
        d = s["direction"]
        t = {**s, "signal_idx": sig}
        for k in PRICE_KEYS:
            if k in t:
                t[k] = d * t[k]
        t.update(fill_idx=int(feed.exec_to_sig[fill]), exit_idx=int(feed.exec_to_sig[x]),
                 fill_time=feed.index[fill], exit_time=feed.index[x], exit_price=d * px, exit_reason=reason,
                 reward_pips=(s["target"] - s["entry"]) / PIP, gross_pips=gross_pips, r=net_r)
        trades.append(t)
    return trades


def run_strategy(bars: pd.DataFrame, p: Params, m1: pd.DataFrame | None = None) -> pd.DataFrame:
    h, l, c = (bars[k].to_numpy(float) for k in ("high", "low", "close"))
    kz = killzone_labels(bars.index, p.killzones)
    setups = find_setups(h, l, c, kz, p, 1) + find_setups(h, l, c, kz, p, -1)
    feed = ExecFeed(bars, m1)
    trades = pd.DataFrame(execute(setups, feed, len(bars), p))
    if trades.empty:
        return trades
    trades["sweep_time"] = bars.index[trades["sweep_idx"].to_numpy()]
    trades["mss_time"] = bars.index[trades["mss_idx"].to_numpy()]
    trades["side"] = np.where(trades["direction"] == 1, "long", "short")
    return trades
