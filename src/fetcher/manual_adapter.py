"""Tier-3 manual CSV / Excel import adapter."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Iterable, Sequence

import pandas as pd

from .base import (
    BaseYieldAdapter,
    empty_yield_frame,
    normalize_curve_name,
    normalize_tenor,
    standardize_yield_frame,
)


def _match_curve_key(raw_label: object, config: dict[str, Any]) -> str | None:
    text = normalize_curve_name(str(raw_label))
    if not text:
        return None
    curves = config.get("curves", {})
    if text in curves:
        return text

    upper = text.upper()
    if upper in curves:
        return upper

    for curve_key, meta in curves.items():
        if normalize_curve_name(meta.get("label", "")) == text:
            return curve_key
        if normalize_curve_name(meta.get("chinabond_name", "")) == text:
            return curve_key

    # Common shorthand aliases in exported spreadsheets
    if "国开" in text or "CDB" in upper:
        return "CDB"
    if "国债" in text or "CGB" in upper:
        return "CGB"
    for rating in ("AA(2)", "AA+", "AA-", "AAA", "AA"):
        if f"({rating})" in text or text.endswith(rating):
            return f"LGFV_{rating}"
    return None


def _find_date_column(columns: Sequence[str]) -> str | None:
    for col in columns:
        low = str(col).strip().lower()
        if low in ("date", "日期", "交易日", "指标名称", "时间"):
            return str(col)
    for col in columns:
        if "日期" in str(col) or "date" in str(col).lower():
            return str(col)
    return None


def _parse_wide_column_header(header: str, config: dict[str, Any]) -> tuple[str, str] | None:
    """Parse combined wide column names like '中债城投债收益率曲线(AA+):3年' or 'LGFV_AAA_3Y'."""
    norm = normalize_curve_name(header)
    parts = [p.strip() for p in re.split(r"[:：|_/\s]+", norm) if p.strip()]
    if len(parts) < 2:
        return None

    # Check rightmost token for tenor, left remainder for curve
    tenor = normalize_tenor(parts[-1])
    if tenor:
        curve_key = _match_curve_key(" ".join(parts[:-1]), config)
        if curve_key:
            return curve_key, tenor

    # Check leftmost token for tenor, remainder for curve (e.g. '3Y_LGFV_AAA')
    tenor_left = normalize_tenor(parts[0])
    if tenor_left:
        curve_key = _match_curve_key(" ".join(parts[1:]), config)
        if curve_key:
            return curve_key, tenor_left
    return None


class ManualImportAdapter(BaseYieldAdapter):
    """Read manually exported CSV/Excel yield tables from data/manual_import/."""

    name = "manual_import"

    def __init__(self, config: dict[str, Any], import_dir: Path) -> None:
        self.config = config
        self.import_dir = Path(import_dir)
        self.import_dir.mkdir(parents=True, exist_ok=True)

    def list_import_files(self) -> list[Path]:
        files: list[Path] = []
        for path in sorted(self.import_dir.iterdir()):
            if not path.is_file():
                continue
            if path.name.startswith("~$") or path.name.upper().startswith("README"):
                continue
            if path.suffix.lower() in (".csv", ".xlsx", ".xls"):
                files.append(path)
        return files

    def _read_table(self, path: Path) -> pd.DataFrame:
        if path.suffix.lower() == ".csv":
            for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
                try:
                    return pd.read_csv(path, encoding=enc)
                except UnicodeDecodeError:
                    continue
            return pd.read_csv(path, encoding="utf-8", errors="ignore")
        return pd.read_excel(path)

    def _parse_dataframe(self, raw: pd.DataFrame, filename: str) -> pd.DataFrame:
        if raw.empty:
            return empty_yield_frame()

        df = raw.copy()
        df.columns = [str(c).strip() for c in df.columns]
        date_col = _find_date_column(list(df.columns))
        if date_col is None:
            return empty_yield_frame()

        # Case 1: Long table (date, curve, tenor, yield)
        curve_col = next(
            (c for c in df.columns if c.lower() in ("curve_key", "curve", "曲线名称", "曲线", "评级", "rating")),
            None,
        )
        tenor_col = next(
            (c for c in df.columns if c.lower() in ("tenor", "期限", "标准期限", "标准期限说明", "term")),
            None,
        )
        yield_col = next(
            (c for c in df.columns if c.lower() in ("yield_pct", "yield", "收益率", "收益率(%)", "到期收益率", "value")),
            None,
        )
        if curve_col and tenor_col and yield_col:
            out = pd.DataFrame({
                "date": df[date_col],
                "curve_key": df[curve_col].map(lambda x: _match_curve_key(x, self.config)),
                "tenor": df[tenor_col],
                "yield_pct": df[yield_col],
                "source": self.name,
            })
            return standardize_yield_frame(out)

        # Case 2: ChinaBond semi-wide export (date + curve_col + tenor columns: 1年, 3年, 5年...)
        tenor_cols = [c for c in df.columns if c != date_col and c != curve_col and normalize_tenor(c)]
        if curve_col and tenor_cols:
            melted = df.melt(id_vars=[date_col, curve_col], value_vars=tenor_cols, var_name="tenor", value_name="yield_pct")
            out = pd.DataFrame({
                "date": melted[date_col],
                "curve_key": melted[curve_col].map(lambda x: _match_curve_key(x, self.config)),
                "tenor": melted["tenor"],
                "yield_pct": melted["yield_pct"],
                "source": self.name,
            })
            return standardize_yield_frame(out)

        # Case 3: Pure wide table where columns encode curve + tenor (e.g. "LGFV_AAA_3Y")
        rows: list[pd.DataFrame] = []
        for col in df.columns:
            if col == date_col:
                continue
            parsed = _parse_wide_column_header(col, self.config)
            if parsed is not None:
                curve_key, tenor = parsed
                rows.append(
                    pd.DataFrame({
                        "date": df[date_col],
                        "curve_key": curve_key,
                        "tenor": tenor,
                        "yield_pct": df[col],
                        "source": self.name,
                    })
                )
        if rows:
            return standardize_yield_frame(pd.concat(rows, ignore_index=True))

        # Case 4: Wide tenor-only table where filename implies the curve_key
        inferred_curve = _match_curve_key(Path(filename).stem, self.config)
        if inferred_curve and tenor_cols:
            melted = df.melt(id_vars=[date_col], value_vars=tenor_cols, var_name="tenor", value_name="yield_pct")
            out = pd.DataFrame({
                "date": melted[date_col],
                "curve_key": inferred_curve,
                "tenor": melted["tenor"],
                "yield_pct": melted["yield_pct"],
                "source": self.name,
            })
            return standardize_yield_frame(out)

        return empty_yield_frame()

    def fetch(
        self,
        curve_keys: Sequence[str],
        start_date: str,
        end_date: str,
        allowed_tenors: Iterable[str] | None = None,
    ) -> pd.DataFrame:
        files = self.list_import_files()
        if not files:
            return empty_yield_frame()

        start_dt = pd.to_datetime(start_date).strftime("%Y-%m-%d")
        end_dt = pd.to_datetime(end_date).strftime("%Y-%m-%d")
        target_set = set(curve_keys)

        frames: list[pd.DataFrame] = []
        for path in files:
            try:
                raw = self._read_table(path)
                parsed = self._parse_dataframe(raw, path.name)
            except Exception:
                continue
            if parsed.empty:
                continue
            parsed = parsed[
                parsed["curve_key"].isin(target_set)
                & (parsed["date"] >= start_dt)
                & (parsed["date"] <= end_dt)
            ]
            if not parsed.empty:
                frames.append(parsed)

        if not frames:
            return empty_yield_frame()
        return standardize_yield_frame(pd.concat(frames, ignore_index=True), allowed_tenors=allowed_tenors)
