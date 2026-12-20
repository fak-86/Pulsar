"""Pulsar CLI. Use python -m pids --help."""

import argparse
import logging
import socket
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

import uvicorn

from . import credentials, jobs, reports
from . import db as store
from .schema import WEEK, Bundle, now


def main():
    parser = argparse.ArgumentParser(prog="pulsar")
    commands = parser.add_subparsers(dest="cmd", required=True)
    serve = commands.add_parser("serve", help="Local API, web UI and automatic scheduler")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--no-schedule", action="store_true")
    serve.add_argument("--container", action="store_true", help="Docker internal interface only")
    for cmd in ["sync", "backup", "preview", "init", "install-translator"]:
        commands.add_parser(cmd)
    publish = commands.add_parser("publish", help="Archive latest closed period without sending")
    publish.add_argument("--regenerate", action="store_true")
    for cmd in ["export", "import"]:
        commands.add_parser(cmd).add_argument("file", type=Path)
    args = parser.parse_args()
    store.folder().mkdir(exist_ok=True, parents=True)
    handlers = [
        RotatingFileHandler(
            store.folder() / "pulsar.log", maxBytes=1_000_000, backupCount=3, encoding="utf8"
        )
    ]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.INFO,
        handlers=handlers,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.cmd == "serve":
        from .api import create_app

        def request_shutdown():
            # Uvicorn drains the active HTTP response and runs the app lifespan cleanup.
            server.should_exit = True

        config = uvicorn.Config(
            create_app(
                not args.no_schedule,
                port=args.port,
                request_shutdown=None if args.container else request_shutdown,
            ),
            host="0.0.0.0" if args.container else "127.0.0.1",
            port=args.port,
            access_log=False,
            proxy_headers=False,
            log_config=None,
        )
        server = uvicorn.Server(config)
        if sys.platform == "win32":
            # Reserve the listener before the lifespan starts any scheduled work.
            with socket.socket() as listener:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                try:
                    listener.bind((config.host, config.port))
                except OSError:
                    logging.getLogger(__name__).error(
                        "無法使用連接埠 %s，請確認 Pulsar 是否已啟動。", args.port
                    )
                    return 1
                server.run(sockets=[listener])
        else:
            server.run()
        return
    store.initialize()
    credentials.load()
    with store.connect() as db, store.exclusive():
        match args.cmd:
            case "install-translator":
                from .translate import install

                print(install())
            case "init":
                print(store.folder())
            case "backup":
                print(store.backup(db))
            case "export":
                args.file.write_text(store.export(db).model_dump_json(indent=2), encoding="utf-8")
            case "import":
                bundle = Bundle.model_validate_json(args.file.read_text(encoding="utf-8-sig"))
                print("Backup:", store.backup(db))
                store.restore(db, bundle)
            case "sync":
                result = jobs.sync(db)
                print(store.dumps(result))
                if result["failures"] and not result["success"]:
                    return 2
            case "publish":
                result = reports.publish(db, store.settings(db).cutoff(now()), args.regenerate)
                print(reports.archive(result))
            case "preview":
                end = now()
                print(reports.generate(db, end - WEEK, end)["markdown"])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except store.Busy as exc:
        sys.exit(str(exc))
