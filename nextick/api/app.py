"""FastAPI 服務（§5.5）：Cloud Run 上同時供應 /api/* 與前端靜態檔。

MVP 端點：/api/latest、/api/watchlist、/api/themes、/api/system/status、/api/health。
bars／indicators／alerts／predictions 屬階段 2–3。
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import Depends, FastAPI

from nextick import __version__
from nextick.api.auth import build_auth
from nextick.settings import Settings, build_repo
from nextick.util import now_tpe

ROOT = Path(__file__).resolve().parents[2]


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
        securities = app.state.repo.load_securities()
        names = {c: (securities.get(c) or {}).get("name") for c in config["unique_codes"]}
        return {"version": config.get("version"), "categories": config["categories"],
                "themes": [{**t, "names": {c: names.get(c) for c in t["codes"]}}
                           for t in config["themes"]]}

    @app.get("/api/themes", dependencies=[Depends(auth)])
    async def themes():
        doc = app.state.repo.get_latest() or {}
        return {"themes": doc.get("themes", []),
                "generated_at": doc.get("generated_at")}

    @app.get("/api/system/status", dependencies=[Depends(auth)])
    async def system_status():
        doc = app.state.repo.get_latest() or {}
        return {"now": now_tpe().isoformat(),
                "latest_generated_at": doc.get("generated_at"),
                "latest_date": doc.get("date"), "latest_slot": doc.get("slot"),
                "runs": app.state.repo.list_runs(20)}

    dist = ROOT / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/", SPAStaticFiles(directory=str(dist), html=True), name="spa")
    return app


app = create_app()
