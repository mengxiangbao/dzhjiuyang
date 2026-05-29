from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

from .errors import MissingDataError


CONFIG_ENV = "DZHJIUYANG_TUSHARE_CONFIG"
CONFIG_RELATIVE_PATH = Path("config") / "tushare.toml"


def load_tushare_config() -> dict[str, Any]:
    config_path = find_tushare_config()
    if config_path is None:
        return {}
    try:
        with config_path.open("rb") as handle:
            data = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise MissingDataError(
            f"Tushare 配置文件格式错误：{config_path}",
            ["检查 config/tushare.toml 是否为合法 TOML，例如 token = \"...\""],
        ) from exc
    if not isinstance(data, dict):
        return {}
    section = data.get("tushare")
    if isinstance(section, dict):
        return section
    return data


def find_tushare_config() -> Path | None:
    explicit = os.environ.get(CONFIG_ENV)
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    candidates.extend(
        [
            Path.cwd() / CONFIG_RELATIVE_PATH,
            project_root() / CONFIG_RELATIVE_PATH,
            Path.home() / ".dzhjiuyang" / "tushare.toml",
        ]
    )
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.expanduser().resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if resolved.exists():
            return resolved
    return None


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]
