"""Standalone HTML monitoring report generator (V1.5)."""

from __future__ import annotations

from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any

import pandas as pd

from src.calculator.alerts import evaluate_alerts
from src.calculator.spreads import build_thermometer_table, pick_primary_rating_spread, resolve_pct_column

from .charts import (
    plot_credit_spread_history,
    plot_cts_decomposition,
    plot_rating_spread_monitor,
    plot_term_spread_history,
)

CATEGORY_LABELS = {
    "valuation": "估值",
    "liquidity": "流动性",
    "credit": "信用",
    "data": "数据",
}


def _format_delta_cell(val: Any) -> str:
    if pd.isna(val):
        return "<td class='num muted'>-</td>"
    num = float(val)
    cls = "pos" if num > 0 else ("neg" if num < 0 else "flat")
    return f"<td class='num {cls}'>{num:+.2f}</td>"


def _format_pct_cell(val: Any) -> str:
    if pd.isna(val):
        return "<td class='num muted'>样本不足</td>"
    num = float(val)
    if num < 10.0:
        style = "background:#1e3a8a;color:#ffffff;font-weight:700;"
    elif num > 80.0:
        style = "background:#ea580c;color:#ffffff;font-weight:700;"
    elif num < 25.0:
        style = "background:#dbeafe;color:#1e3a8a;"
    elif num > 65.0:
        style = "background:#ffedd5;color:#9a3412;"
    else:
        style = ""
    return f"<td class='num' style='{style}'>{num:.1f}%</td>"


def render_thermometer_html(therm_df: pd.DataFrame, pct_col_names: set[str] | str) -> str:
    """Render the valuation thermometer table into styled HTML."""
    if therm_df.empty:
        return "<p>暂无估值温度计数据。</p>"

    pct_cols = {pct_col_names} if isinstance(pct_col_names, str) else set(pct_col_names)
    headers = list(therm_df.columns)
    th_html = "".join(f"<th>{escape(str(col))}</th>" for col in headers)
    rows_html: list[str] = []

    for _, row in therm_df.iterrows():
        cells: list[str] = []
        for col in headers:
            val = row[col]
            if col in ("近1周变动(BP)", "近1月变动(BP)", "YTD变动(BP)"):
                cells.append(_format_delta_cell(val))
            elif col in pct_cols:
                cells.append(_format_pct_cell(val))
            elif col == "到期收益率(%)":
                cells.append(f"<td class='num'>{float(val):.4f}</td>" if pd.notna(val) else "<td class='num'>-</td>")
            elif col == "信用利差(BP)":
                cells.append(f"<td class='num'><b>{float(val):.2f}</b></td>" if pd.notna(val) else "<td class='num'>-</td>")
            else:
                cells.append(f"<td>{escape(str(val))}</td>")
        rows_html.append("<tr>" + "".join(cells) + "</tr>")

    return (
        "<table class='therm-table'>"
        f"<thead><tr>{th_html}</tr></thead>"
        f"<tbody>{''.join(rows_html)}</tbody>"
        "</table>"
    )


def build_report_html(
    metrics_df: pd.DataFrame,
    status: dict[str, Any],
    config: dict[str, Any],
    *,
    funding_df: pd.DataFrame | None = None,
    benchmark: str = "CDB",
    tenor: str = "3Y",
    timeframe: str = "近3年",
    pct_window: int | str = 3,
    highlight_rating: str = "AA(2)",
) -> str:
    """Build a self-contained interactive HTML monitoring & pricing research report."""
    ratings = list(config.get("target_ratings", ["AAA", "AA+", "AA", "AA(2)", "AA-"]))
    display_tenors = list(config.get("display_tenors", ["1Y", "3Y", "5Y"]))
    repricing_thr = float(config.get("alerts", {}).get("repricing_20d_bp_threshold", 15.0))

    therm_df = build_thermometer_table(
        metrics_df,
        benchmark=benchmark,
        tenors=display_tenors,
        ratings=ratings,
        pct_window=pct_window,
    )
    _, pct_label = resolve_pct_column(pct_window)
    pct_cols = {pct_label, "2015至今分位(%)", "化债后分位(%)"}
    therm_html = render_thermometer_html(therm_df, pct_cols)

    alerts = evaluate_alerts(metrics_df, config, funding_df=funding_df, status=status)
    if alerts:
        alert_blocks = []
        for a in alerts:
            cls = "alert-error" if a.level == "error" else "alert-warn"
            cat_tag = CATEGORY_LABELS.get(a.category, a.category)
            alert_blocks.append(
                f"<div class='alert {cls}'><span class='badge'>{escape(cat_tag)}</span> "
                f"<b>{escape(a.title)}</b>：{escape(a.detail)}</div>"
            )
        alerts_html = "".join(alert_blocks)
    else:
        alerts_html = "<div class='alert alert-ok'><b>运行正常</b>：当前未触发估值、流动性、信用或数据质量预警。</div>"

    primary_pair = pick_primary_rating_spread(metrics_df, tenor=tenor) or "AA(2)-AAA"
    fig_credit = plot_credit_spread_history(
        metrics_df,
        benchmark=benchmark,
        tenor=tenor,
        highlight_rating=highlight_rating,
        timeframe=timeframe,
        ratings_order=ratings,
    )
    fig_cts = plot_cts_decomposition(
        metrics_df,
        benchmark=benchmark,
        rating=highlight_rating,
        term_pair="5Y-1Y",
        timeframe=timeframe,
    )
    fig_rating = plot_rating_spread_monitor(
        metrics_df,
        pair=primary_pair,
        tenor=tenor,
        timeframe=timeframe,
        repricing_threshold=repricing_thr,
    )
    fig_term = plot_term_spread_history(
        metrics_df,
        term_pair="5Y-1Y",
        timeframe=timeframe,
        ratings_order=ratings,
    )

    chart1 = fig_credit.to_html(full_html=False, include_plotlyjs=True)
    chart2 = fig_cts.to_html(full_html=False, include_plotlyjs=False)
    chart3 = fig_rating.to_html(full_html=False, include_plotlyjs=False)
    chart4 = fig_term.to_html(full_html=False, include_plotlyjs=False)

    latest_dt = status.get("latest_trade_date") or (str(metrics_df["date"].max()) if not metrics_df.empty else "-")
    sources = ", ".join(status.get("active_sources", [])) or "-"
    xc = status.get("ifind_cross_check", {})
    xc_text = (
        f"通过 (最大偏差 {xc.get('max_diff_bp', '-')} BP)"
        if xc.get("status") == "ok"
        else str(xc.get("status", "未运行"))
    )
    bench_label = "中债国开债" if benchmark == "CDB" else "中债国债"

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>中国城投债信用利差监控与定价简报 ({escape(str(latest_dt))})</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif; margin: 24px auto; max-width: 1280px; color: #0f172a; background: #f8fafc; padding: 0 16px; }}
  h1 {{ margin-bottom: 6px; font-size: 24px; }}
  .meta {{ color: #475569; font-size: 13px; margin-bottom: 16px; }}
  .card {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 18px; margin-bottom: 18px; box-shadow: 0 1px 2px rgba(15,23,42,0.04); }}
  .alert {{ padding: 10px 14px; border-radius: 8px; margin-bottom: 10px; font-size: 14px; }}
  .alert-warn {{ background: #fffbeb; border: 1px solid #fcd34d; color: #92400e; }}
  .alert-error {{ background: #fef2f2; border: 1px solid #fca5a5; color: #991b1b; }}
  .alert-ok {{ background: #f0fdf4; border: 1px solid #86efac; color: #166534; }}
  .badge {{ display: inline-block; padding: 2px 7px; border-radius: 4px; background: rgba(15,23,42,0.08); font-size: 12px; font-weight: 700; margin-right: 6px; }}
  .therm-table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  .therm-table th, .therm-table td {{ border: 1px solid #e2e8f0; padding: 8px 10px; text-align: left; }}
  .therm-table th {{ background: #f1f5f9; font-weight: 600; }}
  .therm-table td.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .pos {{ color: #dc2626; font-weight: 600; }}
  .neg {{ color: #16a34a; font-weight: 600; }}
  .muted {{ color: #94a3b8; }}
</style>
</head>
<body>
  <h1>中国城投债信用利差监控与定价研究简报 (V1.5)</h1>
  <div class="meta">
    最新交易日：<b>{escape(str(latest_dt))}</b> ｜ 基准：<b>{bench_label}</b> ｜ 展示期限：<b>{escape(tenor)}</b> ｜ 窗口：<b>{escape(timeframe)}</b> ｜
    生效数据源：<b>{escape(sources)}</b> ｜ iFinD 核验：<b>{escape(xc_text)}</b> ｜ 生成时间：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
  </div>
  <div class="card">
    <h2 style="margin-top:0;font-size:17px;">四维风险预警状态</h2>
    {alerts_html}
  </div>
  <div class="card">
    <h2 style="margin-top:0;font-size:17px;">城投债估值温度计（多周期分位对照｜基准：{bench_label}）</h2>
    {therm_html}
    <p style="font-size:12px;color:#64748b;margin-bottom:0;">注：变动列红升绿降（走阔标红、收窄标绿）；分位数 &lt;10% 标深蓝，&gt;80% 标暖橙。并列展示2015年以来完整信用周期分位与2023H2化债新中枢分位。</p>
  </div>
  <div class="card">{chart1}</div>
  <div class="card">{chart2}</div>
  <div class="card">{chart3}</div>
  <div class="card">{chart4}</div>
</body>
</html>"""


def export_html_report(
    metrics_df: pd.DataFrame,
    status: dict[str, Any],
    config: dict[str, Any],
    output_path: str | Path,
    **kwargs: Any,
) -> Path:
    """Write standalone HTML report to disk and return its path."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    html = build_report_html(metrics_df, status, config, **kwargs)
    target.write_text(html, encoding="utf-8")
    return target
