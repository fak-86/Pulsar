"""Read versioned arXiv metadata through the public Atom API."""

import re
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from urllib.parse import urlencode

from pids.schema import Candidate, Source

from .feeds import compact, references
from .network import SourceError, fetch

ENDPOINT = "https://export.arxiv.org/api/query"
DEFAULT_CATEGORIES = "cs.AI,cs.CV,cs.CL,cs.LG,eess.AS,cs.RO"
PAGE_SIZE = 1000
MAX_PAGES = 5
_lock = threading.Lock()
_last_call = 0.0
_PAPER_ID = re.compile(r"/abs/((?:[a-zA-Z.-]+/\d{7}|\d{4}\.\d{4,5}))(v\d+)?$")
_ATOM = "{http://www.w3.org/2005/Atom}"


def categories(text: str) -> list[str]:
    cats = list(dict.fromkeys(re.split("[,、\\s]+", text or DEFAULT_CATEGORIES)))
    if len(cats) > 20 or not all(re.fullmatch(r"[a-z-]+(?:\.[A-Za-z-]+)?", cat) for cat in cats):
        raise ValueError("arXiv 分類以逗號分隔，例 cs.AI,cs.CV，最多 20 個")
    return cats


def _page(url: str) -> bytes:
    # arXiv requires one connection and >= 3 seconds between API requests.
    global _last_call
    with _lock:
        wait = _last_call + 3.1 - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            return fetch(url, timeout=30)
        finally:
            _last_call = time.monotonic()


def _parse(raw: bytes) -> tuple[list[Candidate], int]:
    root = ET.fromstring(raw)
    count = root.findtext("{http://a9.com/-/spec/opensearch/1.1/}totalResults")
    if root.tag != _ATOM + "feed" or count is None:
        raise SourceError("arXiv 未提供有效查詢結果，請確認分類")
    papers = []
    for entry in root.findall(_ATOM + "entry"):
        match = _PAPER_ID.search(entry.findtext(_ATOM + "id", ""))
        if not match:
            raise SourceError("arXiv 未提供有效論文識別碼")
        base, version = match.groups()
        version = version or ""
        first = datetime.fromisoformat(entry.findtext(_ATOM + "published", ""))
        updated = datetime.fromisoformat(entry.findtext(_ATOM + "updated", first.isoformat()))
        revision = version not in {"", "v1"}
        text = compact(entry.findtext(_ATOM + "summary", ""), 8000)
        tags = [node.get("term") for node in entry.findall(_ATOM + "category") if node.get("term")]
        authors = [
            compact(node.text)
            for node in entry.findall(_ATOM + "author/" + _ATOM + "name")
            if node.text
        ]
        papers.append(
            Candidate(
                key="arxiv:" + base,
                kind="paper",
                title=compact(entry.findtext(_ATOM + "title", ""), 500),
                url="https://arxiv.org/abs/" + base + version,
                published=updated if revision else first,
                version=version,
                event_type="revision" if revision else "published",
                excerpt=text,
                tags=tags,
                links=references(text),
                meta={
                    "first_published": first.isoformat(),
                    "authors": authors,
                    "categories": tags,
                    "pdf_url": "https://arxiv.org/pdf/" + base + version,
                },
            )
        )
    return papers, int(count)


def papers(source: Source, since: datetime) -> list[Candidate]:
    query = " OR ".join("cat:" + c for c in categories(source.query))
    results = []
    offset = 0
    for _ in range(MAX_PAGES):
        params = urlencode(
            {
                "search_query": query,
                "sortBy": "lastUpdatedDate",
                "sortOrder": "descending",
                "start": offset,
                "max_results": PAGE_SIZE,
            }
        )
        items, total = _parse(_page(ENDPOINT + "?" + params))
        if not items and total > offset:
            raise SourceError("arXiv 分頁暫時無法取得，請稍後重試")
        results.extend(p for p in items if p.published >= since)
        offset += len(items)
        if offset >= total or (items and items[-1].published < since):
            break
    return results
