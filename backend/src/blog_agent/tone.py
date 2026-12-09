"""Tone-of-voice samples, one folder per company, kept outside git."""

import random
import re
from dataclasses import dataclass
from pathlib import Path

_FRONT_MATTER = re.compile(
    r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL
)
_TITLE_LINE = re.compile(r"^title:[ \t]*(.+?)[ \t]*$", re.MULTILINE)
_H1 = re.compile(r"\A\s*#[ \t]+(.+?)[ \t]*(?:\r?\n|\Z)")


@dataclass
class ToneSample:
    title: str
    body: str


def normalize_sample(path: Path, raw: str) -> ToneSample:
    """Give every sample a title and a clean body, whatever its source format."""
    text = raw.removeprefix("﻿")
    title: str | None = None

    fm = _FRONT_MATTER.match(text)
    if fm:
        text = text[fm.end() :]
        m = _TITLE_LINE.search(fm.group(1))
        if m:
            title = m.group(1).strip().strip("\"'").strip() or None

    if title is None:
        h1 = _H1.match(text)
        if h1:
            title = h1.group(1)
            text = text[h1.end() :]

    if title is None:
        title = path.stem.replace("_", " ").replace("-", " ")

    body = re.sub(r"\n{3,}", "\n\n", text.strip())
    return ToneSample(title, body)


_SAFE_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")


class ToneLibrary:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _files(self, name: str) -> list[Path]:
        return sorted((self.root / name).glob("*.md"))

    def companies(self) -> list[str]:
        """Company folders `sample()` can select: lower-case safe names, not `default`."""
        if not self.root.is_dir():
            return []
        return sorted(
            p.name
            for p in self.root.iterdir()
            if p.is_dir() and p.name != "default" and _SAFE_NAME.fullmatch(p.name)
        )

    def sample(
        self, company: str, k: int = 5, rng: random.Random | None = None
    ) -> list[ToneSample]:
        name = company.lower()
        files = (_SAFE_NAME.fullmatch(name) and self._files(name)) or self._files(
            "default"
        )
        if not files:
            return []
        picked = (rng or random).sample(files, min(k, len(files)))
        return [normalize_sample(f, f.read_text(encoding="utf-8")) for f in picked]
