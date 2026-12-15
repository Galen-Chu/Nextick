"""Adapter 基礎例外（NFR-07：資料源以 Adapter 介面抽象，換源不動其他模組）。"""
from __future__ import annotations


class AdapterError(Exception):
    """資料源存取失敗。"""

    def __init__(self, status: int, msg: str):
        super().__init__(f"{status} {msg}")
        self.status = status


class HttpError(AdapterError):
    """底層 HTTP 錯誤（沿用 reference/probe_gate1.py 的 HttpError 語意）。"""


class MisBlocked(AdapterError):
    """證交所 MIS 回 403/429：本輪立即停止，保留上一筆快照（§5.4）。

    不得換 IP 或 User-Agent 規避（CLAUDE.md 規則 5），也不重試。
    """
    def __init__(self, status: int, msg: str = "MIS 回 403/429，本輪停止"):
        super().__init__(status, msg)
