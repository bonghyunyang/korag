"""스캔 PDF 표 되살리기 회귀 테스트 — 상자 좌표로 행·열을 맞춰 마크다운 표로 만든다.

표로 보는 기준은 보수적이다. 애매하면(행이 모자라거나, 칸이 길거나, 열이 안 맞거나,
옆에 글이 나란히 있으면) 평문 그대로 둔다 — 2단 본문을 표로 잘못 읽으면 안 된다.
"""

import pytest

from korag.parsers.ocr import RapidOcrEngine, _join_ocr_lines, layout_lines

# 3열 4행(머리행 포함) 스캔 표. 숫자 칸은 왼쪽이 조금씩 흔들린다(OCR 상자 오차).
TABLE3 = [
    (100, 40, 92, 14, "구분"), (101, 180, 240, 14, "2024년"), (100, 330, 392, 14, "2025년"),
    (140, 40, 92, 14, "매출액"), (141, 175, 246, 14, "1,200"), (140, 325, 396, 14, "1,560"),
    (180, 40, 92, 14, "영업이익"), (181, 172, 238, 14, "130"), (180, 328, 386, 14, "210"),
    (220, 40, 92, 14, "인력"), (221, 178, 224, 14, "12명"), (220, 331, 389, 14, "18명"),
]


def test_three_column_table_becomes_markdown():
    assert layout_lines(TABLE3, 400) == [
        "| 구분 | 2024년 | 2025년 |",
        "|---|---|---|",
        "| 매출액 | 1,200 | 1,560 |",
        "| 영업이익 | 130 | 210 |",
        "| 인력 | 12명 | 18명 |",
    ]


def test_table_order_and_scale_do_not_change_result():
    base = layout_lines(TABLE3, 400)
    shuffled = list(reversed(TABLE3))
    assert layout_lines(shuffled, 400) == base
    scaled = [(y * 2.0, x1 * 2.0, x2 * 2.0, h * 2.0, t) for y, x1, x2, h, t in TABLE3]
    assert layout_lines(scaled, 800) == base


def test_right_aligned_number_column_is_accepted():
    # 숫자 칸이 오른쪽 끝에 맞춰진 표 (x2가 같고 x1이 다르다)
    items = [
        (60, 40, 120, 14, "항목"), (60, 300, 380, 14, "금액"),
        (100, 40, 120, 14, "매출"), (100, 280, 380, 14, "1,200"),
        (140, 40, 120, 14, "비용"), (140, 250, 380, 14, "40,500"),
        (180, 40, 120, 14, "이익"), (180, 290, 380, 14, "300"),
    ]
    lines = layout_lines(items, 400)
    assert lines[0] == "| 항목 | 금액 |"
    assert lines[-1] == "| 이익 | 300 |"


PROSE_LEFT = [
    "한국어 문서는 표와 그림이 많아서 파서가 읽기 어렵습니다.",
    "그래서 읽어 낸 결과를 쪽마다 검수해서 문제 있는 쪽을 찾습니다.",
    "검수에 걸린 쪽만 다시 읽으라고 다음 엔진에 넘겨 줍니다.",
]
PROSE_RIGHT = [
    "표가 있는 쪽은 글자만 깨졌는지, 표까지 망가졌는지 나눠서 봐야 합니다.",
    "글자 몇 개만 깨진 쪽은 OCR로 바꾸면 멀쩡한 표를 잃게 됩니다.",
    "그래서 그런 쪽은 OCR에 넘기지 않고 경고만 남깁니다.",
]


def _two_col_prose():
    items = [(20 + i * 30, 30, 330, 16, t) for i, t in enumerate(PROSE_LEFT)]
    items += [(20 + i * 30, 380, 680, 16, t) for i, t in enumerate(PROSE_RIGHT)]
    return items


def test_two_column_prose_stays_prose():
    lines = layout_lines(_two_col_prose(), 800)
    assert lines == PROSE_LEFT + PROSE_RIGHT
    assert not any(line.startswith("|") for line in lines)


def test_uniform_width_lines_stay_prose():
    # 양끝 맞춤 2단 문단처럼 모든 열의 줄 너비가 똑같고 넓으면 표가 아니다
    items = [(10 + i * 20, 10, 90, 10, f"왼{i}") for i in range(3)]
    items += [(10 + i * 20, 110, 190, 10, f"오{i}") for i in range(3)]
    lines = layout_lines(items, 200)
    assert lines == ["왼0", "왼1", "왼2", "오0", "오1", "오2"]


def test_long_cells_are_not_a_table():
    # 열은 맞지만 칸이 긴 문장이면 문단이다
    items = [(10 + i * 24, 30, 150, 14, "가나다라마바사아자차카타파하가나다라마바사") for i in range(3)]
    items += [(10 + i * 24, 200, 320, 14, "아자차카타파하가나다라마바사가나다라마바사") for i in range(3)]
    lines = layout_lines(items, 400)
    assert not any(line.startswith("|") for line in lines)


def test_mixed_page_keeps_prose_around_table():
    items = [(10, 40, 300, 16, "2025년 사업 실적 요약"), (40, 40, 320, 14, "단위: 백만원")]
    items += [(y + 60, x1, x2, h, t) for y, x1, x2, h, t in TABLE3]  # 표는 y 160~280
    items += [(320, 40, 330, 14, "표 아래 각주입니다."), (344, 40, 300, 14, "자료: 내부 결산")]
    lines = layout_lines(items, 400)
    assert lines[:2] == ["2025년 사업 실적 요약", "단위: 백만원"]
    assert lines[2] == "| 구분 | 2024년 | 2025년 |"
    assert lines[-2:] == ["표 아래 각주입니다.", "자료: 내부 결산"]
    assert lines.count("|---|---|---|") == 1


def test_side_text_beside_table_falls_back_to_plain():
    # 표 높이에 걸쳐 옆에 글이 나란히 있으면 읽는 순서를 가를 수 없다 → 평문
    items = list(TABLE3)
    items.append((160, 420, 520, 14, "옆 칸 설명 글"))
    lines = layout_lines(items, 600)
    assert not any(line.startswith("|") for line in lines)
    assert "매출액" in " ".join(lines)


def test_empty_and_too_few_rows_stay_plain():
    assert layout_lines([], 400) == []
    # 빈 글 상자는 표 판정에서 무시하고 죽지 않는다
    sparse = [(10, 10, 60, 12, "제목"), (10, 100, 160, 12, ""), (40, 10, 60, 12, "본문")]
    assert [ln.strip() for ln in layout_lines(sparse, 400)] == ["제목", "본문"]
    # 행이 2개뿐이면 표가 아니다
    two_rows = [(10, 20, 80, 14, "가"), (10, 120, 180, 14, "나"),
                (40, 20, 80, 14, "다"), (40, 120, 180, 14, "라")]
    assert layout_lines(two_rows, 400) == ["가 나", "다 라"]
    # 열이 흔들려 맞지 않으면 표가 아니다
    skewed = [(10, 20, 80, 14, "가"), (10, 120, 180, 14, "나"),
              (40, 50, 110, 14, "다"), (40, 150, 210, 14, "라"),
              (70, 15, 75, 14, "마"), (70, 115, 175, 14, "바")]
    assert not any(line.startswith("|") for line in layout_lines(skewed, 400))


def test_join_ocr_lines_groups_only_table_lines():
    lines = ["앞 문단", "둘째 줄", "| a | b |", "|---|---|", "| 1 | 2 |", "뒤 문단"]
    text = _join_ocr_lines(lines)
    assert text == "앞 문단\n\n둘째 줄\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n뒤 문단"


def test_ocr_parser_makes_table_block_from_layout_output(scan_pdf):
    """layout이 되살린 표 글이 실제 OCR 경로에서 표 블록으로 들어간다."""
    from korag.parsers import OcrParser

    text = _join_ocr_lines([
        "스캔된 공문서 본문입니다. 수신: 각 부서장. 시행일: 2026년 12월 21일.",
        *layout_lines(TABLE3, 400),
    ])
    doc = OcrParser(lambda png: text).parse(str(scan_pdf))
    tables = [b for b in doc.blocks if b.kind == "table"]
    assert len(tables) == 1 and tables[0].text.startswith("| 구분 | 2024년 | 2025년 |")
    assert any(b.kind == "text" and "공문서" in b.text for b in doc.blocks)


def test_plain_pipe_line_without_separator_stays_text(scan_pdf):
    """구분선 없는 | 한 줄은 표가 아니다 (OCR 글의 기호를 표로 오앬하지 않는다)."""
    from korag.parsers import OcrParser

    doc = OcrParser(lambda png: "| 구분 | 금액 | 공문서 첨부").parse(str(scan_pdf))
    assert {b.kind for b in doc.blocks} == {"text"}


def test_ocr_table_flows_into_chunks_and_quality(scan_pdf):
    """되살린 표가 표 조각으로 잘리고 검수에서도 가는 표로 걸리지 않는다."""
    from korag.chunking import chunk
    from korag.markdown import table_rows
    from korag.parsers import OcrParser
    from korag.quality import inspect

    text = _join_ocr_lines([
        "스캔된 공문서 본문입니다. 수신: 각 부서장. 시행일: 2026년 12월 21일.",
        *layout_lines(TABLE3, 400),
    ])
    doc = OcrParser(lambda png: text).parse(str(scan_pdf))
    tables = [c for c in chunk(doc) if c.meta["kind"] == "table"]
    assert len(tables) == 1
    rows = table_rows(tables[0].text)
    assert rows[0] == ["구분", "2024년", "2025년"] and len(rows) == 4
    codes = {i.code for i in inspect(doc).issues}
    assert not codes & {"table_ragged", "table_sparse"}


@pytest.fixture
def pdf_order_tmp(monkeypatch):
    """자바 없이도 같은 결과가 나오게 PDF 기본 순서를 고정한다 (ocr·vision 자리는 그대로)."""
    from korag.parsers import base

    monkeypatch.setitem(base.DEFAULT_ORDER, ".pdf", ["pymupdf", "ocr", "vision"])


@pytest.mark.skipif(not RapidOcrEngine().available(), reason='rapidocr·onnxruntime 미설치 (pip install "korag[ocr]")')
def test_real_rapidocr_recovers_printed_table(tmp_path, pdf_order_tmp):
    """인쇄된 3열 표를 그림만 있는 PDF로 만들어 실제 RapidOCR로 읽는다 (로컬 검증)."""
    pymupdf = pytest.importorskip("pymupdf")
    from korag import ingest
    from korag.markdown import table_rows

    src = pymupdf.open()
    page = src.new_page(width=595, height=842)
    page.insert_text((72, 80), "2026년 사업 실적 요약", fontname="korea", fontsize=18)
    x0, y0, w, h = 72, 130, 150, 30
    grid = [["구분", "2025년", "2026년"], ["매출액", "1,200", "1,560"],
            ["영업이익", "130", "210"], ["인력", "12명", "18명"]]
    for r, row in enumerate(grid):
        for c, cell in enumerate(row):
            rect = pymupdf.Rect(x0 + c * w, y0 + r * h, x0 + (c + 1) * w, y0 + (r + 1) * h)
            page.draw_rect(rect)
            page.insert_text((rect.x0 + 8, rect.y0 + 20), cell, fontname="korea", fontsize=11)
    page.insert_text((72, 320), "표 아래 각주입니다. 자료: 내부 결산.", fontname="korea", fontsize=10)
    pix = page.get_pixmap(dpi=150)
    doc = pymupdf.open()
    out = doc.new_page(width=595, height=842)
    out.insert_image(out.rect, pixmap=pix)
    path = tmp_path / "표_스캔.pdf"
    doc.save(path)

    res = ingest(path, ocr="rapidocr")
    assert "ocr:rapidocr" in res.doc.engine, res.log
    tables = [b for b in res.doc.blocks if b.kind == "table"]
    assert len(tables) == 1
    rows = table_rows(tables[0].text)
    assert len(rows) == 4 and all(len(r) == 3 for r in rows)  # 칸 수가 행마다 같다
    assert "구분" in rows[0][0] and "사업 실적" in res.doc.markdown()
    assert any(c.meta["kind"] == "table" for c in res.chunks)
