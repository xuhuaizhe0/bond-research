"""Starlette + Uvicorn local web server for the LGFV credit spread research website."""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import math
from pathlib import Path
import sys
import threading
import time
from typing import Any
from urllib.parse import quote
import webbrowser

import numpy as np
import pandas as pd
import plotly
import plotly.io as pio
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
import uvicorn

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.calculator.alerts import evaluate_alerts
from src.calculator.events import build_event_trajectories, build_single_event_cross_rating, compute_event_study_summary
from src.calculator.regional import build_city_spreads_bundle
from src.calculator.scenario import (
    DEFAULT_MOD_DURATION_BY_TENOR,
    ScenarioInput,
    build_scenario_matrix,
    estimate_curve_rolldown_and_convexity,
    evaluate_return_scenario,
)
from src.calculator.spreads import (
    build_thermometer_table,
    compute_funding_percentiles,
    pick_primary_rating_spread,
    resolve_pct_column,
)
from src.calculator.v2_bundle import build_v2_analytics_bundle
from src.config import load_config, resolve_paths
from src.fetcher.manager import YieldDataManager
from src.visualizer.charts import (
    TIMEFRAME_OFFSETS,
    plot_adjacent_rating_spreads,
    plot_credit_spread_history,
    plot_cts_decomposition,
    plot_event_trajectories,
    plot_funding_and_carry,
    plot_rating_spread_monitor,
    plot_scenario_heatmap,
    plot_term_spread_history,
)
from src.visualizer.report import build_report_html

WEB_DIR = PROJECT_ROOT / "web"
PLOTLY_JS_PATH = Path(plotly.__file__).resolve().parent / "package_data" / "plotly.min.js"


def _clean_json(obj: Any) -> Any:
    """Recursively sanitize numpy/pandas/NaN/Inf values for strict JSON serialization."""
    if obj is None or obj is pd.NA:
        return None
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        val = float(obj)
        return None if (math.isnan(val) or math.isinf(val)) else val
    if isinstance(obj, (pd.Timestamp,)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): _clean_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean_json(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return [_clean_json(v) for v in obj.tolist()]
    if pd.isna(obj):
        return None
    return obj


def _json_response(payload: Any, status_code: int = 200) -> Response:
    cleaned = _clean_json(payload)
    body = json.dumps(cleaned, ensure_ascii=False, allow_nan=False)
    return Response(content=body, status_code=status_code, media_type="application/json; charset=utf-8")


def _fig_to_dict(fig: Any) -> dict[str, Any]:
    fig.update_layout(
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        font=dict(family="Inter, 'PingFang SC', 'Microsoft YaHei', sans-serif", color="#0f172a"),
    )
    raw = json.loads(pio.to_json(fig))
    return _clean_json(raw)


def _df_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    if df is None or df.empty:
        return []
    return _clean_json(df.to_dict(orient="records"))


class DataStore:
    """Thread-safe mtime-aware data loader for processed parquet and status JSON files."""

    def __init__(self, config_path: Path | None = None) -> None:
        self._lock = threading.Lock()
        self._config_path = config_path
        self._last_marker: tuple[float, float, float] = (-1.0, -1.0, -1.0)
        self._config: dict[str, Any] = {}
        self._metrics_df: pd.DataFrame = pd.DataFrame()
        self._funding_df: pd.DataFrame = pd.DataFrame()
        self._revision_df: pd.DataFrame = pd.DataFrame()
        self._wealth_df: pd.DataFrame = pd.DataFrame()
        self._macro_df: pd.DataFrame = pd.DataFrame()
        self._regional_df: pd.DataFrame = pd.DataFrame()
        self._yield_df: pd.DataFrame = pd.DataFrame()
        self._city_df: pd.DataFrame = pd.DataFrame()
        self._status: dict[str, Any] = {}
        self.reload(force=True)

    def _marker_for_paths(self, status_path: Path, metrics_path: Path, cfg_path: Path) -> tuple[float, float, float]:
        s_m = status_path.stat().st_mtime if status_path.exists() else 0.0
        m_m = metrics_path.stat().st_mtime if metrics_path.exists() else 0.0
        c_m = cfg_path.stat().st_mtime if cfg_path.exists() else 0.0
        return (s_m, m_m, c_m)

    def reload(self, *, force: bool = False) -> None:
        with self._lock:
            cfg = load_config(self._config_path)
            paths = resolve_paths(cfg)
            cfg_file = self._config_path or (PROJECT_ROOT / "config.yaml")
            marker = self._marker_for_paths(paths.status_file, paths.spread_metrics_file, cfg_file)
            if not force and marker == self._last_marker:
                return
            mgr = YieldDataManager(cfg, paths)
            self._config = cfg
            self._metrics_df = mgr.load_spread_metrics()
            self._funding_df = mgr.load_funding_rates()
            self._revision_df = mgr.load_revision_log()
            self._wealth_df = mgr.load_wealth_indices()
            self._macro_df = mgr.load_macro_drivers()
            self._regional_df = mgr.load_regional_spreads()
            self._yield_df = mgr.load_yield_curves()
            self._city_df = mgr.load_city_spreads()
            self._status = mgr.load_status()
            self._last_marker = marker

    def snapshot(self) -> tuple[dict[str, Any], pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, Any]]:
        self.reload(force=False)
        with self._lock:
            return self._config, self._metrics_df, self._funding_df, self._revision_df, self._status

    def snapshot_v2(self) -> tuple[dict[str, Any], pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        self.reload(force=False)
        with self._lock:
            return self._config, self._metrics_df, self._wealth_df, self._macro_df, self._regional_df

    def snapshot_city(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        self.reload(force=False)
        with self._lock:
            return self._city_df, self._yield_df


class UpdateRunner:
    """Coordinate background incremental/full updates without blocking HTTP requests."""

    def __init__(self, store: DataStore) -> None:
        self._store = store
        self._lock = threading.Lock()
        self._state: dict[str, Any] = {
            "state": "idle",
            "mode": None,
            "started_at": None,
            "finished_at": None,
            "elapsed_sec": None,
            "latest_trade_date": None,
            "error": None,
        }

    def status(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def start(self, mode: str = "incremental", source: str = "auto") -> tuple[bool, dict[str, Any]]:
        with self._lock:
            if self._state["state"] == "running":
                return False, dict(self._state)
            self._state = {
                "state": "running",
                "mode": mode,
                "started_at": datetime.now().isoformat(timespec="seconds"),
                "finished_at": None,
                "elapsed_sec": None,
                "latest_trade_date": None,
                "error": None,
            }
            snapshot = dict(self._state)

        t = threading.Thread(target=self._run_job, args=(mode, source), daemon=True)
        t.start()
        return True, snapshot

    def _run_job(self, mode: str, source: str) -> None:
        t0 = time.perf_counter()
        try:
            cfg = load_config(self._store._config_path)
            paths = resolve_paths(cfg)
            mgr = YieldDataManager(cfg, paths)
            res = mgr.update(mode=mode, source=source)
            self._store.reload(force=True)
            elapsed = round(time.perf_counter() - t0, 2)
            with self._lock:
                self._state.update({
                    "state": "done",
                    "finished_at": datetime.now().isoformat(timespec="seconds"),
                    "elapsed_sec": elapsed,
                    "latest_trade_date": res.get("latest_trade_date"),
                    "error": None,
                })
        except Exception as exc:
            elapsed = round(time.perf_counter() - t0, 2)
            with self._lock:
                self._state.update({
                    "state": "error",
                    "finished_at": datetime.now().isoformat(timespec="seconds"),
                    "elapsed_sec": elapsed,
                    "error": str(exc),
                })


def _latest_row(df: pd.DataFrame) -> pd.Series | None:
    if df is None or df.empty:
        return None
    return df.sort_values("date").iloc[-1]


def _build_ytm_presets(metrics_df: pd.DataFrame, benchmark: str = "CDB") -> dict[str, dict[str, float]]:
    if metrics_df is None or metrics_df.empty:
        return {}
    sub = metrics_df[
        (metrics_df["metric_type"] == "credit_spread")
        & (metrics_df["benchmark"] == benchmark)
    ]
    if sub.empty:
        return {}
    latest = sub.sort_values("date").groupby(["rating", "tenor"], as_index=False).last()
    presets: dict[str, dict[str, float]] = {}
    for _, row in latest.iterrows():
        rating = str(row["rating"])
        tenor = str(row["tenor"])
        ytm = row.get("yield_pct")
        if pd.notna(ytm):
            presets.setdefault(rating, {})[tenor] = round(float(ytm), 4)
    return presets


def create_app(config_path: Path | None = None) -> Starlette:
    """Build and configure the Starlette application."""
    store = DataStore(config_path=config_path)
    updater = UpdateRunner(store)

    async def api_health(request: Request) -> Response:
        _, metrics_df, _, _, status = store.snapshot()
        latest_dt = status.get("latest_trade_date") or (
            str(metrics_df["date"].max()) if not metrics_df.empty else None
        )
        return _json_response({"status": "ok", "latest_trade_date": latest_dt})

    async def api_bootstrap(request: Request) -> Response:
        cfg, metrics_df, funding_df, _, status = store.snapshot()
        alerts = [a.to_dict() for a in evaluate_alerts(metrics_df, cfg, funding_df=funding_df, status=status)]
        latest_r007 = 1.50
        if funding_df is not None and not funding_df.empty:
            r7 = funding_df[funding_df["rate_key"] == "R007"].sort_values("date")
            if not r7.empty:
                latest_r007 = round(float(r7["rate_pct"].iloc[-1]), 4)

        xc = status.get("ifind_cross_check", {})
        primary_bench = cfg.get("benchmarks", {}).get("primary", "CDB")
        ytm_presets = _build_ytm_presets(metrics_df, benchmark=primary_bench)
        rolldown_presets: dict[str, dict[str, dict[str, float]]] = {}
        for r_k, t_map in ytm_presets.items():
            rolldown_presets[r_k] = {
                t_k: estimate_curve_rolldown_and_convexity(t_map, t_k, DEFAULT_MOD_DURATION_BY_TENOR.get(t_k, 2.75))
                for t_k in t_map
            }
        payload = {
            "project_name": cfg.get("project_name", "中国城投债信用利差监控与定价研究系统"),
            "calc_version": status.get("calc_version") or str(cfg.get("calc_version", "2.1.0")),
            "target_ratings": list(cfg.get("target_ratings", ["AAA", "AA+", "AA", "AA(2)", "AA-"])),
            "display_tenors": list(cfg.get("display_tenors", ["1Y", "3Y", "5Y"])),
            "extra_tenors": ["1Y", "2Y", "3Y", "5Y", "7Y", "10Y"],
            "timeframes": list(TIMEFRAME_OFFSETS.keys()),
            "pct_windows": [
                {"value": "1", "label": "近 1 年"},
                {"value": "3", "label": "近 3 年"},
                {"value": "5", "label": "近 5 年"},
                {"value": "since_2015", "label": "2015至今 (完整周期)"},
                {"value": "post_2023h2", "label": "2023H2至今 (化债后)"},
            ],
            "historical_events": cfg.get("historical_events", []),
            "default_durations": DEFAULT_MOD_DURATION_BY_TENOR,
            "latest_r007": latest_r007,
            "ytm_presets": ytm_presets,
            "rolldown_presets": rolldown_presets,
            "funding_percentiles": status.get("funding_percentiles") or compute_funding_percentiles(funding_df),
            "yield_anomalies": status.get("yield_anomalies", {}),
            "latest_trade_date": status.get("latest_trade_date"),
            "earliest_trade_date": status.get("earliest_trade_date"),
            "active_sources": status.get("active_sources", []),
            "ifind_cross_check": {
                "status": xc.get("status"),
                "max_diff_bp": xc.get("max_diff_bp"),
                "matched_points": xc.get("matched_points"),
            },
            "total_metric_rows": status.get("total_metric_rows", len(metrics_df)),
            "v2_coverage": status.get("v2_coverage", {}),
            "alerts": alerts,
        }
        return _json_response(payload)

    async def api_overview(request: Request) -> Response:
        cfg, metrics_df, funding_df, _, status = store.snapshot()
        q = request.query_params
        benchmark = q.get("benchmark", "CDB")
        tenor = q.get("tenor", "3Y")
        timeframe = q.get("timeframe", "近3年")
        pct_window = q.get("pct_window", "3")
        highlight_rating = q.get("highlight_rating", "AA(2)")
        show_events = q.get("show_events", "1") in ("1", "true", "True")
        extra_tenors = q.get("extra_tenors", "0") in ("1", "true", "True")

        ratings_order = list(cfg.get("target_ratings", ["AAA", "AA+", "AA", "AA(2)", "AA-"]))
        therm_tenors = ["1Y", "2Y", "3Y", "5Y", "7Y", "10Y"] if extra_tenors else list(cfg.get("display_tenors", ["1Y", "3Y", "5Y"]))

        alerts = [a.to_dict() for a in evaluate_alerts(metrics_df, cfg, funding_df=funding_df, status=status)]
        therm_df = build_thermometer_table(
            metrics_df,
            benchmark=benchmark,
            tenors=therm_tenors,
            ratings=ratings_order,
            pct_window=pct_window,
        )
        _, pct_label = resolve_pct_column(pct_window)
        pct_cols = [c for c in (pct_label, "2015至今分位(%)", "化债后分位(%)") if c in therm_df.columns]
        delta_cols = [c for c in ("近1周变动(BP)", "近1月变动(BP)", "YTD变动(BP)") if c in therm_df.columns]

        fig_credit = plot_credit_spread_history(
            metrics_df,
            benchmark=benchmark,
            tenor=tenor,
            highlight_rating=highlight_rating,
            timeframe=timeframe,
            ratings_order=ratings_order,
            events=cfg.get("historical_events") if show_events else None,
        )

        # Summary KPIs
        hl_row = _latest_row(
            metrics_df[
                (metrics_df["metric_type"] == "credit_spread")
                & (metrics_df["benchmark"] == benchmark)
                & (metrics_df["rating"] == highlight_rating)
                & (metrics_df["tenor"] == tenor)
            ]
        )
        primary_pair = pick_primary_rating_spread(metrics_df, tenor=tenor) or "AA(2)-AAA"
        rs_row = _latest_row(
            metrics_df[
                (metrics_df["metric_type"] == "rating_spread")
                & (metrics_df["rating"] == primary_pair)
                & (metrics_df["tenor"] == tenor)
            ]
        )
        dr_row = _latest_row(funding_df[funding_df["rate_key"] == "DR007"]) if not funding_df.empty else None
        r7_row = _latest_row(funding_df[funding_df["rate_key"] == "R007"]) if not funding_df.empty else None

        kpis = {
            "latest_trade_date": status.get("latest_trade_date"),
            "highlight_label": f"{highlight_rating} {tenor} 信用利差",
            "highlight_spread_bp": round(float(hl_row["value_bp"]), 2) if hl_row is not None else None,
            "highlight_delta_20d_bp": round(float(hl_row["delta_20d_bp"]), 2) if hl_row is not None and pd.notna(hl_row["delta_20d_bp"]) else None,
            "highlight_pct_3y": round(float(hl_row["pct_3y"]), 1) if hl_row is not None and pd.notna(hl_row["pct_3y"]) else None,
            "highlight_pct_post": round(float(hl_row["pct_post_2023h2"]), 1) if hl_row is not None and pd.notna(hl_row["pct_post_2023h2"]) else None,
            "rating_pair_label": f"{primary_pair} ({tenor})",
            "rating_spread_bp": round(float(rs_row["value_bp"]), 2) if rs_row is not None else None,
            "rating_spread_delta_20d": round(float(rs_row["delta_20d_bp"]), 2) if rs_row is not None and pd.notna(rs_row["delta_20d_bp"]) else None,
            "rating_spread_zscore": round(float(rs_row["delta_20d_zscore"]), 2) if rs_row is not None and pd.notna(rs_row.get("delta_20d_zscore")) else None,
            "dr007_pct": round(float(dr_row["rate_pct"]), 4) if dr_row is not None else None,
            "r007_pct": round(float(r7_row["rate_pct"]), 4) if r7_row is not None else None,
            "alert_count": len(alerts),
        }

        return _json_response({
            "kpis": kpis,
            "alerts": alerts,
            "thermometer": {
                "columns": list(therm_df.columns),
                "delta_columns": delta_cols,
                "pct_columns": pct_cols,
                "rows": _df_records(therm_df),
            },
            "credit_fig": _fig_to_dict(fig_credit),
        })

    async def api_structure(request: Request) -> Response:
        cfg, metrics_df, funding_df, _, _ = store.snapshot()
        q = request.query_params
        benchmark = q.get("benchmark", "CDB")
        tenor = q.get("tenor", "3Y")
        timeframe = q.get("timeframe", "近3年")
        cts_rating = q.get("cts_rating", "AA(2)")
        cts_pair = q.get("cts_pair", "5Y-1Y")
        rs_pair = q.get("rs_pair", pick_primary_rating_spread(metrics_df, tenor=tenor) or "AA(2)-AAA")

        ratings_order = list(cfg.get("target_ratings", ["AAA", "AA+", "AA", "AA(2)", "AA-"]))
        repricing_thr = float(cfg.get("alerts", {}).get("repricing_20d_bp_threshold", 15.0))

        cts_row = _latest_row(
            metrics_df[
                (metrics_df["metric_type"] == "credit_term_spread")
                & (metrics_df["benchmark"] == benchmark)
                & (metrics_df["rating"] == cts_rating)
                & (metrics_df["tenor"] == cts_pair)
            ]
        )
        rs_row = _latest_row(
            metrics_df[
                (metrics_df["metric_type"] == "rating_spread")
                & (metrics_df["rating"] == rs_pair)
                & (metrics_df["tenor"] == tenor)
            ]
        )
        fs_row = _latest_row(metrics_df[metrics_df["metric_type"] == "funding_spread"])
        carry_row = _latest_row(
            metrics_df[
                (metrics_df["metric_type"] == "leverage_carry")
                & (metrics_df["benchmark"] == "R007")
                & (metrics_df["rating"] == cts_rating)
                & (metrics_df["tenor"] == tenor)
            ]
        )

        summary = {
            "cts": {
                "nominal_term_bp": round(float(cts_row["yield_pct"]), 2) if cts_row is not None else None,
                "bench_term_bp": round(float(cts_row["bench_yield_pct"]), 2) if cts_row is not None else None,
                "cts_bp": round(float(cts_row["value_bp"]), 2) if cts_row is not None else None,
                "cts_delta_20d_bp": round(float(cts_row["delta_20d_bp"]), 2) if cts_row is not None and pd.notna(cts_row["delta_20d_bp"]) else None,
                "cts_pct_3y": round(float(cts_row["pct_3y"]), 1) if cts_row is not None and pd.notna(cts_row["pct_3y"]) else None,
            },
            "rating_spread": {
                "pair": rs_pair,
                "value_bp": round(float(rs_row["value_bp"]), 2) if rs_row is not None else None,
                "delta_20d_bp": round(float(rs_row["delta_20d_bp"]), 2) if rs_row is not None and pd.notna(rs_row["delta_20d_bp"]) else None,
                "zscore_20d": round(float(rs_row["delta_20d_zscore"]), 2) if rs_row is not None and pd.notna(rs_row.get("delta_20d_zscore")) else None,
            },
            "funding": {
                "r007_dr007_bp": round(float(fs_row["value_bp"]), 2) if fs_row is not None else None,
                "carry_vs_r007_bp": round(float(carry_row["value_bp"]), 2) if carry_row is not None else None,
                "carry_label": f"{cts_rating} ({tenor}) - R007",
            },
        }

        fig_cts = plot_cts_decomposition(metrics_df, benchmark=benchmark, rating=cts_rating, term_pair=cts_pair, timeframe=timeframe)
        fig_term = plot_term_spread_history(metrics_df, term_pair=cts_pair, timeframe=timeframe, ratings_order=ratings_order, include_benchmarks=True)
        fig_rs = plot_rating_spread_monitor(metrics_df, pair=rs_pair, tenor=tenor, timeframe=timeframe, repricing_threshold=repricing_thr)
        fig_adj = plot_adjacent_rating_spreads(metrics_df, tenor=tenor, timeframe=timeframe)
        fig_fund = plot_funding_and_carry(funding_df, metrics_df, tenor=tenor, timeframe=timeframe, ratings_order=ratings_order)

        accel_rows: list[dict[str, Any]] = []
        accel_series: dict[str, dict[str, list[Any]]] = {}
        for p_lbl in ("AA(2)-AAA", "AA-AAA", "AA--AAA", "AA+-AAA", "AA-AA+", "AA(2)-AA"):
            p_df = metrics_df[
                (metrics_df["metric_type"].isin(["rating_spread", "adjacent_rating_spread"]))
                & (metrics_df["rating"] == p_lbl)
                & (metrics_df["tenor"] == tenor)
            ].sort_values("date")
            if p_df.empty:
                continue
            lr = p_df.iloc[-1]
            accel_rows.append({
                "pair": p_lbl,
                "value_bp": round(float(lr["value_bp"]), 2) if pd.notna(lr["value_bp"]) else None,
                "delta_20d_bp": round(float(lr["delta_20d_bp"]), 2) if pd.notna(lr["delta_20d_bp"]) else None,
                "accel_20d_bp": round(float(lr["accel_20d_bp"]), 2) if "accel_20d_bp" in lr and pd.notna(lr["accel_20d_bp"]) else None,
                "accel_pos_streak": int(lr["accel_pos_streak"]) if "accel_pos_streak" in lr and pd.notna(lr["accel_pos_streak"]) else 0,
            })
            sub_tf = p_df.tail(252 if timeframe == "近1年" else (120 if timeframe == "近6个月" else 756))
            if "accel_20d_bp" in sub_tf.columns:
                accel_series[p_lbl] = {
                    "dates": sub_tf["date"].tolist(),
                    "a20": [round(float(v), 2) if pd.notna(v) else None for v in sub_tf["accel_20d_bp"]],
                }

        return _json_response({
            "summary": summary,
            "funding_percentiles": compute_funding_percentiles(funding_df),
            "accel_rows": accel_rows,
            "accel_series": accel_series,
            "cts_fig": _fig_to_dict(fig_cts),
            "term_fig": _fig_to_dict(fig_term),
            "rating_fig": _fig_to_dict(fig_rs),
            "adjacent_fig": _fig_to_dict(fig_adj),
            "funding_fig": _fig_to_dict(fig_fund),
        })

    async def api_scenario(request: Request) -> Response:
        try:
            body = await request.json()
        except Exception:
            body = {}
        try:
            inp = ScenarioInput(
                ytm_pct=float(body.get("ytm_pct", 2.40)),
                mod_duration=float(body.get("mod_duration", 2.75)),
                horizon_months=float(body.get("horizon_months", 12.0)),
                bench_shift_bp=float(body.get("bench_shift_bp", 0.0)),
                spread_shift_bp=float(body.get("spread_shift_bp", 30.0)),
                leverage_ratio=float(body.get("leverage_ratio", 1.0)),
                funding_rate_pct=float(body.get("funding_rate_pct", 1.45)),
                convexity=float(body.get("convexity", 0.0)),
                rolldown_annual_bp=float(body.get("rolldown_annual_bp", 0.0)),
                trading_cost_bp=float(body.get("trading_cost_bp", 0.0)),
                credit_loss_annual_bp=float(body.get("credit_loss_annual_bp", 0.0)),
            )
            use_levered = bool(body.get("use_levered_matrix", False))
            res = evaluate_return_scenario(inp)
            matrix = build_scenario_matrix(inp, use_levered=use_levered)
        except ValueError as exc:
            return _json_response({"error": str(exc)}, status_code=400)

        fig_hm = plot_scenario_heatmap(matrix, use_levered=use_levered)
        return _json_response({
            "result": {
                "static_carry_pct": res.static_carry_pct,
                "rolldown_pnl_pct": res.rolldown_pnl_pct,
                "bench_rate_pnl_pct": res.bench_rate_pnl_pct,
                "spread_pnl_pct": res.spread_pnl_pct,
                "convexity_pnl_pct": res.convexity_pnl_pct,
                "cost_and_credit_pct": res.cost_and_credit_pct,
                "unlevered_total_return_pct": res.unlevered_total_return_pct,
                "levered_total_return_pct": res.levered_total_return_pct,
                "funding_cost_pct": res.funding_cost_pct,
                "breakeven_spread_bp": res.breakeven_spread_bp,
            },
            "heatmap_fig": _fig_to_dict(fig_hm),
        })

    async def api_events(request: Request) -> Response:
        cfg, metrics_df, _, _, _ = store.snapshot()
        q = request.query_params
        metric_type = q.get("metric_type", "credit_spread")
        benchmark = q.get("benchmark", "CDB")
        rating = q.get("rating", "AA(2)")
        tenor = q.get("tenor", "3Y")
        if metric_type == "rating_spread":
            benchmark = "AAA"

        events = cfg.get("historical_events", [])
        summary_df = compute_event_study_summary(
            metrics_df,
            events,
            metric_type=metric_type,
            benchmark=benchmark,
            rating=rating,
            tenor=tenor,
        )
        traj_df = build_event_trajectories(
            metrics_df,
            events,
            metric_type=metric_type,
            benchmark=benchmark,
            rating=rating,
            tenor=tenor,
        )
        fig_traj = plot_event_trajectories(traj_df, metric_label=f"{rating} ({tenor})")
        delta_cols = [c for c in summary_df.columns if "变动" in c or "最大走阔" in c] if not summary_df.empty else []

        single_id = q.get("event_id", "2026_high_grade_rebound")
        target_ev = next((e for e in events if e.get("id") == single_id), events[-1] if events else {})
        cross_rating = build_single_event_cross_rating(
            metrics_df,
            target_ev,
            benchmark=q.get("benchmark", "CDB"),
            tenor=q.get("cross_tenor", "3Y"),
        )

        return _json_response({
            "summary": {
                "columns": list(summary_df.columns) if not summary_df.empty else [],
                "delta_columns": delta_cols,
                "rows": _df_records(summary_df),
            },
            "trajectory_fig": _fig_to_dict(fig_traj),
            "cross_rating": cross_rating,
        })

    async def api_quality(request: Request) -> Response:
        _, _, _, rev_df, status = store.snapshot()
        rev_records: list[dict[str, Any]] = []
        if rev_df is not None and not rev_df.empty:
            rev_records = _df_records(rev_df.sort_values("revised_at", ascending=False).head(200))

        return _json_response({
            "calc_version": status.get("calc_version") or str(store._config.get("calc_version", "2.1.0")),
            "latest_trade_date": status.get("latest_trade_date"),
            "earliest_trade_date": status.get("earliest_trade_date"),
            "updated_at": status.get("updated_at"),
            "total_yield_rows": status.get("total_yield_rows", 0),
            "total_funding_rows": status.get("total_funding_rows", 0),
            "total_metric_rows": status.get("total_metric_rows", 0),
            "total_wealth_rows": status.get("total_wealth_rows", 0),
            "total_macro_rows": status.get("total_macro_rows", 0),
            "total_regional_rows": status.get("total_regional_rows", 0),
            "revisions_recorded": status.get("revisions_recorded", 0),
            "ifind_cross_check": status.get("ifind_cross_check", {}),
            "adapter_errors": status.get("adapter_errors", {}),
            "curve_quality_report": status.get("curve_quality_report", []),
            "v2_coverage": status.get("v2_coverage", {}),
            "yield_anomalies": status.get("yield_anomalies", {}),
            "revisions": rev_records,
        })

    async def api_v2_backtest(request: Request) -> Response:
        cfg, metrics_df, wealth_df, macro_df, regional_df = store.snapshot_v2()
        bundle = build_v2_analytics_bundle(metrics_df, wealth_df, macro_df, regional_df, cfg)
        return _json_response(bundle)

    async def api_city_spreads(request: Request) -> Response:
        city_df, yield_df = store.snapshot_city()
        bundle = build_city_spreads_bundle(city_df, yield_df)
        return _json_response(bundle)

    async def api_update(request: Request) -> Response:
        try:
            body = await request.json()
        except Exception:
            body = {}
        mode = body.get("mode", "incremental")
        if mode not in ("incremental", "full"):
            mode = "incremental"
        source = body.get("source", "auto")
        if source not in ("auto", "chinabond", "ifind", "akshare", "manual"):
            source = "auto"
        started, state = updater.start(mode=mode, source=source)
        return _json_response({"started": started, **state}, status_code=202 if started else 200)

    async def api_update_status(request: Request) -> Response:
        return _json_response(updater.status())

    async def api_export_html(request: Request) -> Response:
        cfg, metrics_df, funding_df, _, status = store.snapshot()
        q = request.query_params
        benchmark = q.get("benchmark", "CDB")
        tenor = q.get("tenor", "3Y")
        timeframe = q.get("timeframe", "近3年")
        pct_window = q.get("pct_window", "3")
        highlight_rating = q.get("highlight_rating", "AA(2)")
        html = build_report_html(
            metrics_df,
            status,
            cfg,
            funding_df=funding_df,
            benchmark=benchmark,
            tenor=tenor,
            timeframe=timeframe,
            pct_window=pct_window,
            highlight_rating=highlight_rating,
        )
        latest_dt = status.get("latest_trade_date", "latest")
        filename = quote(f"lgfv_spread_report_{latest_dt}.html")
        return Response(
            content=html.encode("utf-8"),
            media_type="text/html; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
        )

    async def api_export_csv(request: Request) -> Response:
        _, metrics_df, _, _, status = store.snapshot()
        latest_dt = status.get("latest_trade_date", "latest")
        filename = quote(f"lgfv_spread_metrics_{latest_dt}.csv")
        csv_bytes = metrics_df.to_csv(index=False).encode("utf-8-sig")
        return Response(
            content=csv_bytes,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
        )

    async def asset_plotly_js(request: Request) -> Response:
        if not PLOTLY_JS_PATH.exists():
            return JSONResponse({"error": "plotly.min.js not found"}, status_code=404)
        return FileResponse(
            PLOTLY_JS_PATH,
            media_type="application/javascript; charset=utf-8",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    async def index_page(request: Request) -> Response:
        index_file = WEB_DIR / "index.html"
        if not index_file.exists():
            return HTMLResponse("<h1>Frontend not built yet</h1>", status_code=500)
        return FileResponse(index_file, media_type="text/html; charset=utf-8")

    routes = [
        Route("/", index_page),
        Route("/assets/plotly.min.js", asset_plotly_js),
        Route("/api/health", api_health),
        Route("/api/bootstrap", api_bootstrap),
        Route("/api/overview", api_overview),
        Route("/api/structure", api_structure),
        Route("/api/scenario", api_scenario, methods=["POST"]),
        Route("/api/events", api_events),
        Route("/api/v2_backtest", api_v2_backtest),
        Route("/api/city_spreads", api_city_spreads),
        Route("/api/quality", api_quality),
        Route("/api/update", api_update, methods=["POST"]),
        Route("/api/update/status", api_update_status),
        Route("/api/export/html", api_export_html),
        Route("/api/export/csv", api_export_csv),
    ]
    if WEB_DIR.exists():
        routes.append(Mount("/static", app=StaticFiles(directory=str(WEB_DIR)), name="static"))

    return Starlette(routes=routes)


app = create_app()


def _open_browser_when_ready(url: str) -> None:
    import urllib.request

    for _ in range(40):
        time.sleep(0.25)
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=1) as resp:
                if resp.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description="启动中国城投债信用利差监控与定价研究网站")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址 (默认 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="监听端口 (默认 8080)")
    parser.add_argument("--open", action="store_true", help="服务就绪后自动打开默认浏览器")
    args = parser.parse_args()

    url = f"http://{args.host}:{args.port}"
    if args.open:
        threading.Thread(target=_open_browser_when_ready, args=(url,), daemon=True).start()

    print(f"[WEB] Starting LGFV Credit Spread Research Website at {url}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
