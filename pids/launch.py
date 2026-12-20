"""Shared Windows launcher for setup and both links. Never open the browser at sign-in."""

import hashlib
import json
import os
import subprocess
import sys
import time
from http.client import HTTPConnection, HTTPException

from . import db

PYTHONW = db.ROOT / ".venv" / "Scripts" / "pythonw.exe"
URL = "http://127.0.0.1:8765/"
CONFLICT = "連接埠 8765 已被其他服務占用，請先確認該服務。"


def instance():
    """Identify this checkout and data directory without returning the local paths."""
    key = os.path.normcase(str(db.ROOT)) + "\n" + os.path.normcase(str(db.folder()))
    return hashlib.sha256(key.encode()).hexdigest()[:24]


def ready():
    connection = HTTPConnection("127.0.0.1", 8765, timeout=3)
    try:
        connection.request("GET", "/api/v1/health")
        response = connection.getresponse()
        if response.status != 200 or json.loads(response.read(1024)) != {
            "service": "Pulsar",
            "instance": instance(),
        }:
            raise ValueError(CONFLICT)
        return True
    except ConnectionRefusedError:
        return False
    except (HTTPException, OSError, json.JSONDecodeError, UnicodeError):
        raise ValueError("無法確認本機 Pulsar 服務，請檢查連接埠 8765。") from None
    finally:
        connection.close()


def launch(*, open_browser, no_schedule=False):
    if sys.platform != "win32" or db.folder() != (db.ROOT / "data").resolve():
        raise ValueError("捷徑僅支援 Windows 及專案預設的 data 目錄。")
    if not PYTHONW.is_file() or not (db.ROOT / "web" / "dist" / "index.html").is_file():
        raise ValueError(r"找不到啟動環境或網頁，請先執行 .\scripts\start.ps1 -Setup。")
    db.folder().mkdir(exist_ok=True)
    deadline = time.monotonic() + 45
    while True:
        if time.monotonic() >= deadline:
            raise ValueError(r"等待啟動逾時，請查看 data\pulsar.log。")
        try:
            # A concurrent desktop click waits for the sign-in launcher, not the job lock.
            with db.exclusive("launch.lock"):
                if not ready():
                    command = [str(PYTHONW), "-X", "utf8", "-m", "pids", "serve"]
                    if no_schedule:
                        command.append("--no-schedule")
                    child = subprocess.Popen(
                        command,
                        cwd=db.ROOT,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                    while not ready():
                        if child.poll() is not None or time.monotonic() >= deadline:
                            raise ValueError(r"無法啟動本機服務，請查看 data\pulsar.log。")
                        time.sleep(0.25)
                break
        except db.Busy:
            time.sleep(0.25)
    if open_browser:
        try:
            os.startfile(URL)
        except OSError as exc:
            raise ValueError(f"Pulsar 已啟動，無法開啟預設瀏覽器。請手動開啟 {URL}") from exc


def main():
    import win32api

    desktop = sys.argv[1:] == ["--open"]
    try:
        launch(open_browser=desktop)
    except (ValueError, OSError) as exc:
        message = (
            str(exc) if isinstance(exc, ValueError) else "請確認 Pulsar 安裝路徑和預設瀏覽器。"
        )
        if desktop:
            win32api.MessageBox(0, message, "Pulsar", 0x10)
        else:
            with (db.folder() / "pulsar.log").open("a", encoding="utf-8") as log:
                print("Pulsar 登入啟動失敗", message, file=log)
        sys.exit(1)


if __name__ == "__main__":
    main()
