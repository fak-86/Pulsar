"""Short-lived PDF-to-plain-text process launched by ai_fulltext."""

import io
import re
import sys

from pypdf import PdfReader


def main() -> None:
    reader = PdfReader(io.BytesIO(sys.stdin.buffer.read(18 * 1024**2)))
    pages = []
    for i, page in enumerate(reader.pages):
        if i >= 40:
            break
        pages.append(page.extract_text()[:16000])
    text = re.split(r"(?im)^\s*(?:references|bibliography)\s*$", "\n".join(pages))[0]
    sys.stdout.buffer.write(text.encode("utf-8", errors="replace"))


if __name__ == "__main__":
    main()
