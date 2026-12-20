"""Deterministic ranking, independent of I/O. No model calls on the candidate pool."""

import re
from collections import Counter
from functools import lru_cache
from urllib.parse import urlsplit


@lru_cache(2048)
def pattern(word):
    return re.compile(r"(?<![a-z0-9])" + re.escape(word.casefold()) + r"(?![a-z0-9])")


def contains(text, word):
    normalized = word.casefold()
    return normalized in text and (
        not normalized.isascii() or pattern(word).search(text) is not None
    )


def hits(text, words):
    return [w for w in words if contains(text, w)]


DEV_TERMS = (
    "compiler",
    "terminal",
    "database",
    "visualization",
    "developer",
    "tool",
    "tools",
    "library",
    "debugging",
    "testing",
    "benchmark",
    "build",
    "runtime",
    "frontend",
    "backend",
    "code review",
    "cuda",
    "linux",
    "programming",
    "compression",
    "deployment",
    "playwright",
    "editor",
    "framework",
    "documentation",
    "productivity",
    "open-source",
    "simulator",
    "git",
    "api",
    "docker",
    "workflow",
    "plugin",
    "extension",
    "package",
    "graphics",
    "visualizer",
    "ffmpeg",
    "開發",
    "工具",
)


def match(item, topics):
    heading = " ".join([item["title"], *item["tags"]]).casefold()
    body = item["excerpt"].casefold()
    full = heading + " " + body + " " + str(item["meta"].get("license") or "").casefold()
    matches = []
    blocked = False
    for topic in topics:
        if not topic.enabled:
            continue
        if any(contains(full, w) for w in topic.exclude):
            blocked = True
            continue
        direct = hits(heading, topic.keywords)
        terms = direct or hits(body, topic.keywords) or hits(full, topic.related)
        if not terms:
            continue
        if not all(contains(full, w) for w in topic.required):
            blocked = True
            continue
        preferred = hits(full, topic.preferences)
        relevance = 5 if direct else (3 if hits(body, topic.keywords) else 2)
        matches.append(
            (topic.name, topic.priority, min(5, relevance + bool(preferred)), terms, preferred)
        )
    return matches, blocked, full


def score(item, topics, cfg, adjustments):
    matches, blocked, full = match(item, topics)
    meta = item["meta"]
    code = int(
        item["kind"] == "repo" or any(urlsplit(u).hostname == "github.com" for u in item["links"])
    )
    code += int(
        any(
            w in full
            for w in (
                "examples/",
                "quickstart",
                "quick start",
                "pretrained weights",
                "model weights",
                "demo:",
                "pip install",
            )
        )
    )
    evidence = int(item["kind"] in ("paper", "news"))
    evidence += int(
        (item["event_type"] == "release" and len(item["excerpt"]) >= 100)
        or any(w in full for w in ("benchmark", "dataset", "ablation", "experiment"))
    )
    matches.sort(key=lambda m: (m[1], m[2], bool(m[4])), reverse=True)
    names = [m[0] for m in matches]
    item["topics"] = names
    item["_preferred"] = sum(bool(m[4]) for m in matches)
    item["_evidence"] = evidence
    item["_explore"] = False
    if not matches:
        item["score"] = 0
        item["reason"] = "未命中啟用中的主題或條件不符"
        if (
            not blocked
            and (item["kind"] == "discovery" or meta.get("discovery"))
            and (terms := hits((item["title"] + " " + item["excerpt"]).casefold(), DEV_TERMS))
        ):
            item["_explore"] = True
            item["score"] = (
                min(3, len(terms))
                + code
                + bool(meta.get("license"))
                + bool(len(item["excerpt"]) >= 80)
                + bool(meta.get("language"))
                + bool(meta.get("votes"))
            )
            item["reason"] = (
                "意外發現 · 主題外的開發工具線索（"
                + "、".join(terms[:3])
                + "），功能仍需查看原始來源確認"
            )
        return
    priority = max(m[1] for m in matches)
    relevance = max(m[2] for m in matches)
    delta = adjustments.get(names[0], 0) if cfg.learn else 0
    item["score"] = round(
        cfg.weight_priority * priority
        + cfg.weight_relevance * relevance
        + cfg.weight_code * code
        + cfg.weight_evidence * evidence
        + delta,
        2,
    )
    terms = list(dict.fromkeys(w for m in matches for w in m[3] + m[4]))
    item["reason"] = (
        f"命中 {'、'.join(terms[:6])} · 相關 {relevance} / 優先 {priority} / 可實作 {code} / 證據 {evidence}"
    )
    if delta:
        item["reason"] += f" / 回饋 {delta:+.2f}"


def identity(url):
    p = urlsplit(url)
    host = (p.hostname or "").lower().removeprefix("www.")
    path = p.path.strip("/")
    if host in ("arxiv.org", "export.arxiv.org"):
        path = re.sub(r"^(?:abs|pdf|html)/", "", path)
        return ("arxiv", re.sub(r"(?:v\d+)?(?:\.pdf)?$", "", path))
    if host == "github.com":
        return ("github", "/".join(path.split("/")[:2]).removesuffix(".git").lower())
    return (host, path, p.query)


def group(items):
    """Union only explicit original URLs and stable IDs, not shared project names or tags."""
    items = list(items)
    parent = list(range(len(items)))

    def find(i):
        while i != parent[i]:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    index = {}
    for i, it in enumerate(items):
        for key in [("item", it["id"]), identity(it["url"])]:
            parent[find(i)] = find(index.setdefault(key, i))
    for i, it in enumerate(items):
        if it["kind"] not in ("news", "paper", "discovery"):
            continue
        for link in it["links"]:
            key = identity(link)
            if key in index and (key[0] in ("github", "arxiv") or it["kind"] == "discovery"):
                parent[find(i)] = find(index[key])
                if it["kind"] == "discovery":
                    break
    groups = {}
    for i, it in enumerate(items):
        groups.setdefault(find(i), []).append(it)
    for members in groups.values():
        winner = max(
            members,
            key=lambda e: (
                e["kind"] != "discovery",
                e["score"],
                e["kind"] == "paper",
                e["published"],
            ),
        )
        item = winner.copy()
        item["_events"] = [m["event_id"] for m in members]
        item["topics"] = list(dict.fromkeys(t for m in [winner, *members] for t in m["topics"]))
        item["links"] = list(
            dict.fromkeys(u for m in members for u in [m["url"], *m["links"]] if u != item["url"])
        )
        paper = next((m for m in members if m["kind"] == "paper"), None)
        if paper and paper != winner:
            item["_paper"] = paper
        yield item


def select(items, cfg):
    ranked = sorted(
        group(items),
        key=lambda i: (i["score"], i["_preferred"], i["_evidence"], i["published"], i["event_id"]),
        reverse=True,
    )
    kinds = Counter()
    topics = Counter()
    chosen = []
    discoveries = []
    for item in ranked:
        # Promotional repositories often add unrelated developer tags. Keep them
        # searchable without including explicit adult offers in the weekly email.
        if item["kind"] in {"repo", "discovery"} and re.search(
            r"18\s*\+|\b(?:nsfw|adult[ -]only|xxx|porn|uncensored)\b",
            " ".join([item["title"], item["excerpt"], *item["tags"]]),
            re.IGNORECASE,
        ):
            continue
        if item["feedback"]["rating"] in ("irrelevant", "duplicate"):
            continue
        if item["_explore"] or item["kind"] == "discovery":
            if item["score"] > 0:
                discoveries.append(item)
            continue
        if not item["topics"] or item["score"] < cfg.min_score:
            continue
        if any(topics[t] >= cfg.topic_limit for t in item["topics"]):
            continue
        kind = item["kind"]
        if kinds[kind] >= 3:
            continue
        item["kind"] = kind
        kinds[kind] += 1
        topics.update(item["topics"])
        chosen.append(item)
    for discovery in discoveries:
        if not any(topics[t] >= cfg.topic_limit for t in discovery["topics"]):
            discovery["kind"] = "discovery"
            chosen.append(discovery)
            break
    return chosen
