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
    """Inputs for first/second-order duration, rolldown, convexity & carry scenario."""

    ytm_pct: float
    mod_duration: float
    horizon_months: float
    bench_shift_bp: float = 0.0
    spread_shift_bp: float = 0.0
    leverage_ratio: float = 1.0
    funding_rate_pct: float = 1.50
    convexity: float = 0.0
    rolldown_annual_bp: float = 0.0
    trading_cost_bp: float = 0.0
    credit_loss_annual_bp: float = 0.0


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
    rolldown_pnl_pct: float = 0.0
    convexity_pnl_pct: float = 0.0
    cost_and_credit_pct: float = 0.0


def estimate_curve_rolldown_and_convexity(
    ytm_by_tenor: dict[str, float],
    tenor: str,
    mod_duration: float | None = None,
) -> dict[str, float]:
    """Estimate annual rolldown return (BP) from local curve slope and approximate bullet convexity."""
    dur = float(mod_duration if mod_duration is not None else DEFAULT_MOD_DURATION_BY_TENOR.get(tenor, 2.75))
    tenor_years = {"1Y": 1.0, "2Y": 2.0, "3Y": 3.0, "5Y": 5.0, "7Y": 7.0, "10Y": 10.0}
    anchor_prev = {"2Y": "1Y", "3Y": "2Y", "5Y": "3Y", "7Y": "5Y", "10Y": "7Y"}

    rolldown_bp = 0.0
    if tenor in anchor_prev and tenor in ytm_by_tenor and anchor_prev[tenor] in ytm_by_tenor:
        prev_t = anchor_prev[tenor]
        dt = tenor_years[tenor] - tenor_years[prev_t]
        if dt > 0:
            slope_bp_per_yr = ((float(ytm_by_tenor[tenor]) - float(ytm_by_tenor[prev_t])) / dt) * 100.0
            rolldown_bp = dur * slope_bp_per_yr
    elif tenor == "1Y" and "1Y" in ytm_by_tenor and "2Y" in ytm_by_tenor:
        slope_bp_per_yr = (float(ytm_by_tenor["2Y"]) - float(ytm_by_tenor["1Y"])) * 100.0 * 0.5
        rolldown_bp = dur * slope_bp_per_yr

    convexity = round(dur * (dur + 1.0), 2)
    return {
        "rolldown_annual_bp": round(rolldown_bp, 2),
        "convexity": convexity,
    }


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
    rolldown_pnl = (float(inp.rolldown_annual_bp) / 100.0) * years
    bench_pnl = -float(inp.mod_duration) * (float(inp.bench_shift_bp) / 100.0)
    spread_pnl = -float(inp.mod_duration) * (float(inp.spread_shift_bp) / 100.0)
    total_shift_dec = (float(inp.bench_shift_bp) + float(inp.spread_shift_bp)) / 10000.0
    convexity_pnl = 0.5 * float(inp.convexity) * (total_shift_dec ** 2) * 100.0
    cost_and_credit = -(float(inp.trading_cost_bp) / 100.0) - (float(inp.credit_loss_annual_bp) / 100.0) * years
    unlevered_total = static_carry + rolldown_pnl + bench_pnl + spread_pnl + convexity_pnl + cost_and_credit

    # Breakeven spread shift (BP) at which first-order return equals 0 given bench_shift_bp, rolldown, and cost drag
    breakeven_bp = ((static_carry + rolldown_pnl + bench_pnl + cost_and_credit) / float(inp.mod_duration)) * 100.0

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
        rolldown_pnl_pct=round(rolldown_pnl, 4),
        convexity_pnl_pct=round(convexity_pnl, 4),
        cost_and_credit_pct=round(cost_and_credit, 4),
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
                    convexity=base_input.convexity,
                    rolldown_annual_bp=base_input.rolldown_annual_bp,
                    trading_cost_bp=base_input.trading_cost_bp,
                    credit_loss_annual_bp=base_input.credit_loss_annual_bp,
                )
            )
            row_vals[float(bm)] = res.levered_total_return_pct if use_levered else res.unlevered_total_return_pct
        rows[float(sp)] = row_vals

    matrix = pd.DataFrame.from_dict(rows, orient="index")
    matrix.index.name = "信用利差变动(BP)"
    matrix.columns = [f"{int(c):+d} BP" if c != 0 else "0 BP" for c in matrix.columns]
    matrix.index = [f"{int(i):+d} BP" if i != 0 else "0 BP" for i in matrix.index]
    return matrix
