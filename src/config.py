"""Configuration loader and path resolution utilities."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.yaml"


@dataclass(frozen=True)
class AppPaths:
    """Resolved filesystem paths used across fetcher, calculator, and UI."""

    root: Path
    raw_dir: Path
    chinabond_raw_dir: Path
    manual_import_dir: Path
    regional_import_dir: Path
    macro_import_dir: Path
    processed_dir: Path
    yield_curves_file: Path
    funding_rates_file: Path
    spread_metrics_file: Path
    wealth_indices_file: Path
    macro_drivers_file: Path
    regional_spreads_file: Path
    city_spreads_file: Path
    revision_log_file: Path
    status_file: Path
    latest_report_file: Path


def load_config(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load YAML configuration from the project config file."""
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Invalid YAML configuration structure in {path}")
    return data


def resolve_paths(config: dict[str, Any], root: Path | None = None) -> AppPaths:
    """Resolve data directories and output artifact paths relative to project root."""
    base = (root or PROJECT_ROOT).resolve()
    paths_cfg = config.get("paths", {})
    raw_dir = _resolve_one(base, paths_cfg.get("raw_dir", "data/raw"))
    manual_dir = _resolve_one(base, paths_cfg.get("manual_import_dir", "data/manual_import"))
    processed_dir = _resolve_one(base, paths_cfg.get("processed_dir", "data/processed"))
    return AppPaths(
        root=base,
        raw_dir=raw_dir,
        chinabond_raw_dir=raw_dir / "chinabond",
        manual_import_dir=manual_dir,
        regional_import_dir=manual_dir / "regional",
        macro_import_dir=manual_dir / "macro",
        processed_dir=processed_dir,
        yield_curves_file=processed_dir / "yield_curves.parquet",
        funding_rates_file=processed_dir / "funding_rates.parquet",
        spread_metrics_file=processed_dir / "spread_metrics.parquet",
        wealth_indices_file=processed_dir / "wealth_indices.parquet",
        macro_drivers_file=processed_dir / "macro_drivers.parquet",
        regional_spreads_file=processed_dir / "regional_spreads.parquet",
        city_spreads_file=processed_dir / "city_spreads.parquet",
        revision_log_file=processed_dir / "revision_log.parquet",
        status_file=processed_dir / "update_status.json",
        latest_report_file=processed_dir / "latest_report.html",
    )


def _resolve_one(base: Path, raw_value: str) -> Path:
    candidate = Path(raw_value)
    return candidate if candidate.is_absolute() else (base / candidate).resolve()


def get_curve_keys(config: dict[str, Any]) -> list[str]:
    """Return ordered list of target curve keys from config."""
    curves = config.get("curves", {})
    return list(curves.keys())


def rating_to_curve_key(rating: str) -> str:
    """Map an LGFV rating label (e.g. 'AA+') to its standardized curve_key."""
    cleaned = rating.strip()
    return cleaned if cleaned.startswith("LGFV_") else f"LGFV_{cleaned}"


def curve_key_to_rating(curve_key: str) -> str:
    """Extract rating label from an LGFV curve_key."""
    return curve_key.removeprefix("LGFV_")
