"""Strategy and backtest parameters.

Every rule that is normally "discretionary" in ICT/SMC trading is pinned down
here as an explicit number, so the test is reproducible and can't be
re-interpreted after the fact.
"""
from dataclasses import dataclass, field, asdict, replace

PIP = 0.0001  # EURUSD pip size


@dataclass(frozen=True)
class Params:
    # --- market structure -------------------------------------------------
    swing_n: int = 3              # fractal width: a swing high needs n lower highs on each side
    # --- setup: liquidity sweep -> market structure shift -> FVG entry ----
    max_bars_to_mss: int = 24     # MSS must happen within this many bars after the sweep (24 x 5m = 2h)
    min_fvg_pips: float = 1.0     # ignore tiny gaps
    entry_mode: str = "ce"        # "ce" = consequent encroachment (50% of FVG), "edge" = first touch of FVG
    stop_buffer_pips: float = 1.0 # stop goes this far beyond the sweep extreme
    rr: float = 2.0               # take-profit as a multiple of risk (R)
    min_risk_pips: float = 3.0
    max_risk_pips: float = 30.0
    entry_window_bars: int = 12   # limit order is cancelled if not filled within 1h of the MSS
    max_hold_bars: int = 96       # time stop: close the trade after 8h
    # --- sessions (New York local time, DST-aware) ------------------------
    killzones: tuple = (("london", 2, 5), ("ny_am", 7, 10))
    use_killzones: bool = True    # sweep must happen inside a killzone
    # --- costs ------------------------------------------------------------
    cost_pips: float = 1.0        # round-trip spread + commission, deducted from every trade

    def to_dict(self):
        return asdict(self)

    def with_(self, **kw):
        return replace(self, **kw)


@dataclass(frozen=True)
class StudyConfig:
    timeframe: str = "5min"
    in_sample_end: str = "2020-12-31"     # parameters are chosen ONLY on data up to here
    n_random_sims: int = 300              # random-entry baseline simulations
    n_bootstrap: int = 10_000
    n_monte_carlo: int = 5_000
    risk_per_trade_pct: float = 1.0       # for drawdown / prop-firm simulation
    prop_target_pct: float = 8.0          # typical prop challenge: +8% target ...
    prop_max_loss_pct: float = 10.0       # ... before -10% max loss
    grid: dict = field(default_factory=lambda: {
        "swing_n": [2, 3, 5],
        "rr": [1.5, 2.0, 3.0],
        "entry_mode": ["ce", "edge"],
    })
    seed: int = 42
