from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

from .errors import MissingDataError


DATE_FIELDS = ("日期", "date", "Date", "交易日期", "时间")
CODE_FIELDS = ("对象代码", "代码", "证券代码", "股票代码", "code", "symbol", "ts_code")
CLOSE_FIELDS = ("收盘价", "收盘", "close", "Close", "CLOSE")
OPEN_FIELDS = ("开盘价", "开盘", "open", "Open", "OPEN")
HIGH_FIELDS = ("最高价", "最高", "high", "High", "HIGH")
LOW_FIELDS = ("最低价", "最低", "low", "Low", "LOW")


@dataclass(frozen=True)
class DailyBar:
    object_code: str
    date: date
    close: float
    open: float | None = None
    high: float | None = None
    low: float | None = None


class CsvDailyPriceSource:
    """Daily price source for DZH-exported or user-prepared CSV files."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.price_type = "CSV收盘价"
        self._bars = self._load(self.path)

    def close(self, object_code: str, trade_date: date) -> float:
        bars = self._bars.get(object_code)
        if not bars or trade_date not in bars:
            raise missing_price_error(object_code, trade_date, "收盘价")
        return bars[trade_date].close

    def ohlc(self, object_code: str, trade_date: date) -> dict[str, float]:
        bars = self._bars.get(object_code)
        if not bars or trade_date not in bars:
            raise missing_price_error(object_code, trade_date, "日线价格")
        bar = bars[trade_date]
        close = bar.close
        return {
            "open": bar.open if bar.open is not None else close,
            "high": bar.high if bar.high is not None else close,
            "low": bar.low if bar.low is not None else close,
            "close": close,
        }

    def ma(self, object_code: str, trade_date: date, window: int) -> float:
        dates = self._dates(object_code)
        prior_dates = [item for item in dates if item <= trade_date]
        if not prior_dates or prior_dates[-1] != trade_date or len(prior_dates) < window:
            raise missing_price_error(object_code, trade_date, f"{window}日均线")
        closes = [self._bars[object_code][item].close for item in prior_dates[-window:]]
        return sum(closes) / window

    @lru_cache(maxsize=10_000)
    def _dates(self, object_code: str) -> tuple[date, ...]:
        return tuple(sorted(self._bars.get(object_code, {})))

    def _load(self, path: Path) -> dict[str, dict[date, DailyBar]]:
        if path.is_dir():
            files = sorted(path.glob("*.csv"))
        else:
            files = [path]
        if not files:
            raise MissingDataError(
                f"没有找到日线价格 CSV：{path}",
                price_download_items(),
            )
        bars: dict[str, dict[date, DailyBar]] = {}
        for file in files:
            self._load_file(file, bars)
        if not bars:
            raise MissingDataError(
                f"日线价格 CSV 中没有可读取的日期/代码/收盘价字段：{path}",
                price_download_items(),
            )
        return bars

    def _load_file(self, path: Path, bars: dict[str, dict[date, DailyBar]]) -> None:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            sample = handle.read(4096)
            handle.seek(0)
            dialect = csv.Sniffer().sniff(sample, delimiters=",\t;") if sample.strip() else csv.excel
            reader = csv.DictReader(handle, dialect=dialect)
            if not reader.fieldnames:
                return
            date_field = first_existing(reader.fieldnames, DATE_FIELDS)
            code_field = first_existing(reader.fieldnames, CODE_FIELDS)
            close_field = first_existing(reader.fieldnames, CLOSE_FIELDS)
            open_field = first_existing(reader.fieldnames, OPEN_FIELDS)
            high_field = first_existing(reader.fieldnames, HIGH_FIELDS)
            low_field = first_existing(reader.fieldnames, LOW_FIELDS)
            if not date_field or not code_field or not close_field:
                return
            for row in reader:
                try:
                    object_code = normalize_stock_code(row.get(code_field, ""))
                    trade_date = parse_date(row.get(date_field, ""))
                    close = parse_number(row.get(close_field, ""))
                    open_price = parse_number(row.get(open_field, "")) if open_field else None
                    high = parse_number(row.get(high_field, "")) if high_field else None
                    low = parse_number(row.get(low_field, "")) if low_field else None
                except ValueError:
                    continue
                bars.setdefault(object_code, {})[trade_date] = DailyBar(
                    object_code=object_code,
                    date=trade_date,
                    close=close,
                    open=open_price,
                    high=high,
                    low=low,
                )


def build_price_source(dzh_root: str | Path, price_csv: str | Path | None = None) -> CsvDailyPriceSource:
    if price_csv:
        return CsvDailyPriceSource(price_csv)

    root = Path(dzh_root)
    auto_candidates = [
        root / "prices.csv",
        root / "export" / "prices.csv",
        Path("prices.csv"),
        Path("reports") / "prices.csv",
    ]
    for candidate in auto_candidates:
        if candidate.exists():
            return CsvDailyPriceSource(candidate)

    compressed = [root / "data" / market / "DAY_2.DAT" for market in ("sh", "sz") if (root / "data" / market / "DAY_2.DAT").exists()]
    found = f"；已发现大智慧压缩日线文件：{', '.join(str(path) for path in compressed)}" if compressed else ""
    raise MissingDataError(
        f"当前没有可读取的日线收盘价数据源，无法执行均线过滤和收盘价买卖{found}。",
        price_download_items(),
    )


def missing_price_error(object_code: str, trade_date: date, field: str) -> MissingDataError:
    return MissingDataError(
        f"{object_code} 缺少 {trade_date.isoformat()} 的{field}数据，无法执行回测。",
        price_download_items(),
    )


def price_download_items() -> list[str]:
    return [
        "沪深 A 股日线历史行情数据：日期、收盘价（用于 5/10/20/30 日均线和收盘价买卖）",
        "近一年回测还需要近一年再加至少 44 个交易日的日线预热数据",
        "如大智慧只生成 DAY_2.DAT 压缩日线文件，请从大智慧导出日线 CSV，并用 --price-csv 指定该文件或目录",
    ]


def first_existing(fieldnames: list[str], choices: tuple[str, ...]) -> str | None:
    normalized = {field.strip(): field for field in fieldnames}
    lowered = {field.strip().lower(): field for field in fieldnames}
    for choice in choices:
        if choice in normalized:
            return normalized[choice]
        if choice.lower() in lowered:
            return lowered[choice.lower()]
    return None


def normalize_stock_code(value: str) -> str:
    text = value.strip().upper()
    if not text:
        raise ValueError("empty code")
    text = re.sub(r"[^0-9A-Z.]", "", text)
    if re.fullmatch(r"(SH|SZ|BJ)\d{6}", text):
        return text
    match = re.fullmatch(r"(\d{6})\.(SH|SZ|BJ)", text)
    if match:
        return f"{match.group(2)}{match.group(1)}"
    match = re.fullmatch(r"(SH|SZ|BJ)\.(\d{6})", text)
    if match:
        return f"{match.group(1)}{match.group(2)}"
    if re.fullmatch(r"\d{6}", text):
        if text.startswith(("600", "601", "603", "605", "688", "689")):
            return f"SH{text}"
        if text.startswith(("000", "001", "002", "003", "300", "301", "302")):
            return f"SZ{text}"
        if text.startswith(("430", "82", "83", "87", "88", "92")):
            return f"BJ{text}"
    raise ValueError(f"unsupported stock code: {value}")


def parse_date(value: str) -> date:
    text = value.strip()
    if not text:
        raise ValueError("empty date")
    if re.fullmatch(r"\d{8}", text):
        return date(int(text[:4]), int(text[4:6]), int(text[6:]))
    text = text.replace("/", "-")
    return date.fromisoformat(text[:10])


def parse_number(value: str | None) -> float:
    if value is None:
        raise ValueError("empty number")
    text = value.strip().replace(",", "")
    if not text:
        raise ValueError("empty number")
    return float(text)
