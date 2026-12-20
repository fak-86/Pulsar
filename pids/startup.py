"""Current-user Windows shortcuts. Only fixed commands in this checkout can be registered."""

import argparse
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from . import db
from .launch import PYTHONW, URL, instance, launch

NAME = "Pulsar.lnk"
_lock = threading.Lock()


@dataclass(frozen=True)
class Locations:
    login: Path
    parked: Path
    desktop: Path


def locations():
    from win32com.shell import shell

    return Locations(
        Path(shell.SHGetKnownFolderPath(shell.FOLDERID_Startup)) / NAME,
        Path(shell.SHGetKnownFolderPath(shell.FOLDERID_RoamingAppData)) / "Pulsar" / NAME,
        Path(shell.SHGetKnownFolderPath(shell.FOLDERID_Desktop)) / NAME,
    )


def _shortcut(path: Path, *, desktop=False, create=False):
    import pythoncom
    from win32com.shell import shell

    link = pythoncom.CoCreateInstance(
        shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink
    )
    file = link.QueryInterface(pythoncom.IID_IPersistFile)
    args = "-X utf8 -m pids.launch" + (" --open" if desktop else "")
    description = "Pulsar · 開啟個人情報" if desktop else "Pulsar · 登入時啟動本機服務"
    if create:
        link.SetPath(str(PYTHONW))
        link.SetWorkingDirectory(str(db.ROOT))
        link.SetArguments(args)
        link.SetDescription(description)
        link.SetIconLocation(str(db.ROOT / "web" / "public" / "pulsar.ico"), 0)
        file.Save(str(path), 1)
        return
    file.Load(str(path))
    if (
        Path(link.GetPath(shell.SLGP_RAWPATH)[0]) != PYTHONW
        or Path(link.GetWorkingDirectory()) != db.ROOT
        or link.GetArguments() != args
        or link.GetDescription() != description
    ):
        raise ValueError("同名捷徑不屬於此專案，請先檢查 Pulsar.lnk，未變更任何檔案。")


def _owned(path, *, desktop=False):
    if path.is_symlink() or path.is_dir():
        raise ValueError("Pulsar.lnk 路徑已被占用，請先檢查同名項目。")
    if not path.exists():
        return False
    _shortcut(path, desktop=desktop)
    return True


def _install(path, *, desktop=False):
    if not PYTHONW.is_file() or not (db.ROOT / "web" / "dist" / "index.html").is_file():
        raise ValueError(r"請先執行 .\scripts\start.ps1 -Setup 安裝環境並建置網頁。")
    path.parent.mkdir(parents=True, exist_ok=True)
    # Publish only a complete, validated link. Windows rename refuses an existing target.
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        temp = Path(staging) / NAME
        _shortcut(temp, desktop=desktop, create=True)
        _shortcut(temp, desktop=desktop)
        temp.rename(path)


def _desktop(action, paths):
    # Remember this account's choice across upgrades, including deletion in Explorer.
    marker = paths.parked.parent / f"desktop-{instance()}.initialized"
    if action == "setup" and marker.is_file():
        return {"created": False}
    exists = _owned(paths.desktop, desktop=True)
    create = action != "remove-desktop" and not exists
    if create:
        _install(paths.desktop, desktop=True)
    elif action == "remove-desktop" and exists:
        paths.desktop.unlink()
    if not marker.exists():
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
    return {"created": create} if action == "setup" else {"desktop": paths.desktop.exists()}


def _apply(action, paths):
    if action in ("setup", "desktop", "remove-desktop"):
        return _desktop(action, paths)

    active = _owned(paths.login)
    parked = _owned(paths.parked)
    if active and parked:
        raise ValueError("登入及停用位置均有 Pulsar 捷徑，請先檢查兩個位置。")
    if action == "enable" and not active:
        if parked:
            paths.login.parent.mkdir(parents=True, exist_ok=True)
            paths.parked.rename(paths.login)
        else:
            _install(paths.login)
    elif action == "disable" and active:
        paths.parked.parent.mkdir(parents=True, exist_ok=True)
        paths.login.rename(paths.parked)
    elif action == "remove" and (active or parked):
        (paths.login if active else paths.parked).unlink()
    return {
        "supported": True,
        "installed": paths.login.exists() or paths.parked.exists(),
        "enabled": paths.login.exists(),
        "detail": "",
    }


def _windows(action, port):
    if sys.platform != "win32":
        raise ValueError("登入自動啟動僅適用於 Windows 本機版。")
    if port != 8765 or db.folder() != (db.ROOT / "data").resolve():
        raise ValueError("Windows 捷徑適用於預設連接埠 8765 及專案的 data 目錄。")
    import pythoncom

    # FastAPI runs synchronous handlers on pooled threads, each with its own COM apartment.
    with _lock:
        pythoncom.CoInitialize()
        try:
            return _apply(action, locations())
        except pythoncom.com_error:
            raise ValueError("Windows 無法讀寫 Pulsar.lnk，請檢查同名捷徑及權限。") from None
        finally:
            pythoncom.CoUninitialize()


def manage(action, *, port=8765):
    try:
        return _windows(action, port)
    except (OSError, ImportError, ValueError) as exc:
        detail = (
            str(exc)
            if isinstance(exc, ValueError)
            else "無法存取 Windows 捷徑，請確認權限與安裝環境。"
        )
        if action == "status":
            return {"supported": False, "installed": False, "enabled": False, "detail": detail}
        raise ValueError(detail) from None


def setup(*, no_schedule=False):
    """A desktop conflict must not prevent reading or change the sign-in shortcut."""
    try:
        state = manage("setup")
    except ValueError as exc:
        print(f"桌面捷徑設定未完成。{exc}", file=sys.stderr)
    else:
        print("已建立 Pulsar 桌面捷徑。" if state["created"] else "保留目前的桌面捷徑設定。")
    print(f"正在啟動或沿用本機 Pulsar，準備開啟 {URL}", flush=True)
    launch(open_browser=True, no_schedule=no_schedule)
    print("Pulsar 已就緒。可關閉此視窗，日後從網頁的「系統設定」關閉 Pulsar。")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=[
            "setup",
            "status",
            "enable",
            "disable",
            "remove",
            "desktop",
            "remove-desktop",
            "open",
        ],
    )
    parser.add_argument("--no-schedule", action="store_true", help="安裝後啟動時先暫停排程")
    args = parser.parse_args()
    action = args.action
    if args.no_schedule and action != "setup":
        parser.error("--no-schedule 僅適用於 setup。")
    try:
        if action == "setup":
            setup(no_schedule=args.no_schedule)
            return
        if action == "open":
            launch(open_browser=True)
            return
        state = manage(action)
        if "desktop" in state:
            print("桌面捷徑已建立" if state["desktop"] else "桌面捷徑已移除")
        elif not state["supported"]:
            raise ValueError(state["detail"])
        else:
            mode = "已啟用" if state["enabled"] else ("已停用" if state["installed"] else "未安裝")
            print("Pulsar · Windows 登入時自動啟動", mode)
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
