from __future__ import annotations

import json
import threading
import time
import webbrowser
from dataclasses import dataclass, replace as dataclass_replace
from datetime import date
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qs, urlparse

from .concepts import build_concept_mappings
from .datasource import OfflineDzhDataSource, is_hushen_a_share
from .errors import MissingDataError
from .factors import FactorEngine, calculate_uzzjc, stock_uzzjc as stock_uzzjc_f
from .backtest import passes_ma_filter
from .selection import aggregate_concept_snapshot
from .tushare_source import TushareDzhDataSource


BOARD_CACHE_SCHEMA = 3
REALTIME_CACHE_SCHEMA = 1
DEFAULT_BOARD_UI_CACHE_DIR = Path("reports/cache/board_ui")
DEFAULT_LATEST_LOOKBACK_DAYS = 20
DEFAULT_REALTIME_TTL_SECONDS = 180
MIN_PRECOMPUTE_TRADING_DAYS = 20


@dataclass(frozen=True)
class BoardUiStockRow:
    object_code: str
    name: str
    uzzjd: float
    uzzjd_1: float
    uzzjd_2: float
    uzzjd_3: float
    uzzjd_4: float
    uzzjc: float
    pct_chg: float


@dataclass(frozen=True)
class BoardUiRow:
    rank: int
    object_code: str
    name: str
    amo_yi: float
    uzzjd: float
    uzzjc: float
    market_turnover_yi: float
    threshold_yi: float
    uzzjd_threshold_yi: float
    passed: bool
    uzzjd_passed: bool
    data_source: str
    members: list[dict[str, object]]
    stocks: list[BoardUiStockRow]
    stocks_enriched: bool


def write_board_ui_html(rows: Iterable[dict[str, object]], trade_date: date, out: str | Path) -> None:
    materialized = list(rows)
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_static_board_ui(materialized, trade_date), encoding="utf-8")
    print(f"已写出：{path}")


def render_static_board_ui(rows: list[dict[str, object]], trade_date: date) -> str:
    return render_board_ui_shell(static_payload=static_payload(rows, trade_date))


def serve_board_ui(
    dzh_root: str,
    data_source: Any,
    host: str,
    port: int,
    limit: int = 5,
    open_browser: bool = False,
    cache_dir: str | Path = DEFAULT_BOARD_UI_CACHE_DIR,
    latest_lookback: int = DEFAULT_LATEST_LOOKBACK_DAYS,
    realtime_ttl_seconds: int = DEFAULT_REALTIME_TTL_SECONDS,
) -> str:
    handler = make_handler(
        BoardUiApp(
            dzh_root=dzh_root,
            data_source=data_source,
            limit=limit,
            cache_dir=cache_dir,
            latest_lookback=latest_lookback,
            realtime_ttl_seconds=realtime_ttl_seconds,
        )
    )
    server = ThreadingHTTPServer((host, port), handler)
    actual_host, actual_port = server.server_address
    url = f"http://{actual_host}:{actual_port}/"
    print(f"概念板块动态界面已启动：{url}")
    if open_browser:
        threading.Timer(0.2, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("已停止概念板块动态界面。")
    finally:
        server.server_close()
    return url


class BoardUiApp:
    def __init__(
        self,
        dzh_root: str,
        data_source: Any,
        limit: int,
        cache_dir: str | Path = DEFAULT_BOARD_UI_CACHE_DIR,
        latest_lookback: int = DEFAULT_LATEST_LOOKBACK_DAYS,
        realtime_ttl_seconds: int = DEFAULT_REALTIME_TTL_SECONDS,
    ):
        self.dzh_root = dzh_root
        self.data_source = data_source
        self.limit = limit
        self.cache_dir = Path(cache_dir)
        self.latest_lookback = max(MIN_PRECOMPUTE_TRADING_DAYS, latest_lookback)
        self.realtime_ttl_seconds = max(1, realtime_ttl_seconds)
        self.dzh_names = OfflineDzhDataSource(dzh_root)
        self._stock_jobs: set[date] = set()
        self._stock_jobs_lock = threading.Lock()

    def payload(self, date_value: str, refresh: bool = False) -> dict[str, Any]:
        if refresh:
            clear_data_source_caches(self.data_source)
        engine = FactorEngine(self.data_source)
        requested_date = (date_value or "latest").strip()
        if requested_date == "latest":
            trade_date, rows, skipped, cached, cache_mode, snapshot_at = self.latest_available_rows(engine, refresh)
        else:
            trade_date = engine.resolve_date(requested_date)
            rows, skipped, cached, cache_mode, snapshot_at = self.rows_for_date(trade_date, refresh)
        return {
            "date": trade_date.isoformat(),
            "limit": self.limit,
            "rows": [row_to_api_dict(row) for row in rows],
            "market_turnover_yi": rows[0].market_turnover_yi if rows else 0.0,
            "threshold_yi": rows[0].threshold_yi if rows else 0.0,
            "passed_count": sum(1 for row in rows if row.passed),
            "skipped": skipped[:20],
            "cached": cached,
            "cache_mode": cache_mode,
            "snapshot_at": snapshot_at,
            "realtime_ttl_seconds": self.realtime_ttl_seconds,
            "cache_dir": str(self.cache_dir),
            "source_note": "概念名称和成分股来自大智慧；AMO、DDXL/DDXB/DDXS、UZZJD、UZZJC来自Tushare moneyflow/daily；当天daily缺失时用Tushare实时行情补成交额和涨跌幅。",
        }

    def rows_for_date(self, trade_date: date, refresh: bool = False) -> tuple[list[BoardUiRow], list[str], bool, str, float | None]:
        if self.is_realtime_date(trade_date):
            return self.realtime_rows_for_date(trade_date, refresh)
        if not refresh:
            cached = load_board_cache(self.cache_dir, trade_date)
            if cached is not None:
                rows, skipped = cached
                visible_rows = rows[: self.limit]
                if any(not row.stocks_enriched for row in visible_rows):
                    self.enqueue_stock_enrichment(trade_date, rows, skipped)
                    skipped = [*skipped, "历史缓存缺少Top5板块下的个股筛选结果；已在后台补算，页面先显示板块结果，稍后刷新可查看个股。"]
                return visible_rows, skipped, True, "historical-cache", None
        rows, skipped = top_concept_boards_from_tushare(
            self.dzh_root,
            self.data_source,
            trade_date,
            None,
            self.dzh_names,
            member_rank_limit=max(self.limit, 20),
            stock_rank_limit=self.limit,
        )
        save_board_cache(self.cache_dir, trade_date, rows, skipped)
        return rows[: self.limit], skipped, False, "historical-refresh", None

    def realtime_rows_for_date(self, trade_date: date, refresh: bool = False) -> tuple[list[BoardUiRow], list[str], bool, str, float | None]:
        if not refresh:
            cached = load_realtime_board_cache(self.cache_dir, trade_date, self.realtime_ttl_seconds)
            if cached is not None:
                rows, skipped, generated_at = cached
                return rows[: self.limit], skipped, True, "realtime-snapshot", generated_at
        stale = load_realtime_board_cache(self.cache_dir, trade_date, None)
        try:
            rows, skipped = top_concept_boards_from_tushare(
                self.dzh_root,
                self.data_source,
                trade_date,
                None,
                self.dzh_names,
                member_rank_limit=max(self.limit, 20),
                stock_rank_limit=self.limit,
            )
        except MissingDataError as exc:
            if stale is not None:
                rows, skipped, generated_at = stale
                return rows[: self.limit], [*skipped, f"实时刷新失败，显示过期快照：{exc}"], True, "stale-realtime-snapshot", generated_at
            raise
        generated_at = time.time()
        save_realtime_board_cache(self.cache_dir, trade_date, rows, skipped, generated_at)
        return rows[: self.limit], skipped, False, "realtime-refresh", generated_at

    def is_realtime_date(self, trade_date: date) -> bool:
        return trade_date == date.today()

    def enqueue_stock_enrichment(self, trade_date: date, rows: list[BoardUiRow], skipped: list[str]) -> None:
        with self._stock_jobs_lock:
            if trade_date in self._stock_jobs:
                return
            self._stock_jobs.add(trade_date)
        worker = threading.Thread(
            target=self.enrich_stock_cache,
            args=(trade_date, rows, skipped),
            daemon=True,
        )
        worker.start()

    def enrich_stock_cache(self, trade_date: date, rows: list[BoardUiRow], skipped: list[str]) -> None:
        try:
            mappings = {mapping.block_object_code: mapping for mapping in build_concept_mappings(self.dzh_root)}
            engine = FactorEngine(self.data_source)
            enriched: list[BoardUiRow] = []
            changed = False
            for row in rows:
                if row.rank > self.limit or row.stocks_enriched:
                    enriched.append(row)
                    continue
                mapping = mappings.get(row.object_code)
                if mapping is None:
                    enriched.append(row)
                    continue
                stocks = filtered_board_stocks(engine, self.data_source, mapping, trade_date)
                enriched.append(dataclass_replace(row, stocks=stocks, stocks_enriched=True))
                changed = True
            if changed:
                save_board_cache(self.cache_dir, trade_date, enriched, skipped)
        finally:
            with self._stock_jobs_lock:
                self._stock_jobs.discard(trade_date)

    def latest_available_rows(self, engine: FactorEngine, refresh: bool = False) -> tuple[date, list[BoardUiRow], list[str], bool, str, float | None]:
        errors: list[str] = []
        dates = list(reversed(engine.data_source.trading_dates()[-self.latest_lookback :]))
        today = date.today()
        if today in dates:
            try:
                return (today, *self.realtime_rows_for_date(today, refresh))
            except MissingDataError as exc:
                errors.append(f"{today.isoformat()}: {exc}")
        if not refresh:
            for trade_date in dates:
                if self.is_realtime_date(trade_date):
                    continue
                cached = load_board_cache(self.cache_dir, trade_date)
                if cached is not None:
                    rows, skipped = cached
                    return trade_date, rows[: self.limit], [*skipped, *errors[-5:]], True, "historical-cache", None
        for trade_date in dates:
            if self.is_realtime_date(trade_date):
                continue
            try:
                rows, skipped, cached, cache_mode, snapshot_at = self.rows_for_date(trade_date, refresh)
            except MissingDataError as exc:
                errors.append(f"{trade_date.isoformat()}: {exc}")
                continue
            if rows:
                return trade_date, rows, [*skipped, *errors[-5:]], cached, cache_mode, snapshot_at
            errors.append(f"{trade_date.isoformat()}: 没有可计算概念板块")
        raise MissingDataError(
            f"最近 {self.latest_lookback} 个交易日没有可用于动态界面的 Tushare daily+moneyflow 数据。",
            ["请确认 Tushare daily、moneyflow 已包含最近交易日数据，或在日历中选择已有数据日期。", *errors[-5:]],
        )


def top_concept_boards_from_tushare(
    dzh_root: str,
    data_source: Any,
    trade_date: date,
    limit: int | None,
    dzh_names: OfflineDzhDataSource | None = None,
    member_rank_limit: int | None = None,
    stock_rank_limit: int = 0,
) -> tuple[list[BoardUiRow], list[str]]:
    engine = FactorEngine(data_source)
    dzh_names = dzh_names or OfflineDzhDataSource(dzh_root)
    preflight_tushare_date(data_source, trade_date)
    rows: list[tuple[Any, Any]] = []
    skipped: list[str] = []
    for mapping in build_concept_mappings(dzh_root):
        try:
            snap = aggregate_concept_snapshot(engine, data_source, mapping, trade_date)
        except MissingDataError as exc:
            skipped.append(f"{mapping.concept.name}({mapping.block_object_code}): {exc}")
            continue
        rows.append((mapping, snap))
    rows.sort(key=lambda item: item[1].uzzjc, reverse=True)
    output: list[BoardUiRow] = []
    selected_rows = rows if limit is None else rows[:limit]
    for rank, (mapping, snap) in enumerate(selected_rows, start=1):
        include_members = member_rank_limit is None or rank <= member_rank_limit
        include_stocks = stock_rank_limit > 0 and rank <= stock_rank_limit
        output.append(
            BoardUiRow(
                rank=rank,
                object_code=mapping.block_object_code,
                name=mapping.concept.name,
                amo_yi=snap.amo_yi,
                uzzjd=snap.uzzjd,
                uzzjc=snap.uzzjc,
                market_turnover_yi=snap.market_turnover_yi,
                threshold_yi=snap.threshold_yi,
                uzzjd_threshold_yi=snap.market_turnover_yi / 500.0,
                passed=snap.uzzjc > snap.threshold_yi,
                uzzjd_passed=snap.uzzjd > snap.market_turnover_yi / 500.0,
                data_source=snap.data_source,
                members=members_for_ui(mapping.members, dzh_names) if include_members else [],
                stocks=filtered_board_stocks(engine, data_source, mapping, trade_date) if include_stocks else [],
                stocks_enriched=include_stocks,
            )
        )
    return output, skipped


def filtered_board_stocks(
    engine: FactorEngine,
    data_source: Any,
    mapping: Any,
    trade_date: date,
) -> list[BoardUiStockRow]:
    stocks: list[BoardUiStockRow] = []
    t1_date, t2_date = engine.prior_dates(trade_date, 2)
    for member in sorted(mapping.members):
        if not is_hushen_a_share(member):
            continue
        try:
            snap = engine.snapshot(member, "个股", data_source.stock_name(member), trade_date)
            if snap.uzzjd <= 0:
                continue
            uzzjc_1 = stock_uzzjc_f(engine, member, t1_date)
            uzzjc_2 = stock_uzzjc_f(engine, member, t2_date)
            if uzzjc_1 >= 0 or uzzjc_2 >= 0:
                continue
            if snap.uzzjd <= abs(uzzjc_1 + uzzjc_2):
                continue
            if not passes_ma_filter(data_source, member, trade_date):
                continue
            stocks.append(
                BoardUiStockRow(
                    object_code=member,
                    name=data_source.stock_name(member),
                    uzzjd=snap.uzzjd,
                    uzzjd_1=snap.uzzjd_1,
                    uzzjd_2=snap.uzzjd_2,
                    uzzjd_3=snap.uzzjd_3,
                    uzzjd_4=snap.uzzjd_4,
                    uzzjc=snap.uzzjc,
                    pct_chg=stock_pct_chg(data_source, member, trade_date),
                )
            )
        except MissingDataError:
            continue
    stocks.sort(key=lambda row: row.uzzjd, reverse=True)
    return stocks


def stock_pct_chg(data_source: Any, object_code: str, trade_date: date) -> float:
    daily_by_date = getattr(data_source, "daily_by_date", None)
    if daily_by_date is None:
        return 0.0
    row = daily_by_date(trade_date).get(object_code)
    if not row:
        return 0.0
    close = float(row.get("close") or 0.0)
    pre_close = float(row.get("pre_close") or 0.0)
    if pre_close == 0:
        return 0.0
    return (close / pre_close - 1.0) * 100.0


def precompute_board_ui_cache(
    dzh_root: str,
    data_source: Any,
    days: int,
    end_date: date,
    cache_dir: str | Path = DEFAULT_BOARD_UI_CACHE_DIR,
    refresh: bool = False,
    prune: bool = True,
    stock_rank_limit: int = 0,
) -> list[dict[str, object]]:
    data_source.ensure_root()
    engine = FactorEngine(data_source)
    dzh_names = OfflineDzhDataSource(dzh_root)
    requested_days = max(MIN_PRECOMPUTE_TRADING_DAYS, days)
    candidate_dates = [item for item in engine.data_source.trading_dates() if item <= end_date]
    summaries: list[dict[str, object]] = []
    keep_dates: set[date] = set()
    success_count = 0
    for trade_date in reversed(candidate_dates):
        if success_count >= requested_days:
            break
        if not refresh:
            cached = load_board_cache(cache_dir, trade_date)
            if cached is not None:
                rows, skipped = cached
                summaries.append(cache_summary_row(trade_date, rows, skipped, True, "", cache_dir))
                keep_dates.add(trade_date)
                success_count += 1
                continue
        try:
            rows, skipped = top_concept_boards_from_tushare(
                dzh_root,
                data_source,
                trade_date,
                None,
                dzh_names,
                member_rank_limit=20,
                stock_rank_limit=max(0, stock_rank_limit),
            )
        except MissingDataError as exc:
            summaries.append(
                {
                    "日期": trade_date.isoformat(),
                    "状态": "失败",
                    "来源": "联网计算",
                    "板块数": 0,
                    "跳过数": 0,
                    "缓存文件": str(board_cache_path(cache_dir, trade_date)),
                    "错误": str(exc),
                }
            )
            continue
        save_board_cache(cache_dir, trade_date, rows, skipped)
        summaries.append(cache_summary_row(trade_date, rows, skipped, False, "", cache_dir))
        keep_dates.add(trade_date)
        success_count += 1
    if prune:
        prune_board_cache(cache_dir, keep_dates)
    summaries.sort(key=lambda row: str(row["日期"]))
    return summaries


def cache_summary_row(
    trade_date: date,
    rows: list[BoardUiRow],
    skipped: list[str],
    cached: bool,
    error: str,
    cache_dir: str | Path = DEFAULT_BOARD_UI_CACHE_DIR,
) -> dict[str, object]:
    return {
        "日期": trade_date.isoformat(),
        "状态": "成功" if not error else "失败",
        "来源": "本地缓存" if cached else "联网计算",
        "板块数": len(rows),
        "跳过数": len(skipped),
        "缓存文件": str(board_cache_path(cache_dir, trade_date)),
        "错误": error,
    }


def board_cache_path(cache_dir: str | Path, trade_date: date) -> Path:
    return Path(cache_dir) / f"{trade_date.isoformat()}.json"


def realtime_board_cache_path(cache_dir: str | Path, trade_date: date) -> Path:
    return Path(cache_dir) / "realtime" / f"{trade_date.isoformat()}.json"


def load_board_cache(cache_dir: str | Path, trade_date: date) -> tuple[list[BoardUiRow], list[str]] | None:
    path = board_cache_path(cache_dir, trade_date)
    if not path.exists():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema") != BOARD_CACHE_SCHEMA or payload.get("date") != trade_date.isoformat():
        return None
    rows = [board_row_from_cache_dict(item) for item in payload.get("rows", [])]
    skipped = [str(item) for item in payload.get("skipped", [])]
    return rows, skipped


def save_board_cache(cache_dir: str | Path, trade_date: date, rows: list[BoardUiRow], skipped: list[str]) -> Path:
    path = board_cache_path(cache_dir, trade_date)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": BOARD_CACHE_SCHEMA,
        "date": trade_date.isoformat(),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "rows": [board_row_to_cache_dict(row) for row in rows],
        "skipped": skipped,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return path


def load_realtime_board_cache(
    cache_dir: str | Path,
    trade_date: date,
    ttl_seconds: int | None,
) -> tuple[list[BoardUiRow], list[str], float] | None:
    path = realtime_board_cache_path(cache_dir, trade_date)
    if not path.exists():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema") != REALTIME_CACHE_SCHEMA or payload.get("date") != trade_date.isoformat():
        return None
    generated_at = float(payload.get("generated_at_epoch") or 0.0)
    if ttl_seconds is not None and (time.time() - generated_at) > ttl_seconds:
        return None
    rows = [board_row_from_cache_dict(item) for item in payload.get("rows", [])]
    skipped = [str(item) for item in payload.get("skipped", [])]
    return rows, skipped, generated_at


def save_realtime_board_cache(
    cache_dir: str | Path,
    trade_date: date,
    rows: list[BoardUiRow],
    skipped: list[str],
    generated_at: float | None = None,
) -> Path:
    generated_at = time.time() if generated_at is None else generated_at
    path = realtime_board_cache_path(cache_dir, trade_date)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": REALTIME_CACHE_SCHEMA,
        "date": trade_date.isoformat(),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(generated_at)),
        "generated_at_epoch": generated_at,
        "rows": [board_row_to_cache_dict(row) for row in rows],
        "skipped": skipped,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return path


def prune_board_cache(cache_dir: str | Path, keep_dates: set[date]) -> None:
    root = Path(cache_dir)
    if not root.exists():
        return
    keep_names = {f"{item.isoformat()}.json" for item in keep_dates}
    for path in root.glob("*.json"):
        if path.name not in keep_names:
            path.unlink()


def board_row_to_cache_dict(row: BoardUiRow) -> dict[str, Any]:
    return {
        "rank": row.rank,
        "object_code": row.object_code,
        "name": row.name,
        "amo_yi": row.amo_yi,
        "uzzjd": row.uzzjd,
        "uzzjc": row.uzzjc,
        "market_turnover_yi": row.market_turnover_yi,
        "threshold_yi": row.threshold_yi,
        "uzzjd_threshold_yi": row.uzzjd_threshold_yi,
        "passed": row.passed,
        "uzzjd_passed": row.uzzjd_passed,
        "data_source": row.data_source,
        "members": row.members,
        "stocks": [stock_row_to_cache_dict(item) for item in row.stocks],
        "stocks_enriched": row.stocks_enriched,
    }


def board_row_from_cache_dict(item: dict[str, Any]) -> BoardUiRow:
    return BoardUiRow(
        rank=int(item["rank"]),
        object_code=str(item["object_code"]),
        name=str(item["name"]),
        amo_yi=float(item["amo_yi"]),
        uzzjd=float(item.get("uzzjd", 0.0)),
        uzzjc=float(item["uzzjc"]),
        market_turnover_yi=float(item["market_turnover_yi"]),
        threshold_yi=float(item["threshold_yi"]),
        uzzjd_threshold_yi=float(item.get("uzzjd_threshold_yi", float(item["market_turnover_yi"]) / 500.0)),
        passed=bool(item["passed"]),
        uzzjd_passed=bool(item.get("uzzjd_passed", False)),
        data_source=str(item.get("data_source", "cache")),
        members=[
            {
                "code": str(member.get("code", "")),
                "name": str(member.get("name", "")),
                "calculable": bool(member.get("calculable", True)),
            }
            for member in item.get("members", [])
        ],
        stocks=[stock_row_from_cache_dict(stock) for stock in item.get("stocks", [])],
        stocks_enriched=bool(item.get("stocks_enriched", bool(item.get("stocks")))),
    )


def stock_row_to_cache_dict(row: BoardUiStockRow) -> dict[str, Any]:
    return {
        "object_code": row.object_code,
        "name": row.name,
        "uzzjd": row.uzzjd,
        "uzzjd_1": row.uzzjd_1,
        "uzzjd_2": row.uzzjd_2,
        "uzzjd_3": row.uzzjd_3,
        "uzzjd_4": row.uzzjd_4,
        "uzzjc": row.uzzjc,
        "pct_chg": row.pct_chg,
    }


def stock_row_from_cache_dict(item: dict[str, Any]) -> BoardUiStockRow:
    return BoardUiStockRow(
        object_code=str(item["object_code"]),
        name=str(item["name"]),
        uzzjd=float(item["uzzjd"]),
        uzzjd_1=float(item.get("uzzjd_1", 0.0)),
        uzzjd_2=float(item.get("uzzjd_2", 0.0)),
        uzzjd_3=float(item.get("uzzjd_3", 0.0)),
        uzzjd_4=float(item.get("uzzjd_4", 0.0)),
        uzzjc=float(item["uzzjc"]),
        pct_chg=float(item.get("pct_chg", 0.0)),
    )


def preflight_tushare_date(data_source: Any, trade_date: date) -> None:
    for method_name in ("daily_by_date", "moneyflow_by_date"):
        method = getattr(data_source, method_name, None)
        if method is not None:
            method(trade_date)


def members_for_ui(members: Iterable[str], dzh_names: OfflineDzhDataSource) -> list[dict[str, object]]:
    names = dzh_names.stock_names()
    output = []
    for code in sorted(members):
        output.append({"code": code, "name": names.get(code, code), "calculable": is_hushen_a_share(code)})
    return output


def row_to_api_dict(row: BoardUiRow) -> dict[str, Any]:
    return {
        "rank": row.rank,
        "object_code": row.object_code,
        "name": row.name,
        "amo_yi": round(row.amo_yi, 6),
        "uzzjd": round(row.uzzjd, 6),
        "uzzjc": round(row.uzzjc, 6),
        "market_turnover_yi": round(row.market_turnover_yi, 6),
        "threshold_yi": round(row.threshold_yi, 6),
        "uzzjd_threshold_yi": round(row.uzzjd_threshold_yi, 6),
        "passed": row.passed,
        "uzzjc_pass": 1 if row.passed else 0,
        "uzzjd_pass": 1 if row.uzzjd_passed else 0,
        "passed_text": "达到" if row.passed else "未达到",
        "data_source": row.data_source,
        "members": row.members,
        "stocks_enriched": row.stocks_enriched,
        "stocks": [stock_row_to_api_dict(item) for item in row.stocks],
    }


def stock_row_to_api_dict(row: BoardUiStockRow) -> dict[str, Any]:
    return {
        "object_code": row.object_code,
        "name": row.name,
        "uzzjd": round(row.uzzjd, 6),
        "uzzjd_1": round(row.uzzjd_1, 6),
        "uzzjd_2": round(row.uzzjd_2, 6),
        "uzzjd_3": round(row.uzzjd_3, 6),
        "uzzjd_4": round(row.uzzjd_4, 6),
        "uzzjc": round(row.uzzjc, 6),
        "pct_chg": round(row.pct_chg, 4),
    }


def clear_data_source_caches(data_source: Any) -> None:
    for name in (
        "daily_by_date",
        "realtime_daily_by_date",
        "moneyflow_by_date",
        "adj_factor_by_date",
        "optional_adj_factor_by_date",
        "qfq_base_factor",
        "records_by_date",
        "records",
        "trading_dates",
        "stock_names",
        "concept_stock_codes",
    ):
        method = getattr(data_source, name, None)
        cache_clear = getattr(method, "cache_clear", None)
        if cache_clear:
            cache_clear()
    market_turnover = getattr(data_source, "_market_turnover", None)
    if hasattr(market_turnover, "clear"):
        market_turnover.clear()


def make_handler(app: BoardUiApp):
    class BoardUiHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/":
                self.send_html(render_board_ui_shell())
                return
            if parsed.path == "/api/boards":
                self.send_json_response(self.api_boards(parsed.query))
                return
            self.send_error(404)

        def api_boards(self, query: str) -> dict[str, Any]:
            params = parse_qs(query)
            date_value = params.get("date", ["latest"])[0] or "latest"
            refresh = params.get("refresh", ["0"])[0] == "1"
            try:
                return {"ok": True, **app.payload(date_value, refresh)}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

        def send_html(self, html: str) -> None:
            data = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def send_json_response(self, payload: dict[str, Any]) -> None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: Any) -> None:
            return

    return BoardUiHandler


def render_board_ui_shell(static_payload: dict[str, Any] | None = None) -> str:
    initial_payload = json.dumps(static_payload, ensure_ascii=False) if static_payload else "null"
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>概念板块 UZZJC Top5</title>
  <style>{BOARD_UI_CSS}</style>
</head>
<body>
  <main class="shell">
    <header>
      <div>
        <h1>概念板块 UZZJC Top 5</h1>
        <div class="subline">
          <span>排序：UZZJC 降序</span>
          <span>阈值：沪深成交额 / 400</span>
          <span>名称与成分股：大智慧</span>
          <span>资金数据：Tushare</span>
        </div>
      </div>
      <form class="toolbar" id="toolbar">
        <label>
          日期
          <input id="tradeDate" type="date">
        </label>
        <button id="refreshBtn" type="submit">刷新</button>
      </form>
    </header>
    <section class="metric-strip" aria-label="概览">
      <div class="metric"><div class="label">沪深成交额</div><div class="value" id="marketTurnover">--</div></div>
      <div class="metric"><div class="label">四百分之一阈值</div><div class="value" id="threshold">--</div></div>
      <div class="metric"><div class="label">Top5 达标数</div><div class="value" id="passedCount">--</div></div>
    </section>
    <div class="status" id="status">准备加载数据。</div>
    <section class="table-scroll">
      <table>
        <thead>
          <tr>
            <th class="rank">排名</th>
            <th class="left">板块代码</th>
            <th class="left">名称</th>
            <th>成交额</th>
            <th>UZZJC</th>
            <th>UZZJD</th>
            <th>UZZJC&gt;1/400</th>
            <th>UZZJD&gt;1/500</th>
          </tr>
        </thead>
        <tbody id="boardRows"></tbody>
      </table>
    </section>
  </main>
  <script>
    const initialPayload = {initial_payload};
    {BOARD_UI_JS}
  </script>
</body>
</html>
"""


def static_payload(rows: list[dict[str, object]], trade_date: date) -> dict[str, Any]:
    converted = []
    for index, row in enumerate(rows, start=1):
        converted.append(
            {
                "rank": index,
                "object_code": str(row.get("对象代码", "")),
                "name": str(row.get("名称", "")),
                "amo_yi": value_or_zero(row.get("AMO_亿元")),
                "uzzjd": value_or_zero(row.get("UZZJD")),
                "uzzjc": value_or_zero(row.get("UZZJC")),
                "market_turnover_yi": value_or_zero(row.get("沪深成交额_亿元")),
                "threshold_yi": value_or_zero(row.get("阈值_亿元")),
                "uzzjd_threshold_yi": value_or_zero(row.get("UZZJD阈值_亿元")),
                "passed": str(row.get("是否通过")) == "是",
                "uzzjc_pass": 1 if str(row.get("是否通过")) == "是" else 0,
                "uzzjd_pass": 0,
                "passed_text": "达到" if str(row.get("是否通过")) == "是" else "未达到",
                "members": [],
                "stocks": [],
                "stocks_enriched": False,
            }
        )
    return {
        "ok": True,
        "date": trade_date.isoformat(),
        "rows": converted,
        "market_turnover_yi": converted[0]["market_turnover_yi"] if converted else 0,
        "threshold_yi": converted[0]["threshold_yi"] if converted else 0,
        "passed_count": sum(1 for row in converted if row["passed"]),
        "skipped": [],
        "cached": True,
        "cache_mode": "static-file",
        "snapshot_at": None,
        "realtime_ttl_seconds": DEFAULT_REALTIME_TTL_SECONDS,
        "source_note": "静态文件",
    }


BOARD_UI_CSS = """
:root {
  color-scheme: light;
  --bg: #f6f7f9;
  --panel: #ffffff;
  --text: #1d2733;
  --muted: #607080;
  --line: #d9e0e7;
  --header: #eef3f7;
  --good: #16834a;
  --bad: #b33b36;
  --button: #16697a;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--text);
  font-family: "Microsoft YaHei", "Segoe UI", Arial, sans-serif;
  font-size: 14px;
}
.shell {
  width: min(1240px, calc(100% - 32px));
  margin: 0 auto;
  padding: 28px 0 40px;
}
header {
  display: flex;
  justify-content: space-between;
  gap: 24px;
  align-items: end;
  margin-bottom: 18px;
}
h1 {
  margin: 0 0 8px;
  font-size: 24px;
  line-height: 1.25;
  font-weight: 700;
  letter-spacing: 0;
}
.subline {
  color: var(--muted);
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
}
.toolbar {
  display: flex;
  align-items: end;
  gap: 10px;
}
.toolbar label {
  color: var(--muted);
  display: grid;
  gap: 5px;
  font-size: 12px;
}
input[type="date"] {
  height: 36px;
  border: 1px solid var(--line);
  border-radius: 6px;
  padding: 0 10px;
  font: inherit;
  background: var(--panel);
}
button {
  height: 36px;
  border: 0;
  border-radius: 6px;
  padding: 0 16px;
  background: var(--button);
  color: white;
  font-weight: 700;
  cursor: pointer;
}
button:disabled { opacity: .6; cursor: wait; }
.metric-strip {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
  margin: 18px 0;
}
.metric {
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 14px 16px;
}
.metric .label { color: var(--muted); font-size: 12px; margin-bottom: 6px; }
.metric .value { font-size: 22px; font-weight: 700; line-height: 1.2; }
.status {
  min-height: 24px;
  color: var(--muted);
  margin: 8px 0 12px;
}
table {
  width: 100%;
  border-collapse: collapse;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 8px;
  overflow: hidden;
}
th, td {
  padding: 12px 14px;
  border-bottom: 1px solid var(--line);
  text-align: right;
  white-space: nowrap;
  vertical-align: top;
}
th {
  background: var(--header);
  color: #34414e;
  font-size: 12px;
  font-weight: 700;
}
tr:last-child td { border-bottom: 0; }
.left { text-align: left; }
.rank { width: 46px; text-align: center; color: var(--muted); font-weight: 700; }
.code { font-family: Consolas, "Courier New", monospace; color: #33485c; font-weight: 700; }
.name { font-weight: 700; color: var(--text); }
.pass { color: var(--good); font-weight: 700; }
.fail { color: var(--bad); font-weight: 700; }
.flag {
  display: inline-flex;
  justify-content: center;
  align-items: center;
  min-width: 24px;
  height: 24px;
  border-radius: 4px;
  font-weight: 700;
}
.flag.pass { background: #e6f4ec; }
.flag.fail { background: #fae9e8; }
.stock-detail td {
  background: #fbfcfd;
  padding: 0;
}
.stock-panel {
  padding: 12px 14px 16px 74px;
  text-align: left;
  white-space: normal;
}
.stock-title {
  color: var(--muted);
  margin-bottom: 8px;
  font-size: 12px;
}
.stock-table {
  width: min(760px, 100%);
  border: 1px solid var(--line);
  border-radius: 6px;
  overflow: hidden;
  background: #ffffff;
}
.stock-table table {
  border: 0;
  border-radius: 0;
}
.stock-table th, .stock-table td {
  padding: 8px 10px;
  font-size: 12px;
}
.pct-up { color: var(--good); font-weight: 700; }
.pct-down { color: var(--bad); font-weight: 700; }
.members {
  max-width: 420px;
  white-space: normal;
  text-align: left;
  color: #3f4d5a;
  line-height: 1.7;
}
.member-code { font-family: Consolas, "Courier New", monospace; color: var(--muted); }
.empty { text-align: center; color: var(--muted); padding: 28px; }
@media (max-width: 880px) {
  .shell { width: min(100% - 18px, 1240px); padding-top: 16px; }
  header { align-items: start; flex-direction: column; }
  .metric-strip { grid-template-columns: 1fr; }
  .table-scroll { overflow-x: auto; }
  table { min-width: 1080px; }
}
"""


BOARD_UI_JS = r"""
const dateInput = document.getElementById("tradeDate");
const refreshBtn = document.getElementById("refreshBtn");
const statusEl = document.getElementById("status");
const rowsEl = document.getElementById("boardRows");
const marketEl = document.getElementById("marketTurnover");
const thresholdEl = document.getElementById("threshold");
const passedEl = document.getElementById("passedCount");

function fmt(value) {
  const n = Number(value || 0);
  return n.toLocaleString("zh-CN", { maximumFractionDigits: 6 });
}

function render(payload) {
  if (!payload || !payload.ok) {
    rowsEl.innerHTML = '<tr><td colspan="8" class="empty">加载失败</td></tr>';
    statusEl.textContent = payload && payload.error ? payload.error : "加载失败";
    return;
  }
  dateInput.value = payload.date;
  marketEl.textContent = `${fmt(payload.market_turnover_yi)} 亿元`;
  thresholdEl.textContent = `${fmt(payload.threshold_yi)} 亿元`;
  passedEl.textContent = `${payload.passed_count} / ${payload.rows.length}`;
  const mode = modeText(payload.cache_mode, payload.cached);
  const snapshot = payload.snapshot_at ? ` 快照：${new Date(payload.snapshot_at * 1000).toLocaleString("zh-CN")}。` : "";
  statusEl.textContent = `已更新：${new Date().toLocaleString("zh-CN")}。来源：${mode}。${snapshot}${payload.source_note || ""}`;
  if (payload.skipped && payload.skipped.length) {
    statusEl.textContent += ` 跳过 ${payload.skipped.length} 条缺失数据。`;
  }
  if (!payload.rows.length) {
    rowsEl.innerHTML = '<tr><td colspan="8" class="empty">没有可展示的概念板块数据</td></tr>';
    return;
  }
  rowsEl.innerHTML = payload.rows.map(row => {
    const stocks = stockRows(row.stocks || []);
    return `<tr>
      <td class="rank">${row.rank}</td>
      <td class="left code">${escapeHtml(row.object_code)}</td>
      <td class="left name">${escapeHtml(row.name)}</td>
      <td>${fmt(row.amo_yi)} 亿元</td>
      <td>${fmt(row.uzzjc)} 亿元</td>
      <td>${fmt(row.uzzjd)} 亿元</td>
      <td><span class="flag ${row.uzzjc_pass ? "pass" : "fail"}">${row.uzzjc_pass ? 1 : 0}</span></td>
      <td><span class="flag ${row.uzzjd_pass ? "pass" : "fail"}">${row.uzzjd_pass ? 1 : 0}</span></td>
    </tr>
    <tr class="stock-detail">
      <td colspan="8">
        <div class="stock-panel">
          <div class="stock-title">满足条件个股：UZZJD&gt;0、前1日UZZJC&lt;0、前2日UZZJC&lt;0、UZZJD&gt;ABS(前1日UZZJC+前2日UZZJC)、5/20/30日均线多头排列</div>
          ${stocks}
        </div>
      </td>
    </tr>`;
  }).join("");
}

function stockRows(stocks) {
  if (!stocks.length) {
    return '<div class="empty">该板块下暂无满足条件的个股</div>';
  }
  const rows = stocks.map(stock => {
    const pctClass = Number(stock.pct_chg || 0) >= 0 ? "pct-up" : "pct-down";
    return `<tr>
      <td class="left code">${escapeHtml(stock.object_code)}</td>
      <td class="left">${escapeHtml(stock.name)}</td>
      <td>${fmt(stock.uzzjd)}</td>
      <td>${fmt(stock.uzzjc)}</td>
      <td class="${pctClass}">${fmt(stock.pct_chg)}%</td>
    </tr>`;
  }).join("");
  return `<div class="stock-table"><table>
    <thead><tr><th class="left">代码</th><th class="left">名称</th><th>UZZJD</th><th>UZZJC</th><th>涨跌幅</th></tr></thead>
    <tbody>${rows}</tbody>
  </table></div>`;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, ch => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  }[ch]));
}

function modeText(mode, cached) {
  const labels = {
    "historical-cache": "历史预处理缓存",
    "historical-refresh": "历史联网重算",
    "realtime-snapshot": "当天实时快照缓存",
    "stale-realtime-snapshot": "过期实时快照缓存",
    "realtime-refresh": "当天实时重算",
    "static-file": "静态文件"
  };
  return labels[mode] || (cached ? "本地缓存" : "联网计算");
}

async function loadBoards(refresh = false) {
  refreshBtn.disabled = true;
  statusEl.textContent = refresh ? "正在刷新 Tushare 数据..." : "正在加载...";
  try {
    const date = dateInput.value || "latest";
    const response = await fetch(`/api/boards?date=${encodeURIComponent(date)}&refresh=${refresh ? "1" : "0"}`, { cache: "no-store" });
    render(await response.json());
  } catch (error) {
    render({ ok: false, error: String(error) });
  } finally {
    refreshBtn.disabled = false;
  }
}

document.getElementById("toolbar").addEventListener("submit", event => {
  event.preventDefault();
  loadBoards(true);
});

dateInput.addEventListener("change", () => {
  loadBoards(false);
});

if (initialPayload) {
  render(initialPayload);
} else {
  loadBoards(false);
}
"""


def value_or_zero(value: object) -> float:
    if value in (None, ""):
        return 0.0
    return float(value)
