"""Spread calculation, alerts, scenario pricing, and historical event study modules."""

from .alerts import AlertItem, evaluate_alerts
from .events import build_event_trajectories, compute_event_study_summary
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
    "compute_rolling_percentiles",
    "empty_metrics_frame",
    "evaluate_alerts",
    "evaluate_return_scenario",
    "pick_primary_rating_spread",
    "resolve_pct_column",
]
