"""測試用假 MIS Adapter：不連網、結果決定性（deterministic）。

fetch_channels 比照 MisAdapter 自行以 batch 分批，回傳每批 meta：
- no_trade：z='-' 但五檔報價仍在 → mid_quote（盤中多數檔屬此類）
- one_side：只有賣邊報價 → one_side_quote
- dead：z/b/a 全 '-'，完全沒價 → stale（沿用上一輪）或待補
- missing：整檔不在回應裡
- data_date：回應的 d 欄日期（給休市情境）
- block_on_batches：第幾批被 429 → MisBlocked（該輪停止）
- fail_batches：第幾批重試後仍失敗 → 該批 meta 帶 error（→ partial／failed）
- retry_ok_batches：第幾批第 1 次失敗、第 2 次重試成功 → 應判定 ok（非 partial）
"""
from __future__ import annotations

import datetime as dt

from nextick.adapters.base import MisBlocked
from nextick.util import TPE, chunks

NOW = dt.datetime(2026, 12, 15, 10, 30, 0, tzinfo=TPE)


class FakeMisAdapter:
    name = "fake"

    def __init__(self, market_map: dict[str, str], data_date: str, *,
                 batch: int = 40, pause: float = 0.0, sleeper=None,
                 no_trade=(), one_side=(), dead=(), missing=(),
                 block_on_batches=(), fail_batches=(), retry_ok_batches=(), now=NOW):
        self.market = dict(market_map)
        self.data_date = data_date
        self.batch = batch
        self._sleep = sleeper or (lambda _s: None)
        self.no_trade = set(no_trade)
        self.one_side = set(one_side)
        self.dead = set(dead)
        self.missing = set(missing)
        self.block_on_batches = set(block_on_batches)
        self.fail_batches = set(fail_batches)
        self.retry_ok_batches = set(retry_ok_batches)
        self.calls = 0
        self.resolve_calls = 0
        self.warmed = False
        self.now = now
        self.order = sorted(market_map)
        self.tlong = str(int(now.timestamp() * 1000))

    def warm(self):
        self.warmed = True

    def resolve_markets(self, codes):
        self.resolve_calls += 1
        found = {c: self.market[c] for c in codes if c in self.market}
        unresolved = [c for c in codes if c not in self.market]
        return found, unresolved, []

    def _item(self, code: str, ex: str) -> dict:
        i = self.order.index(code)
        price = 50 + (i * 7) % 91
        dead = code in self.dead
        one_side = code in self.one_side
        no_z = dead or code in self.no_trade or one_side
        z = "-" if no_z else f"{price:.2f}"
        b = "-" if (dead or one_side) else f"{price - 0.5:.2f}_{price - 1.0:.2f}_"
        a = "-" if dead else f"{price + 0.5:.2f}_{price + 1.0:.2f}_"
        return {"c": code, "n": f"測試{code}", "ex": ex, "z": z, "y": f"{price - 1:.2f}",
                "v": str(1000 + i), "b": b, "a": a,
                "o": f"{price - 2:.2f}", "h": f"{price + 3:.2f}", "l": f"{price - 4:.2f}",
                "d": self.data_date, "t": "10:30:00", "tlong": self.tlong}

    def _items_for(self, part: list[str]) -> list[dict]:
        got = []
        for ch in part:
            ex, rest = ch.split("_", 1)
            code = rest.split(".")[0]
            if code in self.missing or code not in self.market or ex != self.market[code]:
                continue
            got.append(self._item(code, ex))
        return got

    def fetch_channels(self, channels):
        self.calls += 1
        items: list[dict] = []
        meta: list[dict] = []
        for bi, part in enumerate(chunks(list(channels), self.batch), start=1):
            if bi in self.block_on_batches:
                raise MisBlocked(429, "fake blocked")
            if bi in self.fail_batches:
                meta.append({"size": len(part), "secs": None, "got": 0, "rtcode": None,
                             "attempt": 1, "status": 0, "error": "TimeoutError: fake"})
                meta.append({"size": len(part), "secs": None, "got": 0, "rtcode": None,
                             "attempt": 2, "status": 0, "error": "TimeoutError: fake"})
                continue
            if bi in self.retry_ok_batches:
                meta.append({"size": len(part), "secs": None, "got": 0, "rtcode": None,
                             "attempt": 1, "status": 0, "error": "TimeoutError: fake"})
                got = self._items_for(part)
                items.extend(got)
                meta.append({"size": len(part), "secs": 0.02, "got": len(got),
                             "rtcode": "0000", "attempt": 2, "status": 200})
                self._sleep(0)
                continue
            got = self._items_for(part)
            items.extend(got)
            meta.append({"size": len(part), "secs": 0.01, "got": len(got),
                         "rtcode": "0000", "attempt": 1, "status": 200})
            self._sleep(0)
        return items, meta
