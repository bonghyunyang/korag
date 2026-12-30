import sys
import types
from pathlib import Path

import pytest

from korag import pdfutil
from korag.chunking import chunk
from korag.markdown import grid_to_markdown, markdown_to_blocks, table_rows
from korag.parsers.hwp import SyhwpParser
from korag.parsers.office import PptxParser
from korag.parsers.pdf import OpenDataLoaderParser, PyMuPDFParser
from korag.quality import check_blocks, coverage, inspect
from korag.retrieval import HybridIndex
from korag.schema import Block, ParsedDoc


def test_markdown_blocks():
    md = "# 제목\n\n본문 첫 줄\n둘째 줄\n\n|a|b|\n|---|---|\n|1|2|\n\n![차트](c.png)"
    kinds = [b.kind for b in markdown_to_blocks(md, page=3)]
    assert kinds == ["heading", "text", "table", "image"]
    assert table_rows("|a|b|\n|---|---|\n|1|2|") == [["a", "b"], ["1", "2"]]


def test_pptx_cell_line_break_keeps_table_rows(tmp_path):
    """파워포인트 칸 안 줄바꿈(Shift+Enter)은 \\v로 온다 — 표 행이 쪼개지던 실문서(권익위 설명회 자료) 사례."""
    pptx = pytest.importorskip("pptx")
    prs = pptx.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    table = slide.shapes.add_table(2, 2, 0, 0, 4000000, 1000000).table
    for (r, c), text in {(0, 0): "기관유형", (0, 1): "작성요령", (1, 0): "학교", (1, 1): "첫 줄\v둘째 줄"}.items():
        table.cell(r, c).text = text
    path = tmp_path / "설명회.pptx"
    prs.save(path)
    assert "\v" in pptx.Presentation(path).slides[0].shapes[0].table.cell(1, 1).text  # 재현 조건 확인

    doc = PptxParser().parse(str(path))
    assert table_rows(doc.blocks[0].text) == [["기관유형", "작성요령"], ["학교", "첫 줄 둘째 줄"]]
    assert inspect(doc).ok


def test_grid_to_markdown_removes_every_line_break():
    for br in ("\n", "\r\n", "\r", "\v", "\f", "\x1c", "\x85", " ", " "):
        assert table_rows(grid_to_markdown([["가", "나"], [f"다{br}라", "마"]])) == [["가", "나"], ["다 라", "마"]]


def test_hwp_surrogate_pairs_are_joined(monkeypatch):
    """syhwp가 한컴 전용 기호를 UTF-16 반쪽 둘로 내놓아 저장할 때 죽던 실문서(통계청 보도자료) 사례."""
    class Paragraph:
        def __init__(self, text):
            self.text = text

    class Table:
        def grid(self):
            return [["󰊱 작성 개요", "54"]]

    fake = types.SimpleNamespace(open=lambda path: types.SimpleNamespace(
        blocks=[Paragraph("󰊵 산업분류별 일자리"), Table(), Paragraph("짝 없는 조각 \udb80")], format="hwp"))
    monkeypatch.setitem(sys.modules, "syhwp", fake)

    doc = SyhwpParser().parse("보도자료.hwp")
    doc.markdown().encode("utf-8")  # 저장할 수 있어야 한다
    assert doc.blocks[0].text == "\U000f02b5 산업분류별 일자리"
    assert table_rows(doc.blocks[1].text) == [["\U000f02b1 작성 개요", "54"]]
    assert doc.blocks[2].text == "짝 없는 조각 �"  # 검수가 깨진 글자로 셀 수 있게 남긴다


def test_quality_catches_broken_text():
    codes = lambda text: {i.code for i in check_blocks([Block("text", text)])}
    assert "broken_chars" in codes("정상 글자 " + "�" * 5)
    assert "broken_chars" in codes("(cid:12)(cid:13)(cid:14) 본문")
    assert "jamo_split" in codes("ㅎㅏㄴㄱㅡㄹ ㅁㅜㄴㅅㅓ ㅊㅓㄹㅣ ㄱㅕㄹㄱㅘ")
    assert codes("□ 추진 배경: 정상적인 한국어 문장입니다.") == set()


def test_quality_catches_wrong_script():
    """중국어 OCR이 한국어 스캔을 읽으면 한자 위주 결과가 나온다 — 실문서에서 검수가 놓쳐던 가짜 통과 사례."""
    codes = lambda text: {i.code for i in check_blocks([Block("text", text)])}
    # 한글 없이 한자 위주 (중국어 모델 OCR 결과 흔내)
    assert "wrong_script" in codes("豆量 召(Gram, Giemsa)望章礼 引日早 圣叫 1511立1994 試験結果")
    # 한글 위주 + 한자 소량 혼용(판결문 등)은 정상
    assert "wrong_script" not in codes("원고의 請求를 棄却한다. 이 규정은 문서 처리에 필요한 사항을 정한다. 소송비용은 피고가 부담한다.")
    # 영문 전용 쪽도 정상
    assert "wrong_script" not in codes("This page is an English abstract of the Korean journal article.")


def test_quality_catches_ragged_table():
    issues = check_blocks([Block("table", "|a|b|c|\n|---|---|---|\n|1|2|\n|3|4|5|")])
    assert [i.code for i in issues] == ["table_ragged"]


def test_coverage_finds_missing_text():
    doc = ParsedDoc("x.pdf", "e", [Block("table", "|매출|1,200|", page=1)])
    raw = {1: "제1장 사업 개요 추진 배경은 다음과 같다. 한국 문서는 표와 이미지가 많다. 매출 1,200"}
    report = inspect(doc, raw_text=raw)
    assert not report.ok and report.bad_pages == {1}
    assert coverage("가나다", "가 나 다") == 1.0


def test_scan_page_detected():
    doc = ParsedDoc("x.pdf", "e", [])
    report = inspect(doc, raw_text={1: ""}, image_pages={1})
    assert [i.code for i in report.issues] == ["scan_page"]


def _eq_pdf(tmp_path, font_name):
    """사설 영역 글자가 든 작은 PDF. 글꼴 이름만 바꿔 한컴 수식 글꼴인 경우와 아닌 경우를 만든다."""
    # 수식 m(x,t)=2015 + 뜻을 모르는 코드 하나
    codes = [0xE0F1, 0xE044, 0xE0FC, 0xE052, 0xE0F8, 0xE045, 0xE047, 0xE035, 0xE03D, 0xE034, 0xE038, 0xE06D]
    cmap = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /X def /CMapType 2 def\n"
            "1 begincodespacerange <00> <FF> endcodespacerange\n"
            f"{len(codes)} beginbfchar\n" + "".join(f"<{65 + i:02X}> <{c:04X}>\n" for i, c in enumerate(codes))
            + "endbfchar endcmap end end").encode()
    content = b"BT /F1 12 Tf 72 700 Td (" + bytes(65 + i for i in range(len(codes))) + b") Tj ET"
    widths = " ".join(["600"] * len(codes))
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        (f"<< /Type /Font /Subtype /TrueType /BaseFont /{font_name} /FirstChar 65 /LastChar {64 + len(codes)} "
         f"/Widths [{widths}] /ToUnicode 6 0 R /FontDescriptor 7 0 R >>").encode(),
        b"<< /Length %d >>\nstream\n" % len(cmap) + cmap + b"\nendstream",
        (f"<< /Type /FontDescriptor /FontName /{font_name} /Flags 4 /FontBBox [0 0 600 800] /ItalicAngle 0 "
         "/Ascent 800 /Descent 0 /CapHeight 700 /StemV 80 >>").encode(),
    ]
    out, offsets = b"%PDF-1.4\n", []
    for n, obj in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)
    path = tmp_path / f"{font_name}.pdf"
    path.write_bytes(out)
    return str(path), "".join(map(chr, codes))


def test_hancom_equation_font_is_decoded(tmp_path):
    """한컴 수식 글꼴의 글자가 '깨진 글자'로 나오던 실문서(통계청 장래가구추계 PDF) 사례."""
    pytest.importorskip("pypdfium2")
    path, raw = _eq_pdf(tmp_path, "ABCDEF+HyhwpEQ")
    layer = pdfutil.text_layer(path)
    assert layer[1].strip() == "m(x,t)=2015\ue06d"  # 뜻을 모르는 코드는 남겨 검수가 볼 수 있게 한다

    body = "혼인상태별 전이율을 전이확률로 바꾸어 장래인구를 추계한다. 사망은 로지스틱모형으로 보정하고 연장한다. "
    blocks = [Block("text", body + raw, 1), Block("table", "|구분|값|\n|---|---|\n|전이율|" + raw[:-1] + "|", 1)]
    assert "broken_chars" in {i.code for i in check_blocks(blocks, 1)}  # 재현 조건 확인
    decoded = pdfutil.decode_equations(path, blocks)
    assert table_rows(decoded[1].text)[1] == ["전이율", "m(x,t)=2015"]
    assert inspect(ParsedDoc(path, "e", decoded), raw_text={1: body + layer[1]}).ok


def test_private_codes_of_other_fonts_stay_broken(tmp_path):
    """같은 코드라도 다른 글꼴이면 뜻이 다르다 — 바꾸지 않고 검수에 걸리게 둔다."""
    pytest.importorskip("pypdfium2")
    path, raw = _eq_pdf(tmp_path, "OtherFont")
    assert pdfutil.text_layer(path)[1].strip() == raw
    blocks = pdfutil.decode_equations(path, [Block("text", "정상 글자 " + raw, 1)])
    assert [i.code for i in check_blocks(blocks, 1)] == ["broken_chars"]


@pytest.mark.parametrize("engine", ["opendataloader", "pymupdf"])
def test_pdf_engines_decode_equation_font(tmp_path, monkeypatch, engine):
    """두 PDF 엔진 모두 결과를 내놓기 전에 수식 글자를 바꾼다 (엔진은 가짜로 바꿔 끼운다)."""
    pytest.importorskip("pypdfium2")
    path, raw = _eq_pdf(tmp_path, "HyhwpEQ")
    md = f"전이율 {raw[:-1]}"
    if engine == "opendataloader":
        def convert(path, output_dir, **kw):
            (Path(output_dir) / "a.md").write_text(f"<!-- korag-page 1 -->\n{md}", encoding="utf-8")

        monkeypatch.setitem(sys.modules, "opendataloader_pdf", types.SimpleNamespace(convert=convert))
        doc = OpenDataLoaderParser().parse(path)
    else:
        monkeypatch.setitem(sys.modules, "pymupdf", types.SimpleNamespace(set_messages=lambda **kw: None))
        monkeypatch.setitem(sys.modules, "pymupdf4llm", types.SimpleNamespace(
            to_markdown=lambda path, **kw: [{"metadata": {"page": 1}, "text": md}]))
        doc = PyMuPDFParser().parse(path)
    assert [b.text for b in doc.blocks] == ["전이율 m(x,t)=2015"]


def test_replace_pages_keeps_order():
    a = ParsedDoc("x", "a", [Block("text", "a1", 1), Block("text", "a2", 2), Block("text", "a3", 3)])
    b = ParsedDoc("x", "b", [Block("text", "b2", 2)])
    merged = a.replace_pages(b, {2})
    assert [x.text for x in merged.blocks] == ["a1", "b2", "a3"] and merged.engine == "a+b"


LAW = """제1장 총칙
제1조(목적) 이 규정은 문서 관리에 필요한 사항을 정한다.
제2조(정의) 이 규정에서 쓰는 말의 뜻은 다음과 같다.
1. "문서"란 업무상 작성한 기록을 말한다.
2. "전자문서"란 제1조에 따른 문서 중 전자적으로 작성한 것을 말한다.
제2장 문서의 작성
제3조(작성 원칙) 문서는 쉽고 간결하게 쓴다."""


def test_chunking_follows_legal_structure():
    chunks = chunk(ParsedDoc("문서규정.hwpx", "e", [Block("text", LAW)]))
    paths = [c.meta["heading_path"] for c in chunks]
    assert paths == [["제1장 총칙", "제1조(목적)"], ["제1장 총칙", "제2조(정의)"], ["제2장 문서의 작성", "제3조(작성 원칙)"]]
    assert chunks[1].text.startswith("[문서규정 > 제1장 총칙 > 제2조(정의)]")
    assert "전자문서" in chunks[1].text  # '제1조에 따른'을 새 조문으로 착각하지 않는다


def test_chunking_breaks_at_outline_marks_and_keeps_tables_whole():
    body = "\n".join(["□ 추진 배경", "  ○ " + "가" * 200, "  - " + "나" * 200, "□ 추진 전략", "  ○ " + "다" * 200])
    table = "|구분|값|\n|---|---|\n" + "\n".join(f"|항목{i}|{i}|" for i in range(30))
    doc = ParsedDoc("계획.pdf", "e", [Block("heading", "개요", 1, level=1), Block("text", body, 1),
                                     Block("text", "<표 1> 예산 현황", 1), Block("table", table, 1)])
    chunks = chunk(doc, max_chars=1200, min_chars=300)
    assert [c.meta["kind"] for c in chunks] == ["text", "text", "table"]
    assert chunks[1].text.splitlines()[1].startswith("□ 추진 전략")
    assert "<표 1> 예산 현황" in chunks[2].text and "항목29" in chunks[2].text
    small = chunk(doc, max_table_chars=200)
    tables = [c for c in small if c.meta["kind"] == "table"]
    assert len(tables) > 1 and all("|구분|값|" in t.text for t in tables)  # 머리행 반복


def test_hybrid_search_korean():
    doc = ParsedDoc("d.md", "e", [Block("text", "□ 출장비는 사전에 결재를 받아야 지급한다."),
                                  Block("text", "□ 연차 휴가는 입사 1년 후 15일이 생긴다."),
                                  Block("text", "□ 법인카드는 주말 사용이 제한된다.")])
    index = HybridIndex(chunk(doc, min_chars=0))
    top, _ = index.search("휴가는 며칠 생기나요?", k=1)[0]
    assert "연차" in top.text


# ---------- table_sparse: 병합 칸 때문인 거짓 양성 ----------

def test_hwp_merged_cells_fill_covered_slots(monkeypatch):
    """syhwp의 grid()는 병합에 덮인 자리를 빈 칸으로 둔다 — 병합 많은 통계표가 '빈 표'로 검수에 걸렸다."""
    class Cell:
        def __init__(self, row, col, text, row_span=1, col_span=1):
            self.row, self.col, self.text = row, col, text
            self.row_span, self.col_span = row_span, col_span

    class Table:
        n_rows, n_cols = 3, 3

        def __init__(self):
            self.cells = [Cell(0, 0, ""), Cell(0, 1, "일 러 두 기", row_span=2, col_span=1), Cell(0, 2, ""),
                          Cell(1, 0, ""), Cell(1, 2, ""), Cell(2, 0, "□ 신혼부부통계는 행정자료를 연계하여 작성함", col_span=3)]

        def grid(self):  # syhwp grid()와 같은 옛 모양: 병합에 덮인 자리는 빈 문자열
            g = [["" for _ in range(3)] for _ in range(3)]
            for c in self.cells:
                g[c.row][c.col] = c.text
            return g

    fake = types.SimpleNamespace(open=lambda path: types.SimpleNamespace(blocks=[Table()], format="hwp"))
    monkeypatch.setitem(sys.modules, "syhwp", fake)
    old = Table().grid()
    assert sum(1 for row in old for c in row if not c) / 9 > 0.6  # 재현 조건: 옛 grid()는 78% 빈 칸

    doc = SyhwpParser().parse("보도자료.hwp")
    rows = table_rows(doc.blocks[0].text)
    assert rows == [["", "일 러 두 기", ""], ["", "일 러 두 기", ""],
                    ["□ 신혼부부통계는 행정자료를 연계하여 작성함"] * 3]
    assert "table_sparse" not in {i.code for i in check_blocks(doc.blocks)}


def test_pptx_merged_cells_fill_covered_slots(tmp_path):
    """python-pptx는 병합에 덮인 칸의 글자를 ''로 준다 — 국민권익위 설명회 pptx 표가 빈 표로 걸렸다."""
    pptx = pytest.importorskip("pptx")
    prs = pptx.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    tbl = slide.shapes.add_table(4, 5, 0, 0, 5000000, 2000000).table
    tbl.cell(0, 0).text = "징계결과 (단위 : 명)"
    tbl.cell(0, 0).merge(tbl.cell(0, 3))
    tbl.cell(0, 4).text = "비고"
    tbl.cell(0, 4).merge(tbl.cell(2, 4))
    tbl.cell(1, 0).text = "징계현황"
    tbl.cell(1, 0).merge(tbl.cell(1, 2))
    tbl.cell(1, 3).text = "징계부가금"
    tbl.cell(1, 3).merge(tbl.cell(2, 3))
    for c, t in enumerate(["청탁", "금품", "강의"]):
        tbl.cell(2, c).text = t
    path = tmp_path / "설명회.pptx"
    prs.save(path)

    old = [[c.text for c in row.cells] for row in pptx.Presentation(path).slides[0].shapes[0].table.rows]
    assert sum(1 for r in old for c in r if not c.strip()) / 20 > 0.6  # 재현 조건: 옛 표는 65% 빈 칸


    doc = PptxParser().parse(str(path))
    rows = table_rows(doc.blocks[0].text)
    assert rows[0] == ["징계결과 (단위 : 명)"] * 4 + ["비고"]
    assert rows[1] == ["징계현황"] * 3 + ["징계부가금", "비고"]
    assert rows[2] == ["청탁", "금품", "강의", "징계부가금", "비고"]
    assert "table_sparse" not in {i.code for i in check_blocks(doc.blocks)}


def test_table_sparse_still_catches_truly_empty_table():
    """진짜로 빈 칸이 많은 표(추출이 망가진 경우)는 계속 경고한다 — 병합 칸 고친다고 규칙을 없애지 않는다."""
    broken = "| 구분 | 금액 | 비고 |\n|---|---|---|\n| 매출 |  |  |\n|  |  |  |\n|  |  |  |\n|  |  |  |"
    issues = check_blocks([Block("table", broken)])
    assert [(i.code, i.severe) for i in issues] == [("table_sparse", False)]
    report = inspect(ParsedDoc("x.docx", "docx", [Block("table", broken)]))
    assert report.ok and report.score < 1.0
