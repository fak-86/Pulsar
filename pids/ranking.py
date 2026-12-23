"""Deterministic ranking, independent of I/O. No model calls on the candidate pool."""

import re
from collections import Counter
from functools import lru_cache
from urllib.parse import urlsplit

from . import dedupe
from .chinese import GLOSSARY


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


# Words that mark a release or launch, against customer stories and essays.
_LAUNCH = re.compile(
    r"\b(?:introducing|announc\w+|launch\w*|releas\w+|unveil\w*|open[- ]sourc\w+|available|"
    r"new|next generation|meet|v?\d+\.\d+)\b|推出|發表|發布|上線|開源|開放",
    re.IGNORECASE,
)
_STORY = re.compile(r"^how\b|\bcustomer\b|\bcase study\b", re.IGNORECASE)
NEWS = "新聞"
DISCOVERY = "意外發現"
NEWS_POOL = 40
SHORTLIST = 40
POPULAR_STARS = 100
POPULAR_VOTES = 50


def heat(meta):
    """0 to 2 for a repository's stars, so popular projects rank above unknown ones."""
    stars = int(meta.get("stars") or 0)
    return (stars >= 100) + (stars >= 1000)


def popularity(item):
    """Stars, or Hacker News points on a comparable scale, to order finds outside the topics."""
    meta = item["meta"]
    return max(int(meta.get("stars") or 0), 20 * int(meta.get("votes") or 0))


def crowd(meta):
    """How many people already like it, in words, or nothing when too few do."""
    if (stars := int(meta.get("stars") or 0)) >= POPULAR_STARS:
        return f"GitHub 上有 {stars:,} 顆星"
    if (votes := int(meta.get("votes") or 0)) >= POPULAR_VOTES:
        return f"Hacker News 上有 {votes:,} 票"
    return ""


def explain(*parts):
    return "，".join(p for p in parts if p) + "。"


_WORD = re.compile(r"[a-z][a-z0-9+-]{3,}")
_COMMON = frozenset(
    [
        "with",
        "from",
        "into",
        "that",
        "this",
        "towards",
        "toward",
        "through",
        "using",
        "based",
        "your",
        "their",
        "what",
        "when",
        "where",
        "model",
        "models",
        "learning",
        "data",
        "large",
        "language",
        "system",
        "systems",
        "framework",
        "approach",
        "method",
        "introducing",
        "efficient",
        "open",
        "source",
        "github",
    ]
)


def title_words(title):
    return set(_WORD.findall(title.casefold())) - _COMMON


def taste(item, adjustments):
    """How far the reader's saves move this item, at most 2.5 points either way."""
    words = sum(adjustments.get(("word", w), 0) for w in title_words(item["title"]))
    return round(
        adjustments.get(item["topics"][0], 0)
        + adjustments.get(("kind", item["kind"]), 0) / 2
        + max(-1, min(1, words)),
        2,
    )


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
    item["_explore"] = item["_popular"] = False
    item["_blocked"] = blocked
    if not matches:
        item["score"] = 0
        # A project without a description gives an editor nothing to judge.
        described = item["kind"] != "repo" or len(item["excerpt"]) >= 20
        item["_popular"] = (
            not blocked and described and item["kind"] != "news" and bool(crowd(meta))
        )
        item["reason"] = explain(
            "含有你設定的排除詞，或缺少必要詞" if blocked else "沒有提到你追蹤的主題",
            crowd(meta),
        )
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
            item["reason"] = explain(
                f"不在你追蹤的主題內，但和開發工具有關（{'、'.join(terms[:3])}）", crowd(meta)
            )
        return
    priority = max(m[1] for m in matches)
    relevance = max(m[2] for m in matches)
    popular = heat(meta) if item["kind"] == "repo" else 0
    delta = taste(item, adjustments) if cfg.learn else 0
    item["score"] = round(
        cfg.weight_priority * priority
        + cfg.weight_relevance * relevance
        + cfg.weight_code * code
        + cfg.weight_evidence * evidence
        + popular
        + delta,
        2,
    )
    terms = list(dict.fromkeys(w for m in matches for w in m[3] + m[4]))
    item["reason"] = explain(
        f"屬於你追蹤的「{names[0]}」", f"提到 {'、'.join(terms[:3])}", crowd(meta)
    )


def signs(item, topics):
    """What a title is about: followed keywords, and other words that are not part of them."""
    heading = " ".join([item["title"], *item["tags"]]).casefold()
    phrases = {
        w.casefold() for t in topics if t.enabled for w in hits(heading, t.keywords + t.preferences)
    }
    return phrases, title_words(item["title"]) - set(" ".join(phrases).split())


def kinship(item, liked, frequency, total, topics):
    """One sentence tying an item to something the reader liked, or nothing.

    Only distinctive terms count: one shared keyword, or two shared title words, that few of
    the week's items mention. `liked` holds (item, phrases, words), most recent first.
    """
    phrases, words = signs(item, topics)
    rare = max(3, total * 0.02)
    best = None
    for other, their_phrases, their_words in liked:
        if other["id"] == item["id"]:
            continue
        shared = sorted(w for w in phrases & their_phrases if frequency[w] <= rare)
        common = sorted(w for w in words & their_words if frequency[w] <= rare)
        strength = 2 * len(shared) + len(common)
        if strength >= 2 and (best is None or strength > best[0]):
            best = (strength, other, shared or common)
    if not best:
        return ""
    _, other, terms = best
    title = re.split(r"[:：]\s", other["title"])[0]
    title = title if len(title) <= 40 else title[:39] + "…"
    how = "收藏的" if other["feedback"]["saved"] else "標過「值得讀」的"
    named = "、".join(dict.fromkeys(GLOSSARY.get(t, t) for t in terms[:2]))
    return f"你{how}〈{title}〉也和「{named}」有關。"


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


def _originals(items, cfg):
    """Drop copies of a project when the digest pool also holds the original."""
    repos = [
        found
        for it in items
        if it["kind"] == "repo"
        and it.get("event_type") == "created"
        and (
            found := dedupe.parse(
                it["id"], it["url"], it["excerpt"], it["meta"].get("stars"), it["published"]
            )
        )
    ]
    copies = dedupe.redundant(repos, cfg.fork_min_stars)
    return [
        it
        for it in items
        if not (it["kind"] == "repo" and it.get("event_type") == "created" and it["id"] in copies)
    ]


def headline_rank(item):
    """How much an announcement looks like news, when no model is there to choose."""
    title = item["title"]
    return (
        2 * bool(_LAUNCH.search(title)) - 2 * bool(_STORY.search(title)) + bool(item["topics"]),
        item["published"],
        item["event_id"],
    )


def picked(name, offered, limit, choose):
    """The editor's choice, each with its own reason, or none when it gave nothing usable."""
    if not choose or not offered or not limit:
        return []
    chosen = {}
    for position, why in choose(name, offered, min(limit, len(offered))) or []:
        if 0 <= position < len(offered) and len(chosen) < limit:
            chosen.setdefault(position, why)
    if chosen and len(offered) <= limit:
        # Everything fits, so the editor only explains and orders.
        chosen |= {p: "" for p in range(len(offered)) if p not in chosen}
    for position, why in chosen.items():
        offered[position]["why"] = why
    return [offered[p] for p in chosen]


def headlines(items, limit, choose=None):
    """The week's announcements from official sources, whether or not a topic matches.

    Without a usable choice, title rules apply with at most two per source.
    """
    news = [i for i in items if i["kind"] == "news" and (i["topics"] or not i["_blocked"])]
    news = sorted(news, key=headline_rank, reverse=True)[:NEWS_POOL]
    if not news or not limit:
        return []
    chosen = picked(NEWS, news, limit, choose)
    if not chosen:
        per_source = Counter()
        for item in news:
            if len(chosen) < limit and per_source[item["source"]] < 2:
                per_source[item["source"]] += 1
                chosen.append(item)
    for item in chosen:
        if not item["topics"]:
            item["reason"] = "官方發布的重要消息。"
    return chosen


def shortlist(ranked, size=SHORTLIST):
    """The best candidates with papers and projects both represented, in ranking order."""
    papers = [i for i in ranked if i["kind"] == "paper"]
    others = [i for i in ranked if i["kind"] != "paper"]
    share = max(size // 2, size - len(others))
    kept = {i["id"] for i in papers[:share]}
    kept |= {i["id"] for i in others[: size - len(kept)]}
    return [i for i in ranked if i["id"] in kept]


def select(items, cfg, choose=None):
    """News first, then up to topic_limit items per topic, then finds outside them.

    `choose(name, offered, limit)` may return (position, why) for the most interesting items.
    Without it the ranking order decides, and only one find is included.
    """
    ranked = sorted(
        _originals(list(group(items)), cfg),
        key=lambda i: (i["score"], i["_preferred"], i["_evidence"], i["published"], i["event_id"]),
        reverse=True,
    )
    ranked = [i for i in ranked if i["feedback"]["rating"] not in ("irrelevant", "duplicate")]
    chosen = headlines(ranked, cfg.news_limit, choose)
    for item in chosen:
        item["section"] = NEWS
    eligible = []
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
        if item["_explore"] or item["_popular"] or item["kind"] == "discovery":
            if item["score"] > 0 or item["_popular"]:
                discoveries.append(item)
        elif item["kind"] != "news" and item["topics"] and item["score"] >= cfg.min_score:
            eligible.append(item)
    counts = Counter()
    taken = set()
    for name in dict.fromkeys(topic for item in eligible for topic in item["topics"]):
        # Items about this topic first, then those that merely touch on it.
        offered = [i for i in eligible if name in i["topics"] and i["id"] not in taken]
        offered.sort(key=lambda i: i["topics"][0] != name)
        best = picked(name, shortlist(offered), cfg.topic_limit, choose)
        for item in best or offered[: cfg.topic_limit]:
            item["section"] = name
            taken.add(item["id"])
            counts[name] += 1
            chosen.append(item)
    discoveries = [
        i for i in discoveries if not any(counts[t] >= cfg.topic_limit for t in i["topics"])
    ]
    unseen = [i for i in discoveries if not i["feedback"]["saved"]]
    famous = sorted(unseen, key=popularity, reverse=True)[:SHORTLIST]
    # Popularity alone can be bought, so without an editor only the scored finds qualify.
    finds = picked(DISCOVERY, famous, cfg.topic_limit, choose)
    for item in finds or [i for i in discoveries if i["score"] > 0][:1]:
        if item["kind"] != "repo" or item["_explore"]:
            item["kind"] = "discovery"
        item["section"] = ""
        chosen.append(item)
    return chosen
