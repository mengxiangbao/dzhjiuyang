from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

from . import __version__
from .board_ui import (
    DEFAULT_BOARD_UI_CACHE_DIR,
    DEFAULT_LATEST_LOOKBACK_DAYS,
    DEFAULT_REALTIME_TTL_SECONDS,
    MIN_PRECOMPUTE_TRADING_DAYS,
    precompute_board_ui_cache,
    serve_board_ui,
    top_concept_boards_from_tushare,
    write_board_ui_html,
)
from .backtest import backtest_fixed_capital
from .backtest_report import write_backtest_xlsx
from .concepts import build_concept_mappings, read_block_constituents
from .datasource import OfflineDzhDataSource, is_hushen_a_share
from .errors import DzhError, MissingDataError
from .factors import FactorEngine
from .output import write_csv, write_xlsx
from .prices import build_price_source
from .selection import check_ab_rows, select_strong_capital
from .tushare_source import DEFAULT_TUSHARE_HTTP_URL, TushareDzhDataSource


DEFAULT_DZH_ROOT = r"D:\dzh2"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m dzhjiuyang")
    subparsers = parser.add_subparsers(dest="command", required=True)

    check = subparsers.add_parser("check-ab", help="检查板块 UZZJD/UZZJC 和中间字段")
    add_common(check)
    check.add_argument("--limit", type=int, default=50)
    check.add_argument("--out")

    select = subparsers.add_parser("select", help="选择最强资金板块和个股")
    add_common(select)
    select.add_argument("--out")

    board_ui = subparsers.add_parser("board-ui", help="生成概念板块UZZJC Top5界面")
    add_common(board_ui)
    board_ui.add_argument("--limit", type=int, default=5)
    board_ui.add_argument("--out", default="reports/board_top5.html")

    board_ui_server = subparsers.add_parser("board-ui-server", help="启动概念板块UZZJC Top5动态界面")
    board_ui_server.add_argument("--dzh-root", default=DEFAULT_DZH_ROOT)
    add_source_args(board_ui_server)
    board_ui_server.add_argument("--limit", type=int, default=5)
    board_ui_server.add_argument("--host", default="127.0.0.1")
    board_ui_server.add_argument("--port", type=int, default=8765)
    board_ui_server.add_argument("--cache-dir", default=str(DEFAULT_BOARD_UI_CACHE_DIR), help="本地预处理缓存目录")
    board_ui_server.add_argument("--latest-lookback", type=int, default=DEFAULT_LATEST_LOOKBACK_DAYS, help="latest 自动回看最近多少个交易日")
    board_ui_server.add_argument("--realtime-ttl-seconds", type=int, default=DEFAULT_REALTIME_TTL_SECONDS, help="当天实时快照缓存有效秒数")
    board_ui_server.add_argument("--open", action="store_true", help="启动后自动打开浏览器")

    board_cache = subparsers.add_parser("board-cache", help="预处理近N个交易日概念板块UZZJC缓存")
    board_cache.add_argument("--dzh-root", default=DEFAULT_DZH_ROOT)
    add_source_args(board_cache)
    board_cache.set_defaults(data_source="tushare")
    board_cache.add_argument("--days", type=int, default=60, help=f"预处理最近多少个交易日，最少 {MIN_PRECOMPUTE_TRADING_DAYS} 个")
    board_cache.add_argument("--end", default="latest", help="预处理截止日期 YYYY-MM-DD 或 latest")
    board_cache.add_argument("--cache-dir", default=str(DEFAULT_BOARD_UI_CACHE_DIR), help="本地预处理缓存目录")
    board_cache.add_argument("--refresh", action="store_true", help="忽略已有缓存并重新联网计算")
    board_cache.add_argument("--no-prune", action="store_true", help="保留缓存目录中不在本次日期范围内的旧文件")
    board_cache.add_argument("--stock-rank-limit", type=int, default=0, help="预处理每日前N个板块下的个股筛选结果；0表示只预处理板块")
    board_cache.add_argument("--out", default="reports/board_cache_summary.csv", help="预处理摘要CSV")

    concept_audit = subparsers.add_parser("concept-audit", help="审计概念板块成分是否与大智慧B$对象一致")
    concept_audit.add_argument("--dzh-root", default=DEFAULT_DZH_ROOT)
    concept_audit.add_argument("--out", default="reports/concept_member_audit.csv")
    concept_audit.add_argument("--min-score", type=float, default=0.95)
    concept_audit.add_argument("--fail-on-diff", action="store_true", help="发现显示成员与B$对象不一致时返回失败")

    backtest = subparsers.add_parser("backtest", help="近一年固定资金组合回测")
    backtest.add_argument("--dzh-root", default=DEFAULT_DZH_ROOT)
    add_source_args(backtest)
    backtest.add_argument("--range", default="1y", choices=["2y", "1y", "3m", "2m"], help="回测区间：2y、1y、3m 或 2m")
    backtest.add_argument("--start", help="回测开始日期 YYYY-MM-DD；指定后覆盖 --range 的开始日期")
    backtest.add_argument("--end", default="latest", help="回测结束日期 YYYY-MM-DD 或 latest")
    backtest.add_argument("--initial-cash", type=float, default=1_000_000)
    backtest.add_argument("--price-csv", help="日线价格 CSV 文件或目录，需包含日期、代码、收盘价字段")
    backtest.add_argument("--out")
    return parser


def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dzh-root", default=DEFAULT_DZH_ROOT)
    add_source_args(parser)
    parser.add_argument("--date", default="latest", help="YYYY-MM-DD 或 latest")


def add_source_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--data-source", choices=["dzh", "tushare"], default="dzh", help="资金流/行情数据源")
    parser.add_argument("--tushare-token", help="Tushare token；也可用环境变量 TUSHARE_TOKEN")
    parser.add_argument(
        "--tushare-url",
        default=None,
        help=f"Tushare 兼容服务地址；默认使用环境变量 TUSHARE_HTTP_URL 或 {DEFAULT_TUSHARE_HTTP_URL}",
    )
    parser.add_argument("--price-adjustment", choices=["qfq", "none"], default=None, help="Tushare 回测价格复权方式：qfq=前复权，none=不复权")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "check-ab":
            data_source = build_data_source(args)
            engine = FactorEngine(data_source)
            trade_date = engine.resolve_date(args.date)
            rows, skipped = check_ab_rows(args.dzh_root, trade_date, args.limit, data_source=data_source)
            write_csv(rows, args.out)
            print_skipped(skipped)
            return 0
        if args.command == "select":
            data_source = build_data_source(args)
            engine = FactorEngine(data_source)
            trade_date = engine.resolve_date(args.date)
            result = select_strong_capital(args.dzh_root, trade_date, data_source=data_source)
            write_selection_output(result, args.out)
            print_skipped(result.skipped)
            return 0
        if args.command == "board-ui":
            data_source = build_data_source(args)
            engine = FactorEngine(data_source)
            trade_date = engine.resolve_date(args.date)
            if args.data_source == "tushare":
                board_rows, skipped = top_concept_boards_from_tushare(args.dzh_root, data_source, trade_date, args.limit)
                rows = [
                    {
                        "对象代码": item.object_code,
                        "名称": item.name,
                        "AMO_亿元": round(item.amo_yi, 6),
                        "UZZJC": round(item.uzzjc, 6),
                        "沪深成交额_亿元": round(item.market_turnover_yi, 6),
                        "阈值_亿元": round(item.threshold_yi, 6),
                        "是否通过": "是" if item.passed else "否",
                    }
                    for item in board_rows
                ]
            else:
                rows, skipped = check_ab_rows(args.dzh_root, trade_date, args.limit, data_source=data_source)
            write_board_ui_html(rows, trade_date, args.out)
            print_skipped(skipped)
            return 0
        if args.command == "board-ui-server":
            data_source = build_data_source(args)
            data_source.ensure_root()
            serve_board_ui(
                args.dzh_root,
                data_source,
                args.host,
                args.port,
                args.limit,
                args.open,
                args.cache_dir,
                args.latest_lookback,
                args.realtime_ttl_seconds,
            )
            return 0
        if args.command == "board-cache":
            data_source = build_data_source(args)
            engine = FactorEngine(data_source)
            end = engine.latest_date() if args.end == "latest" else date.fromisoformat(args.end)
            rows = precompute_board_ui_cache(
                args.dzh_root,
                data_source,
                args.days,
                end,
                cache_dir=args.cache_dir,
                refresh=args.refresh,
                prune=not args.no_prune,
                stock_rank_limit=args.stock_rank_limit,
            )
            write_csv(rows, args.out)
            ok_count = sum(1 for row in rows if row.get("状态") == "成功")
            print(f"已预处理 {ok_count}/{len(rows)} 个交易日，缓存目录：{args.cache_dir}")
            return 0
        if args.command == "concept-audit":
            rows = audit_concept_members(args.dzh_root, args.min_score)
            write_csv(rows, args.out)
            mapped = [row for row in rows if row["是否B$对象"] == "是"]
            mismatched = [row for row in mapped if row["显示是否等于大智慧B$对象"] != "是"]
            fallback = [row for row in rows if row["是否B$对象"] != "是"]
            print(
                f"已审计 {len(rows)} 个概念；B$对象 {len(mapped)} 个；"
                f"显示成员与B$对象不一致 {len(mismatched)} 个；无B$对象回退 {len(fallback)} 个。"
            )
            if args.fail_on_diff and mismatched:
                return 2
            return 0
        if args.command == "backtest":
            data_source = build_data_source(args)
            engine = FactorEngine(data_source)
            start, end = resolve_backtest_range(args, engine)
            price_source = (
                data_source
                if args.price_csv is None and hasattr(data_source, "close")
                else build_price_source(args.dzh_root, args.price_csv)
            )
            rows = backtest_fixed_capital(
                args.dzh_root,
                start,
                end,
                args.initial_cash,
                args.price_csv,
                data_source=data_source,
                price_source=price_source,
            )
            if args.out and Path(args.out).suffix.lower() == ".xlsx":
                write_backtest_xlsx(rows, args.out, args.initial_cash, args.data_source, __version__, price_source=price_source)
                return 0
            write_csv(rows, args.out)
            return 0
    except MissingDataError as exc:
        print(exc.format_for_cli(), file=sys.stderr)
        return 2
    except DzhError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


def build_data_source(args):
    if args.data_source == "tushare":
        end_date = None
        if hasattr(args, "end") and args.end != "latest":
            end_date = date.fromisoformat(args.end)
        elif hasattr(args, "date") and args.date != "latest":
            end_date = date.fromisoformat(args.date)
        return TushareDzhDataSource(
            args.dzh_root,
            token=args.tushare_token,
            http_url=args.tushare_url,
            end_date=end_date,
            price_adj=args.price_adjustment,
        )
    return OfflineDzhDataSource(args.dzh_root)


def audit_concept_members(dzh_root: str, min_score: float = 0.95) -> list[dict[str, object]]:
    root = Path(dzh_root)
    mappings = build_concept_mappings(root, min_score=min_score)
    blocks = read_block_constituents(root / "data" / "B$" / "block_v2.db")
    rows: list[dict[str, object]] = []
    for mapping in mappings:
        display_members = mapping.members
        calculable_count = sum(1 for member in display_members if is_hushen_a_share(member))
        is_block = mapping.block_id.isdigit()
        block_members = blocks.get(mapping.block_id, frozenset()) if is_block else frozenset()
        display_extra = display_members - block_members if is_block else frozenset()
        block_extra = block_members - display_members if is_block else frozenset()
        equals_block = is_block and not display_extra and not block_extra
        source_extra = mapping.concept.members - block_members if is_block else frozenset()
        source_missing = block_members - mapping.concept.members if is_block else frozenset()
        rows.append(
            {
                "概念名称": mapping.concept.name,
                "对象代码": mapping.block_object_code,
                "是否B$对象": "是" if is_block else "否",
                "映射状态": mapping.status if is_block else "user_fallback",
                "映射分数": round(mapping.score, 6),
                "显示成分数": len(display_members),
                "大智慧B$对象成分数": len(block_members) if is_block else "",
                "原始概念文件成分数": len(mapping.concept.members),
                "可计算沪深成分数": calculable_count,
                "显示但不可计算成分数": len(display_members) - calculable_count,
                "显示是否等于大智慧B$对象": "是" if equals_block else ("无B$对象" if not is_block else "否"),
                "显示多出成分数": len(display_extra),
                "B$对象多出成分数": len(block_extra),
                "原始概念文件相对B$多出成分数": len(source_extra),
                "B$相对原始概念文件多出成分数": len(source_missing),
                "显示差异样例": ",".join(sorted(display_extra | block_extra)[:20]),
                "原始差异样例": ",".join(sorted(source_extra | source_missing)[:20]),
            }
        )
    rows.sort(key=lambda row: (str(row["显示是否等于大智慧B$对象"]), str(row["概念名称"])))
    return rows


def resolve_backtest_range(args, engine: FactorEngine) -> tuple[date, date]:
    end = engine.latest_date() if args.end == "latest" else date.fromisoformat(args.end)
    if args.start:
        return date.fromisoformat(args.start), end
    if args.range == "2y":
        return end - timedelta(days=730), end
    if args.range == "3m":
        return end - timedelta(days=93), end
    if args.range == "2m":
        return end - timedelta(days=62), end
    return end - timedelta(days=365), end


def print_skipped(skipped: list[str]) -> None:
    if not skipped:
        return
    print("", file=sys.stderr)
    print(f"诊断：跳过 {len(skipped)} 条缺失/不可用数据。前 20 条：", file=sys.stderr)
    for item in skipped[:20]:
        print(f"- {item}", file=sys.stderr)


def write_selection_output(result, out: str | None) -> None:
    if out and Path(out).suffix.lower() == ".xlsx":
        write_xlsx({"正向": result.positive_rows(), "反向": result.reverse_rows()}, out)
        return
    write_csv(result.rows(), out)
    if out and Path(out).suffix.lower() == ".csv":
        write_xlsx({"正向": result.positive_rows(), "反向": result.reverse_rows()}, str(Path(out).with_suffix(".xlsx")))
