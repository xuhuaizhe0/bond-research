"""Unit tests for V2.2 prefecture-level city spreads and reference YTM calculation."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.calculator.regional import build_city_spreads_bundle
from src.fetcher.ifind_adapter import parse_city_index_name


def test_parse_city_index_name_strict_filter() -> None:
    assert parse_city_index_name("城投信用利差(余额平均):分地市:江苏省:苏州市") == ("江苏", "苏州市")
    assert parse_city_index_name("城投信用利差(中位数):分地市:新疆维吾尔自治区:阿勒泰地区") == ("新疆", "阿勒泰地区")
    # Reject county-level (分区县) and malformed names
    assert parse_city_index_name("城投信用利差(余额平均):分区县:江苏省:苏州市:太仓市") == (None, None)
    assert parse_city_index_name("城投超额利差(中位数)(分省份):江苏省") == (None, None)


def test_build_city_spreads_bundle_and_reference_ytm() -> None:
    dates = pd.bdate_range("2024-01-02", periods=430).strftime("%Y-%m-%d").tolist()
    city_df = pd.concat([
        pd.DataFrame({
            "date": dates,
            "province": "江苏",
            "city": "苏州市",
            "method": "余额平均",
            "edb_code": "L020049700",
            "spread_bp": np.linspace(30.0, 50.0, 430),
            "source": "ifind_edb",
        }),
        pd.DataFrame({
            "date": dates,
            "province": "贵州",
            "city": "遵义市",
            "method": "余额平均",
            "edb_code": "L020049900",
            "spread_bp": np.linspace(150.0, 185.0, 430),
            "source": "ifind_edb",
        }),
    ], ignore_index=True)

    yield_df = pd.concat([
        pd.DataFrame({
            "date": dates,
            "curve_key": "CGB",
            "tenor": "3Y",
            "yield_pct": np.full(430, 1.25),
            "source": "chinabond",
        }),
        pd.DataFrame({
            "date": dates,
            "curve_key": "CDB",
            "tenor": "3Y",
            "yield_pct": np.full(430, 1.45),
            "source": "chinabond",
        }),
    ], ignore_index=True)

    bundle = build_city_spreads_bundle(city_df, yield_df)
    assert bundle["has_data"] is True
    assert bundle["default_method"] == "余额平均"
    assert bundle["cities_covered"] == 2
    assert bundle["latest_benchmarks"]["CGB"]["3Y"] == pytest.approx(1.25)
    assert bundle["latest_benchmarks"]["CDB"]["3Y"] == pytest.approx(1.45)

    m_obj = bundle["by_method"]["余额平均"]
    assert m_obj["rows"][0]["city"] == "遵义市"
    assert m_obj["rows"][0]["spread_bp"] == pytest.approx(185.0)
    # Reference YTM on frontend: 185 / 100 + 1.25 = 3.10%
    sz_hist = m_obj["history"]["series"]["江苏|苏州市"]
    assert len(sz_hist) == len(bundle["weekly_benchmarks"]["dates"])
    assert len(bundle["weekly_benchmarks"]["CGB"]["3Y"]) == len(sz_hist)
    assert sz_hist[-1] == pytest.approx(50.0)
