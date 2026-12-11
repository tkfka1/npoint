import asyncio
import contextlib
import hashlib
import hmac
import threading
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import logs
from .config import Config, save_settings
from .runner import Runner, now_kst
from .store import Store

STATIC = Path(__file__).parent / "static"
NOVNC = Path("/usr/share/novnc")
PUBLIC = {"/login", "/api/auth", "/healthz"}


def create_app() -> FastAPI:
    cfg0 = Config.from_env()
    if not cfg0.web_token:
        raise SystemExit("NPOINT_WEB_TOKEN is required")
    logs.setup(cfg0.data_dir)
    store = Store(cfg0.data_dir)
    runner = Runner(store)
    cookie_val = hashlib.sha256(("npoint-cookie:" + cfg0.web_token).encode()).hexdigest()

    def authed(cookies) -> bool:
        return hmac.compare_digest(cookies.get("npoint_auth", ""), cookie_val)

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        threading.Thread(target=runner.scheduler_loop, daemon=True).start()
        yield

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        p = request.url.path
        if p in PUBLIC or p.startswith("/static/") or authed(request.cookies):
            return await call_next(request)
        if p.startswith("/api/"):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return RedirectResponse("/login")

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.get("/login")
    def login_page():
        return FileResponse(STATIC / "login.html")

    @app.post("/api/auth")
    async def auth(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        if hmac.compare_digest(str(body.get("token", "")), cfg0.web_token):
            r = JSONResponse({"ok": True})
            r.set_cookie("npoint_auth", cookie_val, httponly=True, samesite="strict", max_age=30 * 86400)
            return r
        await asyncio.sleep(1)
        return JSONResponse({"error": "invalid"}, status_code=401)

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/status")
    def status():
        cfg = runner.cfg
        return {
            "mode": runner.mode, "current": runner.current, "progress": runner.progress,
            "session": store.get("session"), "now": now_kst().isoformat(timespec="seconds"),
            "settings": {"webhook_url": cfg.webhook_url, "secret_set": bool(cfg.webhook_secret),
                         "run_time": cfg.run_time, "schedule_enabled": cfg.schedule_enabled},
            "runs": store.runs(30),
        }

    def _res(ok: bool):
        return {"ok": ok} if ok else JSONResponse({"error": "busy"}, status_code=409)

    @app.post("/api/run")
    async def run(request: Request):
        body = await request.json()
        return _res(runner.start_run(bool(body.get("dry_run", True)), "manual"))

    @app.post("/api/runs/{run_id}/webhook")
    def resend(run_id: int):
        r = store.get_run(run_id)
        if not r or r["dry_run"] or not runner.cfg.webhook_url:
            return JSONResponse({"error": "not sendable"}, status_code=400)
        st = runner.send_webhook(r["summary"], r["trigger"], key=f"npoint-run{run_id}")
        store.set_webhook(run_id, st)
        return {"ok": st == "ok", "webhook": st}

    @app.post("/api/check")
    def check():
        return _res(runner.start_check())

    @app.post("/api/login/start")
    def login_start():
        return _res(runner.start_login())

    @app.post("/api/login/stop")
    def login_stop():
        return _res(runner.stop_login())

    @app.post("/api/login/type")
    async def login_type(request: Request):
        b = await request.json()
        return _res(await asyncio.to_thread(runner.type_text, str(b.get("text", ""))))

    @app.get("/api/logs")
    def get_logs(since: int = 0):
        return {"lines": logs.since(since)}

    @app.get("/api/logs/file", response_class=PlainTextResponse)
    def get_log_file(n: int = 1000):
        return logs.tail_file(cfg0.data_dir, min(max(n, 1), 20000))

    @app.get("/api/shots/{name}")
    def get_shot(name: str):
        f = (cfg0.data_dir / "shots" / name).resolve()
        if f.parent != (cfg0.data_dir / "shots").resolve() or not f.is_file():
            return JSONResponse({"error": "not found"}, status_code=404)
        return FileResponse(f, media_type="image/png")

    @app.post("/api/settings")
    async def settings(request: Request):
        b = await request.json()
        patch = {}
        if "webhook_url" in b:
            u = str(b["webhook_url"]).strip()
            if u and not u.startswith(("http://", "https://")):
                return JSONResponse({"error": "webhook_url must be http(s)"}, status_code=400)
            patch["webhook_url"] = u
        if b.get("webhook_secret"):  # empty = keep current
            patch["webhook_secret"] = str(b["webhook_secret"])
        if "run_time" in b:
            try:
                hh, mm = (int(x) for x in str(b["run_time"]).split(":"))
                assert 0 <= hh < 24 and 0 <= mm < 60
            except Exception:
                return JSONResponse({"error": "run_time must be HH:MM"}, status_code=400)
            patch["run_time"] = f"{hh:02d}:{mm:02d}"
        if "schedule_enabled" in b:
            patch["schedule_enabled"] = bool(b["schedule_enabled"])
        save_settings(cfg0.data_dir, patch)
        return {"ok": True}

    @app.websocket("/vnc/ws")
    @app.websocket("/novnc/vnc/ws")  # noVNC resolves the path relative to /novnc/
    async def vnc_ws(ws: WebSocket):
        if not authed(ws.cookies) or runner.mode != "login":
            await ws.close(code=1008)
            return
        await ws.accept(subprotocol="binary" if "binary" in ws.scope.get("subprotocols", []) else None)
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", 5900)
        except OSError:
            await ws.close(code=1011)
            return

        async def up():
            try:
                while True:
                    writer.write(await ws.receive_bytes())
                    await writer.drain()
            except Exception:
                pass

        async def down():
            try:
                while data := await reader.read(65536):
                    await ws.send_bytes(data)
            except Exception:
                pass

        done, pending = await asyncio.wait(
            [asyncio.create_task(up()), asyncio.create_task(down())], return_when=asyncio.FIRST_COMPLETED)
        for t in pending:
            t.cancel()
        writer.close()
        try:
            await ws.close()
        except Exception:
            pass

    if NOVNC.exists():
        app.mount("/novnc", StaticFiles(directory=NOVNC), name="novnc")
    return app


def serve() -> None:
    cfg = Config.from_env()
    uvicorn.run(create_app(), host=cfg.web_host, port=cfg.web_port, log_level="info")
