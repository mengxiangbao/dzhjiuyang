from __future__ import annotations


class DzhError(Exception):
    """Base exception for user-facing failures."""


class MissingDataError(DzhError):
    def __init__(self, message: str, download_items: list[str] | None = None):
        super().__init__(message)
        self.download_items = download_items or []

    def format_for_cli(self) -> str:
        if not self.download_items:
            return str(self)
        lines = [str(self), "", "请在大智慧软件下载/更新以下数据后重试："]
        lines.extend(f"- {item}" for item in self.download_items)
        return "\n".join(lines)
