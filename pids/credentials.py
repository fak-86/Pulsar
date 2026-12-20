"""Write-only local overrides. Deliberately separate from exported profiles and SQLite."""

import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv

from .db import ROOT, folder

NAMES = {
    "X_BEARER_TOKEN",
    "GITHUB_TOKEN",
    "CUSTOM_API_BASE_URL",
    "OLLAMA_BASE_URL",
    "CUSTOM_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "NVIDIA_API_KEY",
    "DISCORD_BOT_TOKEN",
    "GMAIL_APP_PASSWORD",
}


# Keys of AI sources added in the web page, named after their source id.
_SOURCE_KEY = re.compile(r"AI_KEY_[A-Z0-9_]{1,48}")


def allowed(name: str) -> bool:
    return name in NAMES or bool(_SOURCE_KEY.fullmatch(name))


def path() -> Path:
    return folder() / (".secrets.dpapi" if os.name == "nt" else ".secrets.json")


def values():
    if not path().exists():
        return {}
    raw = path().read_bytes()
    if os.name == "nt":
        import win32crypt

        raw = win32crypt.CryptUnprotectData(raw, None, None, None, 1)[1]
    return json.loads(raw)


def load():
    load_dotenv(ROOT / ".env", interpolate=False)
    for k, v in values().items():
        if allowed(k):
            os.environ[k] = v


def flags():
    names = NAMES | {k for k in os.environ if _SOURCE_KEY.fullmatch(k)}
    return {k: bool(os.environ.get(k)) for k in sorted(names)}


def update(patch):
    if any(
        not allowed(k) or len(v) > 4096 or any(ord(c) < 32 for c in v) for k, v in patch.items()
    ):
        raise ValueError("不支援的憑證欄位或格式")
    target = path()
    tmp = target.with_suffix(".tmp")
    content = json.dumps(values() | patch).encode()
    if os.name == "nt":
        import win32crypt

        content = win32crypt.CryptProtectData(content, "Pulsar", None, None, None, 1)
    with open(tmp, "wb", opener=lambda f, flags: os.open(f, flags, 0o600)) as out:
        out.write(content)
    tmp.replace(target)
    os.environ.update(patch)
    return flags()
