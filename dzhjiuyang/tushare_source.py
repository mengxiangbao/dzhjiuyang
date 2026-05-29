from __future__ import annotations

import os
import time
from dataclasses import replace
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from .config import load_tushare_config
from .datasource import OfflineDzhDataSource, is_hushen_a_share, split_object_code
from .errors import MissingDataError
from .models import L2Record


DEFAULT_TUSHARE_HTTP_URL = "http://101.35.233.113:8020/"
MONEYFLOW_FIELDS = (
    "ts_code,trade_date,buy_sm_amount,buy_md_amount,buy_lg_amount,buy_elg_amount,"
    "sell_sm_amount,sell_md_amount,sell_lg_amount,sell_elg_amount,net_mf_amount"
)
DAILY_FIELDS = "ts_code,trade_date,open,high,low,close,pre_close,vol,amount"
ADJ_FACTOR_FIELDS = "ts_code,trade_date,adj_factor"
REALTIME_QUOTE_BATCH_SIZE = 700


class TushareDzhDataSource:
    """Use Tushare-like daily and moneyflow data with DZH concept constituents."""

    def __init__(
        self,
        dzh_root: str | Path,
        token: str | None = None,
        http_url: str | None = None,
        api: Any | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        price_adj: str | None = None,
    ):
        config = load_tushare_config()
        self.root = Path(dzh_root)
        self.token = token or os.environ.get("TUSHARE_TOKEN") or config.get("token")
        self.http_url = http_url or os.environ.get("TUSHARE_HTTP_URL") or config.get("http_url") or DEFAULT_TUSHARE_HTTP_URL
        self.min_interval = float(os.environ.get("TUSHARE_MIN_INTERVAL") or config.get("min_interval") or 0.35)
        self.retry_count = int(os.environ.get("TUSHARE_RETRY_COUNT") or config.get("retry_count") or 8)
        self.price_adj = str(price_adj or os.environ.get("TUSHARE_PRICE_ADJ") or config.get("price_adj") or "qfq").lower()
        self.price_type = "前复权收盘价" if self.price_adj == "qfq" else "不复权收盘价"
        self._last_api_call = 0.0
        today = date.today()
        self.start_date = start_date or default_history_start(today)
        self.end_date = end_date or today
        self._api = api
        self.offline = OfflineDzhDataSource(dzh_root)
        self.reverse_data_source = self.offline
        self._market_turnover = LazyMarketTurnover(self)

    def ensure_root(self) -> None:
        required = [
            self.root / "data" / "B$" / "block_v2.db",
        ]
        if not (self.root / "USERDATA" / "block").exists() and not (self.root / "Download" / "ABK" / "full.ABK").exists():
            required.append(self.root / "Download" / "ABK" / "full.ABK")
        missing = [str(path) for path in required if not path.exists()]
        if missing:
            raise MissingDataError(
                "大智慧概念板块目录不完整，无法建立概念板块和成分股。",
                [
                    "大智慧板块资料、概念板块、板块指数数据",
                    *missing,
                ],
            )
        self.api()

    def api(self) -> Any:
        if self._api is not None:
            return self._api
        if not self.token:
            raise MissingDataError(
                "使用 Tushare 数据源需要提供 Token。",
                [
                    "设置环境变量 TUSHARE_TOKEN，或在命令中传入 --tushare-token",
                    "或者写入 config/tushare.toml：token = \"...\"",
                    "如使用兼容服务，请设置 TUSHARE_HTTP_URL 或传入 --tushare-url",
                ],
            )
        try:
            import tushare as ts
        except ImportError as exc:
            raise MissingDataError(
                "当前 Python 环境没有安装 tushare，无法使用 Tushare 数据源。",
                ["安装 tushare：pip install tushare"],
            ) from exc
        api = ts.pro_api(self.token)
        if self.http_url:
            api._DataApi__http_url = self.http_url
        self._api = api
        return api

    def query(self, method_name: str, **kwargs: Any) -> Any:
        method = getattr(self.api(), method_name)
        last_error: Exception | None = None
        for attempt in range(self.retry_count + 1):
            self.wait_for_rate_limit()
            try:
                result = method(**kwargs)
                self._last_api_call = time.monotonic()
                return result
            except Exception as exc:
                self._last_api_call = time.monotonic()
                last_error = exc
                if not is_rate_limit_error(exc) or attempt >= self.retry_count:
                    raise
                time.sleep(min(10.0, self.min_interval * (attempt + 2) * 2.0))
        if last_error is not None:
            raise last_error
        raise RuntimeError(f"Tushare query failed unexpectedly: {method_name}")

    def query_rows_for_date(self, method_name: str, trade_date: date, fields: str) -> list[dict[str, Any]]:
        date_text = format_ts_date(trade_date)
        rows = dataframe_rows(self.query(method_name, trade_date=date_text, fields=fields))
        if rows:
            return rows
        return dataframe_rows(
            self.query(method_name, start_date=date_text, end_date=date_text, fields=fields)
        )

    def wait_for_rate_limit(self) -> None:
        if self.min_interval <= 0:
            return
        elapsed = time.monotonic() - self._last_api_call
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)

    def record(self, object_code: str, trade_date: date) -> L2Record:
        market, _ = split_object_code(object_code)
        if market == "B$":
            try:
                board_record = self.offline.record(object_code, trade_date)
            except MissingDataError as exc:
                raise MissingDataError("本地没有可用的大智慧 B$ 板块资金流，使用成分股汇总。") from exc
            return replace(board_record, data_source="dzh_board_l2statdata")
        if not is_hushen_a_share(object_code):
            raise MissingDataError(f"Tushare 数据源暂不纳入非沪深 A 股：{object_code}")

        daily_row = self.daily_by_date(trade_date).get(object_code)
        if daily_row is None:
            raise MissingDataError(
                f"{object_code} 缺少 {trade_date.isoformat()} 的 Tushare 日线成交额。",
                ["Tushare daily/pro_bar 日线历史行情：open/high/low/close/amount"],
            )
        moneyflow_row = self.moneyflow_by_date(trade_date).get(object_code)
        if moneyflow_row is None:
            raise MissingDataError(
                f"{object_code} 缺少 {trade_date.isoformat()} 的 Tushare moneyflow 分档资金流。",
                ["Tushare moneyflow 历史资金流：中单/大单/特大单买入卖出金额"],
            )

        amount_yuan = float(daily_row["amount"]) * 1000.0
        buy_sm = moneyflow_amount_yuan(moneyflow_row, "buy_sm_amount")
        buy_md = moneyflow_amount_yuan(moneyflow_row, "buy_md_amount")
        buy_lg = moneyflow_amount_yuan(moneyflow_row, "buy_lg_amount")
        buy_elg = moneyflow_amount_yuan(moneyflow_row, "buy_elg_amount")
        sell_sm = moneyflow_amount_yuan(moneyflow_row, "sell_sm_amount")
        sell_md = moneyflow_amount_yuan(moneyflow_row, "sell_md_amount")
        sell_lg = moneyflow_amount_yuan(moneyflow_row, "sell_lg_amount")
        sell_elg = moneyflow_amount_yuan(moneyflow_row, "sell_elg_amount")
        return L2Record(
            object_code=object_code,
            date=trade_date,
            amo=amount_yuan,
            buy_total=buy_sm + buy_md + buy_lg + buy_elg,
            buy_mid_plus=buy_md + buy_lg + buy_elg,
            buy_big_plus=buy_lg + buy_elg,
            buy_super=buy_elg,
            sell_total=sell_sm + sell_md + sell_lg + sell_elg,
            sell_mid_plus=sell_md + sell_lg + sell_elg,
            sell_big_plus=sell_lg + sell_elg,
            sell_super=sell_elg,
            data_source="tushare:daily+moneyflow",
        )

    @lru_cache(maxsize=4096)
    def records_by_date(self, object_code: str) -> dict[date, L2Record]:
        records: dict[date, L2Record] = {}
        for trade_date in self.trading_dates():
            try:
                records[trade_date] = self.record(object_code, trade_date)
            except MissingDataError:
                continue
        return records

    @lru_cache(maxsize=4096)
    def records(self, object_code: str) -> tuple[L2Record, ...]:
        return tuple(self.records_by_date(object_code).values())

    @lru_cache(maxsize=2048)
    def daily_by_date(self, trade_date: date) -> dict[str, dict[str, Any]]:
        rows = self.query_rows_for_date("daily", trade_date, DAILY_FIELDS)
        if not rows:
            realtime_rows = self.realtime_daily_by_date(trade_date)
            if realtime_rows:
                return realtime_rows
            raise MissingDataError(
                f"Tushare daily 没有返回 {trade_date.isoformat()} 的全市场日线。",
                ["Tushare daily/pro_bar 日线历史行情"],
            )
        return {ts_code_to_dzh(row["ts_code"]): row for row in rows if is_supported_ts_code(row.get("ts_code"))}

    @lru_cache(maxsize=16)
    def realtime_daily_by_date(self, trade_date: date) -> dict[str, dict[str, Any]]:
        if trade_date != date.today():
            return {}
        try:
            import tushare as ts
        except ImportError:
            return {}
        output: dict[str, dict[str, Any]] = {}
        ts_codes = [dzh_code_to_ts(code) for code in self.concept_stock_codes()]
        for start in range(0, len(ts_codes), REALTIME_QUOTE_BATCH_SIZE):
            batch = ts_codes[start : start + REALTIME_QUOTE_BATCH_SIZE]
            if not batch:
                continue
            self.wait_for_rate_limit()
            try:
                df = ts.realtime_quote(ts_code=",".join(batch), src="dc")
            except Exception:
                continue
            self._last_api_call = time.monotonic()
            for row in dataframe_rows(df):
                ts_code = row_value(row, "ts_code", "TS_CODE")
                if not is_supported_ts_code(ts_code):
                    continue
                dzh_code = ts_code_to_dzh(str(ts_code))
                pre_close = float_or_zero(row_value(row, "pre_close", "PRE_CLOSE"))
                price = float_or_zero(row_value(row, "price", "PRICE")) or pre_close
                open_price = float_or_zero(row_value(row, "open", "OPEN")) or price
                high = float_or_zero(row_value(row, "high", "HIGH")) or price
                low = float_or_zero(row_value(row, "low", "LOW")) or price
                amount_yuan = float_or_zero(row_value(row, "amount", "AMOUNT"))
                output[dzh_code] = {
                    "ts_code": str(ts_code),
                    "trade_date": format_ts_date(trade_date),
                    "open": open_price,
                    "high": high,
                    "low": low,
                    "close": price,
                    "pre_close": pre_close,
                    "vol": float_or_zero(row_value(row, "volume", "VOLUME", "volumn")),
                    "amount": amount_yuan / 1000.0,
                }
        return output

    @lru_cache(maxsize=2048)
    def moneyflow_by_date(self, trade_date: date) -> dict[str, dict[str, Any]]:
        rows = self.query_rows_for_date("moneyflow", trade_date, MONEYFLOW_FIELDS)
        if not rows:
            raise MissingDataError(
                f"Tushare moneyflow 没有返回 {trade_date.isoformat()} 的全市场资金流。",
                ["Tushare moneyflow 历史资金流：中单/大单/特大单买入卖出金额"],
            )
        return {ts_code_to_dzh(row["ts_code"]): row for row in rows if is_supported_ts_code(row.get("ts_code"))}

    @lru_cache(maxsize=2048)
    def adj_factor_by_date(self, trade_date: date) -> dict[str, dict[str, Any]]:
        rows = self.query_rows_for_date("adj_factor", trade_date, ADJ_FACTOR_FIELDS)
        if not rows:
            raise MissingDataError(
                f"Tushare adj_factor 没有返回 {trade_date.isoformat()} 的复权因子。",
                ["Tushare adj_factor 前复权/后复权因子历史数据"],
            )
        return {ts_code_to_dzh(row["ts_code"]): row for row in rows if is_supported_ts_code(row.get("ts_code"))}

    def market_turnover(self) -> LazyMarketTurnover:
        return self._market_turnover

    @lru_cache(maxsize=1)
    def trading_dates(self) -> list[date]:
        df = self.query(
            "trade_cal",
            exchange="SSE",
            start_date=format_ts_date(self.start_date),
            end_date=format_ts_date(self.end_date),
            fields="cal_date,is_open,pretrade_date",
        )
        dates = [
            parse_ts_date(row["cal_date"])
            for row in dataframe_rows(df)
            if int(row.get("is_open", 0)) == 1
        ]
        dates = sorted(set(dates))
        if not dates:
            raise MissingDataError(
                "Tushare trade_cal 没有返回可用交易日。",
                ["Tushare 交易日历 trade_cal"],
            )
        return dates

    @lru_cache(maxsize=1)
    def stock_names(self) -> dict[str, str]:
        df = self.query(
            "stock_basic",
            exchange="",
            list_status="L",
            fields="ts_code,symbol,name,market,list_date",
        )
        names = {}
        for row in dataframe_rows(df):
            ts_code = row.get("ts_code")
            name = row.get("name")
            if is_supported_ts_code(ts_code) and name:
                names[ts_code_to_dzh(ts_code)] = str(name)
        return names

    def stock_name(self, object_code: str) -> str:
        return self.stock_names().get(object_code, object_code)

    @lru_cache(maxsize=1)
    def concept_stock_codes(self) -> tuple[str, ...]:
        from .concepts import build_concept_mappings

        codes: set[str] = set()
        for mapping in build_concept_mappings(self.root):
            codes.update(member for member in mapping.members if is_hushen_a_share(member))
        return tuple(sorted(codes))

    def close(self, object_code: str, trade_date: date) -> float:
        return self.price_bar(object_code, trade_date)["close"]

    def ohlc(self, object_code: str, trade_date: date) -> dict[str, float]:
        return self.price_bar(object_code, trade_date)

    def price_bar(self, object_code: str, trade_date: date) -> dict[str, float]:
        daily_row = self.daily_by_date(trade_date).get(object_code)
        if daily_row is None:
            raise MissingDataError(
                f"{object_code} 缺少 {trade_date.isoformat()} 的 Tushare 日线价格。",
                ["Tushare daily/pro_bar 日线历史行情：open/high/low/close"],
            )
        ratio = self.price_adjustment_ratio(object_code, trade_date)
        return {
            "open": float(daily_row["open"]) * ratio,
            "high": float(daily_row["high"]) * ratio,
            "low": float(daily_row["low"]) * ratio,
            "close": float(daily_row["close"]) * ratio,
        }

    def price_adjustment_ratio(self, object_code: str, trade_date: date) -> float:
        if self.price_adj in {"", "none", "raw", "不复权"}:
            return 1.0
        if self.price_adj != "qfq":
            raise MissingDataError(
                f"暂不支持的价格复权方式：{self.price_adj}",
                ["配置 price_adj = \"qfq\" 或 price_adj = \"none\""],
            )
        rows = self.optional_adj_factor_by_date(trade_date)
        row = rows.get(object_code) if rows is not None else None
        if row is None:
            raise MissingDataError(
                f"{object_code} 缺少 {trade_date.isoformat()} 的 Tushare adj_factor。",
                ["Tushare adj_factor 前复权因子历史数据"],
            )
        base_factor = self.qfq_base_factor(object_code)
        if base_factor == 0:
            raise MissingDataError(f"{object_code} 截止日复权因子为 0，无法计算前复权价格。", ["Tushare adj_factor"])
        return float(row["adj_factor"]) / base_factor

    @lru_cache(maxsize=10_000)
    def qfq_base_factor(self, object_code: str) -> float:
        dates = [item for item in self.trading_dates() if item <= self.end_date]
        for item in reversed(dates):
            rows = self.optional_adj_factor_by_date(item)
            if rows is None:
                continue
            row = rows.get(object_code)
            if row is not None:
                return float(row["adj_factor"])
        raise MissingDataError(
            f"{object_code} 在 {self.end_date.isoformat()} 前没有可用 Tushare adj_factor，无法计算前复权价格。",
            ["Tushare adj_factor 前复权因子历史数据"],
        )

    @lru_cache(maxsize=2048)
    def optional_adj_factor_by_date(self, trade_date: date) -> dict[str, dict[str, Any]] | None:
        try:
            return self.adj_factor_by_date(trade_date)
        except MissingDataError:
            return None

    def ma(self, object_code: str, trade_date: date, window: int) -> float:
        dates = [item for item in self.trading_dates() if item <= trade_date]
        if not dates or dates[-1] != trade_date:
            raise MissingDataError(
                f"{object_code} 在 {trade_date.isoformat()} 之前不足 {window} 个交易日，无法计算均线。",
                ["Tushare daily/pro_bar 日线历史行情：至少覆盖近一年再加 44 个交易日"],
            )
        closes: list[float] = []
        for item in reversed(dates):
            try:
                closes.append(self.close(object_code, item))
            except MissingDataError:
                continue
            if len(closes) == window:
                break
        if len(closes) < window:
            raise MissingDataError(
                f"{object_code} 在 {trade_date.isoformat()} 之前不足 {window} 个可用收盘价，无法计算均线。",
                ["Tushare daily/pro_bar 日线历史行情：至少覆盖近一年再加 44 个交易日"],
            )
        return sum(closes) / window


class LazyMarketTurnover(dict[date, float]):
    def __init__(self, source: TushareDzhDataSource):
        super().__init__()
        self.source = source

    def __missing__(self, key: date) -> float:
        if not isinstance(key, date):
            raise KeyError(key)
        rows = self.source.daily_by_date(key)
        total = sum(float(row["amount"]) * 1000.0 for code, row in rows.items() if is_hushen_a_share(code))
        if total <= 0:
            raise KeyError(key)
        self[key] = total
        return total

    def get(self, key: date, default: float | None = None) -> float | None:
        try:
            return self[key]
        except (KeyError, MissingDataError):
            return default


def dataframe_rows(df: Any) -> list[dict[str, Any]]:
    if df is None:
        return []
    if hasattr(df, "where") and hasattr(df, "notna"):
        df = df.where(df.notna(), None)
    return list(df.to_dict("records"))


def row_value(row: dict[str, Any], *names: str) -> Any:
    for name in names:
        if name in row:
            return row.get(name)
    return None


def float_or_zero(value: Any) -> float:
    if value in (None, ""):
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def moneyflow_amount_yuan(row: dict[str, Any], field: str) -> float:
    value = row.get(field)
    if value is None:
        return 0.0
    return float(value) * 10_000.0


def is_rate_limit_error(exc: Exception) -> bool:
    text = str(exc)
    return "请求速度过快" in text or "rate limit" in text.lower() or "too many" in text.lower()


def format_ts_date(value: date) -> str:
    return value.strftime("%Y%m%d")


def parse_ts_date(value: str) -> date:
    text = str(value)
    return date(int(text[:4]), int(text[4:6]), int(text[6:8]))


def is_supported_ts_code(value: Any) -> bool:
    if not value:
        return False
    text = str(value)
    return text.endswith((".SH", ".SZ"))


def ts_code_to_dzh(value: str) -> str:
    code, market = str(value).split(".", 1)
    return f"{market}{code}"


def dzh_code_to_ts(value: str) -> str:
    market, code = split_object_code(value)
    if market not in {"SH", "SZ"}:
        raise MissingDataError(f"Tushare 数据源暂不支持 {value}")
    return f"{code}.{market}"


def default_history_start(today: date | None = None) -> date:
    today = today or date.today()
    return today - timedelta(days=365 * 3)
