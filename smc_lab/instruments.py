"""Tradable instruments and their units.

The engine works in "engine units" where one pip of the instrument equals 0.0001,
so every rule written in pips (stop buffers, minimum FVG size, risk limits, costs)
means the same thing on every market. Prices are scaled on the way in and scaled
back for anything a person reads (charts, levels).

  EURUSD  1 pip   = 0.0001
  XAUUSD  1 pip   = $0.10   (gold moves ~$20-40 a day, i.e. 200-400 pips)
  NAS100  1 point = 1.0 index point
"""
from __future__ import annotations

from dataclasses import dataclass

ENGINE_PIP = 0.0001


@dataclass(frozen=True)
class Instrument:
    symbol: str          # name used in strategy specs and the UI
    title: str
    histdata: str        # HistData.com pair code
    pip: float           # price change of one pip / point
    unit: str            # what a "pip" is called for this market
    cost_pips: float     # default round-trip spread + commission, in pips
    min_risk_pips: float # default stop-size limits for intraday setups, in pips
    max_risk_pips: float
    start_year: int      # first full year of free 1-minute data used

    @property
    def scale(self) -> float:
        """Multiply real prices by this to get engine units."""
        return ENGINE_PIP / self.pip

    @property
    def grid(self) -> int:
        """Storage resolution: 1/10 of a pip, as integers per price unit."""
        return int(round(10 / self.pip))


INSTRUMENTS = {
    "EURUSD": Instrument("EURUSD", "Euro / US dollar", "eurusd", 0.0001, "pips", 1.0, 3.0, 30.0, 2015),
    "XAUUSD": Instrument("XAUUSD", "Gold / US dollar", "xauusd", 0.1, "pips ($0.10)", 3.0, 10.0, 150.0, 2015),
    "NAS100": Instrument("NAS100", "Nasdaq 100 index", "nsxusd", 1.0, "points", 1.5, 5.0, 80.0, 2015),
}
ALIASES = {"EUR/USD": "EURUSD", "EU": "EURUSD", "GOLD": "XAUUSD", "XAU": "XAUUSD", "XAU/USD": "XAUUSD",
           "NASDAQ": "NAS100", "NAS": "NAS100", "NQ": "NAS100", "US100": "NAS100", "USTEC": "NAS100",
           "NSXUSD": "NAS100", "NDX": "NAS100"}


def get(symbol: str) -> Instrument:
    s = str(symbol).upper().replace(" ", "")
    s = ALIASES.get(s, s)
    if s not in INSTRUMENTS:
        raise KeyError(f"unknown market '{symbol}'. Available: {', '.join(INSTRUMENTS)}")
    return INSTRUMENTS[s]


def to_engine(df, inst: Instrument):
    """Real prices -> engine units (1 pip = 0.0001)."""
    return df if inst.scale == 1 else df * inst.scale


def to_real(x, inst: Instrument):
    return x if inst.scale == 1 else x / inst.scale
