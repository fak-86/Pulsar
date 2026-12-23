"""Public configuration and ingestion boundary. UTC storage, Taipei calendar."""

from datetime import UTC, datetime, time, timedelta
from typing import Annotated, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

TZ = ZoneInfo("Asia/Taipei")
DAY = timedelta(days=1)
WEEK = 7 * DAY
YEAR = 365 * DAY
Name = Annotated[str, StringConstraints(min_length=1, max_length=160, strip_whitespace=True)]
Clock = Annotated[str, StringConstraints(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]
Weight = Annotated[float, Field(ge=0, le=10, allow_inf_nan=False)]
Price = Annotated[float, Field(ge=0, le=1_000_000, allow_inf_nan=False)]
Kind = Literal["news", "paper", "repo", "discovery"]


def now() -> datetime:
    return datetime.now(TZ)


def iso(stamp: datetime | None = None) -> str:
    return (stamp or now()).astimezone(UTC).isoformat(timespec="microseconds")


def public_link(value: str) -> str:
    parts = urlsplit(value)
    if (
        parts.scheme not in {"http", "https"}
        or not parts.hostname
        or parts.username is not None
        or any(ord(c) <= 32 or c in "<>\\" for c in value)
    ):
        raise ValueError("請提供有效的 HTTP(S) 網址")
    return value


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Topic(Config):
    id: int = 0
    name: Name
    description: str = Field(default="", max_length=4000)
    keywords: list[Name] = []
    related: list[Name] = []
    preferences: list[Name] = []
    exclude: list[Name] = []
    required: list[Name] = []
    priority: int = Field(default=3, ge=1, le=5)
    enabled: bool = True


class Project(Config):
    id: int = 0
    name: Name
    description: str = Field(default="", max_length=8000)
    share_cloud: bool = False


class Source(Config):
    id: int = 0
    name: Name
    kind: Literal["rss", "news", "arxiv", "github", "releases", "hn", "x"]
    url: str = Field(max_length=2048)
    query: str = Field(default="", max_length=1000)
    interval_hours: int = Field(default=24, ge=1, le=8760)
    enabled: bool = True
    _url = field_validator("url")(public_link)

    @model_validator(mode="before")
    @classmethod
    def paid_requires_opt_in(cls, data):
        if isinstance(data, dict) and data.get("kind") == "x" and "enabled" not in data:
            return {**data, "enabled": False}
        return data


class Candidate(BaseModel):
    key: str
    kind: Kind
    title: str
    url: str
    published: AwareDatetime | None
    excerpt: str = ""
    version: str = ""
    event_type: str = "published"
    links: list[str] = []
    tags: list[str] = []
    meta: dict = {}


AIKind = Literal["ollama", "openai", "anthropic", "gemini", "nvidia", "custom"]
SourceId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,39}$")]
_BUILTIN_AI = {"ollama", "openai", "anthropic", "gemini", "nvidia"}


class AISource(Config):
    """One AI service card. Keys stay in the local secrets file, never here."""

    id: SourceId
    kind: AIKind
    name: str = Field(default="", max_length=60)
    base_url: str = Field(default="", max_length=2048)
    model: str = Field(default="", max_length=200)
    input_usd_per_million: Price = 0
    output_usd_per_million: Price = 0

    @model_validator(mode="after")
    def id_matches_kind(self):
        if self.kind == "custom":
            if self.id != "custom" and not self.id.startswith("custom-"):
                raise ValueError("自訂來源的代號需以 custom- 開頭")
        elif self.id != self.kind:
            raise ValueError("內建 AI 來源的代號需與服務相同")
        return self


class Settings(Config):
    daily_time: Clock = "09:00"
    weekly_time: Clock = "20:00"
    weekday: int = Field(default=6, ge=0, le=6)
    min_score: float = Field(default=8, ge=0, le=140)
    topic_limit: int = Field(default=3, ge=1, le=10)
    news_limit: int = Field(default=5, ge=0, le=10)
    repo_min_stars: int = Field(default=20, ge=0, le=10_000_000)
    fork_min_stars: int = Field(default=1000, ge=0, le=10_000_000)
    weight_relevance: Weight = 1
    weight_priority: Weight = 1
    weight_code: Weight = 1
    weight_evidence: Weight = 1
    learn: bool = True
    ai_mode: Literal["disabled", "mock", "enabled"] = "disabled"
    ai_sources: list[AISource] = Field(default=[], max_length=30)
    ai_order: list[SourceId] = Field(default=[], max_length=30)
    monthly_budget_usd: Price = 0
    fulltext: bool = True
    discord_enabled: bool = False
    discord_channel: str = Field(default="", pattern=r"^\d{0,24}$")
    discord_inbox: bool = True
    notify_errors: bool = False
    cleanup_enabled: bool = True
    cleanup_days: int = Field(default=14, ge=7, le=3650)
    cleanup_keep: int = Field(default=100, ge=0, le=100_000)

    @model_validator(mode="before")
    @classmethod
    def drop_gmail_settings(cls, data):
        """Gmail delivery was removed; settings and profiles saved with it still load."""
        if isinstance(data, dict) and any(str(key).startswith("gmail_") for key in data):
            data = {k: v for k, v in data.items() if not str(k).startswith("gmail_")}
        return data

    @model_validator(mode="before")
    @classmethod
    def single_provider_settings(cls, data):
        """Settings saved before AI source cards named one provider and its prices."""
        if not isinstance(data, dict) or "ai_provider" not in data:
            return data
        data = dict(data)
        provider = data.pop("ai_provider")
        model = data.pop("ai_model", "")
        prices = {
            key: data.pop(key)
            for key in ("input_usd_per_million", "output_usd_per_million")
            if key in data
        }
        if provider == "mock":
            data.setdefault("ai_mode", "mock")
        elif provider in _BUILTIN_AI | {"custom"}:
            if not data.get("ai_sources"):
                data["ai_sources"] = [{"id": provider, "kind": provider, "model": model, **prices}]
            data.setdefault("ai_order", [provider])
            data.setdefault("ai_mode", "enabled")
        return data

    @model_validator(mode="after")
    def known_ai_order(self):
        ids = [source.id for source in self.ai_sources]
        if len(set(ids)) != len(ids):
            raise ValueError("AI 來源代號重複")
        if len(set(self.ai_order)) != len(self.ai_order) or not set(self.ai_order) <= set(ids):
            raise ValueError("備援順序只能包含已設定且不重複的 AI 來源")
        return self

    def cutoff(self, stamp: datetime, weekly: bool = True) -> datetime:
        local = stamp.astimezone(TZ)
        date = local.date()
        if weekly:
            date -= DAY * ((date.weekday() - self.weekday) % 7)
        hour = time.fromisoformat(self.weekly_time if weekly else self.daily_time)
        target = datetime.combine(date, hour, TZ)
        return target if target <= local else target - (WEEK if weekly else DAY)


class Feedback(Config):
    saved: bool = False
    later: bool = False
    read: bool = False
    rating: Literal["", "useful", "irrelevant", "duplicate", "missed"] = ""
    note: str = Field(default="", max_length=10000)


class Miss(Config):
    url: str = Field(max_length=2048)
    note: str = Field(default="", max_length=4000)
    _url = field_validator("url")(public_link)


def initial_topics():
    return [
        Topic(
            name="AI Agent",
            priority=5,
            description="工具選擇、協作、記憶與評估有哪些可重現的進展？",
            keywords=[
                "AI agent",
                "agents",
                "agentic",
                "MCP",
                "tool calling",
                "agent framework",
                "agent evaluation",
                "multi-agent",
                "model context protocol",
            ],
            related=["function calling", "tool use", "long-term memory"],
        ),
        Topic(
            name="電腦視覺",
            priority=5,
            description="如何更可靠地理解影片與實體環境？",
            keywords=[
                "computer vision",
                "object tracking",
                "pose estimation",
                "video understanding",
                "3D vision",
                "object detection",
                "action spotting",
                "physical AI",
            ],
            related=[
                "occlusion",
                "re-identification",
                "trajectory prediction",
                "depth estimation",
                "visual navigation",
            ],
            preferences=[
                "physical AI",
                "robotics",
            ],
        ),
        Topic(
            name="Physical AI",
            priority=5,
            description="感知如何轉化為可驗證的機器人行動？",
            keywords=[
                "physical AI",
                "robotics",
                "robot",
                "embodied AI",
                "VLA",
                "vision-language-action",
                "world model",
                "sim-to-real",
            ],
            related=["manipulation", "locomotion", "humanoid"],
        ),
        Topic(
            name="開源工具",
            priority=3,
            description="有哪些能改善開發流程的實用工具？",
            keywords=[
                "open source",
                "open-source",
                "developer tools",
                "CLI",
                "automation",
                "SDK",
                "toolkit",
                "devtools",
            ],
            related=["productivity", "self-hosted"],
        ),
    ]
