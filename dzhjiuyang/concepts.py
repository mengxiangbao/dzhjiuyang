from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from .errors import MissingDataError
from .models import Concept, ConceptMapping

CONCEPT_SECTION = "[大智慧概念]"

NON_CONCEPT_BLOCK_NAMES = {
    "H股",
    "MSCI中国",
    "QFII持股",
    "中盘",
    "中证100",
    "低市盈率",
    "低价",
    "创业板",
    "基金重仓",
    "大盘",
    "小盘",
    "ST板块",
    "年度强势",
    "微盘股",
    "养老金概念",
    "历史新高",
    "沪深300",
    "深证成指",
    "百元股",
    "破净股",
    "社保重仓",
    "融资融券",
    "昨日涨停",
    "昨日连板",
    "次新股",
    "近端次新",
    "科创成长层",
    "长期破净",
    "陆股通活跃",
    "高派息",
    "龙虎榜热门",
}


def is_concept_block_name(name: str) -> bool:
    return name.strip() not in NON_CONCEPT_BLOCK_NAMES


def parse_concepts(abk_path: Path) -> list[Concept]:
    if not abk_path.exists():
        raise MissingDataError(
            f"缺少概念板块文件：{abk_path}",
            ["板块资料、概念板块、板块指数数据"],
        )
    concepts: list[Concept] = []
    in_concept_section = False
    for raw_line in abk_path.read_text(encoding="gb18030", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("["):
            in_concept_section = line == CONCEPT_SECTION
            continue
        if not in_concept_section or "=" not in line:
            continue
        left, right = line.split("=", 1)
        match = re.fullmatch(r"(.+?)(\d{7})", left.strip())
        if not match:
            continue
        name = match.group(1)
        if not is_concept_block_name(name):
            continue
        members = frozenset(re.findall(r"\b(?:SH|SZ|BJ)\d{6}\b", right))
        if members:
            concepts.append(Concept(name, match.group(2), members))
    if not concepts:
        raise MissingDataError(
            "未能在 ABK 文件中解析到 [大智慧概念]。",
            ["板块资料、概念板块、板块指数数据"],
        )
    return concepts


def parse_user_block_concepts(block_dir: Path) -> list[Concept]:
    if not block_dir.exists():
        return []
    concepts: list[Concept] = []
    for path in sorted(block_dir.glob("*.blk")):
        match = re.fullmatch(r"(.+?)(070\d{4})\.blk", path.name, flags=re.IGNORECASE)
        if not match:
            continue
        name = match.group(1)
        if not is_concept_block_name(name):
            continue
        data = path.read_bytes()
        members = frozenset(code.decode("ascii") for code in re.findall(rb"(?:SH|SZ|BJ)\d{6}", data))
        if members:
            concepts.append(Concept(name, match.group(2), members))
    return concepts


def read_block_constituents(block_db_path: Path) -> dict[str, frozenset[str]]:
    if not block_db_path.exists():
        raise MissingDataError(
            f"缺少板块对象数据库：{block_db_path}",
            ["板块资料、概念板块、板块指数数据"],
        )
    conn = sqlite3.connect(f"file:{block_db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute("select blockid, constituents from blocks").fetchall()
    finally:
        conn.close()
    blocks: dict[str, frozenset[str]] = {}
    for block_id, blob in rows:
        text = bytes(blob).decode("ascii", errors="ignore")
        blocks[str(block_id)] = frozenset(re.findall(r"(?:SH|SZ|BJ)\d{6}", text))
    return blocks


def build_concept_mappings(dzh_root: str | Path, min_score: float = 0.95) -> list[ConceptMapping]:
    root = Path(dzh_root)
    user_concepts = parse_user_block_concepts(root / "USERDATA" / "block")
    concepts = user_concepts or parse_concepts(root / "Download" / "ABK" / "full.ABK")
    blocks = read_block_constituents(root / "data" / "B$" / "block_v2.db")

    mappings: list[ConceptMapping] = []
    for concept in concepts:
        best_block_id = ""
        best_score = -1.0
        best_members: frozenset[str] = frozenset()
        for block_id, members in blocks.items():
            union_size = len(concept.members | members)
            if union_size == 0:
                continue
            score = len(concept.members & members) / union_size
            if score > best_score:
                best_score = score
                best_block_id = block_id
                best_members = members
                if score == 1.0:
                    break
        if best_score >= min_score:
            mappings.append(
                ConceptMapping(
                    concept=concept,
                    block_id=best_block_id,
                    score=best_score,
                    missing_members=frozenset(concept.members - best_members),
                    extra_members=frozenset(best_members - concept.members),
                    block_members=best_members,
                )
            )
        elif user_concepts:
            mappings.append(
                ConceptMapping(
                    concept=concept,
                    block_id=f"USER{concept.abk_id}",
                    score=0.0,
                    missing_members=frozenset(),
                    extra_members=frozenset(),
                    block_members=concept.members,
                )
            )
    if not mappings:
        raise MissingDataError(
            "未能建立大智慧概念与 B$ 板块对象的映射。",
            ["板块资料、概念板块、板块指数数据"],
        )
    return mappings
