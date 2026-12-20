"""Provider wire formats. Never pass raw provider errors or auth headers to the caller."""

import os
from dataclasses import dataclass

import httpx


class Unavailable(ValueError):
    """A display-safe reason to continue without an AI summary."""


MAX_OUTPUT = 1536
_ENDPOINTS = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "anthropic": "https://api.anthropic.com/v1/messages",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
}


def _base(*, local: bool) -> str:
    raw = (
        os.getenv("OLLAMA_BASE_URL") or "http://127.0.0.1:11434"
        if local
        else os.getenv("CUSTOM_API_BASE_URL", "")
    )
    try:
        url = httpx.URL(raw.strip())
    except httpx.InvalidURL:
        raise Unavailable("模型服務網址格式有誤。") from None
    if not url.host or url.userinfo or url.query or url.fragment:
        raise Unavailable("請設定不含帳密、查詢字串與片段的模型服務網址。")
    if local:
        if url.scheme not in {"http", "https"} or url.host not in {
            "localhost",
            "127.0.0.1",
            "::1",
            "host.docker.internal",
        }:
            raise Unavailable("Ollama 限連本機服務。")
    elif url.scheme != "https":
        raise Unavailable("自訂雲端模型服務需使用 HTTPS。")
    return str(url).rstrip("/")


def _cloud_tag(name: str) -> bool:
    return name.casefold().endswith((":cloud", "-cloud", "-cloud:latest"))


def models() -> list[str]:
    """List already installed local Ollama models. No downloads or account login."""
    try:
        with httpx.Client(timeout=5, trust_env=False, follow_redirects=False) as client:
            response = client.get(_base(local=True) + "/api/tags")
            response.raise_for_status()
            models = response.json()["models"]
            return sorted(
                model["name"]
                for model in models
                if not model.get("remote_host")
                and not model.get("remote_model")
                and not _cloud_tag(model["name"])
            )
    except Unavailable:
        raise
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        raise Unavailable("無法讀取 Ollama 模型清單，請確認服務已啟動。") from None


@dataclass(frozen=True)
class Provider:
    name: str
    model: str
    url: str

    @classmethod
    def load(cls, settings: dict) -> "Provider":
        name = settings.get("ai_provider", "disabled")
        model = settings.get("ai_model", "").strip()
        if name == "disabled":
            raise Unavailable("未啟用 AI 摘要。")
        if not model:
            raise Unavailable("請先填寫模型名稱。")
        if name == "ollama":
            if _cloud_tag(model):
                raise Unavailable("請選擇本機 Ollama 模型。")
            url = _base(local=True) + "/api/chat"
        elif name == "custom":
            url = _base(local=False) + "/chat/completions"
        elif name in _ENDPOINTS:
            url = _ENDPOINTS[name]
        else:
            raise Unavailable("尚未支援此模型服務。")
        return cls(name, model, url)

    @property
    def local(self) -> bool:
        return self.name == "ollama"

    def _headers(self) -> dict:
        if self.local:
            return {}
        key = os.getenv(f"{self.name.upper()}_API_KEY", "").strip()
        if not key or not key.isascii() or not key.isprintable():
            raise Unavailable("請檢查模型 API Key。")
        if self.name == "anthropic":
            return {"x-api-key": key, "anthropic-version": "2023-06-01"}
        return {"Authorization": f"Bearer {key}"}

    def validate(self) -> None:
        if self.local:
            installed = models()
            if self.model not in installed and f"{self.model}:latest" not in installed:
                raise Unavailable("找不到已安裝的本機 Ollama 模型，請確認模型名稱與版本。")
        self._headers()

    def payload(self, system: str, user: str, schema: dict) -> dict:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        data = {"model": self.model, "messages": messages}
        if self.local:
            data.update(
                format=schema,
                stream=False,
                options={"temperature": 0, "num_predict": MAX_OUTPUT, "num_ctx": 16384},
            )
        elif self.name == "anthropic":
            data.update(system=system, messages=messages[1:], max_tokens=MAX_OUTPUT)
        elif self.name == "openai":
            data.update(
                response_format={"type": "json_object"},
                max_completion_tokens=MAX_OUTPUT,
                store=False,
            )
        else:
            data["max_tokens"] = MAX_OUTPUT
        return data

    def request(self, payload: dict) -> dict:
        timeout = httpx.Timeout(120 if self.local else 60, connect=8)
        with httpx.Client(timeout=timeout, trust_env=False, follow_redirects=False) as client:
            response = client.post(self.url, headers=self._headers(), json=payload)
            response.raise_for_status()
            return response.json()

    def counts(self, data: dict) -> tuple[int, int] | None:
        if self.local:
            pair = (data.get("prompt_eval_count"), data.get("eval_count"))
        else:
            usage = data.get("usage") or {}
            if self.name == "anthropic":
                pair = (usage.get("input_tokens"), usage.get("output_tokens"))
            else:
                pair = (usage.get("prompt_tokens"), usage.get("completion_tokens"))
        if all(type(n) is int and 0 <= n < 1_000_000_000 for n in pair) and pair[0] > 0:
            return pair
        return None

    def content(self, data: dict) -> str:
        if self.local:
            return data["message"]["content"]
        if self.name == "anthropic":
            return "".join(c["text"] for c in data["content"] if c["type"] == "text")
        return data["choices"][0]["message"]["content"]
