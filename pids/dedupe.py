"""Keep one GitHub repository per project.

Copies, ports and forks by other owners join the family of the project they copy: the
same repository name, a name that extends it (OpenSample-Android), or a description that
says it is based on, forked from, ported from or cloned from it. Only the repository with
the most stars is kept, plus any member with a notable following of its own: at least
``min_stars`` stars and half the stars of the leader. Repositories of one owner are
always separate projects, and so is work that is only "inspired by" another project.
"""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

SHARE = 0.5
PREFIX = 6
_BASED = re.compile(
    r"\b(?:based on|built on|fork(?:ed)?(?: of| from)?|port(?:ed)? (?:of|from)|"
    r"clone(?:d)? (?:of|from)|copy of|derived from|modified from)\s+"
    r"(?:https?://github\.com/)?(?:[\w.-]+/)?([\w.-]+)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Repo:
    key: object
    owner: str
    name: str
    description: str
    stars: int
    created: str


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def parse(key, url: str, description: str = "", stars=0, created: str = "") -> Repo | None:
    parts = urlsplit(url or "")
    if (parts.hostname or "").lower().removeprefix("www.") != "github.com":
        return None
    path = [p for p in parts.path.split("/") if p]
    if len(path) < 2:
        return None
    try:
        stars = int(stars or 0)
    except (TypeError, ValueError):
        stars = 0
    name = path[1].removesuffix(".git")
    return Repo(key, path[0].casefold(), name, description or "", stars, created or "")


def _based_on(repo: Repo) -> set[str]:
    return {norm(m[1]) for m in _BASED.finditer(repo.description)}


def related(a: Repo, b: Repo) -> bool:
    if a.owner == b.owner:
        return False
    if a.name.startswith(".") or b.name.startswith("."):
        return False  # .github and other profile repositories
    na, nb = norm(a.name), norm(b.name)
    if not na or not nb:
        return False
    if na == nb:
        return True
    if _extends(a.name, b.name) or _extends(b.name, a.name):
        return True
    return nb in _based_on(a) or na in _based_on(b)


def _extends(name: str, base: str) -> bool:
    """OpenSample-Android or opensamplev2 extends OpenSample; opensky does not make open-skydive."""
    name, base = _spaced(name), _spaced(base)
    if len(norm(base)) < PREFIX or not name.startswith(base) or name == base:
        return False
    rest = name[len(base) :]
    return rest.startswith("-") or re.fullmatch(r"v?\d+", rest) is not None


def _spaced(name: str) -> str:
    return re.sub(r"[-_. ]+", "-", name.casefold()).strip("-")


def redundant(repos: list[Repo], min_stars: int) -> set:
    """Keys of repositories that only repeat a project already kept."""
    parent = list(range(len(repos)))

    def find(i):
        while i != parent[i]:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(repos)):
        for j in range(i + 1, len(repos)):
            if related(repos[i], repos[j]):
                parent[find(i)] = find(j)
    families: dict[int, list[Repo]] = {}
    for i, repo in enumerate(repos):
        families.setdefault(find(i), []).append(repo)
    dropped = set()
    for members in families.values():
        if len(members) < 2:
            continue
        # Most stars wins; on a tie the earlier repository is the original.
        leader = min(members, key=lambda r: (-r.stars, r.created or "~", str(r.key)))
        bar = max(min_stars, leader.stars * SHARE)
        dropped.update(
            r.key for r in members if r is not leader and r.owner != leader.owner and r.stars < bar
        )
    return dropped
