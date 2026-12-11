"""HWPML(HML 2.1) 어댑터: 국가법령정보센터 등이 "HWP 저장"으로 내보내는 XML 형식.

확장자는 .hwp지만 속은 XML이라 syhwp가 거부한다(실문서에서 확인).
표준 라이브러리 XML 파서만 쓰며, 문단·표(병합 셀은 값 반복)를 문서 순서대로 뽑는다.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from ..markdown import grid_to_markdown
from ..schema import Block, ParsedDoc


def _cell_text(cell: ET.Element) -> str:
    parts = []
    for char_el in cell.iter("CHAR"):
        t = "".join(char_el.itertext()).strip()
        if t:
            parts.append(t)
    return " ".join(parts)


def _table_block(table: ET.Element) -> Block:
    rows_n = int(table.get("RowCount", 0) or 0)
    cols_n = int(table.get("ColCount", 0) or 0)
    grid = [["" for _ in range(cols_n)] for _ in range(rows_n)]
    for cell in table.iter("CELL"):
        r, c = int(cell.get("RowAddr", 0)), int(cell.get("ColAddr", 0))
        text = _cell_text(cell)
        # 병합 셀은 값을 칸마다 반복해 채운다 (같은 행 검색이 어디서든 걸리게)
        for dr in range(int(cell.get("RowSpan", 1) or 1)):
            for dc in range(int(cell.get("ColSpan", 1) or 1)):
                rr, cc = r + dr, c + dc
                if rr < rows_n and cc < cols_n and not grid[rr][cc]:
                    grid[rr][cc] = text
    return Block("table", grid_to_markdown(grid))


def _emit_paragraph(p: ET.Element, blocks: list[Block]) -> None:
    """문단 하나를 문서 순서대로: 글자는 모으고, 안긴 표를 만나면 끊어서 표 블록으로."""
    buf: list[str] = []

    def flush() -> None:
        text = "".join(buf).strip()
        if text:
            blocks.append(Block("text", text))
        buf.clear()

    def rec(el: ET.Element) -> None:
        for child in el:
            if child.tag == "TABLE":
                flush()
                blocks.append(_table_block(child))
            elif child.tag == "CHAR":
                buf.append("".join(child.itertext()))
            else:
                rec(child)

    rec(p)
    flush()


class HwpmlParser:
    name = "hwpml"
    suffixes = (".hwp", ".hml")

    def available(self) -> bool:
        return True  # 표준 라이브러리만 쓴다

    def parse(self, path: str, pages: set[int] | None = None) -> ParsedDoc:
        data = Path(path).read_bytes()
        if b"<HWPML" not in data[:400]:
            raise ValueError(f"HWPML(XML) 파일이 아닙니다: {path}")
        root = ET.fromstring(data.decode("utf-8", errors="replace"))
        body = root.find("BODY")
        if body is None:
            raise ValueError("HWPML에 BODY가 없습니다")
        blocks: list[Block] = []
        for section in body.iter("SECTION"):
            for p in section.findall("P"):
                _emit_paragraph(p, blocks)
        return ParsedDoc(source=str(path), engine=self.name, blocks=blocks, meta={"format": "hwpml"})
