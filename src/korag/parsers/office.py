"""DOCX·PPTX 엔진 (python-docx, python-pptx)."""

from __future__ import annotations

import re

from ..markdown import grid_to_markdown
from ..schema import Block, ParsedDoc

_HEADING_STYLE = re.compile(r"(?:heading|제목)\s*(\d)", re.IGNORECASE)


class DocxParser:
    name = "docx"
    suffixes = (".docx",)

    def available(self) -> bool:
        try:
            import docx  # noqa: F401

            return True
        except Exception:
            return False

    def parse(self, path: str, pages: set[int] | None = None) -> ParsedDoc:
        import docx
        from docx.table import Table

        document = docx.Document(path)
        blocks: list[Block] = []
        for item in document.iter_inner_content():
            if isinstance(item, Table):
                grid = [[c.text for c in row.cells] for row in item.rows]
                blocks.append(Block("table", grid_to_markdown(grid)))
                continue
            text = item.text.strip()
            has_picture = bool(item._p.xpath(".//w:drawing | .//w:pict"))
            if text:
                style = item.style.name if item.style is not None else ""
                m = _HEADING_STYLE.search(style or "")
                if m:
                    blocks.append(Block("heading", text, level=int(m.group(1))))
                elif (style or "").lower() == "title":
                    blocks.append(Block("heading", text, level=1))
                else:
                    blocks.append(Block("text", text))
            if has_picture:
                blocks.append(Block("image", ""))
        return ParsedDoc(source=str(path), engine=self.name, blocks=blocks)


class PptxParser:
    """슬라이드 한 장을 한 쪽으로 본다. 발표자 노트도 본문에 넣는다."""

    name = "pptx"
    suffixes = (".pptx",)

    def available(self) -> bool:
        try:
            import pptx  # noqa: F401

            return True
        except Exception:
            return False

    def parse(self, path: str, pages: set[int] | None = None) -> ParsedDoc:
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE

        blocks: list[Block] = []

        def walk(shapes, page: int, title_id: int | None) -> None:
            # 위에서 아래, 왼쪽에서 오른쪽 순서로 읽는다
            for shape in sorted(shapes, key=lambda s: ((s.top or 0), (s.left or 0))):
                if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                    walk(shape.shapes, page, title_id)
                elif getattr(shape, "has_table", False) and shape.has_table:
                    grid = [[c.text for c in row.cells] for row in shape.table.rows]
                    blocks.append(Block("table", grid_to_markdown(grid), page))
                elif shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                    blocks.append(Block("image", (shape.name or "").strip(), page, meta={"placeholder": True}))
                elif getattr(shape, "has_chart", False) and shape.has_chart:
                    chart = shape.chart
                    title = chart.chart_title.text_frame.text if chart.has_title else ""
                    blocks.append(Block("image", f"차트 {title}".strip(), page, meta={"chart": True}))
                elif shape.has_text_frame and shape.shape_id != title_id:
                    text = "\n".join(p.text for p in shape.text_frame.paragraphs if p.text.strip())
                    if text:
                        blocks.append(Block("text", text, page))

        prs = Presentation(path)
        for n, slide in enumerate(prs.slides, start=1):
            if pages and n not in pages:
                continue
            title = slide.shapes.title
            if title is not None and title.text_frame.text.strip():
                blocks.append(Block("heading", title.text_frame.text.strip(), n, level=2))
            walk(slide.shapes, n, title.shape_id if title is not None else None)
            if slide.has_notes_slide:
                note = slide.notes_slide.notes_text_frame.text.strip()
                if note:
                    blocks.append(Block("text", f"(발표자 노트) {note}", n))
        return ParsedDoc(source=str(path), engine=self.name, blocks=blocks)
