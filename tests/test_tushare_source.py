from __future__ import annotations

from datetime import date

from dzhjiuyang.config import load_tushare_config
from dzhjiuyang.tushare_source import TushareDzhDataSource


class FakeFrame:
    def __init__(self, rows):
        self.rows = rows

    def to_dict(self, orient):
        assert orient == "records"
        return self.rows


class FakeTushareApi:
    def daily(self, **kwargs):
        assert kwargs["trade_date"] == "20260522"
        return FakeFrame(
            [
                {
                    "ts_code": "300476.SZ",
                    "trade_date": "20260522",
                    "open": 346.04,
                    "high": 375.5,
                    "low": 346.04,
                    "close": 375.5,
                    "pre_close": 331.4,
                    "vol": 801700.12,
                    "amount": 28996147.579,
                }
            ]
        )

    def moneyflow(self, **kwargs):
        assert kwargs["trade_date"] == "20260522"
        return FakeFrame(
            [
                {
                    "ts_code": "300476.SZ",
                    "trade_date": "20260522",
                    "buy_sm_amount": 350790.33,
                    "buy_md_amount": 482553.01,
                    "buy_lg_amount": 776608.8,
                    "buy_elg_amount": 1289662.61,
                    "sell_sm_amount": 481172.5,
                    "sell_md_amount": 695569.16,
                    "sell_lg_amount": 766356.44,
                    "sell_elg_amount": 956516.66,
                    "net_mf_amount": 697203.62,
                }
            ]
        )

    def trade_cal(self, **kwargs):
        return FakeFrame([{"cal_date": "20260522", "is_open": 1, "pretrade_date": "20260521"}])

    def stock_basic(self, **kwargs):
        return FakeFrame([{"ts_code": "300476.SZ", "name": "胜宏科技"}])

    def adj_factor(self, **kwargs):
        assert kwargs["trade_date"] == "20260522"
        return FakeFrame([{"ts_code": "300476.SZ", "trade_date": "20260522", "adj_factor": 2.0}])


class RateLimitedFakeApi(FakeTushareApi):
    def __init__(self):
        self.failures = 0

    def daily(self, **kwargs):
        if self.failures == 0:
            self.failures += 1
            raise Exception("您请求速度过快")
        return super().daily(**kwargs)


class TwoDayAdjustedFakeApi(FakeTushareApi):
    def daily(self, **kwargs):
        trade_date = kwargs["trade_date"]
        close = 10.0 if trade_date == "20260521" else 20.0
        return FakeFrame(
            [
                {
                    "ts_code": "300476.SZ",
                    "trade_date": trade_date,
                    "open": close,
                    "high": close,
                    "low": close,
                    "close": close,
                    "pre_close": close,
                    "vol": 1,
                    "amount": 1,
                }
            ]
        )

    def trade_cal(self, **kwargs):
        return FakeFrame(
            [
                {"cal_date": "20260521", "is_open": 1, "pretrade_date": "20260520"},
                {"cal_date": "20260522", "is_open": 1, "pretrade_date": "20260521"},
            ]
        )

    def adj_factor(self, **kwargs):
        trade_date = kwargs["trade_date"]
        factor = 4.0 if trade_date == "20260521" else 2.0
        return FakeFrame([{"ts_code": "300476.SZ", "trade_date": trade_date, "adj_factor": factor}])


def test_tushare_record_maps_moneyflow_buckets_to_l2_record() -> None:
    source = TushareDzhDataSource("D:/dzh2", api=FakeTushareApi())
    record = source.record("SZ300476", date(2026, 5, 22))

    assert round(record.amo_yi, 6) == 289.961476
    assert round(record.ddxl, 6) == 0.114893
    assert round(record.ddxb, 6) == 0.003536
    assert round(record.ddxs, 6) == -0.073464
    assert source.price_type == "前复权收盘价"
    assert source.close("SZ300476", date(2026, 5, 22)) == 375.5
    assert source.ohlc("SZ300476", date(2026, 5, 22)) == {
        "open": 346.04,
        "high": 375.5,
        "low": 346.04,
        "close": 375.5,
    }


def test_tushare_config_can_be_loaded_from_explicit_path(tmp_path, monkeypatch) -> None:
    config = tmp_path / "tushare.toml"
    config.write_text('[tushare]\ntoken = "abc"\nhttp_url = "http://example.test/"\n', encoding="utf-8")
    monkeypatch.setenv("DZHJIUYANG_TUSHARE_CONFIG", str(config))

    loaded = load_tushare_config()

    assert loaded["token"] == "abc"
    assert loaded["http_url"] == "http://example.test/"


def test_tushare_query_retries_rate_limit_errors() -> None:
    api = RateLimitedFakeApi()
    source = TushareDzhDataSource("D:/dzh2", api=api)
    source.min_interval = 0

    rows = source.daily_by_date(date(2026, 5, 22))

    assert "SZ300476" in rows
    assert api.failures == 1


def test_tushare_qfq_prices_use_end_date_adjustment_factor() -> None:
    source = TushareDzhDataSource("D:/dzh2", api=TwoDayAdjustedFakeApi(), end_date=date(2026, 5, 22))
    source.min_interval = 0

    assert source.close("SZ300476", date(2026, 5, 21)) == 20.0
    assert source.close("SZ300476", date(2026, 5, 22)) == 20.0
    assert source.ma("SZ300476", date(2026, 5, 22), 2) == 20.0
