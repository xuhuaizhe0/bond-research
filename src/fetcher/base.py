"""Base yield curve adapter contract and canonical normalization utilities."""

from __future__ import annotations

from abc import ABC, abstractmethod
import re
from typing import Iterable, Sequence

import pandas as pd

STANDARD_COLUMNS = ["date", "curve_key", "tenor", "yield_pct", "source"]

_FULLWIDTH_TRANS = str.maketrans({
    "＋": "+",
    "－": "-",
    "（": "(",
    "）": ")",
    "：": ":",
    "　": " ",
})

_NUMERIC_YEAR_TENORS: dict[float, str] = {
    0.0: "0D",
    0.08: "1M",
    1 / 12: "1M",
    0.17: "2M",
    2 / 12: "2M",
    0.25: "3M",
    0.5: "6M",
    0.75: "9M",
}


def empty_yield_frame() -> pd.DataFrame:
    """Return an empty DataFrame matching the canonical long-table schema."""
    return pd.DataFrame({
        "date": pd.Series(dtype="object"),
        "curve_key": pd.Series(dtype="object"),
        "tenor": pd.Series(dtype="object"),
        "yield_pct": pd.Series(dtype="float64"),
        "source": pd.Series(dtype="object"),
    })


def normalize_curve_name(raw: str) -> str:
    """Normalize fullwidth punctuation and extra whitespace in curve labels."""
    text = str(raw).translate(_FULLWIDTH_TRANS).strip()
    return re.sub(r"\s+", " ", text)


def normalize_tenor(raw: object) -> str | None:
    """Normalize diverse tenor representations into canonical tags such as '1Y', '3M'."""
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return None
    text = normalize_curve_name(str(raw)).upper().replace(" ", "")
    if not text:
        return None

    # Standard suffixes in Chinese and English
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(年|Y|YR|YRS)", text)
    if m:
        num = float(m.group(1))
        return f"{int(num)}Y" if num.is_integer() else f"{num:g}Y"

    m = re.fullmatch(r"(\d+(?:\.\d+)?)(个月|月|M|MO|MON|MONTHS?)", text)
    if m:
        num = float(m.group(1))
        return f"{int(num)}M" if num.is_integer() else f"{num:g}M"

    m = re.fullmatch(r"(\d+(?:\.\d+)?)(天|日|D|DAY|DAYS)", text)
    if m:
        num = float(m.group(1))
        return f"{int(num)}D" if num.is_integer() else f"{num:g}D"

    # Numeric years (e.g. 0.25 -> 3M, 3.0 -> 3Y)
    try:
        years = float(text)
    except ValueError:
        return None

    for approx, label in _NUMERIC_YEAR_TENORS.items():
        if abs(years - approx) < 0.015:
            return label
    if years >= 1.0 and abs(years - round(years)) < 0.02:
        return f"{int(round(years))}Y"
    return f"{years:g}Y"


def standardize_yield_frame(
    frame: pd.DataFrame,
    *,
    allowed_tenors: Iterable[str] | None = None,
    default_source: str | None = None,
) -> pd.DataFrame:
    """Validate, deduplicate, and sort a yield curve DataFrame into canonical form."""
    if frame is None or frame.empty:
        return empty_yield_frame()

    df = frame.copy()
    if "source" not in df.columns and default_source is not None:
        df["source"] = default_source

    missing = set(STANDARD_COLUMNS) - set(df.columns)
    if missing:
        raise ValueError(f"Yield DataFrame missing required columns: {sorted(missing)}")

    df = df[STANDARD_COLUMNS].copy()
    parsed_dates = pd.to_datetime(df["date"], errors="coerce")
    df["date"] = parsed_dates.dt.strftime("%Y-%m-%d")
    df["curve_key"] = df["curve_key"].astype(str).map(normalize_curve_name)
    df["tenor"] = df["tenor"].map(normalize_tenor)
    df["yield_pct"] = pd.to_numeric(df["yield_pct"], errors="coerce")
    df["source"] = df["source"].astype(str).str.strip()

    df = df.dropna(subset=["date", "curve_key", "tenor", "yield_pct"])
    df = df[df["curve_key"] != ""]
    if allowed_tenors is not None:
        allowed = {normalize_tenor(t) for t in allowed_tenors if normalize_tenor(t)}
        df = df[df["tenor"].isin(allowed)]

    if df.empty:
        return empty_yield_frame()

    df = (
        df.drop_duplicates(subset=["date", "curve_key", "tenor"], keep="last")
        .sort_values(["date", "curve_key", "tenor"])
        .reset_index(drop=True)
    )
    return df


def coalesce_yield_frames(ordered_frames: Sequence[pd.DataFrame]) -> pd.DataFrame:
    """Combine multiple frames in priority order, keeping the first valid observation."""
    non_empty = [standardize_yield_frame(df) for df in ordered_frames if df is not None and not df.empty]
    if not non_empty:
        return empty_yield_frame()
    combined = pd.concat(non_empty, ignore_index=True)
    combined = (
        combined.drop_duplicates(subset=["date", "curve_key", "tenor"], keep="first")
        .sort_values(["date", "curve_key", "tenor"])
        .reset_index(drop=True)
    )
    return combined


def upsert_yield_frames(existing: pd.DataFrame, incoming: pd.DataFrame) -> pd.DataFrame:
    """Merge incoming records onto existing records, overwriting matching keys."""
    frames = [df for df in (existing, incoming) if df is not None and not df.empty]
    if not frames:
        return empty_yield_frame()
    combined = pd.concat([standardize_yield_frame(df) for df in frames], ignore_index=True)
    combined = (
        combined.drop_duplicates(subset=["date", "curve_key", "tenor"], keep="last")
        .sort_values(["date", "curve_key", "tenor"])
        .reset_index(drop=True)
    )
    return combined


class BaseYieldAdapter(ABC):
    """Abstract base class for all yield curve data source adapters."""

    name: str = "base"

    @abstractmethod
    def fetch(
        self,
        curve_keys: Sequence[str],
        start_date: str,
        end_date: str,
        allowed_tenors: Iterable[str] | None = None,
    ) -> pd.DataFrame:
        """Fetch yield curve observations in canonical long-table format."""
