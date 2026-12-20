"""One connection per operation. No write transactions around network calls."""

import json
import os
import sqlite3
import sys
from contextlib import closing, contextmanager
from pathlib import Path

from .schema import Bundle, Project, Settings, Source, Topic, initial_topics, now

ROOT = Path(__file__).resolve().parents[1]
MODELS = {"topics": Topic, "sources": Source, "projects": Project}


def folder():
    return Path(os.getenv("PULSAR_DATA") or ROOT / "data").resolve()


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


class Busy(Exception):
    pass


@contextmanager
def exclusive(name="writer.lock"):
    """Process & thread exclusion. The OS releases the byte lock even after a crash."""
    with (folder() / name).open("a+b") as lock:
        lock.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise Busy("已有工作正在執行，請稍後再試") from exc
        yield


def busy():
    try:
        with exclusive():
            return False
    except Busy:
        return True


@contextmanager
def connect():
    # FastAPI may open and close a request's dependency on different worker threads.
    with closing(
        sqlite3.connect(
            folder() / "pulsar.sqlite3", timeout=15, isolation_level=None, check_same_thread=False
        )
    ) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        yield db


@contextmanager
def transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def initialize():
    from . import ai, sources

    folder().mkdir(parents=True, exist_ok=True)
    with connect() as db:
        db.execute("PRAGMA journal_mode=WAL")
        files = sorted(Path(__file__).with_name("migrations").glob("*.sql"))
        with transaction(db):
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > len(files):
                raise RuntimeError("資料庫來自較新的 Pulsar，請先更新程式")
            for file in files[version:]:
                if int(file.stem) != version + 1:
                    raise RuntimeError("資料庫版本不連續")
                for statement in file.read_text(encoding="utf8").split(";"):
                    if statement.strip():
                        db.execute(statement)
                version += 1
                db.execute(f"PRAGMA user_version={version}")
            if not get(db, "initialized"):
                for cfg in initial_topics():
                    save(db, "topics", cfg)
                for src in sources.defaults():
                    save(db, "sources", src)
                put(db, "initialized", True)
            if not get(db, "topic_index_v1"):
                for topic in configs(db, "topics"):
                    index_topic(db, topic.id, topic)
                put(db, "topic_index_v1", True)
        db.executescript(ai.SCHEMA)


def backup(db):
    directory = folder() / "backups"
    directory.mkdir(exist_ok=True)
    path = directory / f"pulsar-{now():%Y%m%d-%H%M%S-%f}.sqlite3"
    with closing(sqlite3.connect(path)) as copy:
        db.backup(copy)
        if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("備份檢查失敗")
    return str(path)


def get(db, key, default=None):
    row = db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def put(db, key, value):
    db.execute("INSERT OR REPLACE INTO state VALUES(?,?)", (key, dumps(value)))


def settings(db):
    return Settings(**get(db, "settings", {}))


def configs(db, section):
    rows = db.execute("SELECT id,body FROM configs WHERE section=? ORDER BY id", (section,))
    return [MODELS[section](id=row["id"], **json.loads(row["body"])) for row in rows]


def listing(db, section):
    records = [c.model_dump() for c in configs(db, section)]
    if section == "sources":
        health = {r["id"]: dict(r) for r in db.execute("SELECT * FROM health")}
        for cfg in records:
            cfg.update(last_attempt=None, last_success=None, error="", count=0)
            cfg.update(health.get(cfg["id"], {}))
    return records


def index_topic(db, key, topic):
    from .ranking import match

    db.execute("DELETE FROM event_topics WHERE topic_id=?", (key,))
    if topic.enabled:
        db.executemany(
            "INSERT INTO event_topics VALUES(?,?)",
            (
                (key, row["id"])
                for row in db.execute("SELECT id,body FROM events")
                if match(json.loads(row["body"]), [topic])[0]
            ),
        )


def save(db, section, cfg):
    body = cfg.model_dump_json(exclude={"id"})
    if cfg.id:
        row = db.execute(
            "SELECT body FROM configs WHERE id=? AND section=?", (cfg.id, section)
        ).fetchone()
        if not row:
            raise LookupError("找不到設定")
        db.execute("UPDATE configs SET name=?,body=? WHERE id=?", (cfg.name, body, cfg.id))
        if section == "sources" and any(
            json.loads(row[0])[k] != getattr(cfg, k) for k in ("kind", "url", "query")
        ):
            db.execute("DELETE FROM health WHERE id=?", (cfg.id,))
        key = cfg.id
    else:
        key = db.execute(
            "INSERT INTO configs(section,name,body) VALUES(?,?,?)", (section, cfg.name, body)
        ).lastrowid
    if section == "topics":
        index_topic(db, key, cfg)
    return key


def export(db):
    return Bundle(settings=settings(db), **{k: configs(db, k) for k in MODELS})


def restore(db, bundle):
    from .sources import validate_source

    for src in bundle.sources:
        validate_source(src)
    with transaction(db):
        db.execute("DELETE FROM configs")
        put(db, "settings", bundle.settings.model_dump())
        for section in MODELS:
            for cfg in getattr(bundle, section):
                save(db, section, cfg.model_copy(update={"id": 0}))
