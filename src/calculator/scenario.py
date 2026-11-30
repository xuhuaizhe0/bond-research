"""Scenario return, duration P&L, breakeven spread, and leverage calculator."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np
import pandas as pd

DEFAULT_MOD_DURATION_BY_TENOR: dict[str, float] = {
    "1Y": 0.95,
    "2Y": 1.85,
    "3Y": 2.75,
    "5Y": 4.45,
    "7Y": 6.00,
    "10Y": 8.20,
}


@dataclass(frozen=True)
class ScenarioInput:
    """Inputs for first-order duration & carry holding-period return scenario."""

    ytm_pct: float
    mod_duration: float
    horizon_months: float
    bench_shift_bp: float = 0.0
    spread_shift_bp: float = 0.0
    leverage_ratio: float = 1.0
    funding_rate_pct: float = 1.50


@dataclass(frozen=True)
class ScenarioResult:
    """Decomposed return components (%) and breakeven spread widening (BP)."""

    static_carry_pct: float
    bench_rate_pnl_pct: float
    spread_pnl_pct: float
    unlevered_total_return_pct: float
    levered_total_return_pct: float
    funding_cost_pct: float
    breakeven_spread_bp: float


def evaluate_return_scenario(inp: ScenarioInput) -> ScenarioResult:
    """Evaluate first-order holding-period return and breakeven spread widening.

    Approximation:
        TotalReturn ≈ YTM*(T/12) - ModDuration*(Δy_bench + Δspread)/100
    """
    if inp.mod_duration <= 0:
        raise ValueError("修正久期必须大于 0")
    if inp.horizon_months <= 0:
        raise ValueError("持有期限必须大于 0")
    if inp.leverage_ratio < 1.0:
        raise ValueError("杠杆倍数不能小于 1.0")

    years = float(inp.horizon_months) / 12.0
    static_carry = float(inp.ytm_pct) * years
    bench_pnl = -float(inp.mod_duration) * (float(inp.bench_shift_bp) / 100.0)
    spread_pnl = -float(inp.mod_duration) * (float(inp.spread_shift_bp) / 100.0)
    unlevered_total = static_carry + bench_pnl + spread_pnl

    # Breakeven spread shift (BP) at which unlevered total return equals 0 given bench_shift_bp
    breakeven_bp = ((static_carry + bench_pnl) / float(inp.mod_duration)) * 100.0

    extra_lev = float(inp.leverage_ratio) - 1.0
    funding_cost = extra_lev * float(inp.funding_rate_pct) * years
    levered_total = float(inp.leverage_ratio) * unlevered_total - funding_cost

    return ScenarioResult(
        static_carry_pct=round(static_carry, 4),
        bench_rate_pnl_pct=round(bench_pnl, 4),
        spread_pnl_pct=round(spread_pnl, 4),
        unlevered_total_return_pct=round(unlevered_total, 4),
        levered_total_return_pct=round(levered_total, 4),
        funding_cost_pct=round(funding_cost, 4),
        breakeven_spread_bp=round(breakeven_bp, 2),
    )


def build_scenario_matrix(
    base_input: ScenarioInput,
    *,
    bench_shifts_bp: Sequence[float] = (-50, -25, 0, 25, 50),
    spread_shifts_bp: Sequence[float] = (-40, -20, 0, 20, 40, 60, 80),
    use_levered: bool = False,
) -> pd.DataFrame:
    """Build a 2D return matrix indexed by credit spread shift (BP) and columns by benchmark shift (BP)."""
    rows: dict[float, dict[float, float]] = {}
    for sp in spread_shifts_bp:
        row_vals: dict[float, float] = {}
        for bm in bench_shifts_bp:
            res = evaluate_return_scenario(
                ScenarioInput(
                    ytm_pct=base_input.ytm_pct,
                    mod_duration=base_input.mod_duration,
                    horizon_months=base_input.horizon_months,
                    bench_shift_bp=bm,
                    spread_shift_bp=sp,
                    leverage_ratio=base_input.leverage_ratio,
                    funding_rate_pct=base_input.funding_rate_pct,
                )
            )
            row_vals[float(bm)] = res.levered_total_return_pct if use_levered else res.unlevered_total_return_pct
        rows[float(sp)] = row_vals

    matrix = pd.DataFrame.from_dict(rows, orient="index")
    matrix.index.name = "信用利差变动(BP)"
    matrix.columns = [f"{int(c):+d} BP" if c != 0 else "0 BP" for c in matrix.columns]
    matrix.index = [f"{int(i):+d} BP" if i != 0 else "0 BP" for i in matrix.index]
    return matrix
