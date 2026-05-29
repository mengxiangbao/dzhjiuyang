from __future__ import annotations

from datetime import date

from dzhjiuyang.concepts import is_concept_block_name
from dzhjiuyang.factors import calculate_uzzjc
from dzhjiuyang.models import L2Record


def test_l2_record_derives_ddx_from_cumulative_buckets() -> None:
    record = L2Record(
        object_code="SH600000",
        date=date(2026, 5, 22),
        amo=1000.0,
        buy_total=1000.0,
        buy_mid_plus=800.0,
        buy_big_plus=500.0,
        buy_super=200.0,
        sell_total=1000.0,
        sell_mid_plus=700.0,
        sell_big_plus=400.0,
        sell_super=100.0,
    )
    assert record.ddxl == 0.1
    assert record.ddxb == 0.0
    assert record.ddxs == 0.0


def test_calculate_uzzjc_uses_all_four_lagged_a_values() -> None:
    result = calculate_uzzjc(100, 10, 20, 30, 40)
    assert round(result, 6) == round(100 - 0.618 * 10 - 0.71 * 20 - 0.63 * 30 - 0.38 * 40, 6)


def test_non_theme_blocks_are_excluded_from_concept_universe() -> None:
    assert not is_concept_block_name("中盘")
    assert not is_concept_block_name("融资融券")
    assert not is_concept_block_name("昨日涨停")
    assert not is_concept_block_name("昨日连板")
    assert is_concept_block_name("5G")
    assert is_concept_block_name("华为概念")
