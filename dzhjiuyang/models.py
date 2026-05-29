from __future__ import annotations

from dataclasses import dataclass
from datetime import date


YUAN_PER_YI = 100_000_000.0


@dataclass(frozen=True)
class L2Record:
    object_code: str
    date: date
    amo: float
    buy_total: float
    buy_mid_plus: float
    buy_big_plus: float
    buy_super: float
    sell_total: float
    sell_mid_plus: float
    sell_big_plus: float
    sell_super: float
    data_source: str = "offline_l2statdata"

    @property
    def amo_yi(self) -> float:
        return self.amo / YUAN_PER_YI

    @property
    def ddxl(self) -> float:
        if not self.amo:
            return 0.0
        return (self.buy_super - self.sell_super) / self.amo

    @property
    def ddxb(self) -> float:
        if not self.amo:
            return 0.0
        buy_big_only = self.buy_big_plus - self.buy_super
        sell_big_only = self.sell_big_plus - self.sell_super
        return (buy_big_only - sell_big_only) / self.amo

    @property
    def ddxs(self) -> float:
        if not self.amo:
            return 0.0
        buy_mid_only = self.buy_mid_plus - self.buy_big_plus
        sell_mid_only = self.sell_mid_plus - self.sell_big_plus
        return (buy_mid_only - sell_mid_only) / self.amo


@dataclass(frozen=True)
class FactorSnapshot:
    date: date
    object_type: str
    object_code: str
    name: str
    data_source: str
    ddxl: float
    ddxb: float
    ddxs: float
    amo: float
    amo_yi: float
    uzzjd: float
    uzzjd_1: float
    uzzjd_2: float
    uzzjd_3: float
    uzzjd_4: float
    uzzjc: float
    market_turnover_yi: float
    threshold_yi: float
    passed: bool

    def to_row(self) -> dict[str, object]:
        return {
            "日期": self.date.isoformat(),
            "对象类型": self.object_type,
            "对象代码": self.object_code,
            "名称": self.name,
            "数据源": self.data_source,
            "DDXL": round(self.ddxl, 6),
            "DDXB": round(self.ddxb, 6),
            "DDXS": round(self.ddxs, 6),
            "DDXL_百分比": round(self.ddxl * 100.0, 6),
            "DDXB_百分比": round(self.ddxb * 100.0, 6),
            "DDXS_百分比": round(self.ddxs * 100.0, 6),
            "AMO": round(self.amo, 2),
            "AMO_亿元": round(self.amo_yi, 6),
            "UZZJD": round(self.uzzjd, 6),
            "UZZJD_1": round(self.uzzjd_1, 6),
            "UZZJD_2": round(self.uzzjd_2, 6),
            "UZZJD_3": round(self.uzzjd_3, 6),
            "UZZJD_4": round(self.uzzjd_4, 6),
            "UZZJC": round(self.uzzjc, 6),
            "沪深成交额_亿元": round(self.market_turnover_yi, 6),
            "阈值_亿元": round(self.threshold_yi, 6),
            "是否通过": "是" if self.passed else "否",
        }


@dataclass(frozen=True)
class Concept:
    name: str
    abk_id: str
    members: frozenset[str]


@dataclass(frozen=True)
class ConceptMapping:
    concept: Concept
    block_id: str
    score: float
    missing_members: frozenset[str]
    extra_members: frozenset[str]
    block_members: frozenset[str] | None = None

    @property
    def block_object_code(self) -> str:
        if not self.block_id.isdigit():
            return self.block_id
        return f"B${self.block_id}"

    @property
    def members(self) -> frozenset[str]:
        return self.block_members if self.block_members is not None else self.concept.members

    @property
    def status(self) -> str:
        return "exact" if self.score == 1.0 else "near"
