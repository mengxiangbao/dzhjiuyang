from __future__ import annotations

import struct
from datetime import date, datetime
from pathlib import Path

from .errors import MissingDataError
from .models import L2Record

RECORD_SIZE = 92
HEADER_SIZE = 8


def parse_l2stat_day_file(path: Path, object_code: str) -> list[L2Record]:
    if not path.exists():
        raise MissingDataError(
            f"缺少 Level2/ACE 日资金统计文件：{path}",
            ["沪深 A 股和板块指数的 Level2/ACE 大单统计、资金流向、DDE/BIGORDER 相关历史数据"],
        )
    data = path.read_bytes()
    if len(data) < HEADER_SIZE:
        raise MissingDataError(f"Level2/ACE 文件过短或损坏：{path}")

    count = struct.unpack_from("<I", data, 0)[0]
    expected = HEADER_SIZE + count * RECORD_SIZE
    if expected != len(data):
        raise MissingDataError(
            f"Level2/ACE 文件结构不符合预期：{path}，记录数={count}，文件大小={len(data)}",
            ["沪深 A 股和板块指数的 Level2/ACE 大单统计、资金流向、DDE/BIGORDER 相关历史数据"],
        )

    records: list[L2Record] = []
    for index in range(count):
        offset = HEADER_SIZE + index * RECORD_SIZE
        values = struct.unpack_from("<" + "I" * 23, data, offset)
        timestamp = values[0]
        if timestamp <= 0:
            continue
        qwords = [values[i] + (values[i + 1] << 32) for i in range(1, 17, 2)]
        amo = float(qwords[0])
        records.append(
            L2Record(
                object_code=object_code,
                date=datetime.fromtimestamp(timestamp).date(),
                amo=amo,
                buy_total=float(qwords[0]),
                buy_mid_plus=float(qwords[1]),
                buy_big_plus=float(qwords[2]),
                buy_super=float(qwords[3]),
                sell_total=float(qwords[4]),
                sell_mid_plus=float(qwords[5]),
                sell_big_plus=float(qwords[6]),
                sell_super=float(qwords[7]),
            )
        )
    return records


def index_by_date(records: list[L2Record]) -> dict[date, L2Record]:
    return {record.date: record for record in records}
