#!/usr/bin/env python3
"""NexTick 關卡 1 實測：從雲端主機盤中抓得到免費台股資料嗎？

只用 Python 標準函式庫（Cloud Shell、Cloud Run Job、本機都能直接跑）。

一輪實測做四件事：
  1. 解析觀察清單每檔是上市(tse)還是上櫃(otc)——兩種前綴都問一次證交所基本市況網站
  2. 以批次方式向證交所基本市況網站（MIS getStockInfo）抓快照，量測耗時、成功率、資料新鮮度
  3. MIS 沒拿到價格的標的，改問 Yahoo 股價圖表介面（備援），量測延遲
  4. 檢查盤後來源（證交所 OpenAPI、櫃買 OpenAPI）是否連得到

輸出：
  - 終端機摘要（中文）＋ 關卡判定 PASS / WARN / FAIL
  - gate1_reports/report_<時間>.json（完整明細，可貼回給 Claude 或開發 Agent）
  - 一行 `GATE1_REPORT {...}` 的 JSON，方便在 Cloud Logging 搜尋

用法：
  python3 probe_gate1.py                       # 跑一輪
  python3 probe_gate1.py --rounds 3 --interval 30   # 每 30 分鐘一輪，共 3 輪
  python3 probe_gate1.py --mock                # 不連網，用模擬資料檢查腳本本身
"""
import argparse
import datetime as dt
import http.cookiejar
import json
import os
import random
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

TPE = dt.timezone(dt.timedelta(hours=8))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"

MIS_HOME = "https://mis.twse.com.tw/stock/index.jsp"
MIS_API = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp"
YAHOO_HOSTS = ("query1", "query2")
EOD_CHECKS = {
    "twse_openapi_STOCK_DAY_ALL": "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL",
    "tpex_openapi_mainboard_quotes": "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes",
}

# SA 文件「觀察清單與產業題材」15 個題材（代號待本實測核對）
WATCHLIST = {
    "高股息ETF": ["0056", "00878", "00919", "00713", "00918"],
    "防禦金融": ["2886", "2892", "5880", "2880", "2884", "2891", "2882", "2881"],
    "電信": ["2412", "3045", "4904"],
    "光通訊CPO": ["2330", "3081", "3363", "3163", "4979", "3450", "4977", "6451", "2345", "3380"],
    "量子運算": ["2317", "2382", "2312", "2324", "2356", "6829"],
    "資安網通": ["7765", "6690", "7823", "3029", "6112", "6214", "3704", "6590"],
    "機器人": ["2049", "4576", "2233", "3019", "2464", "4585", "2308", "1504"],
    "無人機": ["8033", "3718", "2634", "2645", "2630", "7402", "4916", "7642"],
    "晶片": ["2330", "2454", "2303", "3034", "2379", "3661", "3443", "5269"],
    "封裝測試": ["3711", "6239", "2449", "3374", "6147", "3131", "6187", "3583"],
    "能源重電": ["1519", "1513", "1503", "1514", "1605"],
    "生技新藥": ["6446", "6919", "6712", "4142", "4174", "4743"],
    "藥廠CDMO": ["1795", "6472", "6589", "4726", "1789", "4123"],
    "生活消費": ["1216", "2912", "1227", "5904", "2727", "9904", "1476"],
    "科技品牌": ["2357", "2353", "2376", "2377", "2382", "3231", "6669"],
}


def all_codes():
    seen, out = set(), []
    for codes in WATCHLIST.values():
        for c in codes:
            if c not in seen:
                seen.add(c)
                out.append(c)
    return out


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
class HttpError(Exception):
    def __init__(self, status, msg):
        super().__init__(f"{status} {msg}")
        self.status = status


class Fetcher:
    """真的連網。每次請求回傳 (data, 耗時秒)。"""

    def __init__(self, timeout=15):
        self.timeout = timeout
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def _get(self, url, referer=None):
        headers = {"User-Agent": UA, "Accept": "application/json, text/plain, */*",
                   "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8"}
        if referer:
            headers["Referer"] = referer
        req = urllib.request.Request(url, headers=headers)
        t0 = time.monotonic()
        try:
            with self.opener.open(req, timeout=self.timeout) as resp:
                body = resp.read()
                status = resp.status
        except urllib.error.HTTPError as e:
            raise HttpError(e.code, e.reason)
        except Exception as e:  # timeout, DNS, TLS, reset
            raise HttpError(0, f"{type(e).__name__}: {e}")
        return status, body, time.monotonic() - t0

    def warm_mis(self):
        try:
            self._get(MIS_HOME)
        except HttpError:
            pass  # cookie 不是必要條件，失敗照樣往下

    def get_json(self, url, referer=None):
        status, body, secs = self._get(url, referer)
        text = body.decode("utf-8", errors="replace").strip()
        try:
            return json.loads(text), secs
        except json.JSONDecodeError:
            raise HttpError(status, f"non-JSON response ({text[:80]!r})")


class MockFetcher(Fetcher):
    """不連網的模擬來源，用來驗證腳本本身。

    模擬情境：上市/上櫃混合、幾檔查無代號（興櫃或代號錯誤）、
    幾檔 MIS 回 '-' 沒有成交價（觸發 Yahoo 備援）、偶發一批逾時。
    """

    OTC = {"3081", "3363", "3163", "4979", "6690", "7765", "8033", "2233", "4576", "3131",
           "6187", "3583", "6446", "6919", "4743", "4174", "6589", "4726", "5904",
           "3374", "6147", "3718", "7402", "7642", "4123", "1795", "6472", "6712", "4142",
           "6669", "3661", "5269", "3443", "4977"}
    UNKNOWN = {"4585", "7823", "6829"}
    NO_TRADE = {"6590", "1789"}

    def __init__(self, fail_on_mis_call=8, now=None, yahoo_blocked=False):
        super().__init__()
        self.mis_calls = 0
        self.fail_on_mis_call = fail_on_mis_call  # 第幾次 MIS 請求模擬逾時（預設落在快照輪）
        self.now = now or dt.datetime.now(TPE)
        self.yahoo_blocked = yahoo_blocked

    def warm_mis(self):
        pass

    def get_json(self, url, referer=None):
        secs = random.uniform(0.15, 0.6)
        q = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(q.query)
        if q.netloc == "mis.twse.com.tw":
            self.mis_calls += 1
            if self.mis_calls == self.fail_on_mis_call:
                raise HttpError(0, "TimeoutError: mock timeout")
            msgs = []
            for ch in params["ex_ch"][0].split("|"):
                ex, rest = ch.split("_", 1)
                code = rest.split(".")[0]
                if code in self.UNKNOWN:
                    continue
                want = "otc" if code in self.OTC else "tse"
                if ex != want:
                    continue
                ts = self.now - dt.timedelta(seconds=random.randint(5, 90))
                last = "-" if code in self.NO_TRADE else f"{random.uniform(20, 900):.2f}"
                msgs.append({"c": code, "n": f"模擬{code}", "ex": ex, "z": last,
                             "y": "100.00", "v": str(random.randint(100, 50000)),
                             "b": "-" if code in self.NO_TRADE else "99.50_99.40_99.30_99.20_99.10_",
                             "a": "-" if code in self.NO_TRADE else "100.50_100.60_100.70_100.80_100.90_",
                             "t": ts.strftime("%H:%M:%S"), "d": ts.strftime("%Y%m%d"),
                             "tlong": str(int(ts.timestamp() * 1000))})
            return {"msgArray": msgs, "rtcode": "0000", "rtmessage": "OK"}, secs
        if "finance.yahoo.com" in q.netloc:
            if self.yahoo_blocked:
                raise HttpError(429, "Too Many Requests")
            sym = q.path.rsplit("/", 1)[-1]
            ts = self.now - dt.timedelta(minutes=random.randint(15, 25))
            return {"chart": {"result": [{"meta": {
                "symbol": sym, "regularMarketPrice": 101.5, "chartPreviousClose": 100.0,
                "regularMarketTime": int(ts.timestamp()), "currency": "TWD"}}], "error": None}}, secs
        if "openapi" in q.path or "openapi" in q.netloc:
            if "tpex" in q.netloc:
                return [{"SecuritiesCompanyCode": c} for c in sorted(self.OTC)], secs
            return [{"Code": c} for c in ("2330", "2317", "4585")], secs
        raise HttpError(404, "mock: unknown url")


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------
def _num(s):
    if s is None:
        return None
    s = str(s).strip().rstrip("_")
    if not s or s == "-":
        return None
    try:
        return float(s.split("_")[0].replace(",", ""))
    except ValueError:
        return None


def parse_mis_item(m, now, allow_prev_close=False):
    """把 MIS 的一筆 msgArray 轉成統一快照格式。

    盤前／收盤後還沒有今天的成交與委託時，allow_prev_close=True 會以昨收價代替，
    並以 price_kind='prev_close' 標明（盤中一律不這樣做）。
    """
    last = _num(m.get("z"))
    price_kind = "last"
    if last is None:
        last = _num(m.get("pz"))
        price_kind = "prev_trade" if last is not None else price_kind
    if last is None:
        bid, ask = _num(m.get("b")), _num(m.get("a"))
        if bid is not None and ask is not None:
            last, price_kind = round((bid + ask) / 2, 4), "mid_quote"
        elif bid is not None or ask is not None:
            last, price_kind = (bid if bid is not None else ask), "one_side_quote"
    prev = _num(m.get("y"))
    if last is None and allow_prev_close and prev is not None:
        last, price_kind = prev, "prev_close"
    ts = None
    if m.get("tlong"):
        try:
            ts = dt.datetime.fromtimestamp(int(m["tlong"]) / 1000, TPE)
        except (ValueError, OverflowError):
            ts = None
    if ts is None and m.get("d") and m.get("t"):
        try:
            ts = dt.datetime.strptime(m["d"] + m["t"], "%Y%m%d%H:%M:%S").replace(tzinfo=TPE)
        except ValueError:
            ts = None
    return {
        "code": m.get("c"), "name": m.get("n"), "ex": m.get("ex"),
        "price": last, "price_kind": price_kind if last is not None else None,
        "prev_close": prev,
        "change_pct": round((last - prev) / prev * 100, 2) if last is not None and prev else None,
        "cum_volume_lots": _num(m.get("v")),
        "data_time": ts.isoformat() if ts else None,
        "age_sec": round((now - ts).total_seconds()) if ts else None,
        "source": "mis",
    }


def parse_yahoo(payload, code, now):
    res = (payload.get("chart") or {}).get("result") or []
    if not res:
        return None
    meta = res[0].get("meta") or {}
    price = meta.get("regularMarketPrice")
    if price is None:
        return None
    prev = meta.get("chartPreviousClose") or meta.get("previousClose")
    ts = dt.datetime.fromtimestamp(meta["regularMarketTime"], TPE) if meta.get("regularMarketTime") else None
    return {
        "code": code, "name": None, "ex": None, "price": float(price), "price_kind": "yahoo",
        "prev_close": prev,
        "change_pct": round((price - prev) / prev * 100, 2) if prev else None,
        "cum_volume_lots": None,
        "data_time": ts.isoformat() if ts else None,
        "age_sec": round((now - ts).total_seconds()) if ts else None,
        "source": "yahoo",
    }


# ---------------------------------------------------------------------------
# 實測步驟
# ---------------------------------------------------------------------------
def chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def mis_batch(fetcher, channels):
    url = MIS_API + "?" + urllib.parse.urlencode(
        {"ex_ch": "|".join(channels), "json": "1", "delay": "0",
         "_": str(int(time.time() * 1000))}, safe="|")
    data, secs = fetcher.get_json(url, referer=MIS_HOME)
    return data.get("msgArray") or [], secs, data.get("rtcode")


def resolve_exchanges(fetcher, codes, batch, pause, retries, log):
    """兩種前綴都問。

    回傳 ({code: 'tse'|'otc'}, 查無的代號, 因請求失敗而沒問到的代號, 錯誤)。
    「查無」= 請求成功但兩種前綴都沒有資料（多半是興櫃或代號錯誤）；
    請求失敗的那批另外列出，不混進「查無」。
    """
    channels = [f"{ex}_{c}.tw" for c in codes for ex in ("tse", "otc")]
    found, errors, failed_codes = {}, [], set()
    for part in chunks(channels, batch):
        attempt, ok = 0, False
        while attempt <= retries and not ok:
            attempt += 1
            try:
                items, _, _ = mis_batch(fetcher, part)
                for m in items:
                    if m.get("c") and m.get("ex") in ("tse", "otc"):
                        found[m["c"]] = m["ex"]
                ok = True
            except HttpError as e:
                errors.append({"step": "resolve", "status": e.status, "error": str(e), "attempt": attempt})
                log(f"  解析市場別時一批失敗（第 {attempt} 次）：{e}")
                time.sleep(pause * 2)
        if not ok:
            failed_codes.update(ch.split("_", 1)[1].split(".")[0] for ch in part)
        time.sleep(pause)
    not_asked = [c for c in codes if c not in found and c in failed_codes]
    unresolved = [c for c in codes if c not in found and c not in failed_codes]
    return found, unresolved, not_asked, errors


def run_round(fetcher, exmap, batch, pause, retries, log, yahoo_trip=3):
    now = dt.datetime.now(TPE)
    market_open = in_market_hours(now)
    channels = [f"{ex}_{c}.tw" for c, ex in exmap.items()]
    snaps, batches, errors = {}, [], []
    t_round = time.monotonic()
    for part in chunks(channels, batch):
        attempt, ok = 0, False
        while attempt <= retries and not ok:
            attempt += 1
            try:
                items, secs, rtcode = mis_batch(fetcher, part)
                batches.append({"size": len(part), "secs": round(secs, 3), "attempt": attempt,
                                "got": len(items), "rtcode": rtcode})
                for m in items:
                    s = parse_mis_item(m, now, allow_prev_close=not market_open)
                    if s["code"]:
                        snaps[s["code"]] = s
                ok = True
            except HttpError as e:
                errors.append({"step": "mis", "source": "mis", "status": e.status, "error": str(e),
                               "attempt": attempt})
                log(f"  MIS 批次失敗（第 {attempt} 次）：{e}")
                time.sleep(pause * 2)
        time.sleep(pause)
    mis_secs = time.monotonic() - t_round

    # Yahoo 備援：MIS 沒拿到價格的
    missing = [c for c in exmap if snaps.get(c, {}).get("price") is None]
    yahoo = {"needed": len(missing), "tried": 0, "ok": 0, "blocked": 0, "secs": [],
             "circuit_open": False}
    consecutive_blocked = 0
    for code in missing:
        if consecutive_blocked >= yahoo_trip:
            yahoo["circuit_open"] = True  # 連續被擋就停，不要繼續打擾來源
            break
        yahoo["tried"] += 1
        suffix = ".TWO" if exmap[code] == "otc" else ".TW"
        got = None
        for host in YAHOO_HOSTS:
            url = f"https://{host}.finance.yahoo.com/v8/finance/chart/{code}{suffix}?interval=30m&range=1d"
            try:
                payload, secs = fetcher.get_json(url)
                yahoo["secs"].append(round(secs, 3))
                got = parse_yahoo(payload, code, now)
                if got:
                    break
            except HttpError as e:
                errors.append({"step": "yahoo", "source": "yahoo", "code": code, "status": e.status,
                               "error": str(e)})
                if e.status in (403, 429):
                    yahoo["blocked"] += 1
                    consecutive_blocked += 1
                    break  # 同一檔不必再換 host 重打
            else:
                consecutive_blocked = 0
        if got:
            yahoo["ok"] += 1
            prev = snaps.get(code, {})
            got["name"], got["ex"] = prev.get("name"), exmap[code]
            snaps[code] = got
        time.sleep(pause / 2)

    if yahoo["circuit_open"]:
        log(f"  Yahoo 連續 {yahoo_trip} 次被擋，停止備援（還有 {len(missing) - yahoo['tried']} 檔未嘗試）")
    return {
        "started_at": now.isoformat(),
        "market_open": market_open,
        "wall_secs": round(time.monotonic() - t_round, 2),
        "mis_secs": round(mis_secs, 2),
        "batches": batches,
        "yahoo": yahoo,
        "snapshots": [snaps[c] for c in exmap if c in snaps],
        "missing_after_fallback": [c for c in exmap if snaps.get(c, {}).get("price") is None],
        "errors": errors,
    }


EOD_CODE_FIELDS = ("Code", "SecuritiesCompanyCode", "證券代號", "股票代號")


def check_eod(fetcher, log):
    """回傳 (摘要, {來源名稱: 代號集合})。"""
    out, codes = {}, {}
    for name, url in EOD_CHECKS.items():
        try:
            data, secs = fetcher.get_json(url)
            rows = data if isinstance(data, list) else []
            found = set()
            for r in rows:
                if isinstance(r, dict):
                    for f in EOD_CODE_FIELDS:
                        if r.get(f):
                            found.add(str(r[f]).strip())
                            break
            codes[name] = found
            out[name] = {"ok": True, "rows": len(rows), "codes": len(found), "secs": round(secs, 2)}
        except HttpError as e:
            out[name] = {"ok": False, "status": e.status, "error": str(e)}
            log(f"  盤後來源 {name} 失敗：{e}")
    return out, codes


def lookup_unresolved(unresolved, eod_codes):
    out = {}
    for c in unresolved:
        hits = [n for n, cs in eod_codes.items() if c in cs]
        out[c] = hits or ["兩份盤後清單都沒有：可能是興櫃、已下市或代號錯誤"]
    return out


def in_market_hours(t):
    return t.weekday() < 5 and dt.time(9, 0) <= t.time() <= dt.time(13, 30)


def judge(rnd, n_resolved, market_open, thresholds):
    snaps = rnd["snapshots"]
    mis_ok = sum(1 for s in snaps if s["source"] == "mis" and s["price"] is not None)
    total_ok = sum(1 for s in snaps if s["price"] is not None)
    ages = [s["age_sec"] for s in snaps if s["source"] == "mis" and s["age_sec"] is not None]
    secs = [b["secs"] for b in rnd["batches"]]
    mis_blocked = [e for e in rnd["errors"]
                   if e.get("status") in (403, 429) and e.get("source", e.get("step")) in ("mis", "resolve")]
    yahoo_blocked = [e for e in rnd["errors"]
                     if e.get("status") in (403, 429) and e.get("source", e.get("step")) == "yahoo"]
    kinds = {}
    for s in snaps:
        if s["price"] is not None:
            k = s.get("price_kind") or s.get("source")
            kinds[k] = kinds.get(k, 0) + 1
    m = {
        "resolved": n_resolved,
        "mis_coverage": round(mis_ok / n_resolved, 3) if n_resolved else 0.0,
        "total_coverage": round(total_ok / n_resolved, 3) if n_resolved else 0.0,
        "wall_secs": rnd["wall_secs"],
        "batch_p50_secs": round(statistics.median(secs), 2) if secs else None,
        "batch_max_secs": round(max(secs), 2) if secs else None,
        "mis_age_p50_sec": round(statistics.median(ages)) if ages else None,
        "yahoo_used": rnd["yahoo"]["ok"],
        "price_kinds": kinds,
        "mis_blocked": len(mis_blocked),
        "yahoo_blocked": len(yahoo_blocked),
        "error_count": len(rnd["errors"]),
    }
    fails, warns = [], []
    if n_resolved == 0:
        fails.append("一檔都解析不到：MIS 很可能整個被擋")
    if mis_blocked:
        fails.append(f"證交所 MIS 回 {len(mis_blocked)} 次 403/429（主來源被封鎖或限流）")
    if yahoo_blocked:
        warns.append(f"Yahoo 回 {len(yahoo_blocked)} 次 403/429：從這台主機無法當備援")
    if m["mis_coverage"] < thresholds["mis_cov"]:
        (fails if m["mis_coverage"] < 0.5 else warns).append(
            f"MIS 覆蓋率 {m['mis_coverage']:.0%} < {thresholds['mis_cov']:.0%}")
    if m["total_coverage"] < thresholds["total_cov"]:
        fails.append(f"含備援覆蓋率 {m['total_coverage']:.0%} < {thresholds['total_cov']:.0%}")
    if m["wall_secs"] > thresholds["wall"]:
        fails.append(f"一輪耗時 {m['wall_secs']} 秒 > {thresholds['wall']} 秒")
    if market_open and m["mis_age_p50_sec"] is not None and m["mis_age_p50_sec"] > thresholds["age"]:
        warns.append(f"盤中資料中位數落後 {m['mis_age_p50_sec']} 秒 > {thresholds['age']} 秒")
    if not market_open:
        warns.append("非盤中時段：連線與解析已驗證，但盤中節流與新鮮度需在 09:00–13:30 再跑一次")
    verdict = "FAIL" if fails else ("WARN" if warns else "PASS")
    return verdict, m, fails, warns


def environment():
    return {
        "host_hint": ("cloud_run_job" if os.environ.get("CLOUD_RUN_JOB") else
                      "cloud_shell" if os.environ.get("CLOUD_SHELL") else
                      "github_actions" if os.environ.get("GITHUB_ACTIONS") else "other"),
        "cloud_run_region": os.environ.get("CLOUD_RUN_REGION") or os.environ.get("GOOGLE_CLOUD_REGION"),
        "python": sys.version.split()[0],
    }


def main(argv=None, mock_options=None):
    ap = argparse.ArgumentParser(description="NexTick 關卡 1：雲端盤中免費資料實測")
    ap.add_argument("--rounds", type=int, default=1, help="輪數（預設 1）")
    ap.add_argument("--interval", type=float, default=30, help="每輪間隔分鐘（預設 30）")
    ap.add_argument("--batch", type=int, default=40, help="每次 MIS 請求的標的數（預設 40）")
    ap.add_argument("--pause", type=float, default=1.0, help="請求間隔秒數（預設 1.0，避免打擾來源）")
    ap.add_argument("--retries", type=int, default=1, help="MIS 批次失敗重試次數")
    ap.add_argument("--out", default="gate1_reports", help="報告輸出資料夾")
    ap.add_argument("--mock", action="store_true", help="不連網，用模擬資料驗證腳本")
    args = ap.parse_args(argv)

    log = print
    fetcher = (MockFetcher(**(mock_options or {})) if args.mock else Fetcher())
    thresholds = {"mis_cov": 0.90, "total_cov": 0.95, "wall": 120, "age": 300}
    codes = all_codes()
    started = dt.datetime.now(TPE)
    log(f"NexTick 關卡 1 實測　{started:%Y-%m-%d %H:%M} 台北　標的 {len(codes)} 檔　"
        f"{'（模擬模式）' if args.mock else ''}")

    fetcher.warm_mis()
    log("步驟 1/4　解析上市／上櫃…")
    exmap, unresolved, not_asked, resolve_errors = resolve_exchanges(
        fetcher, codes, args.batch, args.pause, args.retries, log)
    log(f"  解析到 {len(exmap)} 檔（上市 {sum(v == 'tse' for v in exmap.values())}、"
        f"上櫃 {sum(v == 'otc' for v in exmap.values())}），查無 {len(unresolved)} 檔："
        f"{', '.join(unresolved) or '無'}")
    if not_asked:
        log(f"  ✗ 因請求失敗沒問到 {len(not_asked)} 檔：{', '.join(not_asked)}")

    log("步驟 2/4　檢查盤後來源…")
    eod, eod_codes = check_eod(fetcher, log)
    for k, v in eod.items():
        log(f"  {k}: {'OK' if v['ok'] else 'FAIL'} {v.get('rows', '')}")
    unresolved_lookup = lookup_unresolved(unresolved, eod_codes)
    for c, where in unresolved_lookup.items():
        log(f"  查無代號 {c}：{'、'.join(where)}")

    rounds, worst = [], "PASS"
    order = {"PASS": 0, "WARN": 1, "FAIL": 2}
    for i in range(args.rounds):
        if i:
            log(f"等待 {args.interval:g} 分鐘後進行下一輪…")
            time.sleep(args.interval * 60)
        log(f"步驟 3/4　第 {i + 1}/{args.rounds} 輪快照…")
        rnd = run_round(fetcher, exmap, args.batch, args.pause, args.retries, log)
        market_open = rnd["market_open"]
        verdict, metrics, fails, warns = judge(rnd, len(exmap), market_open, thresholds)
        rnd.update({"verdict": verdict, "metrics": metrics,
                    "fails": fails, "warns": warns})
        rounds.append(rnd)
        worst = max(worst, verdict, key=order.get)
        log(f"  判定 {verdict}　MIS 覆蓋 {metrics['mis_coverage']:.0%}　含備援 "
            f"{metrics['total_coverage']:.0%}　耗時 {metrics['wall_secs']} 秒　"
            f"批次中位 {metrics['batch_p50_secs']} 秒　資料落後中位 {metrics['mis_age_p50_sec']} 秒　"
            f"Yahoo 補 {metrics['yahoo_used']} 檔　價格類型 {metrics['price_kinds']}")
        for f in fails:
            log(f"  ✗ {f}")
        for w in warns:
            log(f"  ! {w}")

    if not_asked:
        worst = "FAIL"
    elif resolve_errors and worst == "PASS":
        worst = "WARN"
    report = {
        "probe": "nextick-gate1", "version": 2, "started_at": started.isoformat(),
        "mock": args.mock, "environment": environment(),
        "settings": {"batch": args.batch, "pause": args.pause, "retries": args.retries,
                     "thresholds": thresholds},
        "watchlist_size": len(codes), "exchange_map": exmap, "unresolved_codes": unresolved,
        "not_asked_due_to_errors": not_asked, "unresolved_lookup": unresolved_lookup,
        "resolve_errors": resolve_errors, "eod_sources": eod,
        "rounds": rounds, "overall_verdict": worst,
    }
    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, f"report_{started:%Y%m%d_%H%M}{'_mock' if args.mock else ''}.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    summary = {k: report[k] for k in ("started_at", "mock", "environment", "overall_verdict",
                                      "unresolved_codes", "unresolved_lookup", "not_asked_due_to_errors",
                                      "eod_sources")}
    summary["rounds"] = [{k: r[k] for k in ("started_at", "market_open", "verdict", "metrics",
                                            "fails", "warns")} for r in rounds]
    log("步驟 4/4　輸出報告")
    log(f"  完整報告：{path}")
    log("GATE1_REPORT " + json.dumps(summary, ensure_ascii=False))
    log(f"整體判定：{worst}")
    return 0 if worst != "FAIL" else 1


if __name__ == "__main__":
    sys.exit(main())
