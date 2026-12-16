"""HWP·HWPX 엔진: syhwp (MIT, 순수 파이썬). PDF로 바꾸지 않고 원본을 바로 읽는다."""

from __future__ import annotations

from ..markdown import grid_to_markdown
from ..schema import Block, ParsedDoc


def _join_surrogates(text: str | None) -> str:
    """syhwp는 HWP의 UTF-16 글자를 반쪽씩 내놓아, 한컴 전용 기호(네모 숫자 등)가 두 조각으로 온다.
    그대로 두면 UTF-8로 저장할 때 죽는다. 짝은 한 글자로 합치고, 짝 없는 조각은 깨진 글자(U+FFFD)로 남긴다."""
    return (text or "").encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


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
                grid = [[_join_surrogates(c) for c in row] for row in b.grid()]
                blocks.append(Block("table", grid_to_markdown(grid)))
            elif kind == "Image":
                blocks.append(Block("image", ""))
            else:  # Paragraph, Equation
                text = _join_surrogates(b.text).strip()
                if text:
                    blocks.append(Block("text", text))
        return ParsedDoc(source=str(path), engine=self.name, blocks=blocks, meta={"format": doc.format})
