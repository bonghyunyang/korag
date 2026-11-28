"""HWP·HWPX 엔진: syhwp (MIT, 순수 파이썬). PDF로 바꾸지 않고 원본을 바로 읽는다."""

from __future__ import annotations

from ..markdown import grid_to_markdown
from ..schema import Block, ParsedDoc


class SyhwpParser:
    name = "syhwp"
    suffixes = (".hwp", ".hwpx")

    def available(self) -> bool:
        try:
            import syhwp  # noqa: F401

            return True
        except Exception:
            return False

    def parse(self, path: str, pages: set[int] | None = None) -> ParsedDoc:
        import syhwp

        doc = syhwp.open(path)
        blocks: list[Block] = []
        for b in doc.blocks:
            kind = type(b).__name__
            if kind == "Table":
                blocks.append(Block("table", grid_to_markdown(b.grid())))
            elif kind == "Image":
                blocks.append(Block("image", ""))
            else:  # Paragraph, Equation
                text = b.text.strip()
                if text:
                    blocks.append(Block("text", text))
        return ParsedDoc(source=str(path), engine=self.name, blocks=blocks, meta={"format": doc.format})
