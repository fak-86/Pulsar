"""Provider wire formats. Never pass raw provider errors or auth headers to the caller."""

import os
import re
from dataclasses import dataclass

import httpx


class Unavailable(ValueError):
    """A display-safe reason to continue without an AI summary."""


# Reasoning models spend output tokens on thinking first; NVIDIA suggests at least 4,096.
MAX_OUTPUT = 4096
_TRUNCATED = "模型輸出達長度上限仍未完成回答。推理模型可能把額度用在思考，請改用非推理模型。"
_BASES = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    # NVIDIA NIM hosted API (build.nvidia.com), OpenAI compatible.
    "nvidia": "https://integrate.api.nvidia.com/v1",
}
KINDS = ("ollama", "openai", "anthropic", "gemini", "nvidia", "custom")
LABELS = {
    "ollama": "Ollama",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "gemini": "Gemini",
    "nvidia": "NVIDIA NIM",
    "custom": "自訂來源",
}
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "host.docker.internal"}
# Model catalogs also list embedding, speech and image models that cannot write a summary.
_NOT_CHAT = (
    "embed",
    "rerank",
    "tts",
    "whisper",
    "dall-e",
    "moderation",
    "transcribe",
    "realtime",
    "audio",
    "image",
)


def key_name(source_id: str, kind: str) -> str:
    """Built-in sources keep their historical variable; added sources get their own key."""
    if source_id == kind:
        return f"{kind.upper()}_API_KEY"
    return "AI_KEY_" + re.sub(r"[^A-Z0-9]", "_", source_id.upper())


def _base(raw: str, *, ollama: bool) -> str:
    if not raw.strip():
        raise Unavailable("請填寫模型服務網址。")
    try:
        url = httpx.URL(raw.strip())
    except httpx.InvalidURL:
        raise Unavailable("模型服務網址格式有誤。") from None
    if not url.host or url.userinfo or url.query or url.fragment:
        raise Unavailable("請設定不含帳密、查詢字串與片段的模型服務網址。")
    if url.scheme not in {"http", "https"}:
        raise Unavailable("模型服務網址需使用 HTTP 或 HTTPS。")
    if ollama and url.host not in _LOCAL_HOSTS:
        raise Unavailable("Ollama 限連本機服務。")
    if url.scheme == "http" and url.host not in _LOCAL_HOSTS:
        raise Unavailable("非本機的模型服務需使用 HTTPS。")
    return str(url).rstrip("/")


def _cloud_tag(name: str) -> bool:
    return name.casefold().endswith((":cloud", "-cloud", "-cloud:latest"))


def label(source: dict) -> str:
    kind = source.get("kind", "")
    return (source.get("name") or "").strip() or LABELS.get(kind, source.get("id", kind))


@dataclass(frozen=True)
class Provider:
    """One configured AI source: which service, which model and its own prices."""

    id: str
    name: str
    model: str
    base: str
    label: str
    input_price: float = 0
    output_price: float = 0

    @classmethod
    def from_source(cls, source: dict, *, need_model: bool = True) -> "Provider":
        kind = source.get("kind", "")
        sid = source.get("id") or kind
        model = (source.get("model") or "").strip()
        if kind not in KINDS:
            raise Unavailable("尚未支援此模型服務。")
        if need_model and not model:
            raise Unavailable("請先選擇模型。")
        raw = (source.get("base_url") or "").strip()
        if kind == "ollama":
            if _cloud_tag(model):
                raise Unavailable("請選擇本機 Ollama 模型。")
            base = _base(
                raw or os.getenv("OLLAMA_BASE_URL") or "http://127.0.0.1:11434", ollama=True
            )
        elif kind == "custom":
            # The first custom service predates source cards and kept its URL in the secrets.
            fallback = os.getenv("CUSTOM_API_BASE_URL", "") if sid == "custom" else ""
            base = _base(raw or fallback, ollama=False)
        else:
            base = _BASES[kind]
        prices = (source.get("input_usd_per_million", 0), source.get("output_usd_per_million", 0))
        return cls(sid, kind, model, base, label(source), *prices)

    @property
    def local(self) -> bool:
        """Runs on this machine: no budget, and private project context may be shared."""
        return self.name == "ollama" or (
            self.name == "custom" and httpx.URL(self.base).host in _LOCAL_HOSTS
        )

    @property
    def url(self) -> str:
        if self.name == "ollama":
            return self.base + "/api/chat"
        if self.name == "anthropic":
            return self.base + "/messages"
        return self.base + "/chat/completions"

    @property
    def key_name(self) -> str:
        return key_name(self.id, self.name)

    def _headers(self) -> dict:
        if self.name == "ollama":
            return {}
        key = os.getenv(self.key_name, "").strip()
        if not key and self.local:  # A local OpenAI-compatible server often needs no key.
            return {}
        if not key or not key.isascii() or not key.isprintable():
            raise Unavailable("請檢查模型 API Key。")
        if self.name == "anthropic":
            return {"x-api-key": key, "anthropic-version": "2023-06-01"}
        return {"Authorization": f"Bearer {key}"}

    def models(self) -> list[str]:
        """List what the service offers. Lists only; never downloads or bills."""
        if self.name == "ollama":
            return self._ollama_models()
        url = self.base + "/models"
        if self.name == "anthropic":
            url += "?limit=1000"
        try:
            with httpx.Client(timeout=15, trust_env=False, follow_redirects=False) as client:
                response = client.get(url, headers=self._headers())
                response.raise_for_status()
                names = {str(m["id"]).removeprefix("models/") for m in response.json()["data"]}
        except Unavailable:
            raise
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            hint = "請檢查 API Key" if code in {401, 403} else "請檢查服務網址"
            raise Unavailable(f"模型服務回傳 HTTP {code}，{hint}。") from None
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
            raise Unavailable("無法讀取模型清單，請確認服務網址與 API Key。") from None
        return sorted(
            name
            for name in names
            if name and len(name) <= 200 and not any(w in name.casefold() for w in _NOT_CHAT)
        )

    def _ollama_models(self) -> list[str]:
        try:
            with httpx.Client(timeout=5, trust_env=False, follow_redirects=False) as client:
                response = client.get(self.base + "/api/tags")
                response.raise_for_status()
                return sorted(
                    model["name"]
                    for model in response.json()["models"]
                    if not model.get("remote_host")
                    and not model.get("remote_model")
                    and not _cloud_tag(model["name"])
                )
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
            raise Unavailable("無法讀取 Ollama 模型清單，請確認服務已啟動。") from None

    def validate(self) -> None:
        if self.name == "ollama":
            installed = self._ollama_models()
            if self.model not in installed and f"{self.model}:latest" not in installed:
                raise Unavailable("找不到已安裝的本機 Ollama 模型，請確認模型名稱與版本。")
        self._headers()

    def payload(self, system: str, user: str, schema: dict) -> dict:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        data = {"model": self.model, "messages": messages}
        if self.name == "ollama":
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
        if self.name == "nvidia":
            # Nemotron and other NIM reasoning models think unless told not to; the schema
            # keeps the answer to the requested JSON fields. Both are dropped on a 400.
            data.update(
                chat_template_kwargs={"enable_thinking": False},
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "result", "schema": schema},
                },
            )
        return data

    def request(self, payload: dict) -> dict:
        timeout = httpx.Timeout(120 if self.local else 60, connect=8)
        with httpx.Client(timeout=timeout, trust_env=False, follow_redirects=False) as client:
            response = client.post(self.url, headers=self._headers(), json=payload)
            optional = {"chat_template_kwargs", "response_format"} & payload.keys()
            if self.name == "nvidia" and response.status_code == 400 and optional:
                # Not every hosted NIM model accepts template switches or JSON schemas.
                plain = {k: v for k, v in payload.items() if k not in optional}
                response = client.post(self.url, headers=self._headers(), json=plain)
            response.raise_for_status()
            return response.json()

    def counts(self, data: dict) -> tuple[int, int] | None:
        if self.name == "ollama":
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
        if self.name == "ollama":
            text, stop = data["message"].get("content"), data.get("done_reason")
            thought = data["message"].get("thinking")
        elif self.name == "anthropic":
            text = "".join(c["text"] for c in data["content"] if c["type"] == "text")
            stop, thought = data.get("stop_reason"), None
        else:
            choice = data["choices"][0]
            message = choice["message"]
            text, stop = message.get("content"), choice.get("finish_reason")
            thought = message.get("reasoning_content") or message.get("reasoning")
        if isinstance(text, list):  # Some OpenAI-compatible servers return content parts.
            text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
        text = text if isinstance(text, str) else ""
        if not text.strip() or stop in {"length", "max_tokens"} and "}" not in text:
            if stop in {"length", "max_tokens"}:
                raise Unavailable(_TRUNCATED)
            if thought:
                raise Unavailable("模型只回傳推理過程，沒有回答內容，請改用非推理模型。")
            raise Unavailable("模型回傳空白內容。")
        return text


def chain(settings: dict, only: str | None = None) -> list[Provider | tuple[str, Unavailable]]:
    """The fallback order. A misconfigured source stays in place so its reason is reported."""
    sources = {s["id"]: s for s in settings.get("ai_sources") or []}
    order = [only] if only else settings.get("ai_order") or []
    result: list[Provider | tuple[str, Unavailable]] = []
    for sid in order:
        source = sources.get(sid)
        if source is None:
            result.append((sid, Unavailable("找不到此 AI 來源，請先儲存設定。")))
            continue
        try:
            result.append(Provider.from_source(source))
        except Unavailable as exc:
            result.append((label(source), exc))
    return result


def models(source: dict) -> list[str]:
    return Provider.from_source(source, need_model=False).models()
