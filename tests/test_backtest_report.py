from __future__ import annotations

import zipfile
from datetime import date
from xml.etree import ElementTree as ET

from openpyxl import load_workbook

from dzhjiuyang.backtest_report import (
    EQUITY_SHEET,
    SIGNAL_SHEET,
    SUMMARY_SHEET,
    TRADE_SHEET,
    write_backtest_xlsx,
)


def test_backtest_xlsx_uses_reference_workbook_layout(tmp_path) -> None:
    rows = [
        {
            "日期": "2026-05-20",
            "现金": 800000.0,
            "持仓市值": 200000.0,
            "总资产": 1000000.0,
            "累计收益率": 0.0,
            "持仓数": 1,
            "买入": "SZ000001 平安银行@10.0 数量20000 金额200000.0",
            "卖出": "",
            "GC1_UZZJD反转后": 1,
            "GC1_均线后": 1,
        },
        {
            "日期": "2026-05-21",
            "现金": 1020000.0,
            "持仓市值": 0.0,
            "总资产": 1020000.0,
            "累计收益率": 0.02,
            "持仓数": 0,
            "买入": "",
            "卖出": "SZ000001 平安银行@11.0 数量20000 金额220000.0 跌破10日线",
            "GC1_UZZJD反转后": 0,
            "GC1_均线后": 0,
        },
    ]
    out = tmp_path / "backtest.xlsx"

    write_backtest_xlsx(rows, out, 1_000_000, data_source="tushare", version="0.1.0", price_source=FakePriceSource())

    workbook = load_workbook(out, data_only=True)
    assert workbook.sheetnames == [SUMMARY_SHEET, TRADE_SHEET, EQUITY_SHEET, SIGNAL_SHEET, "收益率曲线图"]
    assert workbook[SUMMARY_SHEET]["A1"].value == "版本"
    assert workbook[SUMMARY_SHEET]["K2"].value == 0.02
    assert workbook[TRADE_SHEET]["E2"].value == "买入"
    assert workbook[TRADE_SHEET]["E3"].value == "卖出"
    assert workbook[TRADE_SHEET]["H2"].value == 20000
    assert workbook[TRADE_SHEET]["L2"].value == 5
    assert workbook[TRADE_SHEET]["Q2"].value == 0
    assert workbook[TRADE_SHEET]["Q3"].value == 20000
    assert workbook[EQUITY_SHEET]["I1"].value == "策略累计收益率"
    assert workbook[SIGNAL_SHEET]["O2"].value == 1

    chart_workbook = load_workbook(out, data_only=False)
    assert len(chart_workbook["收益率曲线图"]._charts) == 1
    assert chart_point_labels(out) == ["1", "2"]


class FakePriceSource:
    def ohlc(self, object_code: str, trade_date: date) -> dict[str, float]:
        return {"open": 9.8, "high": 11.2, "low": 9.6, "close": 10.0 if trade_date.day == 20 else 11.0}

    def ma(self, object_code: str, trade_date: date, window: int) -> float:
        return float(window)


def chart_point_labels(path) -> list[str]:
    chart_ns = "http://schemas.openxmlformats.org/drawingml/2006/chart"
    drawing_ns = "http://schemas.openxmlformats.org/drawingml/2006/main"
    with zipfile.ZipFile(path) as archive:
        chart_name = next(name for name in archive.namelist() if name.startswith("xl/charts/chart"))
        root = ET.fromstring(archive.read(chart_name))
    labels = []
    for label in root.findall(f".//{{{chart_ns}}}dLbl"):
        text = label.find(f".//{{{drawing_ns}}}t")
        if text is not None and text.text:
            labels.append(text.text)
    return labels
