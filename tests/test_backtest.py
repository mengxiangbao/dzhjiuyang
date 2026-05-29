from __future__ import annotations

from datetime import date, timedelta

from dzhjiuyang.backtest import passes_gc1_factor_filter, passes_ma_filter, select_positive_signal_stocks, whole_lot_quantity
from dzhjiuyang.errors import MissingDataError
from dzhjiuyang.models import FactorSnapshot
from dzhjiuyang.prices import CsvDailyPriceSource, normalize_stock_code


def test_gc1_factor_filter_requires_positive_reversal_strength() -> None:
    snapshot = make_snapshot(uzzjd=9.0, uzzjd_1=-3.0, uzzjd_2=-4.0)
    assert passes_gc1_factor_filter(snapshot)

    assert not passes_gc1_factor_filter(make_snapshot(uzzjd=6.9, uzzjd_1=-3.0, uzzjd_2=-4.0))
    assert not passes_gc1_factor_filter(make_snapshot(uzzjd=9.0, uzzjd_1=1.0, uzzjd_2=-4.0))
    assert not passes_gc1_factor_filter(make_snapshot(uzzjd=0.0, uzzjd_1=-3.0, uzzjd_2=-4.0))


def test_csv_price_source_supports_ma_filters(tmp_path) -> None:
    rows = ["日期,代码,开盘价,最高价,最低价,收盘价"]
    start = date(2026, 1, 1)
    for idx in range(30):
        rows.append(f"{(start + timedelta(days=idx)).isoformat()},300476,{9 + idx},{11 + idx},{8 + idx},{10 + idx}")
    path = tmp_path / "prices.csv"
    path.write_text("\n".join(rows), encoding="utf-8")

    source = CsvDailyPriceSource(path)
    trade_date = start + timedelta(days=29)
    assert source.close("SZ300476", trade_date) == 39
    assert source.ohlc("SZ300476", trade_date) == {"open": 38.0, "high": 40.0, "low": 37.0, "close": 39.0}
    assert passes_ma_filter(source, "SZ300476", trade_date)


def test_normalize_stock_code_infers_market() -> None:
    assert normalize_stock_code("300476") == "SZ300476"
    assert normalize_stock_code("688256.SH") == "SH688256"
    assert normalize_stock_code("SZ.000725") == "SZ000725"


def test_whole_lot_quantity_rounds_down_to_100_shares() -> None:
    assert whole_lot_quantity(200_000, 40.69) == 4900
    assert whole_lot_quantity(3_000, 40.69) == 0


def test_backtest_signal_selection_can_continue_when_no_board_passes() -> None:
    class EmptyEngine:
        def snapshot(self, *args, **kwargs):
            raise MissingDataError("missing")

    assert select_positive_signal_stocks(object(), EmptyEngine(), [], date(2026, 5, 22), allow_partial=True) == []


def make_snapshot(uzzjd: float, uzzjd_1: float, uzzjd_2: float) -> FactorSnapshot:
    return FactorSnapshot(
        date=date(2026, 5, 22),
        object_type="个股",
        object_code="SZ300476",
        name="胜宏科技",
        data_source="test",
        ddxl=0.0,
        ddxb=0.0,
        ddxs=0.0,
        amo=0.0,
        amo_yi=0.0,
        uzzjd=uzzjd,
        uzzjd_1=uzzjd_1,
        uzzjd_2=uzzjd_2,
        uzzjd_3=0.0,
        uzzjd_4=0.0,
        uzzjc=0.0,
        market_turnover_yi=0.0,
        threshold_yi=0.0,
        passed=True,
    )
