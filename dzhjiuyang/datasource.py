from __future__ import annotations

import re
import unicodedata
from datetime import date
from functools import lru_cache
from pathlib import Path

from .errors import MissingDataError
from .l2stat import index_by_date, parse_l2stat_day_file
from .models import L2Record


class OfflineDzhDataSource:
    def __init__(self, dzh_root: str | Path):
        self.root = Path(dzh_root)

    def ensure_root(self) -> None:
        required = [
            self.root / "Download" / "ABK" / "full.ABK",
            self.root / "data" / "sh" / "L2STATDATA",
            self.root / "data" / "sz" / "L2STATDATA",
            self.root / "data" / "B$" / "L2STATDATA",
            self.root / "data" / "B$" / "block_v2.db",
        ]
        missing = [str(path) for path in required if not path.exists()]
        if missing:
            raise MissingDataError(
                "大智慧数据目录不完整，无法开始计算。",
                [
                    "板块资料、概念板块、板块指数数据",
                    "沪深 A 股和板块指数的 Level2/ACE 大单统计、资金流向、DDE/BIGORDER 相关历史数据",
                    *missing,
                ],
            )

    def l2_path(self, object_code: str) -> Path:
        market, code = split_object_code(object_code)
        if market == "SH":
            return self.root / "data" / "sh" / "L2STATDATA" / f"{code}_day.DAT"
        if market == "SZ":
            return self.root / "data" / "sz" / "L2STATDATA" / f"{code}_day.DAT"
        if market == "B$":
            return self.root / "data" / "B$" / "L2STATDATA" / f"{code}_day.DAT"
        raise MissingDataError(f"暂不支持的对象代码：{object_code}")

    @lru_cache(maxsize=20_000)
    def records(self, object_code: str) -> tuple[L2Record, ...]:
        return tuple(parse_l2stat_day_file(self.l2_path(object_code), object_code))

    @lru_cache(maxsize=20_000)
    def records_by_date(self, object_code: str) -> dict[date, L2Record]:
        return index_by_date(list(self.records(object_code)))

    def record(self, object_code: str, trade_date: date) -> L2Record:
        record = self.records_by_date(object_code).get(trade_date)
        if record is None:
            raise MissingDataError(
                f"{object_code} 缺少 {trade_date.isoformat()} 的 Level2/ACE 大单统计数据。",
                ["沪深 A 股和板块指数的 Level2/ACE 大单统计、资金流向、DDE/BIGORDER 相关历史数据"],
            )
        return record

    def stock_l2_files(self) -> list[Path]:
        files: list[Path] = []
        for market_dir in [self.root / "data" / "sh" / "L2STATDATA", self.root / "data" / "sz" / "L2STATDATA"]:
            if market_dir.exists():
                files.extend(market_dir.glob("*_day.DAT"))
        return files

    @lru_cache(maxsize=1)
    def market_turnover(self) -> dict[date, float]:
        totals: dict[date, float] = {}
        for path in self.stock_l2_files():
            object_code = stock_object_from_l2_path(path)
            if object_code is None or not is_hushen_a_share(object_code):
                continue
            try:
                for record in parse_l2stat_day_file(path, object_code):
                    totals[record.date] = totals.get(record.date, 0.0) + record.amo
            except MissingDataError:
                continue
        if not totals:
            raise MissingDataError(
                "缺少沪深两市成交额计算所需的 Level2/ACE 日资金统计数据。",
                ["沪深 A 股 Level2/ACE 大单统计、资金流向、DDE/BIGORDER 相关历史数据"],
            )
        return totals

    def trading_dates(self) -> list[date]:
        return sorted(self.market_turnover())

    @lru_cache(maxsize=1)
    def stock_names(self) -> dict[str, str]:
        names: dict[str, str] = {}
        for market in ["SH", "SZ", "BJ"]:
            path = self.root / "drvdata" / market / "FullDatFile.dat"
            if path.exists():
                names.update(read_full_dat_file_names(path, market))
        return names

    def stock_name(self, object_code: str) -> str:
        return self.stock_names().get(object_code, object_code)


def split_object_code(object_code: str) -> tuple[str, str]:
    if object_code.startswith("B$"):
        return "B$", object_code[2:]
    match = re.fullmatch(r"(SH|SZ|BJ)(\d{6})", object_code)
    if not match:
        raise MissingDataError(f"对象代码格式错误：{object_code}")
    return match.group(1), match.group(2)


def stock_object_from_l2_path(path: Path) -> str | None:
    match = re.fullmatch(r"(\d{6})_day\.DAT", path.name, flags=re.IGNORECASE)
    if not match:
        return None
    code = match.group(1)
    parent = path.parent.parent.name.lower()
    if parent == "sh":
        return f"SH{code}"
    if parent == "sz":
        return f"SZ{code}"
    return None


def is_hushen_a_share(object_code: str) -> bool:
    market, code = split_object_code(object_code)
    if market == "SH":
        return code.startswith(("600", "601", "603", "605", "688", "689"))
    if market == "SZ":
        return code.startswith(("000", "001", "002", "003", "300", "301", "302"))
    return False


def read_full_dat_file_names(path: Path, market: str) -> dict[str, str]:
    data = path.read_bytes()
    names: dict[str, str] = {}
    for match in re.finditer(rb"(?P<code>\d{6})\x00{4}(?P<name>[^\x00]{2,32})\x00", data):
        try:
            code = match.group("code").decode("ascii")
            name = match.group("name").decode("gb18030").strip()
        except UnicodeDecodeError:
            continue
        if name:
            names[f"{market}{code}"] = unicodedata.normalize("NFKC", name)
    return names
