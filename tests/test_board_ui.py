from __future__ import annotations

from datetime import date

from dzhjiuyang.board_ui import (
    BoardUiRow,
    BoardUiStockRow,
    load_board_cache,
    load_realtime_board_cache,
    members_for_ui,
    render_static_board_ui,
    save_board_cache,
    save_realtime_board_cache,
)


def test_board_ui_renders_top_board_threshold_status() -> None:
    html = render_static_board_ui(
        [
            {
                "对象代码": "B$993066",
                "名称": "小金属",
                "AMO_亿元": 1111.373996,
                "UZZJC": 90.25,
                "沪深成交额_亿元": 34812.288626,
                "阈值_亿元": 87.030722,
                "是否通过": "是",
            },
            {
                "对象代码": "B$993977",
                "名称": "无人驾驶",
                "AMO_亿元": 1656.801242,
                "UZZJC": 72.1,
                "沪深成交额_亿元": 34812.288626,
                "阈值_亿元": 87.030722,
                "是否通过": "否",
            },
        ],
        date(2026, 5, 22),
    )

    assert "概念板块 UZZJC Top 5" in html
    assert "B$993066" in html
    assert "小金属" in html
    assert "UZZJC&gt;1/400" in html
    assert "UZZJD&gt;1/500" in html


def test_board_ui_cache_roundtrip(tmp_path) -> None:
    trade_date = date(2026, 5, 22)
    rows = [
        BoardUiRow(
            rank=1,
            object_code="B$993054",
            name="5G",
            amo_yi=5863.792113,
            uzzjd=120.5,
            uzzjc=519.482156,
            market_turnover_yi=29030.481344,
            threshold_yi=72.576203,
            uzzjd_threshold_yi=58.060963,
            passed=True,
            uzzjd_passed=True,
            data_source="tushare:daily+moneyflow",
            members=[{"code": "SZ000001", "name": "平安银行"}],
            stocks=[
                BoardUiStockRow(
                    object_code="SZ000001",
                    name="平安银行",
                    uzzjd=12.3,
                    uzzjd_1=-1.0,
                    uzzjd_2=-2.0,
                    uzzjd_3=0.0,
                    uzzjd_4=0.0,
                    uzzjc=9.8,
                    pct_chg=2.15,
                )
            ],
            stocks_enriched=True,
        )
    ]

    save_board_cache(tmp_path, trade_date, rows, ["skip sample"])

    loaded = load_board_cache(tmp_path, trade_date)
    assert loaded is not None
    loaded_rows, skipped = loaded
    assert skipped == ["skip sample"]
    assert loaded_rows[0].object_code == "B$993054"
    assert loaded_rows[0].name == "5G"
    assert loaded_rows[0].members[0]["name"] == "平安银行"
    assert loaded_rows[0].uzzjd == 120.5
    assert loaded_rows[0].uzzjd_passed is True
    assert loaded_rows[0].stocks[0].pct_chg == 2.15


def test_realtime_board_cache_respects_ttl(tmp_path) -> None:
    trade_date = date(2026, 5, 28)
    rows = [
        BoardUiRow(
            rank=1,
            object_code="B$993980",
            name="人工智能",
            amo_yi=100.0,
            uzzjd=2.0,
            uzzjc=3.0,
            market_turnover_yi=1000.0,
            threshold_yi=2.5,
            uzzjd_threshold_yi=2.0,
            passed=True,
            uzzjd_passed=False,
            data_source="tushare:daily+moneyflow",
            members=[],
            stocks=[],
            stocks_enriched=True,
        )
    ]
    save_realtime_board_cache(tmp_path, trade_date, rows, [], generated_at=1000.0)

    assert load_realtime_board_cache(tmp_path, trade_date, ttl_seconds=None) is not None
    assert load_realtime_board_cache(tmp_path, trade_date, ttl_seconds=1) is None


def test_board_ui_members_include_non_hushen_display_members() -> None:
    class Names:
        def stock_names(self):
            return {"SZ000001": "平安银行", "BJ920021": "北证样本"}

    members = members_for_ui({"SZ000001", "BJ920021"}, Names())

    assert [item["code"] for item in members] == ["BJ920021", "SZ000001"]
    assert members[0]["name"] == "北证样本"
    assert members[0]["calculable"] is False
    assert members[1]["calculable"] is True
