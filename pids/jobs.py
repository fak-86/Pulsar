"""Deterministic worker. Callers hold db.exclusive across a job (including HTTP)."""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from . import cleanup, library, reports, sources, watch
from . import db as store
from .schema import DAY, WEEK, iso, now

log = logging.getLogger(__name__)


def sync(db, source_id=None, *, due=False, stamp=None, lookback=None):
    stamp = stamp or now()
    topics = store.configs(db, "topics")
    health = {s["id"]: s for s in store.listing(db, "sources")}
    cfg = store.settings(db)
    tasks = []
    for src in store.configs(db, "sources"):
        state = health[src.id]
        if source_id is not None:
            if source_id != src.id:
                continue
        elif not src.enabled:
            continue
        if due and state["last_attempt"]:
            # Anchor daily sources to the configured wall clock. Shorter intervals run from last attempt.
            last = datetime.fromisoformat(state["last_attempt"])
            if state["error"]:
                if last + timedelta(hours=src.interval_hours if src.kind == "x" else 1) > stamp:
                    continue
            elif src.interval_hours % 24 == 0:
                if last >= cfg.cutoff(stamp, False) - timedelta(hours=src.interval_hours - 24):
                    continue
            elif last + timedelta(hours=src.interval_hours) > stamp:
                continue
        since = stamp - WEEK
        if state["last_success"]:
            since = max(stamp - 4 * WEEK, datetime.fromisoformat(state["last_success"]) - DAY)
        if lookback:
            since = min(since, lookback)
        tasks.append((src, since))
    if source_id is not None and not tasks:
        raise LookupError("找不到來源")
    failures = []
    added = 0
    with ThreadPoolExecutor(max_workers=5) as pool:
        floor = cfg.repo_min_stars
        futures = [(s, pool.submit(sources.collect, s, topics, at, floor)) for s, at in tasks]
        for src, future in futures:
            try:
                events = future.result()
                with store.transaction(db):
                    count = library.ingest(db, src.name, events)
                    db.execute(
                        """INSERT OR REPLACE INTO health(id,last_attempt,last_success,count)
                                  VALUES(?,?,?,?)""",
                        (src.id, iso(stamp), iso(stamp), len(events)),
                    )
                added += count
                log.info("%s: %d retrieved, %d added", src.name, len(events), count)
            except Exception as exc:  # noqa: BLE001 - isolate each source
                failures.append(src.name)
                error = (
                    str(exc)
                    if isinstance(exc, sources.SourceError)
                    else f"同步失敗（{type(exc).__name__}）"
                )
                log.warning("%s: %s", src.name, error)
                db.execute(
                    """INSERT INTO health(id,last_attempt,error) VALUES(?,?,?)
                           ON CONFLICT(id) DO UPDATE SET last_attempt=excluded.last_attempt,error=excluded.error""",
                    (src.id, iso(stamp), error),
                )
    if source_id is None and tasks:
        try:
            watch.run(db, stamp)
        except Exception as exc:  # noqa: BLE001 - follow-up searches never fail a sync
            log.warning("補搜未完成 (%s)", type(exc).__name__)
    success = len(tasks) - len(failures)
    if tasks:
        db.execute(
            "INSERT INTO sync_runs(created,success,failures,count) VALUES(?,?,?,?)",
            (iso(stamp), success, store.dumps(failures), added),
        )
    return {"success": success, "failures": failures, "count": added}


def tick(db, stamp=None):
    stamp = stamp or now()
    cfg = store.settings(db)
    cutoff = cfg.cutoff(stamp)
    # New installs collect the last seven days and wait for the next cutoff.
    if not store.get(db, "schedule_started"):
        store.put(db, "schedule_started", iso(stamp))
    last = db.execute("SELECT max(end) FROM digests").fetchone()[0] or store.get(
        db, "schedule_started"
    )
    pending = []
    while cutoff > datetime.fromisoformat(last):
        pending.append(cutoff)
        cutoff -= WEEK
    stats = sync(db, due=not pending, stamp=stamp, lookback=pending[-1] - WEEK if pending else None)
    published = []
    channels = ["discord"] if cfg.discord_enabled else []
    for end in reversed(pending):
        issue = reports.publish(db, end)
        published.append(issue["id"])
        if issue["status"] == "failed" and not cfg.notify_errors:
            continue
        for channel in channels:
            try:
                reports.send_digest(db, issue, channel, automatic=True)
            except ValueError as exc:
                log.warning("%s: %s", channel, exc)
    if not pending and stats["failures"] and cfg.notify_errors:
        for channel in channels:
            try:
                reports.deliver(
                    db,
                    channel,
                    f"error-{stamp.date()}",
                    "Pulsar · 同步失敗",
                    "未取得下列來源的資料：" + "、".join(stats["failures"]),
                    True,
                )
            except ValueError as exc:
                log.warning("%s: %s", channel, exc)
    if cfg.cleanup_enabled and cleanup.due(db, stamp):
        try:
            cleanup.run(db, stamp)
        except Exception as exc:  # noqa: BLE001 - cleanup never blocks collection or delivery
            log.warning("清理未完成 (%s)", type(exc).__name__)
    return stats | {"published": published}
