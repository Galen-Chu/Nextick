"""FastAPI 服務（§5.5）：Cloud Run 上同時供應 /api/* 與前端靜態檔。

MVP 端點：/api/latest、/api/watchlist、/api/themes、/api/system/status、/api/health。
bars／indicators／alerts／predictions 屬階段 2–3。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from fastapi import Depends, FastAPI

from nextick import __version__
from nextick.api.auth import build_auth
from nextick.settings import Settings, build_repo
from nextick.util import now_tpe

ROOT = Path(__file__).resolve().parents[2]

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

    def names(self, codes: list[str]) -> dict[str, str | None]:
        if self._names is None or self._clock() - self._at > self._ttl:
            securities = self._repo.load_securities()
            fresh = {c: (securities.get(c) or {}).get("name") for c in codes}
            if any(v is not None for v in fresh.values()):
                self._names, self._at = fresh, self._clock()
            return fresh
        return self._names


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


def _load_watchlist(settings: Settings) -> dict:
    return json.loads(Path(settings.watchlist_path).read_text(encoding="utf-8"))


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    app = FastAPI(title="NexTick API", version=__version__)
    app.state.settings = settings
    app.state.repo = build_repo(settings)
    app.state.names_cache = SecuritiesNameCache(app.state.repo)
    auth = build_auth(settings)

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
    async def latest():
        doc = app.state.repo.get_latest()
        if doc is None:
            return {"empty": True, "reason": "尚無快照（等待盤中 Job 或休市）"}
        return doc

    @app.get("/api/watchlist", dependencies=[Depends(auth)])
    async def watchlist():
        config = _load_watchlist(settings)
        names = app.state.names_cache.names(config["unique_codes"])
        return {"version": config.get("version"), "categories": config["categories"],
                "themes": [{**t, "names": {c: names.get(c) for c in t["codes"]}}
                           for t in config["themes"]]}

    @app.get("/api/themes", dependencies=[Depends(auth)])
    async def themes():
        doc = app.state.repo.get_latest() or {}
        return {"themes": doc.get("themes", []),
                "generated_at": doc.get("generated_at")}

    @app.get("/api/system/status", dependencies=[Depends(auth)])
    async def system_status(runs: int = 20):
        """runs：清單筆數，夾在 1–50（O1：輪詢可帶 runs=1，完整清單留給系統分頁）。"""
        doc = app.state.repo.get_latest() or {}
        return {"now": now_tpe().isoformat(),
                "latest_generated_at": doc.get("generated_at"),
                "latest_date": doc.get("date"), "latest_slot": doc.get("slot"),
                "runs": app.state.repo.list_runs(max(1, min(runs, 50)))}

    dist = ROOT / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/", SPAStaticFiles(directory=str(dist), html=True), name="spa")
    return app


app = create_app()
