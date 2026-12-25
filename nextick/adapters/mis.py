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
MIS_HOME = "https://mis.twse.com.tw/stock/index.jsp"
MIS_API = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp"
WARM_TIMEOUT = 12  # 首頁拿 cookie 專用短逾時，避免拖掉整輪 45s（§10 地雷 11）
WARM_PAUSE = 1.0   # 規則 5：重試間隔 ≥ 1 秒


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

    def _get(self, url: str, referer: str | None = None, timeout: int | None = None):
        headers = {"User-Agent": UA, "Accept": "application/json, text/plain, */*",
                   "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8"}
        if referer:
            headers["Referer"] = referer
        req = urllib.request.Request(url, headers=headers)
        t0 = time.monotonic()
        try:
            with self.opener.open(req, timeout=self.timeout if timeout is None else timeout) as resp:
                body = resp.read()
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

    def get_json(self, url: str, referer: str | None = None):
        body, secs = self._get(url, referer)
        text = body.decode("utf-8", errors="replace").strip()
        try:
            return json.loads(text), secs
        except json.JSONDecodeError:
            raise HttpError(0, f"non-JSON response ({text[:80]!r})")


class MisAdapter:
    """觀察清單快照擷取（唯一盤中來源，CLAUDE.md 規則 2）。"""

    name = "mis"

    def __init__(self, fetcher: Fetcher | None = None, batch: int = 40, pause: float = 1.0,
                 retries: int = 1, timeout: int = 30, sleeper: Callable[[float], None] = time.sleep):
        self.fetcher = fetcher or Fetcher(timeout=timeout, sleeper=sleeper)
        self.batch = batch
        self.pause = pause
        self.retries = retries
        self._sleep = sleeper

    def warm(self) -> bool:
        return self.fetcher.warm()

    def _mis_batch(self, channel_part: list[str]):
        url = MIS_API + "?" + urllib.parse.urlencode(
            {"ex_ch": "|".join(channel_part), "json": "1", "delay": "0",
             "_": str(int(time.time() * 1000))}, safe="|")
        data, secs = self.fetcher.get_json(url, referer=MIS_HOME)
        return (data.get("msgArray") or [], secs, data.get("rtcode"))

    def fetch_channels(self, channels: list[str]) -> tuple[list[dict], list[dict]]:
        """逐批抓取。回傳 (msgArray 原始項目, 每批 meta)。

        403/429 → MisBlocked（本輪停止）；其他錯誤重試 retries 次後放棄該批。
        """
        items: list[dict] = []
        meta: list[dict] = []
        for part in chunks(channels, self.batch):
            attempt = 0
            while True:
                attempt += 1
                try:
                    got, secs, rtcode = self._mis_batch(part)
                    meta.append({"size": len(part), "secs": round(secs, 3), "got": len(got),
                                 "rtcode": rtcode, "attempt": attempt, "status": 200})
                    items.extend(got)
                    break
                except HttpError as e:
                    if e.status in (403, 429):
                        raise MisBlocked(e.status) from e
                    meta.append({"size": len(part), "secs": None, "got": 0, "rtcode": None,
                                 "attempt": attempt, "status": e.status, "error": str(e)})
                    if attempt > self.retries:
                        break
                    self._sleep(self.pause * 2)
            self._sleep(self.pause)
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
                items, _ = self.fetch_channels(list(part))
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
