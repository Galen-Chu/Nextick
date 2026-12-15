"""共用小工具：台北時區、時間字串、批次切分。"""
from __future__ import annotations

import datetime as dt
from typing import Iterable, Iterator, Sequence

TPE = dt.timezone(dt.timedelta(hours=8))


def now_tpe() -> dt.datetime:
    return dt.datetime.now(TPE)


def in_market_hours(t: dt.datetime) -> bool:
    """台股盤中時段：週一至週五 09:00–13:30（台北時間）。"""
    return t.weekday() < 5 and dt.time(9, 0) <= t.time() <= dt.time(13, 30)


def date_str(t: dt.datetime) -> str:
    return t.strftime("%Y%m%d")


def slot_str(t: dt.datetime) -> str:
    return t.strftime("%H%M")


def chunks(seq: Sequence, n: int) -> Iterator[Sequence]:
    for i in range(0, len(seq), n):
        yield seq[i:i + n]
