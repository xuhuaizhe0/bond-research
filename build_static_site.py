"""Build a 100% static GitHub Pages bundle under docs/ from local processed data."""

from __future__ import annotations

import json
import math
from pathlib import Path
import shutil
import sys
from typing import Any

import numpy as np
import pandas as pd
import plotly

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.calculator.alerts import evaluate_alerts
from src.calculator.regional import build_city_spreads_bundle
from src.calculator.scenario import DEFAULT_MOD_DURATION_BY_TENOR, estimate_curve_rolldown_and_convexity
from src.calculator.v2_bundle import build_v2_analytics_bundle
from src.config import load_config, resolve_paths
from src.fetcher.manager import YieldDataManager
from src.visualizer.charts import TIMEFRAME_OFFSETS

DOCS_DIR = PROJECT_ROOT / "docs"
DOCS_DATA_DIR = DOCS_DIR / "data"
DOCS_ASSETS_DIR = DOCS_DIR / "assets"
PLOTLY_JS_SRC = Path(plotly.__file__).resolve().parent / "package_data" / "plotly.min.js"
WEB_STYLES_SRC = PROJECT_ROOT / "web" / "styles.css"


def clean_json(obj: Any) -> Any:
    """Recursively sanitize numpy/pandas/NaN/Inf values for strict JSON."""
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
        return {str(k): clean_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean_json(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return [clean_json(v) for v in obj.tolist()]
    if pd.isna(obj):
        return None
    return obj


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cleaned = clean_json(payload)
    text = json.dumps(cleaned, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    path.write_text(text, encoding="utf-8")


def _aligned_array(
    sub_df: pd.DataFrame,
    date_index: pd.Index,
    col: str = "value_bp",
    digits: int = 2,
) -> list[float | None]:
    if sub_df.empty:
        return [None] * len(date_index)
    s = (
        sub_df.drop_duplicates(subset=["date"], keep="last")
        .set_index("date")[col]
        .reindex(date_index)
    )
    out: list[float | None] = []
    for val in s.tolist():
        if val is None or pd.isna(val):
            out.append(None)
        else:
            f = float(val)
            out.append(None if (math.isnan(f) or math.isinf(f)) else round(f, digits))
    return out


def _build_thermometer_rows(metrics_df: pd.DataFrame, ratings_order: list[str]) -> dict[str, list[dict[str, Any]]]:
    all_tenors = ["1Y", "2Y", "3Y", "5Y", "7Y", "10Y"]
    rating_ord = {r: i for i, r in enumerate(ratings_order)}
    tenor_ord = {t: i for i, t in enumerate(all_tenors)}

    out: dict[str, list[dict[str, Any]]] = {}
    for bench in ("CDB", "CGB"):
        sub = metrics_df[
            (metrics_df["metric_type"] == "credit_spread")
            & (metrics_df["benchmark"] == bench)
            & (metrics_df["tenor"].isin(all_tenors))
        ]
        if sub.empty:
            out[bench] = []
            continue
        latest = sub.sort_values("date").groupby(["rating", "tenor"], as_index=False).last()
        latest["_r"] = latest["rating"].map(lambda x: rating_ord.get(x, 999))
        latest["_t"] = latest["tenor"].map(lambda x: tenor_ord.get(x, 999))
        latest = latest.sort_values(["_r", "_t"]).drop(columns=["_r", "_t"])

        rows = []
        for _, row in latest.iterrows():
            rows.append({
                "rating": row["rating"],
                "tenor": row["tenor"],
                "date": row["date"],
                "yield_pct": round(float(row["yield_pct"]), 4) if pd.notna(row["yield_pct"]) else None,
                "value_bp": round(float(row["value_bp"]), 2) if pd.notna(row["value_bp"]) else None,
                "delta_5d_bp": round(float(row["delta_5d_bp"]), 2) if pd.notna(row["delta_5d_bp"]) else None,
                "delta_20d_bp": round(float(row["delta_20d_bp"]), 2) if pd.notna(row["delta_20d_bp"]) else None,
                "delta_ytd_bp": round(float(row["delta_ytd_bp"]), 2) if pd.notna(row["delta_ytd_bp"]) else None,
                "pct_1y": round(float(row["pct_1y"]), 1) if pd.notna(row["pct_1y"]) else None,
                "pct_3y": round(float(row["pct_3y"]), 1) if pd.notna(row["pct_3y"]) else None,
                "pct_5y": round(float(row["pct_5y"]), 1) if pd.notna(row["pct_5y"]) else None,
                "pct_since_2015": round(float(row["pct_since_2015"]), 1) if pd.notna(row["pct_since_2015"]) else None,
                "pct_post_2023h2": round(float(row["pct_post_2023h2"]), 1) if pd.notna(row["pct_post_2023h2"]) else None,
            })
        out[bench] = rows
    return out


def _build_ytm_presets(metrics_df: pd.DataFrame) -> dict[str, dict[str, dict[str, float]]]:
    presets: dict[str, dict[str, dict[str, float]]] = {}
    for bench in ("CDB", "CGB"):
        sub = metrics_df[
            (metrics_df["metric_type"] == "credit_spread")
            & (metrics_df["benchmark"] == bench)
        ]
        if sub.empty:
            presets[bench] = {}
            continue
        latest = sub.sort_values("date").groupby(["rating", "tenor"], as_index=False).last()
        b_map: dict[str, dict[str, float]] = {}
        for _, row in latest.iterrows():
            if pd.notna(row["yield_pct"]):
                b_map.setdefault(str(row["rating"]), {})[str(row["tenor"])] = round(float(row["yield_pct"]), 4)
        presets[bench] = b_map
    return presets


def _build_rolldown_presets(ytm_presets: dict[str, dict[str, dict[str, float]]]) -> dict[str, dict[str, dict[str, dict[str, float]]]]:
    out: dict[str, dict[str, dict[str, dict[str, float]]]] = {}
    for bench, rating_map in ytm_presets.items():
        out[bench] = {}
        for rating, tenor_map in rating_map.items():
            out[bench][rating] = {}
            for tenor in tenor_map:
                dur = DEFAULT_MOD_DURATION_BY_TENOR.get(tenor, 2.75)
                out[bench][rating][tenor] = estimate_curve_rolldown_and_convexity(tenor_map, tenor, dur)
    return out


def build_static_site(config_path: Path | None = None, docs_dir: Path | None = None) -> dict[str, Path]:
    """Generate sanitized JSON bundles and static assets under docs/."""
    cfg = load_config(config_path)
    paths = resolve_paths(cfg)
    mgr = YieldDataManager(cfg, paths)

    metrics_df = mgr.load_spread_metrics()
    yield_df = mgr.load_yield_curves()
    funding_df = mgr.load_funding_rates()
    rev_df = mgr.load_revision_log()
    wealth_df = mgr.load_wealth_indices()
    macro_df = mgr.load_macro_drivers()
    regional_df = mgr.load_regional_spreads()
    city_df = mgr.load_city_spreads()
    status = mgr.load_status()

    if metrics_df.empty:
        raise RuntimeError("spread_metrics.parquet is empty. Run run_update.py before building static site.")

    target_docs = (docs_dir or DOCS_DIR).resolve()
    data_dir = target_docs / "data"
    assets_dir = target_docs / "assets"
    target_docs.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)

    # 1. Static assets & .nojekyll
    (target_docs / ".nojekyll").write_text("", encoding="utf-8")
    if PLOTLY_JS_SRC.exists():
        shutil.copy2(PLOTLY_JS_SRC, assets_dir / "plotly.min.js")
    if WEB_STYLES_SRC.exists() and target_docs == DOCS_DIR.resolve():
        # Append print styles cleanly when syncing styles.css
        css_text = WEB_STYLES_SRC.read_text(encoding="utf-8")
        print_css = (
            "\n@media print {\n"
            "  .sidebar, .topbar, .toast, #btnExportCsv, #btnPrintPdf { display: none !important; }\n"
            "  .content { padding: 0; max-width: 100%; }\n"
            "  .card { break-inside: avoid; box-shadow: none; }\n"
            "}\n"
        )
        if "@media print" not in css_text:
            css_text += print_css
        (target_docs / "styles.css").write_text(css_text, encoding="utf-8")

    ratings_order = list(cfg.get("target_ratings", ["AAA", "AA+", "AA", "AA(2)", "AA-"]))
    alerts = [a.to_dict() for a in evaluate_alerts(metrics_df, cfg, funding_df=funding_df, status=status)]

    latest_r007 = 1.50
    latest_dr007 = None
    if funding_df is not None and not funding_df.empty:
        r7 = funding_df[funding_df["rate_key"] == "R007"].sort_values("date")
        dr = funding_df[funding_df["rate_key"] == "DR007"].sort_values("date")
        if not r7.empty:
            latest_r007 = round(float(r7["rate_pct"].iloc[-1]), 4)
        if not dr.empty:
            latest_dr007 = round(float(dr["rate_pct"].iloc[-1]), 4)

    xc = status.get("ifind_cross_check", {})
    sanitized_xc = {
        "status": xc.get("status"),
        "max_diff_bp": xc.get("max_diff_bp"),
        "mean_diff_bp": xc.get("mean_diff_bp"),
        "matched_points": xc.get("matched_points"),
        "start_date": xc.get("start_date"),
        "end_date": xc.get("end_date"),
    }

    revisions_list = []
    if rev_df is not None and not rev_df.empty:
        revisions_list = rev_df.sort_values("revised_at", ascending=False).head(200).to_dict(orient="records")

    ytm_presets = _build_ytm_presets(metrics_df)
    bootstrap_payload = {
        "project_name": cfg.get("project_name", "中国城投债信用利差监控与定价研究系统"),
        "calc_version": status.get("calc_version") or str(cfg.get("calc_version", "2.1.0")),
        "generated_at": status.get("updated_at"),
        "latest_trade_date": status.get("latest_trade_date") or str(metrics_df["date"].max()),
        "earliest_trade_date": status.get("earliest_trade_date") or str(metrics_df["date"].min()),
        "active_sources": status.get("active_sources", []),
        "total_yield_rows": status.get("total_yield_rows", 0),
        "total_funding_rows": status.get("total_funding_rows", 0),
        "total_metric_rows": status.get("total_metric_rows", len(metrics_df)),
        "total_wealth_rows": status.get("total_wealth_rows", len(wealth_df)),
        "total_macro_rows": status.get("total_macro_rows", len(macro_df)),
        "total_regional_rows": status.get("total_regional_rows", len(regional_df)),
        "total_city_rows": status.get("total_city_rows", len(city_df)),
        "revisions_recorded": status.get("revisions_recorded", len(revisions_list)),
        "target_ratings": ratings_order,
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
        "repricing_threshold_bp": float(cfg.get("alerts", {}).get("repricing_20d_bp_threshold", 15.0)),
        "latest_r007": latest_r007,
        "latest_dr007": latest_dr007,
        "ytm_presets": ytm_presets,
        "rolldown_presets": _build_rolldown_presets(ytm_presets),
        "funding_percentiles": status.get("funding_percentiles", {}),
        "yield_anomalies": status.get("yield_anomalies", {}),
        "ifind_cross_check": sanitized_xc,
        "alerts": alerts,
        "thermometer_rows": _build_thermometer_rows(metrics_df, ratings_order),
        "curve_quality_report": status.get("curve_quality_report", []),
        "v2_coverage": status.get("v2_coverage", {}),
        "revisions": revisions_list,
    }
    bootstrap_path = data_dir / "bootstrap.json"
    _write_json(bootstrap_path, bootstrap_payload)

    # 2. Columnar time series bundle aligned to master sorted date index
    all_dates = sorted(metrics_df["date"].unique().tolist())
    date_index = pd.Index(all_dates, name="date")

    # Credit spreads: [benchmark][tenor][rating]
    credit_out: dict[str, dict[str, dict[str, list[float | None]]]] = {}
    cs_all = metrics_df[metrics_df["metric_type"] == "credit_spread"]
    for bench in ("CDB", "CGB"):
        credit_out[bench] = {}
        b_df = cs_all[cs_all["benchmark"] == bench]
        for tenor in ("1Y", "2Y", "3Y", "5Y", "7Y", "10Y"):
            t_df = b_df[b_df["tenor"] == tenor]
            if t_df.empty:
                continue
            credit_out[bench][tenor] = {}
            for rating in ratings_order:
                r_df = t_df[t_df["rating"] == rating]
                if not r_df.empty:
                    credit_out[bench][tenor][rating] = _aligned_array(r_df, date_index, "value_bp", 2)

    # Rating spreads: [tenor][pair] -> {v, d20, latest_z20}
    rating_out: dict[str, dict[str, dict[str, Any]]] = {}
    rs_all = metrics_df[metrics_df["metric_type"] == "rating_spread"]
    for tenor in ("1Y", "3Y", "5Y"):
        t_df = rs_all[rs_all["tenor"] == tenor]
        if t_df.empty:
            continue
        rating_out[tenor] = {}
        for pair in ("AA(2)-AAA", "AA-AAA", "AA--AAA", "AA+-AAA"):
            p_df = t_df[t_df["rating"] == pair].sort_values("date")
            if p_df.empty:
                continue
            z_last = p_df["delta_20d_zscore"].iloc[-1]
            rating_out[tenor][pair] = {
                "v": _aligned_array(p_df, date_index, "value_bp", 2),
                "d20": _aligned_array(p_df, date_index, "delta_20d_bp", 2),
                "latest_z20": round(float(z_last), 2) if pd.notna(z_last) else None,
            }

    # Adjacent rating spreads: [tenor][pair]
    adj_out: dict[str, dict[str, list[float | None]]] = {}
    adj_all = metrics_df[metrics_df["metric_type"] == "adjacent_rating_spread"]
    for tenor in ("1Y", "3Y", "5Y"):
        t_df = adj_all[adj_all["tenor"] == tenor]
        if t_df.empty:
            continue
        adj_out[tenor] = {}
        for pair in ("AA+-AAA", "AA-AA+", "AA(2)-AA", "AA--AA(2)"):
            p_df = t_df[t_df["rating"] == pair]
            if not p_df.empty:
                adj_out[tenor][pair] = _aligned_array(p_df, date_index, "value_bp", 2)

    # Rating & adjacent acceleration monitor: [tenor][pair] -> {a20, latest_a20, streak, d20}
    accel_out: dict[str, dict[str, dict[str, Any]]] = {}
    rs_and_adj = metrics_df[metrics_df["metric_type"].isin(["rating_spread", "adjacent_rating_spread"])]
    for tenor in ("1Y", "3Y", "5Y"):
        t_df = rs_and_adj[rs_and_adj["tenor"] == tenor]
        if t_df.empty:
            continue
        accel_out[tenor] = {}
        for pair in ("AA(2)-AAA", "AA-AAA", "AA--AAA", "AA+-AAA", "AA-AA+", "AA(2)-AA"):
            p_df = t_df[t_df["rating"] == pair].sort_values("date")
            if p_df.empty:
                continue
            a_last = p_df["accel_20d_bp"].iloc[-1] if "accel_20d_bp" in p_df.columns else None
            st_last = p_df["accel_pos_streak"].iloc[-1] if "accel_pos_streak" in p_df.columns else 0
            d20_last = p_df["delta_20d_bp"].iloc[-1]
            v_last = p_df["value_bp"].iloc[-1]
            accel_out[tenor][pair] = {
                "a20": _aligned_array(p_df, date_index, "accel_20d_bp", 2) if "accel_20d_bp" in p_df.columns else [None] * len(date_index),
                "latest_v": round(float(v_last), 2) if pd.notna(v_last) else None,
                "latest_d20": round(float(d20_last), 2) if pd.notna(d20_last) else None,
                "latest_a20": round(float(a_last), 2) if a_last is not None and pd.notna(a_last) else None,
                "streak": int(st_last) if st_last is not None and pd.notna(st_last) else 0,
            }

    # Nominal term spreads: [term_pair][label]
    term_out: dict[str, dict[str, list[float | None]]] = {}
    ts_all = metrics_df[metrics_df["metric_type"] == "term_spread"]
    for pair in ("5Y-1Y", "3Y-1Y"):
        p_df = ts_all[ts_all["tenor"] == pair]
        if p_df.empty:
            continue
        term_out[pair] = {}
        for label in [*ratings_order, "CDB", "CGB"]:
            l_df = p_df[p_df["rating"] == label]
            if not l_df.empty:
                term_out[pair][label] = _aligned_array(l_df, date_index, "value_bp", 2)

    # Pure credit term spreads (CTS): [benchmark][term_pair][rating] -> {cts, d20, pct3}
    cts_out: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}
    cts_all = metrics_df[metrics_df["metric_type"] == "credit_term_spread"]
    for bench in ("CDB", "CGB"):
        cts_out[bench] = {}
        b_df = cts_all[cts_all["benchmark"] == bench]
        for pair in ("5Y-1Y", "3Y-1Y"):
            p_df = b_df[b_df["tenor"] == pair]
            if p_df.empty:
                continue
            cts_out[bench][pair] = {}
            for rating in ratings_order:
                r_df = p_df[p_df["rating"] == rating].sort_values("date")
                if r_df.empty:
                    continue
                d20_last = r_df["delta_20d_bp"].iloc[-1]
                p3_last = r_df["pct_3y"].iloc[-1]
                cts_out[bench][pair][rating] = {
                    "cts": _aligned_array(r_df, date_index, "value_bp", 2),
                    "d20": round(float(d20_last), 2) if pd.notna(d20_last) else None,
                    "pct3": round(float(p3_last), 1) if pd.notna(p3_last) else None,
                }

    # Funding & leverage carry
    fs_df = metrics_df[metrics_df["metric_type"] == "funding_spread"]
    funding_out = {
        "DR007": _aligned_array(
            funding_df[funding_df["rate_key"] == "DR007"] if not funding_df.empty else pd.DataFrame(),
            date_index,
            "rate_pct",
            4,
        ),
        "R007": _aligned_array(
            funding_df[funding_df["rate_key"] == "R007"] if not funding_df.empty else pd.DataFrame(),
            date_index,
            "rate_pct",
            4,
        ),
        "spread": _aligned_array(fs_df, date_index, "value_bp", 2),
    }

    carry_out: dict[str, dict[str, list[float | None]]] = {}
    carry_all = metrics_df[(metrics_df["metric_type"] == "leverage_carry") & (metrics_df["benchmark"] == "R007")]
    for tenor in ("1Y", "3Y", "5Y"):
        t_df = carry_all[carry_all["tenor"] == tenor]
        if t_df.empty:
            continue
        carry_out[tenor] = {}
        for rating in ratings_order:
            r_df = t_df[t_df["rating"] == rating]
            if not r_df.empty:
                carry_out[tenor][rating] = _aligned_array(r_df, date_index, "value_bp", 2)

    series_payload = {
        "dates": all_dates,
        "credit_spread": credit_out,
        "rating_spread": rating_out,
        "adjacent_rating_spread": adj_out,
        "rating_accel": accel_out,
        "term_spread": term_out,
        "credit_term_spread": cts_out,
        "funding": funding_out,
        "leverage_carry": carry_out,
    }
    series_path = data_dir / "series.json"
    _write_json(series_path, series_payload)

    v2_payload = build_v2_analytics_bundle(metrics_df, wealth_df, macro_df, regional_df, cfg)
    v2_path = data_dir / "v2_backtest.json"
    _write_json(v2_path, v2_payload)

    city_payload = build_city_spreads_bundle(city_df, yield_df)
    city_path = data_dir / "city_spreads.json"
    _write_json(city_path, city_payload)

    return {
        "bootstrap": bootstrap_path,
        "series": series_path,
        "v2_backtest": v2_path,
        "city_spreads": city_path,
        "plotly_js": assets_dir / "plotly.min.js",
    }


def main() -> int:
    outputs = build_static_site()
    for name, path in outputs.items():
        kb = path.stat().st_size / 1024.0 if path.exists() else 0.0
        print(f"[BUILD] {name}: {path} ({kb:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
