"""Visualization components and static report exporters."""

from .charts import (
    TIMEFRAME_OFFSETS,
    filter_by_timeframe,
    plot_adjacent_rating_spreads,
    plot_credit_spread_history,
    plot_cts_decomposition,
    plot_event_trajectories,
    plot_funding_and_carry,
    plot_rating_spread_monitor,
    plot_scenario_heatmap,
    plot_term_spread_history,
)
from .report import build_report_html, export_html_report, render_thermometer_html

__all__ = [
    "TIMEFRAME_OFFSETS",
    "build_report_html",
    "export_html_report",
    "filter_by_timeframe",
    "plot_adjacent_rating_spreads",
    "plot_credit_spread_history",
    "plot_cts_decomposition",
    "plot_event_trajectories",
    "plot_funding_and_carry",
    "plot_rating_spread_monitor",
    "plot_scenario_heatmap",
    "plot_term_spread_history",
    "render_thermometer_html",
]
