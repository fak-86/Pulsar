"""Versioned localhost API. CLI and HTTP share the same application services."""

import logging
import sqlite3
import threading
import time as clock
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import date, datetime, time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, StrictBool, ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import (
    ai,
    cleanup,
    credentials,
    inbox,
    jobs,
    library,
    notify,
    reports,
    sources,
    startup,
    translate,
    watch,
)
from . import db as store
from .launch import instance
from .schema import DAY, TZ, WEEK, AISource, Config, Kind, Miss, Settings, iso, now

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1")
_writing = threading.Lock()  # One brief at a time, in the order the reader opened them.
Channel = Literal["discord"]


def connection():
    with store.connect() as db:
        yield db


DB = Annotated[sqlite3.Connection, Depends(connection)]


def calendar(start, end):
    if start and end and start > end:
        raise ValueError("起始日不可晚於結束日")
    return (
        datetime.combine(start, time.min, TZ) if start else None,
        datetime.combine(end, time.min, TZ) + DAY if end else None,
    )


@router.get("/status")
def status(db: DB):
    stats = db.execute("""SELECT count(*) items,coalesce(sum(json_extract(feedback,'$.saved')),0) saved,
       coalesce(sum(json_extract(feedback,'$.later')),0) later,
       count(*)-coalesce(sum(json_extract(feedback,'$.read')),0) unread FROM items""").fetchone()
    enabled = [s for s in store.configs(db, "sources") if s.enabled]
    return dict(stats) | {
        "sources": len(enabled),
        "x_accounts": sum(s.kind == "x" for s in enabled),
        "last_sync": db.execute("SELECT max(created) FROM sync_runs").fetchone()[0],
        "next_digest": iso(store.settings(db).cutoff(now()) + WEEK),
        "busy": store.busy(),
    }


@router.get("/health")
def health():
    return {"service": "Pulsar", "instance": instance()}


class LoginSwitch(Config):
    enabled: StrictBool


class ResidentSwitch(Config):
    resident: StrictBool


def startup_status(request: Request, action="status"):
    state = request.app.state
    return startup.manage(action, port=state.port) | {
        "resident": state.scheduler.enabled,
        "can_shutdown": state.request_shutdown is not None and not state.stopping,
    }


@router.get("/startup")
def get_startup(request: Request):
    return startup_status(request)


@router.put("/startup")
def change_startup(request: Request, body: LoginSwitch | ResidentSwitch):
    if isinstance(body, ResidentSwitch):
        request.app.state.scheduler.set_enabled(body.resident)
        return startup_status(request)
    return startup_status(request, "enable" if body.enabled else "disable")


@router.delete("/startup")
def remove_startup(request: Request):
    return startup_status(request, "remove")


class Shutdown(Config):
    confirm: StrictBool


@router.post("/shutdown", status_code=202)
async def shutdown(request: Request, body: Shutdown):
    state = request.app.state
    if state.request_shutdown is None:
        raise HTTPException(403, "請從啟動 Pulsar 的主機或容器管理工具停止服務。")
    # The middleware already checked any supplied Origin against the exact scheme and host.
    if not (
        request.client
        and request.client.host in {"127.0.0.1", "::1"}
        and request.headers.get("origin")
        and request.headers.get("content-type", "").split(";")[0].strip().lower()
        == "application/json"
    ):
        raise HTTPException(403, "僅支援從本機 Pulsar 網頁確認關閉。")
    if not body.confirm:
        raise HTTPException(422, "請先確認要關閉 Pulsar。")
    # This handler and the admission check in guard run on the same event loop.
    # No await between checking other writes and refusing new ones.
    if state.writes_in_flight > 1:
        raise store.Busy("正在處理其他操作，請等候完成後再關閉 Pulsar。")
    with store.exclusive():
        state.stopping = True
        state.scheduler.set_enabled(False)
        state.request_shutdown()
    return {"message": "正在關閉 Pulsar。"}


@router.get("/items")
def items(
    db: DB,
    q: Annotated[str, Query(max_length=500)] = "",
    kind: Kind | None = None,
    topic: str = "",
    start: date | None = None,
    end: date | None = None,
    saved: bool | None = None,
    later: bool | None = None,
    read: bool | None = None,
    page: Annotated[int, Query(ge=1, le=1000000)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    lo, hi = calendar(start, end)
    return library.query(
        db,
        q=q,
        kind=kind,
        topic=topic,
        start=lo,
        end=hi,
        saved=saved,
        later=later,
        read=read,
        page=page,
        size=size,
    )


@router.get("/items/{item_id}")
def item(db: DB, item_id: int):
    result = library.query(db, item_id=item_id)["items"]
    if not result:
        raise LookupError("找不到項目")
    events = db.execute(
        "SELECT id,event_type,version,published,source FROM events WHERE item_id=? ORDER BY published DESC",
        (item_id,),
    )
    record = result[0]
    if not record.get("details") and "機器翻譯" not in record["basis"]:
        analysis = translate.enrich(record, library.basic(record))
        if "機器翻譯" in analysis["basis"]:
            # Subject labels say less than the original title, so lists keep the latter.
            analysis["display_title"] = ""
            library.annotate(db, record["event_id"], analysis)
        record.update(analysis)
    return record | {
        "events": [dict(e) for e in events],
        "writable": ai.writable(record, store.settings(db).model_dump()),
    }


@router.post("/items/{item_id}/brief")
def write_brief(db: DB, item_id: int):
    """Have the model explain one item the reader opened. The result is kept for next time."""
    with _writing:  # A second click waits here, then finds the finished brief.
        found = library.query(db, item_id=item_id)["items"]
        if not found:
            raise LookupError("找不到項目")
        record = found[0]
        settings = store.settings(db).model_dump()
        if not ai.writable(record, settings):
            return record
        projects = [p.model_dump() for p in store.configs(db, "projects")]
        analysis = ai.summarize(record, settings, projects, db)
        if error := analysis.get("error"):
            return record | {"error": error}
        library.annotate(db, record["event_id"], analysis)
        return record | analysis


@router.put("/items/{item_id}/feedback")
def feedback(db: DB, item_id: int, patch: dict):
    return library.feedback(db, item_id, patch)


@router.get("/misses")
def missed(db: DB):
    return [dict(r) for r in db.execute("SELECT * FROM misses ORDER BY id DESC")]


@router.post("/misses", status_code=201)
def record_miss(db: DB, miss: Miss):
    stamp = iso()
    key = db.execute(
        "INSERT INTO misses(created,url,note) VALUES(?,?,?)", (stamp, miss.url, miss.note)
    ).lastrowid
    return miss.model_dump() | {"id": key, "created": stamp}


class Watch(Config):
    term: str = Field(max_length=200)


@router.get("/watches")
def watches(db: DB):
    return watch.listing(db)


@router.post("/watches", status_code=201)
def add_watch(db: DB, body: Watch):
    return watch.add(db, body.term)


@router.post("/watches/{watch_id}/retry")
def retry_watch(db: DB, watch_id: int):
    return watch.retry(db, watch_id)


@router.post("/watches/{watch_id}/dismiss", status_code=204)
def dismiss_watch(db: DB, watch_id: int):
    watch.dismiss(db, watch_id)
    return Response(status_code=204)


@router.delete("/watches/{watch_id}", status_code=204)
def remove_watch(db: DB, watch_id: int):
    watch.remove(db, watch_id)
    return Response(status_code=204)


class Sync(Config):
    source_id: int | None = None


@router.post("/sync")
def sync(db: DB, body: Sync | None = None):
    body = body or Sync()
    with store.exclusive():
        return jobs.sync(db, body.source_id)


@router.post("/sources/{source_id}/test")
def test_source(db: DB, source_id: int):
    with store.exclusive():
        src = next((s for s in store.configs(db, "sources") if s.id == source_id), None)
        if not src:
            raise LookupError("找不到來源")
        topics, floor = store.configs(db, "topics"), store.settings(db).repo_min_stars
        return {"count": len(sources.collect(src, topics, now() - WEEK, floor))}


class Report(Config):
    start: date | None = None
    end: date | None = None
    topic: str = ""


@router.post("/reports")
def preview(db: DB, body: Report | None = None):
    body = body or Report()
    lo, hi = calendar(body.start, body.end)
    hi = hi or now()
    if lo and lo >= hi:
        raise ValueError("請檢查日期範圍")
    with store.exclusive():
        return reports.generate(db, lo or hi - WEEK, hi, body.topic)


class Publish(Config):
    regenerate: bool = False


@router.post("/publish")
def publish(db: DB, body: Publish | None = None):
    body = body or Publish()
    with store.exclusive():
        return reports.publish(db, store.settings(db).cutoff(now()), body.regenerate)


@router.get("/digests")
def history(db: DB):
    return reports.history(db)


@router.get("/digests/latest")
def latest(db: DB):
    return reports.fetch(db)


@router.get("/digests/{digest_id}")
def digest(db: DB, digest_id: int):
    return reports.fetch(db, digest_id)


@router.delete("/digests/{digest_id}", status_code=204)
def remove_digest(db: DB, digest_id: int):
    with store.exclusive():
        reports.delete(db, digest_id)
    return Response(status_code=204)


@router.post("/digests/{digest_id}/send/{channel}")
def send(db: DB, digest_id: int, channel: Channel):
    with store.exclusive():
        return {"message": reports.send_digest(db, reports.fetch(db, digest_id), channel)}


@router.get("/deliveries")
def deliveries(db: DB):
    return [dict(r) for r in db.execute("SELECT * FROM deliveries ORDER BY updated DESC LIMIT 100")]


@router.post("/test/{channel}")
def test(db: DB, channel: Literal["ai", "discord"], source: str | None = None):
    with store.exclusive():
        cfg = store.settings(db).model_dump()
        if channel == "ai":
            return {"message": ai.test(cfg, db, source)}
        notify.send(channel, "Pulsar · 測試通知", "收到此訊息代表測試通知已送達。", cfg)
        return {"message": "已傳送測試通知"}


@router.get("/usage")
def usage(db: DB):
    return ai.usage(db)


@router.post("/models")
def models(source: AISource):
    """Lists models for a source card as drafted, before it is saved. Listing is free."""
    return ai.models(source.model_dump())


@router.get("/secrets")
def secret_flags():
    return credentials.flags()


@router.put("/secrets")
def save_secrets(patch: dict[str, str]):
    with store.exclusive():
        return credentials.update(patch)


@router.get("/settings")
def settings(db: DB) -> Settings:
    return store.settings(db)


@router.put("/settings")
def change_settings(db: DB, patch: dict) -> Settings:
    with store.exclusive(), store.transaction(db):
        value = Settings(**(store.settings(db).model_dump() | patch))
        store.put(db, "settings", value.model_dump())
        return value


@router.post("/backup")
def backup(db: DB):
    return {"file": store.backup(db)}


@router.get("/cleanup")
def cleanup_plan(db: DB):
    return {"removable": len(cleanup.plan(db)), "last": store.get(db, cleanup.STATE)}


@router.post("/cleanup")
def clean_now(db: DB):
    with store.exclusive():
        return cleanup.run(db)


@router.get("/inbox")
def inbox_status(db: DB):
    return inbox.status(db)


@router.post("/inbox")
def read_inbox(db: DB):
    return inbox.poll(db) | inbox.status(db)


def crud(section, model):
    path = "/" + section

    def read_all(db: DB):
        return store.listing(db, section)

    def write(db, data, identifier):
        if section == "sources":
            for k in ("last_attempt", "last_success", "error", "count"):
                data.pop(k, None)
        with store.exclusive(), store.transaction(db):
            if identifier is not None:
                prev = next(
                    (entry for entry in store.configs(db, section) if entry.id == identifier), None
                )
                if not prev:
                    raise LookupError("找不到設定")
                if data.get("kind") == "x" and prev.kind != "x":
                    data.setdefault("enabled", False)
                data = prev.model_dump() | data
            data["id"] = identifier or 0
            cfg = model(**data)
            if section == "sources":
                sources.validate_source(cfg)
            key = store.save(db, section, cfg)
            return next(entry for entry in read_all(db) if entry["id"] == key)

    def create(db: DB, body: model):
        return write(db, body.model_dump(), None)

    def change(db: DB, identifier: int, patch: dict):
        return write(db, patch, identifier)

    def remove(db: DB, identifier: int):
        with store.exclusive():
            if not db.execute(
                "DELETE FROM configs WHERE section=? AND id=?", (section, identifier)
            ).rowcount:
                raise LookupError("找不到設定")
            return Response(status_code=204)

    for func, method in [(read_all, "GET"), (create, "POST"), (change, "PUT"), (remove, "DELETE")]:
        url = path + ("/{identifier}" if method in ("PUT", "DELETE") else "")
        router.add_api_route(
            url,
            func,
            methods=[method],
            name=func.__name__ + "_" + section,
            status_code={"POST": 201, "DELETE": 204}.get(method, 200),
        )


for section, model in store.MODELS.items():
    crud(section, model)


class Scheduler:
    """One worker per app. Pausing never interrupts an in-flight job or delivery."""

    INBOX_SECONDS = 120

    def __init__(self, enabled):
        self.enabled = enabled
        self._wake = threading.Event()
        self._closed = False
        self._inbox_due = 0.0
        self._thread = threading.Thread(target=self._run, name="pulsar-scheduler", daemon=True)
        self._thread.start()

    def set_enabled(self, enabled):
        if self.enabled != enabled:
            self.enabled = enabled
            self._wake.set()

    def close(self):
        self._closed = True
        self._wake.set()
        self._thread.join(timeout=3)

    def _read_inbox(self):
        # Outside the writer lock, so waiting on Discord never blocks the user's actions.
        if clock.monotonic() < self._inbox_due:
            return
        self._inbox_due = clock.monotonic() + self.INBOX_SECONDS
        try:
            with store.connect() as db:
                inbox.poll(db)
        except Exception as exc:  # noqa: BLE001 - keep future scheduled runs alive
            log.error("讀取 Discord 未完成 (%s)", type(exc).__name__)

    def _run(self):
        while not self._closed:
            if self.enabled:
                self._read_inbox()
                try:
                    with store.connect() as db, store.exclusive():
                        if self.enabled and not self._closed:
                            jobs.tick(db)
                except store.Busy:
                    pass
                except Exception as exc:  # noqa: BLE001 - keep future scheduled runs alive
                    log.error("排程未完成 (%s)", type(exc).__name__)
            self._wake.wait(30 if self.enabled else None)
            self._wake.clear()


def create_app(schedule=False, *, port=8765, request_shutdown: Callable[[], None] | None = None):
    @asynccontextmanager
    async def lifespan(app):
        store.initialize()
        credentials.load()
        app.state.port = port
        app.state.request_shutdown = request_shutdown
        app.state.stopping = False
        app.state.writes_in_flight = 0
        app.state.scheduler = Scheduler(schedule)
        try:
            yield
        finally:
            app.state.scheduler.close()

    app = FastAPI(title="Pulsar", version="1.0.0", lifespan=lifespan, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.middleware("http")
    async def guard(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.url.path.startswith("/api/") and (
            (origin and origin != f"{request.url.scheme}://{request.headers.get('host')}")
            or request.headers.get("sec-fetch-site") == "cross-site"
        ):
            return JSONResponse({"detail": "僅支援同源操作"}, 403)
        if request.method in {"GET", "HEAD", "OPTIONS"}:
            response = await call_next(request)
        else:
            if app.state.stopping:
                return JSONResponse({"detail": "Pulsar 正在關閉，無法開始新的操作。"}, 409)
            app.state.writes_in_flight += 1
            try:
                response = await call_next(request)
            finally:
                app.state.writes_in_flight -= 1
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif request.url.path != "/docs":
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'"
            )
        return response

    @app.exception_handler(ValidationError)
    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse(
            {
                "detail": "、".join(
                    ".".join(map(str, e["loc"])) + " " + e["msg"] for e in exc.errors()[:3]
                )
            },
            422,
        )

    @app.exception_handler(sqlite3.IntegrityError)
    async def conflict(request, exc):
        return JSONResponse({"detail": "名稱重複或設定衝突"}, 409)

    @app.exception_handler(store.Busy)
    @app.exception_handler(LookupError)
    @app.exception_handler(sources.SourceError)
    @app.exception_handler(ValueError)
    async def problem(request, exc):
        status = (
            409 if isinstance(exc, store.Busy) else 404 if isinstance(exc, LookupError) else 422
        )
        return JSONResponse({"detail": str(exc)}, status)

    app.include_router(router)
    assets = store.ROOT / "web" / "dist"
    if assets.is_dir():
        app.mount("/", StaticFiles(directory=assets, html=True), name="web")
    return app
