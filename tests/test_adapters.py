"""Unit tests for date chunking, fullwidth normalization, and manual import parsing."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd

from src.fetcher.akshare_adapter import AkShareAdapter, iter_date_chunks
from src.fetcher.base import normalize_curve_name, normalize_tenor, upsert_yield_frames
from src.fetcher.manual_adapter import ManualImportAdapter


def test_normalization_and_upsert() -> None:
    assert normalize_curve_name("中债城投债收益率曲线(AA＋)") == "中债城投债收益率曲线(AA+)"
    assert normalize_tenor("3年") == "3Y"
    assert normalize_tenor("6月") == "6M"
    assert normalize_tenor(0.25) == "3M"
    assert normalize_tenor("10y") == "10Y"

    old = pd.DataFrame([
        ("2026-11-26", "CGB", "3Y", 1.20, "chinabond"),
        ("2026-11-27", "CGB", "3Y", 1.21, "chinabond"),
    ], columns=["date", "curve_key", "tenor", "yield_pct", "source"])
    new = pd.DataFrame([
        ("2026-11-27", "CGB", "3Y", 1.22, "manual_import"),
    ], columns=["date", "curve_key", "tenor", "yield_pct", "source"])
    merged = upsert_yield_frames(old, new)
    assert len(merged) == 2
    row_27 = merged[merged["date"] == "2026-11-27"].iloc[0]
    assert row_27["yield_pct"] == 1.22
    assert row_27["source"] == "manual_import"


def test_akshare_chunks_under_365_days() -> None:
    chunks = iter_date_chunks("2024-01-01", "2026-01-15", max_days=300)
    assert len(chunks) >= 3
    for s, e in chunks:
        d0 = datetime.strptime(s, "%Y-%m-%d")
        d1 = datetime.strptime(e, "%Y-%m-%d")
        assert (d1 - d0).days < 365

    mock_ak = MagicMock()
    mock_ak.bond_china_yield.return_value = pd.DataFrame({
        "曲线名称": ["中债国债收益率曲线"],
        "日期": ["2025-01-02"],
        "1年": [1.10],
        "3年": [1.20],
        "5年": [1.35],
    })
    adapter = AkShareAdapter({"network": {"request_delay_range": [0, 0]}}, ak_module=mock_ak)
    df = adapter.fetch(["CGB"], "2024-01-01", "2025-02-01", allowed_tenors=["1Y", "3Y", "5Y"])
    assert mock_ak.bond_china_yield.call_count == 2
    assert set(df["tenor"]) == {"1Y", "3Y", "5Y"}


def test_manual_import_long_and_wide(tmp_path: Path) -> None:
    cfg = {
        "curves": {
            "CDB": {"label": "中债国开债收益率曲线", "chinabond_name": "中债国开债收益率曲线"},
            "LGFV_AA+": {"label": "中债城投债收益率曲线(AA+)", "chinabond_name": "中债城投债收益率曲线(AA+)"},
        }
    }
    # Long CSV
    long_csv = tmp_path / "manual_long.csv"
    long_csv.write_text(
        "日期,曲线名称,期限,收益率(%)\n2026-11-27,中债城投债收益率曲线(AA＋),3年,1.88\n",
        encoding="utf-8-sig",
    )
    # Wide CSV
    wide_csv = tmp_path / "manual_wide.csv"
    wide_csv.write_text(
        "date,CDB_5Y\n2026-11-27,1.48\n",
        encoding="utf-8-sig",
    )

    adapter = ManualImportAdapter(cfg, tmp_path)
    out = adapter.fetch(["CDB", "LGFV_AA+"], "2026-01-01", "2026-12-31", allowed_tenors=["3Y", "5Y"])
    assert len(out) == 2
    assert set(zip(out["curve_key"], out["tenor"], out["yield_pct"])) == {
        ("LGFV_AA+", "3Y", 1.88),
        ("CDB", "5Y", 1.48),
    }
