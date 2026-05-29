from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from .concepts import build_concept_mappings
from .datasource import OfflineDzhDataSource, is_hushen_a_share
from .errors import MissingDataError
from .factors import FactorEngine, calculate_uzzjc, stock_uzzjc
from .models import ConceptMapping, FactorSnapshot, L2Record

SELECTED_BOARD_COUNT = 5
STOCKS_PER_BOARD = 10
REVERSE_STOCK_COUNT = 8


@dataclass(frozen=True)
class SelectionResult:
    trade_date: date
    board_snapshots: list[FactorSnapshot]
    stock_snapshots: list[FactorSnapshot]
    reverse_board_snapshot: FactorSnapshot
    reverse_stock_snapshots: list[FactorSnapshot]
    skipped: list[str]

    def rows(self) -> list[dict[str, object]]:
        return self.positive_rows() + self.reverse_rows()

    def positive_rows(self) -> list[dict[str, object]]:
        rows: list[dict[str, object]] = []
        for rank, snap in enumerate(self.board_snapshots, start=1):
            row = snap.to_row()
            row["方向"] = "正向"
            row["排名"] = rank
            row["概念映射"] = "板块"
            row["所属板块"] = snap.name
            row["板块代码"] = snap.object_code
            row["板块排名"] = rank
            row["板块内个股排名"] = ""
            rows.append(row)
        for rank, snap in enumerate(self.stock_snapshots, start=1):
            row = snap.to_row()
            row["方向"] = "正向"
            row["排名"] = rank
            row["概念映射"] = "个股"
            board_name, _, stock_name = snap.name.partition(":")
            row["所属板块"] = board_name
            row["板块代码"] = getattr(snap, "board_code", "")
            row["板块排名"] = getattr(snap, "board_rank", "")
            row["板块内个股排名"] = getattr(snap, "stock_rank_in_board", "")
            row["名称"] = stock_name or snap.name
            rows.append(row)
        return rows

    def reverse_rows(self) -> list[dict[str, object]]:
        rows: list[dict[str, object]] = []
        board_row = self.reverse_board_snapshot.to_row()
        board_row["方向"] = "反向"
        board_row["排名"] = 1
        board_row["概念映射"] = "板块"
        board_row["所属板块"] = self.reverse_board_snapshot.name
        board_row["板块代码"] = self.reverse_board_snapshot.object_code
        board_row["板块排名"] = "倒数第1"
        board_row["板块内个股排名"] = ""
        rows.append(board_row)

        for rank, snap in enumerate(self.reverse_stock_snapshots, start=1):
            row = snap.to_row()
            row["方向"] = "反向"
            row["排名"] = rank
            row["概念映射"] = "个股"
            board_name, _, stock_name = snap.name.partition(":")
            row["所属板块"] = board_name
            row["板块代码"] = getattr(snap, "board_code", "")
            row["板块排名"] = getattr(snap, "board_rank", "")
            row["板块内个股排名"] = getattr(snap, "stock_rank_in_board", "")
            row["名称"] = stock_name or snap.name
            rows.append(row)
        return rows


def select_strong_capital(dzh_root: str, trade_date: date, data_source: Any | None = None) -> SelectionResult:
    data_source = data_source or OfflineDzhDataSource(dzh_root)
    data_source.ensure_root()
    engine = FactorEngine(data_source)
    mappings = build_concept_mappings(dzh_root)

    all_board_snaps: list[tuple[ConceptMapping, FactorSnapshot]] = []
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
        all_board_snaps.append((mapping, snap))
        if snap.uzzjc > snap.threshold_yi:
            board_snaps.append((mapping, snap))

    board_snaps.sort(key=lambda item: item[1].uzzjc, reverse=True)
    selected_boards = board_snaps[:SELECTED_BOARD_COUNT]
    if len(selected_boards) < SELECTED_BOARD_COUNT:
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
                uzzjc_1 = stock_uzzjc(engine, snap.object_code, t1_date)
                uzzjc_2 = stock_uzzjc(engine, snap.object_code, t2_date)
            except MissingDataError as exc:
                skipped.append(f"{mapping.concept.name}/{snap.object_code}: {exc}")
                continue
            if uzzjc_1 >= 0 or uzzjc_2 >= 0:
                continue
            if snap.uzzjd <= abs(uzzjc_1 + uzzjc_2):
                continue
            used_stock_codes.add(snap.object_code)
            stock_rank += 1
            decorated = FactorSnapshot(
                date=snap.date,
                object_type=snap.object_type,
                object_code=snap.object_code,
                name=f"{mapping.concept.name}:{snap.name}",
                data_source=snap.data_source,
                ddxl=snap.ddxl,
                ddxb=snap.ddxb,
                ddxs=snap.ddxs,
                amo=snap.amo,
                amo_yi=snap.amo_yi,
                uzzjd=snap.uzzjd,
                uzzjd_1=snap.uzzjd_1,
                uzzjd_2=snap.uzzjd_2,
                uzzjd_3=snap.uzzjd_3,
                uzzjd_4=snap.uzzjd_4,
                uzzjc=snap.uzzjc,
                market_turnover_yi=snap.market_turnover_yi,
                threshold_yi=snap.threshold_yi,
                passed=snap.uzzjd > board_snapshot.threshold_yi,
            )
            object.__setattr__(decorated, "board_code", mapping.block_object_code)
            object.__setattr__(decorated, "board_rank", board_rank)
            object.__setattr__(decorated, "stock_rank_in_board", stock_rank)
            stock_snaps.append(decorated)


    if len(stock_snaps) < expected_stock_count:
        raise MissingDataError(
            f"{trade_date.isoformat()} 最强资金板块内可用个股不足 {expected_stock_count} 只。",
            ["沪深 A 股 Level2/ACE 大单统计、资金流向、DDE/BIGORDER 相关历史数据"],
        )

    if not all_board_snaps:
        raise MissingDataError(
            f"{trade_date.isoformat()} 没有可用于反向筛选的概念板块。",
            [
                "板块资料、概念板块、板块指数数据",
                "板块指数 Level2/ACE 大单统计、资金流向、DDE/BIGORDER 相关历史数据",
            ],
        )
    all_board_snaps.sort(key=lambda item: item[1].uzzjc, reverse=True)
    reverse_mapping, reverse_board_snapshot = all_board_snaps[-1]
    reverse_data_source = getattr(data_source, "reverse_data_source", data_source)
    reverse_engine = engine if reverse_data_source is data_source else FactorEngine(reverse_data_source)
    reverse_stock_snaps = select_reverse_stocks(
        reverse_engine,
        reverse_data_source,
        reverse_mapping,
        reverse_board_snapshot,
        trade_date,
        skipped,
    )

    return SelectionResult(
        trade_date=trade_date,
        board_snapshots=[snap for _, snap in selected_boards],
        stock_snapshots=stock_snaps,
        reverse_board_snapshot=reverse_board_snapshot,
        reverse_stock_snapshots=reverse_stock_snaps,
        skipped=skipped,
    )


def select_reverse_stocks(
    engine: FactorEngine,
    data_source: Any,
    mapping: ConceptMapping,
    board_snapshot: FactorSnapshot,
    trade_date: date,
    skipped: list[str],
) -> list[FactorSnapshot]:
    candidates: list[FactorSnapshot] = []
    for member in sorted(mapping.members):
        if not is_hushen_a_share(member):
            continue
        try:
            candidates.append(engine.snapshot(member, "个股", data_source.stock_name(member), trade_date))
        except MissingDataError as exc:
            skipped.append(f"反向/{mapping.concept.name}/{member}: {exc}")
    candidates.sort(key=lambda snap: snap.uzzjd)
    picked: list[FactorSnapshot] = []
    for stock_rank, snap in enumerate(candidates, start=1):
        decorated = FactorSnapshot(
            date=snap.date,
            object_type=snap.object_type,
            object_code=snap.object_code,
            name=f"{mapping.concept.name}:{snap.name}",
            data_source=snap.data_source,
            ddxl=snap.ddxl,
            ddxb=snap.ddxb,
            ddxs=snap.ddxs,
            amo=snap.amo,
            amo_yi=snap.amo_yi,
            uzzjd=snap.uzzjd,
            uzzjd_1=snap.uzzjd_1,
            uzzjd_2=snap.uzzjd_2,
            uzzjd_3=snap.uzzjd_3,
            uzzjd_4=snap.uzzjd_4,
            uzzjc=snap.uzzjc,
            market_turnover_yi=snap.market_turnover_yi,
            threshold_yi=snap.threshold_yi,
            passed=snap.uzzjd > board_snapshot.threshold_yi,
        )
        object.__setattr__(decorated, "board_code", mapping.block_object_code)
        object.__setattr__(decorated, "board_rank", "倒数第1")
        object.__setattr__(decorated, "stock_rank_in_board", stock_rank)
        picked.append(decorated)
        if len(picked) == REVERSE_STOCK_COUNT:
            break
    if len(picked) < REVERSE_STOCK_COUNT:
        raise MissingDataError(
            f"{trade_date.isoformat()} 最弱资金板块 {mapping.concept.name} 内可用个股不足 {REVERSE_STOCK_COUNT} 只。",
            ["沪深 A 股 Level2/ACE 大单统计、资金流向、DDE/BIGORDER 相关历史数据"],
        )
    return picked


def check_ab_rows(
    dzh_root: str,
    trade_date: date,
    limit: int = 50,
    data_source: Any | None = None,
) -> tuple[list[dict[str, object]], list[str]]:
    data_source = data_source or OfflineDzhDataSource(dzh_root)
    data_source.ensure_root()
    engine = FactorEngine(data_source)
    rows: list[dict[str, object]] = []
    skipped: list[str] = []
    for mapping in build_concept_mappings(dzh_root):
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
        row = snap.to_row()
        row["映射状态"] = mapping.status
        row["映射相似度"] = round(mapping.score, 6)
        row["缺失成分数"] = len(mapping.missing_members)
        row["额外成分数"] = len(mapping.extra_members)
        rows.append(row)
    rows.sort(key=lambda row: float(row["UZZJC"]), reverse=True)
    return rows[:limit], skipped


def aggregate_concept_snapshot(
    engine: FactorEngine,
    data_source: Any,
    mapping: ConceptMapping,
    trade_date: date,
) -> FactorSnapshot:
    dates = [trade_date, *engine.prior_dates(trade_date, 4)]
    records = {item_date: aggregate_concept_record(data_source, mapping, item_date) for item_date in dates}
    uzzjd_values: dict[date, float] = {}
    for item_date, record in records.items():
        coef = 0.6 if engine.market_condition_yi(item_date) < 25_000.0 else 0.96
        uzzjd_values[item_date] = (coef * record.ddxl + record.ddxb - 0.07 * record.ddxs) * record.amo / 100_000_000.0

    record = records[trade_date]
    prior = dates[1:]
    uzzjd = uzzjd_values[trade_date]
    uzzjc = calculate_uzzjc(uzzjd, uzzjd_values[prior[0]], uzzjd_values[prior[1]], uzzjd_values[prior[2]], uzzjd_values[prior[3]])
    turnover_yi = engine.market_turnover_yi(trade_date)
    threshold_yi = turnover_yi / 400.0
    return FactorSnapshot(
        date=trade_date,
        object_type="概念板块",
        object_code=mapping.block_object_code,
        name=mapping.concept.name,
        data_source=record.data_source,
        ddxl=record.ddxl,
        ddxb=record.ddxb,
        ddxs=record.ddxs,
        amo=record.amo,
        amo_yi=record.amo_yi,
        uzzjd=uzzjd,
        uzzjd_1=uzzjd_values[prior[0]],
        uzzjd_2=uzzjd_values[prior[1]],
        uzzjd_3=uzzjd_values[prior[2]],
        uzzjd_4=uzzjd_values[prior[3]],
        uzzjc=uzzjc,
        market_turnover_yi=turnover_yi,
        threshold_yi=threshold_yi,
        passed=uzzjc > threshold_yi,
    )


def aggregate_concept_record(data_source: Any, mapping: ConceptMapping, trade_date: date) -> L2Record:
    records: list[L2Record] = []
    missing = 0
    for member in mapping.members:
        if not is_hushen_a_share(member):
            continue
        try:
            records.append(data_source.record(member, trade_date))
        except MissingDataError:
            missing += 1
    if not records:
        raise MissingDataError(
            f"{mapping.concept.name} 在 {trade_date.isoformat()} 没有可汇总的成分股 Level2/ACE 数据。",
            ["沪深 A 股 Level2/ACE 大单统计、资金流向、DDE/BIGORDER 相关历史数据"],
        )
    return L2Record(
        object_code=mapping.block_object_code,
        date=trade_date,
        amo=sum(record.amo for record in records),
        buy_total=sum(record.buy_total for record in records),
        buy_mid_plus=sum(record.buy_mid_plus for record in records),
        buy_big_plus=sum(record.buy_big_plus for record in records),
        buy_super=sum(record.buy_super for record in records),
        sell_total=sum(record.sell_total for record in records),
        sell_mid_plus=sum(record.sell_mid_plus for record in records),
        sell_big_plus=sum(record.sell_big_plus for record in records),
        sell_super=sum(record.sell_super for record in records),
        data_source=f"aggregate_members:{len(records)} ok/{missing} missing",
    )
