import sys
import types

import pytest

from korag.chunking import chunk
from korag.markdown import grid_to_markdown, markdown_to_blocks, table_rows
from korag.parsers.hwp import SyhwpParser
from korag.parsers.office import PptxParser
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
