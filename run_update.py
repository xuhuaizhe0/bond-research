"""Headless CLI script for daily incremental or full yield & funding updates."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_config, resolve_paths
from src.fetcher.manager import YieldDataManager
from src.visualizer.report import export_html_report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="中国城投债信用利差自动更新与简报导出工具 (V1.5)")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--incremental", action="store_true", help="分曲线增量更新（默认，回溯5天修正估值）")
    mode_group.add_argument("--full", action="store_true", help="全量拉取历史区间")
    parser.add_argument(
        "--source",
        choices=["auto", "chinabond", "ifind", "akshare", "manual"],
        default="auto",
        help="数据源模式（默认 auto 多源协同与降级）",
    )
    parser.add_argument("--start-date", default=None, help="覆盖起始日期 (YYYY-MM-DD)")
    parser.add_argument("--end-date", default=None, help="覆盖结束日期 (YYYY-MM-DD)")
    parser.add_argument("--no-ifind-check", action="store_true", help="跳过 iFinD 国债曲线交叉核验")
    parser.add_argument(
        "--export-report",
        nargs="?",
        const="data/processed/latest_report.html",
        default=None,
        help="导出静态 HTML 监控简报路径",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config()
    paths = resolve_paths(config)
    manager = YieldDataManager(config, paths)

    mode = "full" if args.full else "incremental"
    status = manager.update(
        mode=mode,
        source=args.source,
        start_date=args.start_date,
        end_date=args.end_date,
        run_ifind_crosscheck=not args.no_ifind_check,
    )

    print(f"[OK] mode={status['mode']} source={status['requested_source']}")
    print(
        f"[OK] window={status['fetch_window']['start_date']}..{status['fetch_window']['end_date']} | "
        f"earliest={status['earliest_trade_date']} | latest={status['latest_trade_date']}"
    )
    print(
        f"[OK] total_yield_rows={status['total_yield_rows']} | "
        f"total_funding_rows={status.get('total_funding_rows', 0)} | "
        f"total_metric_rows={status['total_metric_rows']} | "
        f"revisions={status.get('revisions_recorded', 0)} | "
        f"active_sources={status['active_sources']}"
    )

    xc = status.get("ifind_cross_check", {})
    print(f"[CHECK] ifind_cross_check={xc}")

    q_issues = [
        f"{r['series_key']}:{r['quality_status']}(miss={r['missing_dates_count']})"
        for r in status.get("curve_quality_report", [])
        if r.get("quality_status") != "正常"
    ]
    print(f"[QUALITY] issues={q_issues if q_issues else 'ALL_OK'}")

    alerts = status.get("alerts", [])
    if alerts:
        for item in alerts:
            print(f"[ALERT:{item['category'].upper()}:{item['level'].upper()}] {item['title']} - {item['detail']}")
    else:
        print("[ALERT] None triggered")

    if args.export_report:
        metrics_df = manager.load_spread_metrics()
        funding_df = manager.load_funding_rates()
        out = export_html_report(metrics_df, status, config, args.export_report, funding_df=funding_df)
        print(f"[REPORT] exported to {out}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
