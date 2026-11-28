"""마크다운·일반 텍스트."""

from __future__ import annotations

from pathlib import Path

from ..markdown import markdown_to_blocks
from ..schema import ParsedDoc


class TextParser:
    name = "text"
    suffixes = (".md", ".markdown", ".txt")

    def available(self) -> bool:
        return True

    def parse(self, path: str, pages: set[int] | None = None) -> ParsedDoc:
        raw = Path(path).read_bytes()
        for enc in ("utf-8-sig", "cp949"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            text = raw.decode("utf-8", errors="replace")
        return ParsedDoc(source=str(path), engine=self.name, blocks=markdown_to_blocks(text))
