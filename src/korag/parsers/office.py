"""DOCX·PPTX·XLSX·XLS 엔진 (python-docx, python-pptx, openpyxl, xlrd)."""

from __future__ import annotations

import datetime as _dt
import io
import re
from typing import Callable

from ..markdown import grid_to_markdown
from ..pdfutil import MAX_RENDER_PIXELS
from ..schema import Block, ParsedDoc, QualityReport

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
        blocks = [b for items in _slides(path, pages)[0].values() for b, _, _ in items]
        return ParsedDoc(source=str(path), engine=self.name, blocks=blocks)


def _pptx_table_grid(table) -> list[list[str]]:
    """파워포인트 표를 글자 격자로. 병합 칸이 덮는 자리에는 병합 셀의 값을 채운다.

    python-pptx는 병합에 덮인 칸의 text를 빈 문자열로 내놓는다. 그대로 쓰면 병합이 많은 표가
    빈 칸 60%를 넘는 것으로 검수(table_sparse)에 걸렸다 — 실문서(국민권익위 청탁금지법
    설명회 pptx)의 4x33 표는 병합 69곳 때문에 62%가 빈 칸로 잡혔다.
    """
    rows, cols = len(table.rows), len(table.columns)
    grid = [["" for _ in range(cols)] for _ in range(rows)]
    for r in range(rows):
        for c in range(cols):
            cell = table.cell(r, c)
            if cell.is_spanned:
                continue  # 병합의 첫 칸이 값을 채운다
            height = cell.span_height if cell.is_merge_origin else 1
            width = cell.span_width if cell.is_merge_origin else 1
            for dr in range(height):
                for dc in range(width):
                    if r + dr < rows and c + dc < cols:
                        grid[r + dr][c + dc] = cell.text
    return grid


def _slides(path: str, pages: set[int] | None = None) -> tuple[dict[int, list[tuple]], int]:
    """({쪽 → [(블록, 그림 도형, 그림이 장에서 차지하는 넓이 비율)]}, 전체 장 수). 그림이 아니면 (블록, None, 0)."""
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from pptx.shapes.picture import Picture
    from pptx.shapes.placeholder import PlaceholderPicture

    prs = Presentation(path)
    slide_area = max(1, (prs.slide_width or 0) * (prs.slide_height or 0))

    def walk(shapes, page: int, title_id: int | None, zoom: float = 1.0) -> list[tuple]:
        items: list[tuple] = []
        # 위에서 아래, 왼쪽에서 오른쪽 순서로 읽는다
        for shape in sorted(shapes, key=lambda s: ((s.top or 0), (s.left or 0))):
            if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                # 묶음 안의 크기는 묶음만의 눈금(chExt)으로 적혀 있다 → 슬라이드 넓이로 바꾸는 배율
                inner = [int(e.get("cx")) * int(e.get("cy")) for e in shape._element.xpath("./p:grpSpPr/a:xfrm/a:chExt")]
                ratio = (shape.width or 0) * (shape.height or 0) / inner[0] if inner and inner[0] else 1.0
                items += walk(shape.shapes, page, title_id, zoom * ratio)
            elif getattr(shape, "has_table", False) and shape.has_table:
                items.append((Block("table", grid_to_markdown(_pptx_table_grid(shape.table)), page), None, 0))
            elif isinstance(shape, (Picture, PlaceholderPicture)):  # 개체 틀에 넣은 그림은 shape_type이 PICTURE가 아니다
                block = Block("image", (shape.name or "").strip(), page, meta={"placeholder": True})
                items.append((block, shape, (shape.width or 0) * (shape.height or 0) * zoom / slide_area))
            elif getattr(shape, "has_chart", False) and shape.has_chart:
                chart = shape.chart
                title = chart.chart_title.text_frame.text if chart.has_title else ""
                items.append((Block("image", f"차트 {title}".strip(), page, meta={"chart": True}), None, 0))
            elif shape.has_text_frame and shape.shape_id != title_id:
                text = "\n".join(p.text for p in shape.text_frame.paragraphs if p.text.strip())
                if text:
                    items.append((Block("text", text, page), None, 0))
        return items

    out: dict[int, list[tuple]] = {}
    for n, slide in enumerate(prs.slides, start=1):
        if pages and n not in pages:
            continue
        items = out[n] = []
        title = slide.shapes.title
        if title is not None and title.has_text_frame and title.text_frame.text.strip():
            items.append((Block("heading", title.text_frame.text.strip(), n, level=2), None, 0))
        items += walk(slide.shapes, n, title.shape_id if title is not None else None)
        note = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
        if note is not None and note.text.strip():
            items.append((Block("text", f"(발표자 노트) {note.text.strip()}", n, meta={"note": True}), None, 0))
    return out, len(prs.slides)


def picture_slides(path: str) -> set[int]:
    """그림이 내용인 장. 그림이 장의 절반을 넘거나, 화면에 글이 하나도 없는데(노트는 화면에 없다) 그림이 있는 장이다.

    제목 한 줄짜리 간지에 로고가 붙은 장은 넣지 않는다 (글이 짧은 것이 맞다).
    """
    return {n for n, items in _slides(path)[0].items()
            if any(pic is not None for _, pic, _ in items)
            and (sum(share for _, _, share in items) >= 0.5
                 or not any(b.content.strip() for b, _, _ in items if not b.meta.get("note")))}


def is_deck(doc: ParsedDoc) -> bool:
    return doc.source.lower().endswith(".pptx")


def picture_only_slides(report: QualityReport) -> set[int | None]:
    """OCR·비전이 맡을 장. 장에 든 그림만 읽을 수 있으니, 표·글자 문제로 걸린 장은 맡아도 고칠 수 없다."""
    return {i.page for i in report.issues if i.severe and i.code == "scan_page"}


def picture_png(shape) -> bytes:
    """슬라이드에 놓인 그림을 화면에 보이는 대로(자르기·회전, 투명한 곳은 흰색) PNG로."""
    from PIL import Image

    image = Image.open(io.BytesIO(shape.image.blob)).convert("RGBA")
    w, h = image.size
    left, top = max(0.0, shape.crop_left), max(0.0, shape.crop_top)  # 음수는 여백을 늘린 것
    right, bottom = 1 - max(0.0, shape.crop_right), 1 - max(0.0, shape.crop_bottom)
    if right > left and bottom > top:
        image = image.crop((int(left * w), int(top * h), max(int(left * w) + 1, round(right * w)),
                            max(int(top * h) + 1, round(bottom * h))))
    if shape.rotation:
        image = image.rotate(-shape.rotation, expand=True)
    zoom = (MAX_RENDER_PIXELS / (image.width * image.height)) ** 0.5
    if zoom < 1:
        image = image.resize((max(1, int(image.width * zoom)), max(1, int(image.height * zoom))))
    page = Image.new("RGB", image.size, "white")
    page.paste(image, mask=image.getchannel("A"))
    buf = io.BytesIO()
    page.save(buf, format="PNG")
    return buf.getvalue()


class SlideReader:
    """슬라이드에 든 그림을 OCR·비전으로 읽어, 그림이 있던 자리에 읽은 글을 넣는다."""

    def __init__(self, path: str, pages: set[int] | None = None) -> None:
        self.slides, self.count = _slides(path, pages)
        self._seen: dict[bytes, str] = {}  # 장마다 되풀이되는 같은 그림(로고 등)은 한 번만 읽는다

    def read(self, page: int, read: Callable[[bytes], str], to_blocks: Callable[[str, int], list[Block]],
             notes: list[str]) -> list[Block]:
        """한 장의 블록 전부. `read`의 실패는 그대로 올리고, 열 수 없는 그림은 `notes`에 적고 자리표시로 둔다."""
        blocks: list[Block] = []
        for block, shape, _ in self.slides.get(page, []):
            found: list[Block] = []
            if shape is not None:
                try:
                    png = picture_png(shape)
                except Exception as e:  # 파일에 없는(연결된) 그림, 그림 라이브러리가 모르는 형식
                    notes.append(f"그림을 열 수 없음 ({type(e).__name__}: {e}) — {page}쪽 {block.text}")
                else:
                    if png not in self._seen:
                        self._seen[png] = read(png) or ""
                    found = to_blocks(self._seen[png], page)
            blocks += found or [block]
        return blocks


def _cell_text(value) -> str:
    """엑셀 값 하나를 사람이 보는 글자로. 1200.0 → 1200, 날짜 → 2026-01-02."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, _dt.datetime):
        return value.date().isoformat() if value.time() == _dt.time() else value.isoformat(sep=" ")
    if isinstance(value, (_dt.date, _dt.time)):
        return value.isoformat()
    return str(value).strip()


_NUMBER = re.compile(r"^[-+]?[\d,]*\.?\d+%?$")


def _fill_row_labels(table: list[list[str]]) -> list[list[str]]:
    """통계표의 행 이름표(왼쪽 글자 칸)는 묶음의 첫 행에만 적힌다.
    빈 행 이름칸은 윗행 값으로 채워, 행만 떼어 읽어도 무엇의 숫자인지 남게 한다.
    머리행(첫 행)과, 숫자 칸이 없는 행은 건드리지 않는다."""
    out = [list(table[0])] if table else []
    for row in table[1:]:
        row = list(row)
        nums = [c for c, x in enumerate(row) if _NUMBER.match(x)]
        prev = out[-1] if out else []
        if nums and len(out) > 1 and any(_NUMBER.match(x) for x in prev):
            for c in range(nums[0]):
                if not row[c] and c < len(prev) and not _NUMBER.match(prev[c]):
                    row[c] = prev[c]
        out.append(row)
    return out


def _sheet_blocks(title: str, grid: list[list[str]], merged: list[tuple[int, int, int, int]], n: int) -> list[Block]:
    """시트 하나(글자 격자)를 블록으로. merged는 (첫 행, 끝 행, 첫 열, 끝 열) — 0부터, 끝은 포함하지 않음.

    - 병합 셀은 묶인 칸마다 같은 값을 채운다 (행만 떼어 읽어도 뜻이 통하게)
    - 빈 행·빈 열은 버린다 (통계표는 빈 행을 표 안 간격으로 쓰므로 표를 나누지 않는다)
    - 묶음의 첫 행에만 있는 행 이름(예: "총계" 아래 남·여)은 아래 행에 채운다
    - 표 위아래의 값 하나짜리 줄(표 제목·단위·주석)은 표가 아니라 글로 본다
    """
    for r0, r1, c0, c1 in merged:
        if r0 >= len(grid) or c0 >= len(grid[r0]):
            continue
        top = grid[r0][c0]
        for r in range(r0, min(r1, len(grid))):
            for c in range(c0, min(c1, len(grid[r]))):
                grid[r][c] = top
    keep = [c for c in range(max((len(r) for r in grid), default=0)) if any(c < len(r) and r[c] for r in grid)]
    rows = [[r[c] if c < len(r) else "" for c in keep] for r in grid]
    rows = [r for r in rows if any(r)]

    blocks = [Block("heading", title, n, level=2)]
    multi = [i for i, r in enumerate(rows) if len({x for x in r if x}) > 1]
    first, last = (multi[0], multi[-1]) if multi else (len(rows), len(rows) - 1)
    for r in rows[:first]:
        blocks.append(Block("text", next(x for x in r if x), n))
    if multi:
        blocks.append(Block("table", grid_to_markdown(_fill_row_labels(rows[first:last + 1])), n))
    for r in rows[last + 1:]:
        blocks.append(Block("text", next(x for x in r if x), n))
    return blocks


class XlsxParser:
    """엑셀(.xlsx). 시트 한 장을 한 쪽으로 본다. 수식은 마지막으로 저장된 계산값을 읽는다."""

    name = "xlsx"
    suffixes = (".xlsx",)

    def available(self) -> bool:
        try:
            import openpyxl  # noqa: F401

            return True
        except Exception:
            return False

    def parse(self, path: str, pages: set[int] | None = None) -> ParsedDoc:
        import openpyxl

        wb = openpyxl.load_workbook(path, data_only=True)
        blocks: list[Block] = []
        for n, ws in enumerate(wb.worksheets, start=1):
            if pages and n not in pages:
                continue
            grid = [[_cell_text(v) for v in row] for row in ws.iter_rows(values_only=True)]
            merged = [(m.min_row - 1, m.max_row, m.min_col - 1, m.max_col) for m in ws.merged_cells.ranges]
            blocks += _sheet_blocks(ws.title, grid, merged, n)
            for _ in getattr(ws, "_images", []):
                blocks.append(Block("image", "", n, meta={"placeholder": True}))
            for chart in getattr(ws, "_charts", []):
                title = ""
                try:
                    title = "".join(r.t for p in chart.title.tx.rich.p for r in (p.r or []))
                except Exception:
                    pass
                blocks.append(Block("image", f"차트 {title}".strip(), n, meta={"chart": True}))
        wb.close()
        return ParsedDoc(source=str(path), engine=self.name, blocks=blocks)


class XlsParser:
    """옛 엑셀(.xls, 97-2003). 시트 한 장을 한 쪽으로 본다. 통계청 통계표에 아직 많다."""

    name = "xls"
    suffixes = (".xls",)

    def available(self) -> bool:
        try:
            import xlrd  # noqa: F401

            return True
        except Exception:
            return False

    def parse(self, path: str, pages: set[int] | None = None) -> ParsedDoc:
        import xlrd

        book = xlrd.open_workbook(path, formatting_info=True, on_demand=True)
        blocks: list[Block] = []
        try:
            for n in range(1, book.nsheets + 1):
                if pages and n not in pages:
                    continue
                sh = book.sheet_by_index(n - 1)
                grid = []
                for r in range(sh.nrows):
                    row = []
                    for c in range(sh.ncols):
                        cell = sh.cell(r, c)
                        v = cell.value
                        if cell.ctype == xlrd.XL_CELL_DATE:
                            v = xlrd.xldate.xldate_as_datetime(v, book.datemode)
                        elif cell.ctype in (xlrd.XL_CELL_ERROR, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_EMPTY):
                            v = None
                        row.append(_cell_text(v))
                    grid.append(row)
                blocks += _sheet_blocks(sh.name, grid, list(sh.merged_cells), n)
                book.unload_sheet(n - 1)
        finally:
            book.release_resources()
        return ParsedDoc(source=str(path), engine=self.name, blocks=blocks)
