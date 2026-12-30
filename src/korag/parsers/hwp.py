"""HWP·HWPX 엔진: syhwp (MIT, 순수 파이썬). PDF로 바꾸지 않고 원본을 바로 읽는다."""

from __future__ import annotations

from ..markdown import grid_to_markdown
from ..schema import Block, ParsedDoc


def _join_surrogates(text: str | None) -> str:
    """syhwp는 HWP의 UTF-16 글자를 반쪽씩 내놓아, 한컴 전용 기호(네모 숫자 등)가 두 조각으로 온다.
    그대로 두면 UTF-8로 저장할 때 죽는다. 짝은 한 글자로 합치고, 짝 없는 조각은 깨진 글자(U+FFFD)로 남긴다."""
    return (text or "").encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def _table_grid(table) -> list[list[str]]:
    """syhwp 표를 글자 격자로. 병합 칸이 덮는 자리에는 병합 셀의 값을 채운다 (엑셀과 같은 규칙).

    syhwp의 grid()는 병합에 덮인 자리를 빈 칸으로 남긴다(GFM에는 칸 병합이 없다). 그대로 쓰면
    병합이 많은 통계표가 빈 칸 60%를 넘는 것으로 검수(table_sparse)에 걸린다 — 실문서(통계청
    보도자료 hwp)에서 병합 413곳짜리 표가 실제 빈 칸은 11%인데 69% 빈 표로 잡혔다.
    """
    cells = getattr(table, "cells", None)
    if not cells:
        return [[_join_surrogates(c) for c in row] for row in table.grid()]
    n_rows, n_cols = table.n_rows, table.n_cols
    grid = [["" for _ in range(n_cols)] for _ in range(n_rows)]
    for cell in cells:
        text = _join_surrogates(cell.text)
        for r in range(cell.row, min(n_rows, cell.row + max(1, getattr(cell, "row_span", 1)))):
            for c in range(cell.col, min(n_cols, cell.col + max(1, getattr(cell, "col_span", 1)))):
                grid[r][c] = text
    return grid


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
                blocks.append(Block("table", grid_to_markdown(_table_grid(b))))
            elif kind == "Image":
                blocks.append(Block("image", ""))
            else:  # Paragraph, Equation
                text = _join_surrogates(b.text).strip()
                if text:
                    blocks.append(Block("text", text))
        return ParsedDoc(source=str(path), engine=self.name, blocks=blocks, meta={"format": doc.format})
