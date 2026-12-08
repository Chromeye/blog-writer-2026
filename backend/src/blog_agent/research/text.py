"""Text helpers for fetched pages and LLM prompt formatting."""

import re
from collections.abc import Sequence

import trafilatura
from bs4 import BeautifulSoup

from blog_agent.research.types import ResearchDoc

WALL_MARKERS = (
    "authwall",
    "sign in to view",
    "join linkedin",
    "log in to continue",
    "enable javascript",
    "verify you are human",
)
MIN_CHARS = 800

_IMG = re.compile(r"Image \d+(:[^\n]*)?")


def html_to_text(html: str | None) -> str | None:
    if not html:
        return None
    text = trafilatura.extract(html, include_tables=True, include_links=False)
    if text:
        return text
    return BeautifulSoup(html, "html.parser").get_text(" ", strip=True)


def normalize_title(title: str | None) -> str:
    title = (title or "").lower().split(" | ")[0]
    return " ".join(title.split())


def is_bad(text: str | None) -> bool:
    if not text or len(text) < MIN_CHARS:
        return True
    head = text[:2000].lower()
    return any(m in head for m in WALL_MARKERS)


def clean_text(text: str | None, min_words: int = 3) -> str | None:
    if not text:
        return text
    text = _IMG.sub("", text)
    seen: set[str] = set()
    out: list[str] = []
    for line in text.splitlines():
        line = " ".join(line.split())
        if len(line.split()) < min_words or line in seen:
            continue
        seen.add(line)
        out.append(line)
    return "\n".join(out)


def format_docs(docs: Sequence[ResearchDoc], max_doc_chars: int) -> str:
    """Format docs for an LLM prompt, capping each article at max_doc_chars."""
    return "\n\n".join(
        f"<title>{d['title']}</title>\n<link>{d['url']}</link>\n"
        f"<article>{d['raw'][:max_doc_chars]}</article>"
        for d in docs
    )
