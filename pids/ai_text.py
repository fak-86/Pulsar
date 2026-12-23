"""Short-lived HTML/Markdown-to-text process launched by ai_article.

Pages come from strangers, so every step takes one pass over the input and the caller
enforces a time limit. A hostile or malformed page can only cost its own summary.
"""

import re
import sys

from bs4 import BeautifulSoup, CData, NavigableString, Tag

ENOUGH = 20_000  # Characters. The caller keeps less than half of this.
README_INPUT = 300_000
_BLOCKS = {"h2", "h3", "p", "li"}
_DROP = {"nav", "footer", "aside", "script", "style", "form"}
_IMAGE = re.compile(r"!\[[^\[\]]{0,500}\]\([^)\n]{0,1000}\)")
_TAG = re.compile(r"<[^<>\n]+>")
_LINK = re.compile(r"\[([^\[\]\n]{0,500})\]\([^)\n]{0,1000}\)")


def page(html: str, loose: bool = False) -> str:
    """Headings, paragraphs and list items of the main text, one per line."""
    soup = BeautifulSoup(html, "html.parser")
    main = soup.find("article") or soup.find("main") or (soup.body if loose else None)
    if not main:
        return ""
    # Per tag: None when dropped, else (inside a block, inside a list item).
    state = {id(main): (False, False)}
    lines, size = [], 0
    for node in main.descendants:
        above = state[id(node.parent)]
        if isinstance(node, Tag):
            if above is None or node.name in _DROP:
                state[id(node)] = None
            elif node.name in _BLOCKS and not above[1]:
                lines.append([])
                state[id(node)] = (True, node.name == "li")
            else:
                state[id(node)] = above
        elif above and above[0] and type(node) in (NavigableString, CData):
            lines[-1].append(node)
            size += len(node)
            if size > ENOUGH:
                break
    joined = (" ".join(" ".join(parts).split()) for parts in lines)
    return "\n".join(line for line in joined if line)


def _uncomment(text: str) -> str:
    kept, position = [], 0
    while (start := text.find("<!--", position)) >= 0:
        end = text.find("-->", start + 4)
        if end < 0:
            break
        kept.append(text[position:start])
        position = end + 3
    return " ".join([*kept, text[position:]])


def readme(text: str) -> str:
    """Markdown without comments, images, tags and link targets."""
    text = _uncomment(text[:README_INPUT])
    text = _LINK.sub(r"\1", _TAG.sub(" ", _IMAGE.sub(" ", text)))
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)[:ENOUGH]


def main() -> None:
    raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    kind = sys.argv[1]
    text = readme(raw) if kind == "readme" else page(raw, loose=kind == "loose")
    sys.stdout.buffer.write(text.encode("utf-8", errors="replace"))


if __name__ == "__main__":
    main()
