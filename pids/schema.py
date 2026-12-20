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


class Settings(Config):
    daily_time: Clock = "09:00"
    weekly_time: Clock = "20:00"
    weekday: int = Field(default=6, ge=0, le=6)
    min_score: float = Field(default=8, ge=0, le=140)
    topic_limit: int = Field(default=3, ge=1, le=10)
    weight_relevance: Weight = 1
    weight_priority: Weight = 1
    weight_code: Weight = 1
    weight_evidence: Weight = 1
    learn: bool = True
    ai_provider: Literal[
        "disabled", "mock", "ollama", "openai", "anthropic", "gemini", "custom"
    ] = "disabled"
    ai_model: str = Field(default="", max_length=200)
    monthly_budget_usd: Price = 0
    input_usd_per_million: Price = 0
    output_usd_per_million: Price = 0
    fulltext: bool = True
    gmail_enabled: bool = False
    gmail_sender: str = Field(default="", max_length=320)
    gmail_recipient: str = Field(default="", max_length=320)
    discord_enabled: bool = False
    discord_channel: str = Field(default="", pattern=r"^\d{0,24}$")
    notify_errors: bool = False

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


class Bundle(Config):
    settings: Settings
    topics: list[Topic]
    sources: list[Source]
    projects: list[Project]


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
