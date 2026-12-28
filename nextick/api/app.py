"""FastAPI 服務（§5.5）：Cloud Run 上同時供應 /api/* 與前端靜態檔。

階段 1：/api/latest、/api/watchlist、/api/themes、/api/system/status、/api/health、/api/config。
階段 2：/api/securities/{code}/bars|indicators、/api/alerts/rules|events。
predictions／evaluation 屬階段 3。
"""
from __future__ import annotations

import datetime as dt
import json
import math
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import Body, Depends, FastAPI, HTTPException

from nextick import __version__
from nextick.api.auth import build_auth
from nextick.domain.alerts import EOD_KINDS, KIND_LABELS, SNAPSHOT_KINDS
from nextick.domain.evaluation import evaluate_predictions
from nextick.domain.freshness import late_notice
from nextick.domain.indicators import indicator_series
from nextick.vendor.task_schedule.backtest import backtest_summary
from nextick.domain.market import chips_panel, sectors_panel, taiex_panel, taiex_series
from nextick.settings import Settings, build_bars, build_market_store, build_repo
from nextick.util import TPE, date_str, now_tpe

ROOT = Path(__file__).resolve().parents[2]

# 需登入的端點一律用一般 def（FastAPI 放到執行緒池）：Firestore／GCS／Google 憑證都是
# 同步 I/O，寫成 async def 會佔住唯一執行個體的事件迴圈，期間其他請求全部等待。

BAR_READERS = 8  # 評估頁同時讀取的日 K 檔數（預設 HTTP 連線池為 10）
SEC_CACHE_TTL = 600.0  # 秒；名稱變動（少見）最遲 10 分鐘生效


class SecuritiesNameCache:
    """watchlist 名稱的 in-memory 快取（O1）：前端的 60 秒輪詢原本每次重讀
    securities 全集合（101 次文件讀取），頁面全天開著會超過 Firestore 免費額度。
    服務 max-instances=1，單一進程內快取即一致。查無任何名稱時不快取（下次重試）。
    """

    def __init__(self, repo, ttl: float = SEC_CACHE_TTL, clock=time.monotonic):
        self._repo = repo
        self._ttl = ttl
        self._clock = clock
        self._names: dict[str, str | None] | None = None
        self._at = 0.0
        self._lock = threading.Lock()   # 同時多個請求只重載一次

    def names(self, codes: list[str]) -> dict[str, str | None]:
        with self._lock:
            if self._names is None or self._clock() - self._at > self._ttl:
                securities = self._repo.load_securities()
                fresh = {c: (securities.get(c) or {}).get("name") for c in codes}
                if any(v is not None for v in fresh.values()):
                    self._names, self._at = fresh, self._clock()
                return fresh
            return self._names


class BarsHistoryCache:
    """全部代號的日 K 快取（FR-10 評估用）：評估請求原本每次重讀 101 個
    bars 物件（GCS/local），改 10 分鐘 TTL 重載一次。"""

    def __init__(self, bars_store, ttl: float = 600.0, clock=time.monotonic):
        self._bars = bars_store
        self._ttl = ttl
        self._clock = clock
        self._cache: dict[str, list[dict]] | None = None
        self._at = 0.0
        self._lock = threading.Lock()

    def all_bars(self, codes: list[str]) -> dict[str, list[dict]]:
        with self._lock:
            if self._cache is None or self._clock() - self._at > self._ttl:
                with ThreadPoolExecutor(max_workers=BAR_READERS) as pool:
                    self._cache = dict(zip(codes, pool.map(self._bars.load, codes)))
                self._at = self._clock()
            return self._cache


class SPAStaticFiles:
    """給 Starlette StaticFiles 加 SPA fallback（非 /api 路徑 404 → index.html）。"""

    def __new__(cls, **kwargs):
        from starlette.staticfiles import StaticFiles

        class _SPA(StaticFiles):
            async def get_response(self, path: str, scope):
                resp = await super().get_response(path, scope)
                if resp.status_code == 404 and not path.startswith(("api", "assets")):
                    return await super().get_response("index.html", scope)
                return resp

        return _SPA(**kwargs)


def _rule_value(raw) -> float:
    """警示門檻：nan／inf 無法存成合法 JSON，存進去會讓規則清單一直 500。"""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = math.nan
    if not math.isfinite(value):
        raise HTTPException(400, "value 須為數字")
    return value


def _load_watchlist(settings: Settings) -> dict:
    return json.loads(Path(settings.watchlist_path).read_text(encoding="utf-8"))


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    app = FastAPI(title="NexTick API", version=__version__)
    app.state.settings = settings
    app.state.repo = build_repo(settings)
    app.state.bars = build_bars(settings)
    app.state.market_store = build_market_store(settings)
    app.state.names_cache = SecuritiesNameCache(app.state.repo)
    app.state.bars_cache = BarsHistoryCache(app.state.bars)
    auth = build_auth(settings)

    @app.middleware("http")
    async def security_headers(request, call_next):
        """基本安全標頭（§5.6）：不做完整 CSP script-src——Google 登入（GSI）與
        Vite 產物需要 inline／跨源腳本，保守組合避免弄壞登入與圖表。"""
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        resp.headers["Content-Security-Policy"] = (
            "frame-ancestors 'none'; base-uri 'self'; object-src 'none'")
        return resp

    @app.get("/api/health")
    async def health():
        return {"ok": True, "version": __version__, "storage": settings.storage_mode}

    @app.get("/api/config")
    async def config():
        """公開端點：前端據此決定是否顯示 Google 登入（client ID 屬公開資訊）。"""
        return {"auth_mode": settings.auth_mode,
                "google_client_id": settings.google_client_id or None,
                "version": __version__}

    @app.get("/api/latest", dependencies=[Depends(auth)])
    def latest():
        doc = app.state.repo.get_latest()
        if doc is None:
            return {"empty": True, "reason": "尚無快照（等待盤中 Job 或休市）"}
        late = late_notice(now_tpe(), doc.get("generated_at"), lambda: app.state.repo.list_runs(20))
        return {**doc, "late": late}

    @app.get("/api/watchlist", dependencies=[Depends(auth)])
    def watchlist():
        config = _load_watchlist(settings)
        names = app.state.names_cache.names(config["unique_codes"])
        return {"version": config.get("version"), "categories": config["categories"],
                "themes": [{**t, "names": {c: names.get(c) for c in t["codes"]}}
                           for t in config["themes"]]}

    @app.get("/api/themes", dependencies=[Depends(auth)])
    def themes():
        doc = app.state.repo.get_latest() or {}
        return {"themes": doc.get("themes", []),
                "generated_at": doc.get("generated_at")}

    @app.get("/api/system/status", dependencies=[Depends(auth)])
    def system_status(runs: int = 20):
        """runs：清單筆數，夾在 1–50（O1：輪詢可帶 runs=1，完整清單留給系統分頁）。"""
        doc = app.state.repo.get_latest() or {}
        return {"now": now_tpe().isoformat(),
                "latest_generated_at": doc.get("generated_at"),
                "latest_date": doc.get("date"), "latest_slot": doc.get("slot"),
                "runs": app.state.repo.list_runs(max(1, min(runs, 50)))}

    # ---- 階段 2：個股（§5.5）----

    @app.get("/api/securities/{code}/bars", dependencies=[Depends(auth)])
    def securities_bars(code: str, interval: str = "1d", days: int = 60):
        """interval=1d：官方日 K（真實 OHLCV）；interval=30m：快照顯示價序列
        （MIS 無每 30 分真實 OHLC，以顯示價＋量差呈現，§5.6 個股頁）。"""
        if interval not in ("1d", "30m"):
            raise HTTPException(400, "interval 須為 1d 或 30m")
        if interval == "1d":
            return {"code": code, "interval": "1d",
                    "bars": app.state.bars.load(code, limit=max(1, min(days, 365)))}
        n_days = max(1, min(days, 10))
        today = now_tpe().date()
        points = []
        for back in range(n_days - 1, -1, -1):
            d = date_str(dt.datetime.combine(today - dt.timedelta(days=back), dt.time(), TPE))
            prev_vol = 0   # 累計量每天從 0 開始：第一筆即開盤至該時點的量
            for doc in app.state.repo.load_day_slots(d):
                q = (doc.get("quotes") or {}).get(code) or {}
                if q.get("price") is None:
                    continue
                # 延遲報價沿用上一筆（可能是前一天）的累計量，不能算進今天
                vol = None if q.get("price_kind") == "stale" else q.get("cum_volume_lots")
                points.append({
                    "t": f"{doc.get('date')}T{doc.get('slot')[:2]}:{doc.get('slot')[2:]}:00+08:00",
                    "price": q["price"], "price_kind": q.get("price_kind"),
                    "volume": vol - prev_vol if vol is not None and vol >= prev_vol else None,
                    "cum_volume_lots": vol})
                prev_vol = vol if vol is not None else prev_vol
        return {"code": code, "interval": "30m", "points": points}

    @app.get("/api/securities/{code}/indicators", dependencies=[Depends(auth)])
    def securities_indicators(code: str, series: int = 0):
        """最近一份日線指標（指標自 eod_job 上線起才有；往前找 10 天）。
        series=1 附整段序列（FR-06：個股頁疊圖/切換）。"""
        today = now_tpe().date()
        for back in range(10):
            d = date_str(dt.datetime.combine(today - dt.timedelta(days=back), dt.time(), TPE))
            doc = app.state.repo.load_indicators(d)
            if doc and code in doc.get("codes", {}):
                out = {"code": code, "date": d, **doc["codes"][code]}
                if series:
                    out["series"] = indicator_series(
                        app.state.bars.load(code, limit=365))
                return out
            if doc:  # 有文件但沒這檔
                return {"code": code, "date": d, "ready": False}
        return {"code": code, "date": None, "ready": False}

    @app.get("/api/securities/{code}/backtest", dependencies=[Depends(auth)])
    def securities_backtest(code: str, horizon: int = 20):
        """指標策略歷史回測（FR-14）：六票趨勢分桶的前瞻報酬統計。
        vendor 演算法（TASK-Schedule §5.7 複製）；日 K 自 eod 上線起累積，
        需 ≥ MIN_SESSIONS＋horizon＋20 根，不足如實回 empty。"""
        horizon = max(5, min(horizon, 60))
        out = backtest_summary(app.state.bars.load(code), horizon=horizon)
        if out is None:
            return {"code": code, "empty": True,
                    "reason": "日 K 樣本不足（回測需 ≥ 105 個交易日，自 eod_job 上線起累積）"}
        return {"code": code, **out}

    @app.get("/api/securities/{code}/fundamentals", dependencies=[Depends(auth)])
    def securities_fundamentals(code: str):
        """最近一份基本面（FR-13：上市／上櫃估值＋月營收；缺項待補）。"""
        today = now_tpe().date()
        for back in range(10):
            d = date_str(dt.datetime.combine(today - dt.timedelta(days=back), dt.time(), TPE))
            doc = app.state.repo.load_fundamentals(d)
            if doc:
                return {"code": code, "date": d,
                        **(doc.get("codes", {}).get(code) or {})}
        return {"code": code, "date": None}

    # ---- 階段 2：警示（FR-08）----

    @app.get("/api/alerts/rules", dependencies=[Depends(auth)])
    def alerts_rules():
        return {"rules": app.state.repo.load_rules()}

    @app.post("/api/alerts/rules", dependencies=[Depends(auth)], status_code=201)
    def create_alert_rule(rule: dict = Body(...)):
        kind = str(rule.get("kind") or "")
        if kind not in SNAPSHOT_KINDS + EOD_KINDS:
            raise HTTPException(400, f"kind 須為 {'/'.join(SNAPSHOT_KINDS + EOD_KINDS)}")
        value = _rule_value(rule.get("value"))
        code = str(rule.get("code") or "")
        if code not in _load_watchlist(settings)["unique_codes"]:
            raise HTTPException(400, "code 須在觀察清單內")
        doc = {"id": uuid.uuid4().hex[:8], "code": code,
               "kind": kind, "value": value, "note": str(rule.get("note") or ""),
               "active": True, "created_at": now_tpe().isoformat()}
        app.state.repo.save_rule(doc)
        return doc

    @app.put("/api/alerts/rules/{rule_id}", dependencies=[Depends(auth)])
    def update_alert_rule(rule_id: str, patch: dict = Body(...)):
        for r in app.state.repo.load_rules():
            if r["id"] == rule_id:
                if "active" in patch:
                    r["active"] = bool(patch["active"])
                if "value" in patch:
                    r["value"] = _rule_value(patch["value"])
                if "note" in patch:
                    r["note"] = str(patch["note"])
                app.state.repo.save_rule(r)
                return r
        raise HTTPException(404, "rule 不存在")

    @app.delete("/api/alerts/rules/{rule_id}", dependencies=[Depends(auth)])
    def delete_alert_rule(rule_id: str):
        if not app.state.repo.delete_rule(rule_id):
            raise HTTPException(404, "rule 不存在")
        return {"deleted": rule_id}

    @app.get("/api/alerts/events", dependencies=[Depends(auth)])
    def alerts_events(since: str = "", days: int = 3):
        """最近 N 天的觸發事件（新到舊）；since=ISO 只回之後的（前端輪詢用）。"""
        today = now_tpe().date()
        out = []
        for back in range(max(1, min(days, 30))):
            d = date_str(dt.datetime.combine(today - dt.timedelta(days=back), dt.time(), TPE))
            out.extend(app.state.repo.load_events(d))
        out.sort(key=lambda e: e.get("ts") or "", reverse=True)
        if since:
            out = [e for e in out if (e.get("ts") or "") > since]
        return {"events": out}

    # ---- 階段 3：模型與報告（FR-09／10／12）----

    @app.get("/api/predictions/latest", dependencies=[Depends(auth)])
    def predictions_latest():
        for back in range(10):
            d = date_str(dt.datetime.combine(
                now_tpe().date() - dt.timedelta(days=back), dt.time(), TPE))
            doc = app.state.repo.load_predictions(d)
            if doc:
                return doc
        return {"empty": True, "reason": "尚無預測（等待 eod_job 累積）"}

    @app.get("/api/evaluation", dependencies=[Depends(auth)])
    def evaluation(days: int = 90):
        """FR-10：命中率（近 20／60）、與兩基準比較、關卡 3 判定。"""
        days = max(1, min(days, 365))
        today = now_tpe().date()
        preds = {}
        for back in range(days):
            d = date_str(dt.datetime.combine(today - dt.timedelta(days=back), dt.time(), TPE))
            doc = app.state.repo.load_predictions(d)
            if doc:
                preds[d] = doc
        codes = _load_watchlist(settings)["unique_codes"]
        bars_by_code = app.state.bars_cache.all_bars(codes)
        return evaluate_predictions(preds, bars_by_code)

    @app.get("/api/reports/latest", dependencies=[Depends(auth)])
    def reports_latest():
        for back in range(10):
            d = date_str(dt.datetime.combine(
                now_tpe().date() - dt.timedelta(days=back), dt.time(), TPE))
            doc = app.state.repo.load_report(d)
            if doc:
                return doc
        return {"empty": True, "reason": "尚無摘要（等待 eod_job）"}

    @app.get("/api/market", dependencies=[Depends(auth)])
    def market(series: int = 0):
        """大盤面板（eod 步驟 6 更新；最近盤後）：加權指數指標／32 類股（含龍頭
        KD 時機）／籌碼；series=1 附指數 K 線序列（§5.6 大盤頁：OHLC＋成交值＋
        MA20／MA60，尾端 180 根）。無資料時各區塊為 null——前端如實顯示等待 eod。"""
        store = app.state.market_store
        taiex = store.load("taiex")
        out = {"taiex": taiex_panel(taiex),
               "sectors": sectors_panel(store.load("sectors"), taiex,
                                        leaders=(store.load("leaders") or {}).get("map"),
                                        leader_bars=store.load("leader_bars")),
               "chips": chips_panel(store.load("chips"))}
        if series:
            out["series"] = taiex_series(taiex)
        return out

    dist = ROOT / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/", SPAStaticFiles(directory=str(dist), html=True), name="spa")
    return app


app = create_app()
