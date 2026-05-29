from __future__ import annotations

from datetime import date
from functools import lru_cache

from .datasource import OfflineDzhDataSource
from .errors import MissingDataError
from .models import FactorSnapshot, L2Record, YUAN_PER_YI


def stock_uzzjc(engine, object_code: str, trade_date) -> float:
    snap = engine.snapshot(object_code, '个股', engine.data_source.stock_name(object_code), trade_date)
    return snap.uzzjc


LOW_TURNOVER_THRESHOLD_YI = 25_000.0


class FactorEngine:
    def __init__(self, data_source: OfflineDzhDataSource):
        self.data_source = data_source

    @lru_cache(maxsize=4096)
    def uzzjd_value(self, object_code: str, trade_date: date) -> float:
        record = self.data_source.record(object_code, trade_date)
        coef = 0.6 if self.market_condition_yi(trade_date) < LOW_TURNOVER_THRESHOLD_YI else 0.96
        return (coef * record.ddxl + record.ddxb - 0.07 * record.ddxs) * record.amo / YUAN_PER_YI

    def snapshot(self, object_code: str, object_type: str, name: str, trade_date: date) -> FactorSnapshot:
        record = self.data_source.record(object_code, trade_date)
        uzzjd_values = [self.uzzjd_value(object_code, prior_date) for prior_date in self.prior_dates(trade_date, 4)]
        a = self.uzzjd_value(object_code, trade_date)
        uzzjc = calculate_uzzjc(uzzjd, *uzzjd_values)
        turnover_yi = self.market_turnover_yi(trade_date)
        threshold_yi = turnover_yi / 400.0
        return FactorSnapshot(
            date=trade_date,
            object_type=object_type,
            object_code=object_code,
            name=name,
            data_source=record.data_source,
            ddxl=record.ddxl,
            ddxb=record.ddxb,
            ddxs=record.ddxs,
            amo=record.amo,
            amo_yi=record.amo_yi,
            uzzjd=uzzjd,
            uzzjd_1=uzzjd_values[0],
            uzzjd_2=uzzjd_values[1],
            uzzjd_3=uzzjd_values[2],
            uzzjd_4=uzzjd_values[3],
            uzzjc=uzzjc,
            market_turnover_yi=turnover_yi,
            threshold_yi=threshold_yi,
            passed=b > threshold_yi if object_type == "概念板块" else a > threshold_yi,
        )

    def latest_date(self) -> date:
        return self.data_source.trading_dates()[-1]

    def resolve_date(self, value: str) -> date:
        if value == "latest":
            return self.latest_date()
        return date.fromisoformat(value)

    def prior_dates(self, trade_date: date, count: int) -> list[date]:
        dates = self.data_source.trading_dates()
        try:
            idx = dates.index(trade_date)
        except ValueError as exc:
            raise MissingDataError(
                f"沪深成交额数据中没有 {trade_date.isoformat()}。",
                ["沪深 A 股日线 Level2/ACE 大单统计、资金流向、DDE/BIGORDER 相关历史数据"],
            ) from exc
        if idx < count:
            raise MissingDataError(
                f"{trade_date.isoformat()} 之前不足 {count} 个交易日，无法计算 B。",
                ["近一年数据外，还需要至少 44 个交易日预热数据"],
            )
        return list(reversed(dates[idx - count : idx]))

    def market_turnover_yi(self, trade_date: date) -> float:
        turnover = self.data_source.market_turnover().get(trade_date)
        if turnover is None:
            raise MissingDataError(
                f"缺少 {trade_date.isoformat()} 的沪深两市成交额。",
                ["沪深 A 股 Level2/ACE 大单统计、资金流向、DDE/BIGORDER 相关历史数据"],
            )
        return turnover / YUAN_PER_YI

    def market_condition_yi(self, trade_date: date) -> float:
        dates = self.data_source.trading_dates()
        try:
            idx = dates.index(trade_date)
        except ValueError as exc:
            raise MissingDataError(f"沪深成交额数据中没有 {trade_date.isoformat()}。") from exc
        if idx < 29:
            raise MissingDataError(
                f"{trade_date.isoformat()} 之前不足 30 个交易日，无法计算成交额条件。",
                ["近一年数据外，还需要至少 44 个交易日预热数据"],
            )
        turnover = self.data_source.market_turnover()
        rolling_30_yi = sum(turnover[d] for d in dates[idx - 29 : idx + 1]) / 30.0 / YUAN_PER_YI
        prev_yi = turnover[dates[idx - 1]] / YUAN_PER_YI
        return (rolling_30_yi + prev_yi) / 2.0


def calculate_uzzjc(uzzjd: float, uzzjd_1: float, uzzjd_2: float, uzzjd_3: float, uzzjd_4: float) -> float:
    return uzzjd - 0.618 * uzzjd_1 - 0.71 * uzzjd_2 - 0.63 * uzzjd_3 - 0.38 * uzzjd_4
