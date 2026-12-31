"""證交所基本市況網站 MIS Adapter（§4.1）。

擷取與節流邏輯 port 自 reference/probe_gate1.py（關卡 1 已實測）的
Fetcher／mis_batch／resolve_exchanges；差異：
- 403/429 一律不重試、立即拋 MisBlocked（規則 5：不得規避）。
- 市場別解析結果由呼叫端存入 securities，之後不再重問。
"""
from __future__ import annotations

import http.cookiejar
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

from nextick.adapters.base import HttpError, MisBlocked
from nextick.util import chunks

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537"
MIS_HOME = "https://mis.twse.com.tw/stock/index?lang=zhHant"  # 舊 index.jsp 已 404（2026-12-28 實測）
MIS_API = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp"
WARM_TIMEOUT = 12  # 首頁拿 cookie 專用短逾時，避免拖掉整輪 45s（§10 地雷 11）
WARM_PAUSE = 1.0   # 規則 5：重試間隔 ≥ 1 秒
RETRY_COOLDOWN = 45.0  # 失敗後隔多久才重試同一批（§10 地雷 18）
RETRY_RESERVE = 30.0   # 等待時至少留給重試的時間
MIN_ATTEMPT_SECS = 5  # 單輪剩餘時間低於此值就不再發請求（注定逾時，徒增來源負擔）


def _time_left(limit: float, deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError("超過單輪時間上限")
    return min(limit, left)


def _read_until(resp, limit: float, deadline: float) -> bytes:
    """分段讀取，每段前依剩餘時間縮短 socket 逾時——標頭已到但內文卡住或緩慢時也守得住。"""
    sock = getattr(getattr(getattr(resp, "fp", None), "raw", None), "_sock", None)
    parts = []
    while True:
        left = _time_left(limit, deadline)
        if sock is not None and sock.fileno() != -1:  # 內文讀完時 http.client 會先關閉 socket
            sock.settimeout(left)
        part = resp.read1(65536)
        if not part:
            return b"".join(parts)
        parts.append(part)


class Fetcher:
    """HTTP 取 JSON。回傳 (data, 耗時秒)。port 自 probe_gate1.Fetcher。"""

    def __init__(self, timeout: int = 30, warm_timeout: int | None = None,
                 warm_retries: int = 1, sleeper: Callable[[float], None] = time.sleep):
        self.timeout = timeout
        self.warm_timeout = min(timeout, WARM_TIMEOUT) if warm_timeout is None else warm_timeout
        self.warm_retries = min(max(warm_retries, 0), 1)  # 規則 5：重試 ≤ 1 次
        self._sleep = sleeper
        self.last_warm_error: str | None = None
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def _get(self, url: str, referer: str | None = None, timeout: float | None = None,
             deadline: float | None = None):
        """timeout 是「每次等待資料」的上限；deadline（time.monotonic 時刻）是整個請求的上限。"""
        headers = {"User-Agent": UA, "Accept": "application/json, text/plain, */*",
                   "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8"}
        if referer:
            headers["Referer"] = referer
        req = urllib.request.Request(url, headers=headers)
        limit = self.timeout if timeout is None else timeout
        t0 = time.monotonic()
        try:
            if deadline is None:
                with self.opener.open(req, timeout=limit) as resp:
                    body = resp.read()
            else:
                with self.opener.open(req, timeout=_time_left(limit, deadline)) as resp:
                    body = _read_until(resp, limit, deadline)
        except urllib.error.HTTPError as e:
            raise HttpError(e.code, str(e.reason))
        except Exception as e:  # timeout, DNS, TLS, reset
            raise HttpError(0, f"{type(e).__name__}: {e}")
        return body, time.monotonic() - t0

    def warm(self) -> bool:
        """先逛首頁拿 cookie：專用短逾時、失敗重試 1 次；403/429 立即拋 MisBlocked。"""
        self.last_warm_error = None
        for attempt in range(self.warm_retries + 1):
            try:
                self._get(MIS_HOME, timeout=self.warm_timeout)
                self.last_warm_error = None
                return True
            except HttpError as e:
                if e.status in (403, 429):
                    raise MisBlocked(e.status) from e
                self.last_warm_error = str(e)
                if attempt < self.warm_retries:
                    self._sleep(WARM_PAUSE)
        return False

    def get_json(self, url: str, referer: str | None = None, deadline: float | None = None):
        body, secs = self._get(url, referer, deadline=deadline)
        text = body.decode("utf-8", errors="replace").strip()
        try:
            return json.loads(text), secs
        except json.JSONDecodeError:
            raise HttpError(0, f"non-JSON response ({text[:80]!r})")


class MisAdapter:
    """觀察清單快照擷取（唯一盤中來源，CLAUDE.md 規則 2）。"""

    name = "mis"

    def __init__(self, fetcher: Fetcher | None = None, batch: int = 40, pause: float = 1.0,
                 retries: int = 1, timeout: int = 30, sleeper: Callable[[float], None] = time.sleep,
                 budget: float | None = None, clock: Callable[[], float] = time.monotonic):
        """budget：從 warm()（或第一次抓取）起算的單輪總秒數上限；None 不限。"""
        self.fetcher = fetcher or Fetcher(timeout=timeout, sleeper=sleeper)
        self.batch = batch
        self.pause = pause
        self.retries = retries
        self._sleep = sleeper
        self.budget = budget
        self._clock = clock
        self._deadline: float | None = None

    def _start_budget(self) -> None:
        if self.budget is not None and self._deadline is None:
            self._deadline = self._clock() + self.budget

    def _out_of_time(self) -> bool:
        return self._deadline is not None and self._deadline - self._clock() < MIN_ATTEMPT_SECS

    def warm(self) -> bool:
        self._start_budget()
        return self.fetcher.warm()

    def _mis_batch(self, channel_part: list[str]):
        url = MIS_API + "?" + urllib.parse.urlencode(
            {"ex_ch": "|".join(channel_part), "json": "1", "delay": "0",
             "_": str(int(time.time() * 1000))}, safe="|")
        data, secs = self.fetcher.get_json(url, referer=MIS_HOME, deadline=self._deadline)
        return (data.get("msgArray") or [], secs, data.get("rtcode"))

    def _retry_wait(self, failed_at: float) -> float:
        """距離該批失敗滿 RETRY_COOLDOWN 秒才重試；時間不夠時縮短，留 RETRY_RESERVE 秒給重試。"""
        now = self._clock()
        wait = failed_at + RETRY_COOLDOWN - now
        if self._deadline is not None:
            wait = min(wait, self._deadline - now - RETRY_RESERVE)
        return max(wait, self.pause)

    def fetch_channels(self, channels: list[str]) -> tuple[list[dict], list[dict]]:
        """逐批抓取。回傳 (msgArray 原始項目, 每次嘗試的 meta；batch 為批次序號)。

        403/429 → MisBlocked（本輪停止）；其他錯誤先跳過，**全部批次抓完後**再重試
        （最多 retries 次）：來源常是一陣一陣地卡住或斷線，立刻重試會落在同一波故障裡。
        單輪時間用完 → 不再發請求，剩餘批次記為失敗（skipped），該輪判 partial、
        未取得的標的沿用上一筆標「延遲」（規則 3）。
        """
        self._start_budget()
        items: list[dict] = []
        meta: list[dict] = []
        todo = [(bi, part, None) for bi, part in enumerate(chunks(channels, self.batch), start=1)]
        for attempt in range(1, self.retries + 2):
            failed = []
            for bi, part, failed_at in todo:
                base = {"batch": bi, "size": len(part), "attempt": attempt}
                if failed_at is not None and not self._out_of_time():
                    self._sleep(self._retry_wait(failed_at))
                if self._out_of_time():
                    meta.append({**base, "secs": None, "got": 0, "rtcode": None,
                                 "status": 0, "skipped": True,
                                 "error": f"超過單輪時間上限 {self.budget:g} 秒，未發出請求"})
                    continue
                try:
                    got, secs, rtcode = self._mis_batch(part)
                    meta.append({**base, "secs": round(secs, 3), "got": len(got),
                                 "rtcode": rtcode, "status": 200})
                    items.extend(got)
                except HttpError as e:
                    if e.status in (403, 429):
                        raise MisBlocked(e.status) from e
                    meta.append({**base, "secs": None, "got": 0, "rtcode": None,
                                 "status": e.status, "error": str(e)})
                    failed.append((bi, part, self._clock()))
                if attempt == 1 and not self._out_of_time():
                    self._sleep(self.pause)
            todo = failed
        return items, meta

    def resolve_markets(self, codes: list[str]) -> tuple[dict[str, str], list[str], list[dict]]:
        """新代號的上市/上櫃解析（§4.1）：tse_、otc_ 都問一次，以回應 ex 為準。

        回傳 ({code: 'tse'|'otc'}, 查無代號, 錯誤清單)。
        """
        channels = [f"{ex}_{c}.tw" for c in codes for ex in ("tse", "otc")]
        found: dict[str, str] = {}
        errors: list[dict] = []
        failed = set()
        for part in chunks(channels, self.batch):
            try:
                items, meta = self.fetch_channels(list(part))
                if meta and meta[-1].get("error"):
                    # 抓取失敗不等於查無代號：下一輪再問，不可當成 tse 存起來
                    errors.append({"step": "resolve", "status": meta[-1]["status"],
                                   "error": meta[-1]["error"]})
                    failed.update(ch.split("_", 1)[1].split(".")[0] for ch in part)
                for m in items:
                    if m.get("c") and m.get("ex") in ("tse", "otc"):
                        found[m["c"]] = m["ex"]
            except MisBlocked as e:
                errors.append({"step": "resolve", "status": e.status, "error": str(e)})
                failed.update(ch.split("_", 1)[1].split(".")[0] for ch in part)
            except HttpError as e:
                errors.append({"step": "resolve", "status": e.status, "error": str(e)})
                failed.update(ch.split("_", 1)[1].split(".")[0] for ch in part)
        unresolved = [c for c in codes if c not in found and c not in failed]
        return found, unresolved, errors
