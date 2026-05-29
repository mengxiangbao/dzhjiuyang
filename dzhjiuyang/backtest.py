from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .concepts import build_concept_mappings
from .datasource import OfflineDzhDataSource, is_hushen_a_share
from .errors import MissingDataError
from .factors import FactorEngine, calculate_uzzjc, stock_uzzjc as _stock_uzzjc
from .models import ConceptMapping, FactorSnapshot
from .prices import build_price_source
from .selection import SELECTED_BOARD_COUNT, STOCKS_PER_BOARD, aggregate_concept_snapshot


MAX_POSITIONS = 5
STOCK_THRESHOLD_DIVISOR = 500.0
WARMUP_DAYS = 44
LOT_SIZE = 100


@dataclass
class Position:
    object_code: str
    name: str
    quantity: float
    entry_date: date
    entry_price: float
    entry_value: float


@dataclass
class SignalStage:
    raw: list[FactorSnapshot]
    threshold: list[FactorSnapshot]
    factor: list[FactorSnapshot]
    ma: list[FactorSnapshot]
    stock_threshold_yi: float
    market_turnover_yi: float


def backtest_fixed_capital(
    dzh_root: str,
    start: date | None,
    end: date | None,
    initial_cash: float,
    price_csv: str | Path | None = None,
    data_source: Any | None = None,
    price_source: Any | None = None,
) -> list[dict[str, object]]:
    data_source = data_source or OfflineDzhDataSource(dzh_root)
    data_source.ensure_root()
    if price_source is None:
        price_source = data_source if price_csv is None and hasattr(data_source, "close") else build_price_source(dzh_root, price_csv)
    engine = FactorEngine(data_source)
    mappings = build_concept_mappings(dzh_root)
    trading_dates = data_source.trading_dates()
    backtest_dates = resolve_backtest_dates(trading_dates, start, end)

    cash = float(initial_cash)
    positions: dict[str, Position] = {}
    rows: list[dict[str, object]] = []
    previous_total = float(initial_cash)

    for trade_date in backtest_dates:
        stage = build_gc1(data_source, engine, mappings, price_source, trade_date)

        sells: list[str] = []
        for object_code, position in list(positions.items()):
            close = price_source.close(object_code, trade_date)
            ma10 = price_source.ma(object_code, trade_date, 10)
            if close < ma10:
                value = position.quantity * close
                cash += value
                sells.append(
                    f"{object_code} {position.name}@{round(close, 4)} "
                    f"数量{int(position.quantity)} 金额{round(value, 2)} 跌破10日线"
                )
                del positions[object_code]

        buys: list[str] = []
        candidates = [snap for snap in stage.ma if snap.object_code not in positions]
        candidates.sort(key=lambda snap: snap.uzzjd, reverse=True)
        for snap in candidates:
            if len(positions) >= MAX_POSITIONS or cash <= 0:
                break
            close = price_source.close(snap.object_code, trade_date)
            portfolio_value = cash + positions_value(positions, price_source, trade_date)
            target_value = portfolio_value / MAX_POSITIONS
            quantity = whole_lot_quantity(min(cash, target_value), close)
            if quantity <= 0 or close <= 0:
                continue
            buy_value = quantity * close
            cash -= buy_value
            stock_name = stock_display_name(snap)
            positions[snap.object_code] = Position(
                object_code=snap.object_code,
                name=stock_name,
                quantity=quantity,
                entry_date=trade_date,
                entry_price=close,
                entry_value=buy_value,
            )
            buys.append(f"{snap.object_code} {stock_name}@{round(close, 4)} 数量{quantity} 金额{round(buy_value, 2)}")

        holding_value = positions_value(positions, price_source, trade_date)
        total = cash + holding_value
        daily_return = 0.0 if previous_total == 0 else total / previous_total - 1.0
        previous_total = total
        rows.append(
            {
                "日期": trade_date.isoformat(),
                "现金": round(cash, 2),
                "持仓市值": round(holding_value, 2),
                "总资产": round(total, 2),
                "当日收益率": round(daily_return, 6),
                "累计收益率": round(total / initial_cash - 1.0, 6),
                "持仓数": len(positions),
                "持仓": format_positions(positions, price_source, trade_date),
                "买入": "；".join(buys),
                "卖出": "；".join(sells),
                "GC1_正向信号数": len(stage.raw),
                "GC1_UZZJD阈值后": len(stage.threshold),
                "GC1_UZZJD反转后": len(stage.factor),
                "GC1_均线后": len(stage.ma),
                "候选代码": "；".join(f"{snap.object_code}:{stock_display_name(snap)}" for snap in stage.ma),
                "沪深成交额_亿元": round(stage.market_turnover_yi, 6),
                "个股UZZJD阈值_亿元": round(stage.stock_threshold_yi, 6),
            }
        )

    return rows


def resolve_backtest_dates(trading_dates: list[date], start: date | None, end: date | None) -> list[date]:
    if not trading_dates:
        raise MissingDataError(
            "没有可用交易日，无法回测。",
            ["沪深 A 股 Level2/ACE 大单统计、资金流向、DDE/BIGORDER 相关历史数据"],
        )
    end_date = end or trading_dates[-1]
    start_date = start or (end_date - timedelta(days=365))
    dates = [item for item in trading_dates if start_date <= item <= end_date]
    if not dates:
        raise MissingDataError(
            f"{start_date.isoformat()} 到 {end_date.isoformat()} 没有可用交易日，无法回测。",
            ["近一年沪深 A 股日线和 Level2/ACE 历史数据"],
        )
    first_index = trading_dates.index(dates[0])
    if first_index < WARMUP_DAYS:
        raise MissingDataError(
            f"{dates[0].isoformat()} 之前不足 {WARMUP_DAYS} 个交易日预热数据，无法计算 30日成交额、A滞后和均线。",
            ["近一年回测需要近一年再加至少 44 个交易日的沪深 A 股日线、板块指数日线、Level2/ACE 历史数据"],
        )
    return dates


def build_gc1(
    data_source: Any,
    engine: FactorEngine,
    mappings: list[ConceptMapping],
    price_source: Any,
    trade_date: date,
) -> SignalStage:
    raw = select_positive_signal_stocks(data_source, engine, mappings, trade_date, allow_partial=True)
    market_turnover_yi = engine.market_turnover_yi(trade_date)
    stock_threshold_yi = market_turnover_yi / STOCK_THRESHOLD_DIVISOR
    threshold = [snap for snap in raw if snap.uzzjd >= stock_threshold_yi]
    t1_date, t2_date = engine.prior_dates(trade_date, 2)
    factor: list[FactorSnapshot] = []
    for snap in threshold:
        try:
            uzzjc_1 = _stock_uzzjc(engine, snap.object_code, t1_date)
            uzzjc_2 = _stock_uzzjc(engine, snap.object_code, t2_date)
            if passes_gc1_factor_filter(snap, uzzjc_1, uzzjc_2):
                factor.append(snap)
        except MissingDataError:
            continue
    ma: list[FactorSnapshot] = []
    for snap in factor:
        try:
            if passes_ma_filter(price_source, snap.object_code, trade_date):
                ma.append(snap)
        except MissingDataError:
            continue
    ma.sort(key=lambda snap: snap.uzzjd, reverse=True)
    return SignalStage(
        raw=raw,
        threshold=threshold,
        factor=factor,
        ma=ma,
        stock_threshold_yi=stock_threshold_yi,
        market_turnover_yi=market_turnover_yi,
    )


def passes_gc1_factor_filter(snapshot: FactorSnapshot, uzzjc_1: float = 0.0, uzzjc_2: float = 0.0) -> bool:
    return snapshot.uzzjd > 0 and uzzjc_1 < 0 and uzzjc_2 < 0 and snapshot.uzzjd > abs(uzzjc_1 + uzzjc_2)


def passes_ma_filter(price_source: Any, object_code: str, trade_date: date) -> bool:
    ma5 = price_source.ma(object_code, trade_date, 5)
    ma20 = price_source.ma(object_code, trade_date, 20)
    ma30 = price_source.ma(object_code, trade_date, 30)
    return ma5 > ma20 > ma30


def select_positive_signal_stocks(
    data_source: Any,
    engine: FactorEngine,
    mappings: list[ConceptMapping],
    trade_date: date,
    allow_partial: bool = False,
) -> list[FactorSnapshot]:
    board_snaps: list[tuple[ConceptMapping, FactorSnapshot]] = []
    skipped: list[str] = []
    for mapping in mappings:
        direct_error: MissingDataError | None = None
        try:
            if mapping.block_id.isdigit():
                snap = engine.snapshot(mapping.block_object_code, "概念板块", mapping.concept.name, trade_date)
            else:
                raise MissingDataError("没有可直接读取的 B$ 板块对象，使用成分股汇总。")
        except MissingDataError as exc:
            direct_error = exc
            try:
                snap = aggregate_concept_snapshot(engine, data_source, mapping, trade_date)
            except MissingDataError as aggregate_exc:
                skipped.append(f"{mapping.concept.name}({mapping.block_object_code}): {direct_error}; 成分汇总也失败：{aggregate_exc}")
                continue
        if snap.uzzjc > snap.threshold_yi:
            board_snaps.append((mapping, snap))

    board_snaps.sort(key=lambda item: item[1].uzzjc, reverse=True)
    selected_boards = board_snaps[:SELECTED_BOARD_COUNT]
    if len(selected_boards) < SELECTED_BOARD_COUNT:
        if allow_partial:
            if not selected_boards:
                return []
        else:
            detail = ""
            if skipped:
                detail = "\n\n缺失/不可用数据示例：\n" + "\n".join(f"- {item}" for item in skipped[:10])
            raise MissingDataError(
                f"{trade_date.isoformat()} 可用且满足 UZZJC > 沪深成交额/400 的概念板块不足 {SELECTED_BOARD_COUNT} 个。{detail}",
                [
                    "板块资料、概念板块、板块指数数据",
                    "板块指数 Level2/ACE 大单统计、资金流向、DDE/BIGORDER 相关历史数据",
                ],
            )

    stock_snaps: list[FactorSnapshot] = []
    used_stock_codes: set[str] = set()
    t1_date, t2_date = engine.prior_dates(trade_date, 2)
    for board_rank, (mapping, board_snapshot) in enumerate(selected_boards, start=1):
        candidates: list[FactorSnapshot] = []
        for member in sorted(mapping.members):
            if not is_hushen_a_share(member):
                continue
            try:
                candidates.append(engine.snapshot(member, "个股", data_source.stock_name(member), trade_date))
            except MissingDataError as exc:
                skipped.append(f"{mapping.concept.name}/{member}: {exc}")
        candidates.sort(key=lambda snap: snap.uzzjd, reverse=True)
        stock_rank = 0
        for snap in candidates:
            if snap.object_code in used_stock_codes:
                continue
            if snap.uzzjd <= 0:
                continue
            try:
                uzzjc_1 = _stock_uzzjc(engine, snap.object_code, t1_date)
                uzzjc_2 = _stock_uzzjc(engine, snap.object_code, t2_date)
            except MissingDataError as exc:
                skipped.append(f"{mapping.concept.name}/{snap.object_code}: {exc}")
                continue
            if uzzjc_1 >= 0 or uzzjc_2 >= 0:
                continue
            if snap.uzzjd <= abs(uzzjc_1 + uzzjc_2):
                continue
            used_stock_codes.add(snap.object_code)
            stock_rank += 1
            decorated = decorate_stock_snapshot(snap, mapping, board_rank, stock_rank, board_snapshot.threshold_yi)
            stock_snaps.append(decorated)


    return stock_snaps


def decorate_stock_snapshot(
    snapshot: FactorSnapshot,
    mapping: ConceptMapping,
    board_rank: int,
    stock_rank: int,
    board_threshold_yi: float,
) -> FactorSnapshot:
    decorated = FactorSnapshot(
        date=snapshot.date,
        object_type=snapshot.object_type,
        object_code=snapshot.object_code,
        name=f"{mapping.concept.name}:{snapshot.name}",
        data_source=snapshot.data_source,
        ddxl=snapshot.ddxl,
        ddxb=snapshot.ddxb,
        ddxs=snapshot.ddxs,
        amo=snapshot.amo,
        amo_yi=snapshot.amo_yi,
        uzzjd=snapshot.uzzjd,
        uzzjd_1=snapshot.uzzjd_1,
        uzzjd_2=snapshot.uzzjd_2,
        uzzjd_3=snapshot.uzzjd_3,
        uzzjd_4=snapshot.uzzjd_4,
        uzzjc=snapshot.uzzjc,
        market_turnover_yi=snapshot.market_turnover_yi,
        threshold_yi=snapshot.threshold_yi,
        passed=snapshot.uzzjd > board_threshold_yi,
    )
    object.__setattr__(decorated, "board_code", mapping.block_object_code)
    object.__setattr__(decorated, "board_rank", board_rank)
    object.__setattr__(decorated, "stock_rank_in_board", stock_rank)
    return decorated


def positions_value(positions: dict[str, Position], price_source: Any, trade_date: date) -> float:
    return sum(position.quantity * price_source.close(position.object_code, trade_date) for position in positions.values())


def format_positions(positions: dict[str, Position], price_source: Any, trade_date: date) -> str:
    parts = []
    for position in positions.values():
        close = price_source.close(position.object_code, trade_date)
        value = position.quantity * close
        parts.append(f"{position.object_code} {position.name} 数量{int(position.quantity)} 市值{round(value, 2)}")
    return "；".join(parts)


def stock_display_name(snapshot: FactorSnapshot) -> str:
    _, _, stock_name = snapshot.name.partition(":")
    return stock_name or snapshot.name


def whole_lot_quantity(max_value: float, price: float, lot_size: int = LOT_SIZE) -> int:
    if max_value <= 0 or price <= 0 or lot_size <= 0:
        return 0
    return int(max_value // (price * lot_size)) * lot_size
