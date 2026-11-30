"""Spread calculation, alerts, scenario pricing, and historical event study modules."""

from .alerts import AlertItem, evaluate_alerts
from .backtest import compute_forward_holding_stats, compute_wealth_nav_comparison
from .events import build_event_trajectories, compute_event_study_summary
from .regional import compute_regional_analytics
from .scenario import (
    DEFAULT_MOD_DURATION_BY_TENOR,
    ScenarioInput,
    ScenarioResult,
    build_scenario_matrix,
    evaluate_return_scenario,
)
from .spreads import (
    METRIC_COLUMNS,
    build_thermometer_table,
    compute_all_spreads,
    compute_rolling_percentiles,
    empty_metrics_frame,
    pick_primary_rating_spread,
    resolve_pct_column,
)
from .v2_bundle import REGIONAL_TEMPLATE_CSV, build_v2_analytics_bundle

__all__ = [
    "AlertItem",
    "DEFAULT_MOD_DURATION_BY_TENOR",
    "METRIC_COLUMNS",
    "ScenarioInput",
    "ScenarioResult",
    "build_event_trajectories",
    "build_scenario_matrix",
    "build_thermometer_table",
    "compute_all_spreads",
    "compute_event_study_summary",
    "compute_forward_holding_stats",
    "compute_regional_analytics",
    "compute_rolling_percentiles",
    "compute_wealth_nav_comparison",
    "empty_metrics_frame",
    "evaluate_alerts",
    "evaluate_return_scenario",
    "pick_primary_rating_spread",
    "REGIONAL_TEMPLATE_CSV",
    "resolve_pct_column",
    "build_v2_analytics_bundle",
]
