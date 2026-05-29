from __future__ import annotations

import re
import os
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable
from xml.etree import ElementTree as ET

from .errors import MissingDataError


SUMMARY_SHEET = "回测汇总"
TRADE_SHEET = "交易记录"
EQUITY_SHEET = "收益率曲线"
SIGNAL_SHEET = "信号明细"
CHART_SHEET = "收益率曲线图"

SUMMARY_HEADERS = [
    "版本",
    "股票代码",
    "股票名称",
    "数据源",
    "价格类型",
    "数据起始日期",
    "回测起始日期",
    "回测结束日期",
    "初始资金",
    "最终资产",
    "总收益率",
    "年化收益率",
    "最大回撤",
    "交易次数",
    "买入持有收益率",
    "开仓条件1",
    "开仓条件2",
    "卖出条件",
    "成交规则",
    "是否使用未来函数",
    "预热区间是否交易",
    "错误",
]

TRADE_HEADERS = [
    "股票代码",
    "股票名称",
    "信号日期",
    "成交日期",
    "操作",
    "信号收盘价",
    "成交价格",
    "成交数量",
    "成交金额",
    "手续费",
    "信号原因",
    "MA5",
    "MA10",
    "MA15",
    "MA20",
    "MA30",
    "单笔盈亏",
    "单笔收益率",
]

EQUITY_HEADERS = [
    "股票代码",
    "股票名称",
    "日期",
    "收盘价",
    "持仓数量",
    "现金",
    "持仓市值",
    "资产总值",
    "策略累计收益率",
    "买入持有累计收益率",
]

SIGNAL_HEADERS = [
    "股票代码",
    "股票名称",
    "日期",
    "开盘价",
    "最高价",
    "最低价",
    "收盘价",
    "MA5",
    "MA10",
    "MA15",
    "MA20",
    "MA30",
    "开仓条件1",
    "开仓条件2",
    "收盘后开仓信号",
    "收盘后平仓信号",
    "次日日期",
    "次日开盘价",
]

COLUMN_WIDTHS = {
    SUMMARY_SHEET: [8, 8, 12, 12, 10, 12, 12, 12, 12, 14, 12, 12, 12, 10, 16, 48, 20, 18, 42, 16, 16, 18],
    TRADE_SHEET: [12, 12, 12, 12, 8, 12, 12, 12, 14, 10, 24, 10, 10, 10, 10, 10, 12, 12],
    EQUITY_SHEET: [12, 12, 12, 12, 10, 14, 14, 14, 16, 18],
    SIGNAL_SHEET: [12, 12, 12, 10, 10, 10, 10, 10, 10, 10, 10, 10, 18, 18, 14, 14, 12, 12],
    CHART_SHEET: [10, 12, 16],
}

DATE_HEADERS = {"数据起始日期", "回测起始日期", "回测结束日期", "信号日期", "成交日期", "日期", "次日日期"}
PERCENT_HEADERS = {"总收益率", "年化收益率", "最大回撤", "买入持有收益率", "策略累计收益率", "单笔收益率"}
MONEY_HEADERS = {"初始资金", "最终资产", "现金", "持仓市值", "资产总值", "成交金额", "手续费", "单笔盈亏"}
PRICE_HEADERS = {"信号收盘价", "成交价格", "开盘价", "最高价", "最低价", "收盘价", "次日开盘价", "MA5", "MA10", "MA15", "MA20", "MA30"}

TRADE_PATTERN = re.compile(
    r"(?P<code>(?:SH|SZ)\d{6})\s+(?P<name>.*?)@(?P<price>-?\d+(?:\.\d+)?)\s+"
    r"(?:(?:数量|股数)(?P<quantity>\d+(?:\.\d+)?)\s+)?金额(?P<amount>-?\d+(?:\.\d+)?)(?:\s+(?P<reason>.*))?$"
)


@dataclass
class ParsedTrade:
    code: str
    name: str
    price: float
    amount: float
    quantity: float
    reason: str


@dataclass
class OpenLot:
    quantity: float
    amount: float


def write_backtest_xlsx(
    rows: Iterable[dict[str, object]],
    out: str | Path,
    initial_cash: float,
    data_source: str = "",
    version: str = "",
    strategy_name: str = "最强资金组合",
    price_source: Any | None = None,
) -> None:
    try:
        from openpyxl import Workbook
        from openpyxl.chart import LineChart, Reference
        from openpyxl.chart.label import DataLabelList
        from openpyxl.styles import Alignment, Font
        from openpyxl.utils import get_column_letter
    except ImportError as exc:  # pragma: no cover - exercised only in lean environments.
        raise MissingDataError(
            "写入回测 Excel 需要 openpyxl，但当前 Python 环境未安装。",
            ["安装 openpyxl：python -m pip install openpyxl"],
        ) from exc

    materialized = list(rows)
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)

    workbook = Workbook()
    summary_ws = workbook.active
    summary_ws.title = SUMMARY_SHEET
    trade_ws = workbook.create_sheet(TRADE_SHEET)
    equity_ws = workbook.create_sheet(EQUITY_SHEET)
    signal_ws = workbook.create_sheet(SIGNAL_SHEET)
    chart_ws = workbook.create_sheet(CHART_SHEET)

    append_table(
        summary_ws,
        SUMMARY_HEADERS,
        [summary_row(materialized, initial_cash, data_source, version, strategy_name, price_type_label(price_source))],
    )
    trade_rows = trade_records(materialized, price_source)
    append_table(trade_ws, TRADE_HEADERS, trade_rows)
    append_table(equity_ws, EQUITY_HEADERS, equity_rows(materialized, strategy_name, initial_cash))
    append_table(signal_ws, SIGNAL_HEADERS, signal_rows(materialized, strategy_name, price_source))

    chart_ws["A1"] = f"日线策略累计收益率曲线 - v{version or 'dzhjiuyang'}"
    chart_ws["A1"].font = Font(bold=True, size=14)
    chart_ws["A1"].alignment = Alignment(vertical="center")
    chart_ws.row_dimensions[1].height = 24
    append_chart_annotations(chart_ws, materialized)

    for ws in workbook.worksheets:
        apply_table_style(ws, get_column_letter)

    if len(materialized) >= 1:
        chart = LineChart()
        chart.title = "策略累计收益率"
        chart.y_axis.title = "累计收益率"
        chart.x_axis.title = "日期"
        chart.height = 15
        chart.width = 28
        chart.y_axis.numFmt = "0.00%"
        chart.y_axis.majorTickMark = "out"
        chart.y_axis.minorTickMark = "none"
        data = Reference(equity_ws, min_col=9, min_row=1, max_row=equity_ws.max_row)
        categories = Reference(equity_ws, min_col=3, min_row=2, max_row=equity_ws.max_row)
        chart.add_data(data, titles_from_data=True)
        chart.set_categories(categories)
        chart.x_axis.numFmt = "yyyy-mm-dd"
        chart.x_axis.majorTickMark = "out"
        chart.x_axis.minorTickMark = "none"
        chart.x_axis.tickLblPos = "nextTo"
        chart.y_axis.tickLblPos = "nextTo"
        returns = [_as_float(row.get("累计收益率")) for row in materialized]
        chart.y_axis.scaling.min = min(0, min(returns))
        chart.y_axis.scaling.max = max(0, max(returns))
        chart.y_axis.majorUnit = choose_major_unit(chart.y_axis.scaling.min, chart.y_axis.scaling.max)
        chart.dataLabels = DataLabelList()
        chart.dataLabels.showVal = True
        chart.dataLabels.numFmt = "0.00%"
        chart.dataLabels.dLblPos = "t"
        if chart.series:
            chart.series[0].marker.symbol = "circle"
            chart.series[0].marker.size = 5
        chart_ws.add_chart(chart, "A3")

    workbook.save(path)
    patch_chart_point_number_labels(path, len(materialized))
    print(f"已写出：{path}")


def append_table(ws, headers: list[str], data_rows: list[list[object]]) -> None:
    ws.append(headers)
    for row in data_rows:
        ws.append(row)


def append_chart_annotations(ws, rows: list[dict[str, object]]) -> None:
    from openpyxl.styles import Font

    start_row = 35
    headers = ["点号", "日期", "累计收益率"]
    for col_index, header in enumerate(headers, start=1):
        cell = ws.cell(row=start_row, column=col_index, value=header)
        cell.font = Font(bold=True)
    for point_index, row in enumerate(rows, start=1):
        sheet_row = start_row + point_index
        ws.cell(row=sheet_row, column=1, value=point_index)
        date_cell = ws.cell(row=sheet_row, column=2, value=_as_date(row.get("日期")))
        date_cell.number_format = "yyyy-mm-dd"
        return_cell = ws.cell(row=sheet_row, column=3, value=_as_float(row.get("累计收益率")))
        return_cell.number_format = "0.00%"


def price_type_label(price_source: Any | None) -> str:
    if price_source is None:
        return "收盘价"
    return str(getattr(price_source, "price_type", "收盘价"))


def patch_chart_point_number_labels(path: Path, point_count: int) -> None:
    if point_count <= 0:
        return

    chart_ns = "http://schemas.openxmlformats.org/drawingml/2006/chart"
    drawing_ns = "http://schemas.openxmlformats.org/drawingml/2006/main"
    ET.register_namespace("", chart_ns)
    ET.register_namespace("a", drawing_ns)

    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with zipfile.ZipFile(path, "r") as source, zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename.startswith("xl/charts/chart") and item.filename.endswith(".xml"):
                data = patch_chart_xml(data, point_count, chart_ns, drawing_ns)
            target.writestr(item, data)
    os.replace(tmp_path, path)


def patch_chart_xml(data: bytes, point_count: int, chart_ns: str, drawing_ns: str) -> bytes:
    def c(tag: str) -> str:
        return f"{{{chart_ns}}}{tag}"

    root = ET.fromstring(data)
    line_chart = root.find(f".//{c('lineChart')}")
    if line_chart is None:
        return data
    for old_labels in list(line_chart.findall(c("dLbls"))):
        line_chart.remove(old_labels)
    labels = ET.Element(c("dLbls"))
    for idx in range(point_count):
        labels.append(point_label(idx, chart_ns, drawing_ns))
    ET.SubElement(labels, c("showVal"), {"val": "0"})
    ET.SubElement(labels, c("showCatName"), {"val": "0"})
    ET.SubElement(labels, c("showSerName"), {"val": "0"})
    ET.SubElement(labels, c("showLegendKey"), {"val": "0"})
    ET.SubElement(labels, c("showPercent"), {"val": "0"})
    ET.SubElement(labels, c("showBubbleSize"), {"val": "0"})

    insert_at = 1
    for index, child in enumerate(list(line_chart)):
        if child.tag.endswith("ser"):
            insert_at = index + 1
    line_chart.insert(insert_at, labels)
    return ET.tostring(root, encoding="utf-8", xml_declaration=False)


def point_label(idx: int, chart_ns: str, drawing_ns: str) -> ET.Element:
    def c(tag: str) -> str:
        return f"{{{chart_ns}}}{tag}"

    def a(tag: str) -> str:
        return f"{{{drawing_ns}}}{tag}"

    label = ET.Element(c("dLbl"))
    ET.SubElement(label, c("idx"), {"val": str(idx)})
    tx = ET.SubElement(label, c("tx"))
    rich = ET.SubElement(tx, c("rich"))
    ET.SubElement(rich, a("bodyPr"))
    ET.SubElement(rich, a("lstStyle"))
    paragraph = ET.SubElement(rich, a("p"))
    run = ET.SubElement(paragraph, a("r"))
    ET.SubElement(run, a("rPr"), {"lang": "zh-CN"})
    ET.SubElement(run, a("t")).text = str(idx + 1)
    ET.SubElement(label, c("dLblPos"), {"val": "t"})
    ET.SubElement(label, c("showVal"), {"val": "0"})
    ET.SubElement(label, c("showCatName"), {"val": "0"})
    ET.SubElement(label, c("showSerName"), {"val": "0"})
    ET.SubElement(label, c("showLegendKey"), {"val": "0"})
    ET.SubElement(label, c("showPercent"), {"val": "0"})
    ET.SubElement(label, c("showBubbleSize"), {"val": "0"})
    return label


def summary_row(
    rows: list[dict[str, object]],
    initial_cash: float,
    data_source: str,
    version: str,
    strategy_name: str,
    price_type: str,
) -> list[object]:
    dates = [_as_date(row.get("日期")) for row in rows if row.get("日期")]
    totals = [_as_float(row.get("总资产")) for row in rows if row.get("总资产") not in (None, "")]
    start_date = dates[0] if dates else ""
    end_date = dates[-1] if dates else ""
    final_asset = totals[-1] if totals else float(initial_cash)
    total_return = _as_float(rows[-1].get("累计收益率")) if rows else 0.0
    annual_return = calculate_annual_return(total_return, len(rows))
    return [
        version or "dzhjiuyang",
        "组合",
        strategy_name,
        data_source or "未指定",
        price_type,
        start_date,
        start_date,
        end_date,
        float(initial_cash),
        final_asset,
        total_return,
        annual_return,
        calculate_max_drawdown(totals),
        count_trade_actions(rows),
        "不适用",
        "正向2板块*3股；个股UZZJD>=沪深成交额/500；UZZJD>0且UZZJD_1<0且UZZJD_2<0且UZZJD>(-UZZJD_1-UZZJD_2)",
        "前复权 MA5 > MA20 > MA30",
        "前复权收盘价跌破10日均线",
        "前复权收盘价成交；买卖按100股整手向下取整；不计费用、滑点、涨跌停和停牌",
        "否",
        "否",
        "无",
    ]


def trade_records(rows: list[dict[str, object]], price_source: Any | None = None) -> list[list[object]]:
    records: list[list[object]] = []
    open_lots: dict[str, list[OpenLot]] = defaultdict(list)
    for row in rows:
        trade_date = _as_date(row.get("日期"))
        for trade in parse_trade_cell(row.get("卖出")):
            close, ma_values = trade_price_values(price_source, trade.code, trade_date, trade.price)
            pnl, single_return = realize_trade(open_lots[trade.code], trade.quantity, trade.amount)
            records.append(
                trade_record_row(
                    trade,
                    trade_date,
                    "卖出",
                    trade.reason or "收盘价跌破MA10卖出",
                    close,
                    ma_values,
                    pnl,
                    single_return,
                )
            )
        for trade in parse_trade_cell(row.get("买入")):
            close, ma_values = trade_price_values(price_source, trade.code, trade_date, trade.price)
            open_lots[trade.code].append(OpenLot(trade.quantity, trade.amount))
            records.append(
                trade_record_row(
                    trade,
                    trade_date,
                    "买入",
                    trade.reason or "GC1通过后按UZZJD排序收盘价买入",
                    close,
                    ma_values,
                    0.0,
                    0.0,
                )
            )
    return records


def trade_record_row(
    trade: ParsedTrade,
    trade_date: date | str,
    action: str,
    reason: str,
    signal_close: float | str,
    ma_values: dict[int, float | str],
    pnl: float | str,
    single_return: float | str,
) -> list[object]:
    return [
        trade.code,
        trade.name,
        trade_date,
        trade_date,
        action,
        signal_close,
        trade.price,
        int(trade.quantity) if float(trade.quantity).is_integer() else trade.quantity,
        trade.amount,
        0.0,
        reason,
        ma_values.get(5, "缺失"),
        ma_values.get(10, "缺失"),
        ma_values.get(15, "缺失"),
        ma_values.get(20, "缺失"),
        ma_values.get(30, "缺失"),
        pnl,
        single_return,
    ]


def equity_rows(rows: list[dict[str, object]], strategy_name: str, initial_cash: float) -> list[list[object]]:
    output = []
    for row in rows:
        total_asset = _as_float(row.get("总资产"))
        net_value = 0.0 if initial_cash == 0 else total_asset / initial_cash
        output.append(
            [
                "组合",
                strategy_name,
                _as_date(row.get("日期")),
                net_value,
                total_position_quantity(row.get("持仓")),
                _as_float(row.get("现金")),
                _as_float(row.get("持仓市值")),
                total_asset,
                _as_float(row.get("累计收益率")),
                "不适用",
            ]
        )
    return output


def signal_rows(rows: list[dict[str, object]], strategy_name: str, price_source: Any | None = None) -> list[list[object]]:
    dates = [_as_date(row.get("日期")) for row in rows]
    output = []
    for index, row in enumerate(rows):
        next_date = dates[index + 1] if index + 1 < len(dates) else ""
        trade_date = dates[index]
        candidates = signal_candidates(row)
        if not candidates:
            output.append(portfolio_signal_row(row, strategy_name, trade_date, next_date))
            continue
        bought_codes = {trade.code for trade in parse_trade_cell(row.get("买入"))}
        sold_codes = {trade.code for trade in parse_trade_cell(row.get("卖出"))}
        for code, name in candidates:
            bar = safe_ohlc(price_source, code, trade_date)
            ma_values = safe_ma_values(price_source, code, trade_date)
            next_open = ""
            if next_date:
                next_bar = safe_ohlc(price_source, code, next_date)
                next_open = next_bar["open"]
            output.append(
                [
                    code,
                    name,
                    trade_date,
                    bar["open"],
                    bar["high"],
                    bar["low"],
                    bar["close"],
                    ma_values.get(5, "缺失"),
                    ma_values.get(10, "缺失"),
                    ma_values.get(15, "缺失"),
                    ma_values.get(20, "缺失"),
                    ma_values.get(30, "缺失"),
                    "通过UZZJD阈值和UZZJD反转过滤",
                    "通过MA5>MA20>MA30过滤",
                    1 if code in bought_codes else 0,
                    1 if code in sold_codes else 0,
                    next_date,
                    next_open,
                ]
            )
    return output


def parse_trade_cell(value: object) -> list[ParsedTrade]:
    if value in (None, ""):
        return []
    trades: list[ParsedTrade] = []
    for part in str(value).split("；"):
        part = part.strip()
        if not part:
            continue
        match = TRADE_PATTERN.match(part)
        if not match:
            continue
        price = float(match.group("price"))
        amount = float(match.group("amount"))
        quantity = float(match.group("quantity")) if match.group("quantity") else (0.0 if price == 0 else amount / price)
        trades.append(
            ParsedTrade(
                code=match.group("code"),
                name=match.group("name").strip(),
                price=price,
                amount=amount,
                quantity=quantity,
                reason=(match.group("reason") or "").strip(),
            )
        )
    return trades


def signal_candidates(row: dict[str, object]) -> list[tuple[str, str]]:
    seen: dict[str, str] = {}
    for part in str(row.get("候选代码", "") or "").split("；"):
        part = part.strip()
        if not part:
            continue
        code, _, name = part.partition(":")
        if code:
            seen.setdefault(code, name or code)
    for trade in parse_trade_cell(row.get("买入")) + parse_trade_cell(row.get("卖出")):
        seen.setdefault(trade.code, trade.name)
    return list(seen.items())


def portfolio_signal_row(row: dict[str, object], strategy_name: str, trade_date: date | str, next_date: date | str) -> list[object]:
    total_asset = _as_float(row.get("总资产"))
    return [
        "组合",
        strategy_name,
        trade_date,
        total_asset,
        total_asset,
        total_asset,
        total_asset,
        "无候选",
        "无候选",
        "无候选",
        "无候选",
        "无候选",
        f"GC1_UZZJD反转后={row.get('GC1_UZZJD反转后', 0)}",
        f"GC1_均线后={row.get('GC1_均线后', 0)}",
        0,
        0,
        next_date,
        "不适用",
    ]


def trade_price_values(price_source: Any | None, object_code: str, trade_date: date | str, fallback_price: float) -> tuple[float, dict[int, float | str]]:
    if isinstance(trade_date, date):
        bar = safe_ohlc(price_source, object_code, trade_date)
        signal_close = bar["close"] if isinstance(bar["close"], (int, float)) else fallback_price
        return float(signal_close), safe_ma_values(price_source, object_code, trade_date)
    return fallback_price, {window: "缺失" for window in (5, 10, 15, 20, 30)}


def safe_ohlc(price_source: Any | None, object_code: str, trade_date: date | str) -> dict[str, float | str]:
    if price_source is None or not isinstance(trade_date, date):
        return missing_bar()
    try:
        if hasattr(price_source, "ohlc"):
            bar = price_source.ohlc(object_code, trade_date)
            return {
                "open": float(bar["open"]),
                "high": float(bar["high"]),
                "low": float(bar["low"]),
                "close": float(bar["close"]),
            }
        close = float(price_source.close(object_code, trade_date))
        return {"open": close, "high": close, "low": close, "close": close}
    except (MissingDataError, KeyError, TypeError, ValueError, AttributeError):
        return missing_bar()


def safe_ma_values(price_source: Any | None, object_code: str, trade_date: date | str) -> dict[int, float | str]:
    values: dict[int, float | str] = {}
    if price_source is None or not isinstance(trade_date, date):
        return {window: "缺失" for window in (5, 10, 15, 20, 30)}
    for window in (5, 10, 15, 20, 30):
        try:
            values[window] = float(price_source.ma(object_code, trade_date, window))
        except (MissingDataError, KeyError, TypeError, ValueError, AttributeError):
            values[window] = "缺失"
    return values


def missing_bar() -> dict[str, str]:
    return {"open": "缺失", "high": "缺失", "low": "缺失", "close": "缺失"}


def total_position_quantity(value: object) -> int:
    total = 0.0
    for match in re.finditer(r"数量(-?\d+(?:\.\d+)?)", str(value or "")):
        total += float(match.group(1))
    return int(total) if total.is_integer() else round(total, 4)


def realize_trade(open_lots: list[OpenLot], quantity: float, amount: float) -> tuple[float | str, float | str]:
    if quantity <= 0 or not open_lots:
        return "", ""
    remaining = quantity
    cost = 0.0
    while remaining > 1e-8 and open_lots:
        lot = open_lots[0]
        used = min(remaining, lot.quantity)
        if lot.quantity > 0:
            cost += lot.amount * used / lot.quantity
        lot.quantity -= used
        lot.amount -= lot.amount * used / max(lot.quantity + used, 1e-12)
        remaining -= used
        if lot.quantity <= 1e-8:
            open_lots.pop(0)
    if cost <= 0:
        return "", ""
    pnl = amount - cost
    return pnl, pnl / cost


def calculate_annual_return(total_return: float, trading_days: int) -> float:
    if trading_days <= 0 or total_return <= -1:
        return 0.0
    return (1.0 + total_return) ** (252.0 / trading_days) - 1.0


def calculate_max_drawdown(totals: list[float]) -> float:
    peak = 0.0
    max_drawdown = 0.0
    for total in totals:
        peak = max(peak, total)
        if peak > 0:
            max_drawdown = min(max_drawdown, total / peak - 1.0)
    return max_drawdown


def choose_major_unit(min_value: float, max_value: float) -> float:
    span = max_value - min_value
    if span <= 0.05:
        return 0.01
    if span <= 0.15:
        return 0.02
    if span <= 0.3:
        return 0.05
    return 0.1


def count_trade_actions(rows: list[dict[str, object]]) -> int:
    return sum(len(parse_trade_cell(row.get("买入"))) + len(parse_trade_cell(row.get("卖出"))) for row in rows)


def apply_table_style(ws, get_column_letter) -> None:
    from openpyxl.styles import Alignment, Font

    widths = COLUMN_WIDTHS.get(ws.title, [])
    for index, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(index)].width = width

    if ws.title == CHART_SHEET:
        return

    if ws.max_row >= 1:
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(ws.max_column)}{ws.max_row}"
        for cell in ws[1]:
            cell.font = Font(bold=True)
            cell.alignment = Alignment(horizontal="center", vertical="center")

    if ws.max_row < 2:
        return

    for column in ws.iter_cols(min_row=2):
        header = ws.cell(row=1, column=column[0].column).value
        for cell in column:
            if header in DATE_HEADERS and isinstance(cell.value, (date, datetime)):
                cell.number_format = "yyyy-mm-dd"
            elif header in PERCENT_HEADERS and isinstance(cell.value, (int, float)):
                cell.number_format = "0.00%"
            elif header in MONEY_HEADERS and isinstance(cell.value, (int, float)):
                cell.number_format = "#,##0.00"
            elif header in PRICE_HEADERS and isinstance(cell.value, (int, float)):
                cell.number_format = "0.0000"
            elif isinstance(cell.value, float):
                cell.number_format = "0.000000"
            cell.alignment = Alignment(vertical="center")


def _as_date(value: object) -> date | str:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value in (None, ""):
        return ""
    return date.fromisoformat(str(value)[:10])


def _as_float(value: object, default: float = 0.0) -> float:
    if value in (None, ""):
        return default
    return float(str(value).replace(",", ""))


def _as_int(value: object, default: int = 0) -> int:
    if value in (None, ""):
        return default
    return int(float(str(value).replace(",", "")))
