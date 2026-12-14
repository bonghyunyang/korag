import json

import pytest

from korag import ingest
from korag import evalset
from korag.cli import main
from korag.integrations import KoragLoader
from korag.parsers import OpenDataLoaderParser, PyMuPDFParser, get


def test_hwpx_tables_and_articles(sample_hwpx):
    pytest.importorskip("syhwp")
    res = ingest(sample_hwpx)
    assert res.report.ok and res.doc.engine == "syhwp"
    table = [c for c in res.chunks if c.meta["kind"] == "table"][0]
    assert "| 영업이익 | 130 | 210 |" in table.text
    assert table.meta["heading_path"] == ["제2조(정의)"]


def test_hwpml_disguised_as_hwp_falls_back(sample_hwpml):
    """법령정보센터의 'HWP 저장'은 XML(HWPML)이라 syhwp가 거부 → hwpml 엔진이 받는다."""
    res = ingest(sample_hwpml)
    assert res.doc.engine == "hwpml" and res.report.ok, res.report.summary()
    md = res.doc.markdown()
    assert "제1조(목적)" in md and "별표:" in md and "끝." in md
    table = [b for b in res.doc.blocks if b.kind == "table"][0]
    rows = [r for r in table.text.splitlines() if "---" not in r]
    assert rows[0].count("구분") == 2  # 병합 셀은 값을 반복해 채운다
    assert "| 과태료 | 1차 | 300만원 |" in table.text
    assert [c.meta["heading_path"] for c in res.chunks][0] == ["제1조(목적)"]


def test_pdf_missing_text_is_repaired_by_next_engine(sample_pdf):
    """기본 엔진이 본문을 놓치면 검수에서 걸리고, 다음 엔진이 그 쪽만 다시 읽는다."""
    if not (OpenDataLoaderParser().available() and PyMuPDFParser().available()):
        pytest.skip("opendataloader + pymupdf 둘 다 필요")
    res = ingest(sample_pdf)
    md = res.doc.markdown()
    assert res.report.ok, res.report.summary()
    assert "추진 배경" in md and "영업이익" in md
    assert res.doc.pages == [1, 2]
    print("\n".join(res.log))


def test_scan_pdf_goes_to_vision(scan_pdf):
    pytest.importorskip("pypdfium2")
    if not get("opendataloader").available():
        pytest.skip("opendataloader 필요")
    seen = []

    def fake_vision(png: bytes, prompt: str) -> str:
        seen.append(png[:8])
        return "# 스캔된 공문서\n\n스캔된 공문서 본문입니다. 비전 모델이 읽어 낸 내용."

    # 엔진을 직접 지정: 환경에 OCR이 깔려 있어도 결과가 같도록
    from korag.parsers import VisionParser, engines_for

    assert engines_for(str(scan_pdf), {"vision": VisionParser(fake_vision)})[-1].name == "vision"
    res = ingest(scan_pdf, engines=[get("opendataloader"), VisionParser(fake_vision)])
    assert seen and seen[0].startswith(b"\x89PNG")
    assert "vision" in res.doc.engine and res.report.ok
    assert "비전 모델이 읽어 낸" in res.doc.markdown()


def test_scan_pdf_without_vision_is_flagged(scan_pdf):
    pytest.importorskip("pypdfium2")
    if not get("opendataloader").available():
        pytest.skip("opendataloader 필요")
    res = ingest(scan_pdf, engines=[get("opendataloader")])
    assert not res.report.ok and any(i.code == "scan_page" for i in res.report.issues)


def test_vision_with_langchain_chat_model(scan_pdf):
    pytest.importorskip("pypdfium2")
    from langchain_core.language_models.fake_chat_models import FakeListChatModel

    model = FakeListChatModel(responses=["```markdown\n본문 한 줄과 표\n\n|가|나|\n|---|---|\n|1|2|\n```"])
    from korag.parsers import VisionParser

    res = ingest(scan_pdf, engines=[VisionParser(model)])
    assert [b.kind for b in res.doc.blocks] == ["text", "table"]


def test_table_summary_enrichment(sample_hwpx):
    pytest.importorskip("syhwp")
    res = ingest(sample_hwpx, llm=lambda prompt: "연도별 매출과 영업이익 표.")
    table = [c for c in res.chunks if c.meta["kind"] == "table"][0]
    assert table.text.endswith("[표 요약] 연도별 매출과 영업이익 표.")


def test_docx_and_pptx(tmp_path):
    docx = pytest.importorskip("docx")
    pptx = pytest.importorskip("pptx")
    from pptx.util import Inches

    d = docx.Document()
    d.add_heading("운영 계획", level=1)
    d.add_paragraph("□ 목표: 문서 처리 자동화")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text, t.cell(1, 0).text, t.cell(1, 1).text = "항목", "값", "예산", "500"
    d.save(tmp_path / "계획.docx")
    res = ingest(tmp_path / "계획.docx")
    assert [c.meta["kind"] for c in res.chunks] == ["text", "table"]
    assert res.chunks[0].meta["heading_path"] == ["운영 계획"]

    prs = pptx.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "분기 실적"
    tbl = slide.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(1)).table
    tbl.cell(0, 0).text, tbl.cell(0, 1).text, tbl.cell(1, 0).text, tbl.cell(1, 1).text = "분기", "매출", "3분기", "88"
    slide.notes_slide.notes_text_frame.text = "전년 대비 12% 증가"
    prs.save(tmp_path / "실적.pptx")
    res = ingest(tmp_path / "실적.pptx")
    text = "\n".join(c.text for c in res.chunks)
    assert "| 3분기 | 88 |" in text and "전년 대비 12% 증가" in text
    assert res.chunks[0].meta["pages"] == [1] and res.chunks[0].meta["heading_path"] == ["분기 실적"]


def test_xlsx_sheets_merged_cells_and_captions(tmp_path):
    """통계청식 엑셀: 병합된 표 제목 + 단위 줄 + 병합 머리칸 + 주석, 시트 두 장."""
    import datetime

    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "시도별"
    ws.append(["표 1. 시도별 인구", None, None])
    ws.merge_cells("A1:C1")
    ws.append(["(단위: 명)"])
    ws.append(["지역", "인구", None])
    ws.merge_cells("B3:C3")
    ws.append([None, "2025", "2026"])
    ws.append([])  # 통계표는 빈 행을 표 안 간격으로 쓴다
    ws.append(["서울", 9400000.0, 9380000])
    ws.append(["부산", 3300000, 3280000])
    ws.append([None, 1.5, 2])  # 행 이름이 윗행에만 있는 묶음
    ws.append([])
    ws.append(["※ 자료: 통계청"])
    ws2 = wb.create_sheet("메모")
    ws2.append(["작성일", datetime.datetime(2026, 1, 2)])
    wb.save(tmp_path / "인구.xlsx")

    res = ingest(tmp_path / "인구.xlsx")
    assert res.doc.engine == "xlsx" and res.report.ok
    texts = [b.text for b in res.doc.blocks if b.kind == "text"]
    assert texts == ["표 1. 시도별 인구", "(단위: 명)", "※ 자료: 통계청"]
    tables = [b for b in res.doc.blocks if b.kind == "table"]
    assert [b.page for b in tables] == [1, 2]
    # 병합 머리칸은 묶인 칸마다 채워지고, 1200.0 같은 실수는 정수로
    assert "| 지역 | 인구 | 인구 |" in tables[0].text
    assert "| 서울 | 9400000 | 9380000 |" in tables[0].text
    assert "| 부산 | 1.5 | 2 |" in tables[0].text
    # 두째 머리행은 데이터가 아니라서 이름을 채우지 않는다
    assert "|  | 2025 | 2026 |" in tables[0].text
    assert "| 작성일 | 2026-01-02 |" in tables[1].text
    table_chunk = [c for c in res.chunks if c.meta["kind"] == "table"][0]
    assert table_chunk.meta["heading_path"] == ["시도별"]


def test_xls_legacy_excel(tmp_path):
    """통계청에 아직 많은 97-2003 .xls: 병합 제목·날짜·실수형 정수."""
    import datetime

    pytest.importorskip("xlrd")
    xlwt = pytest.importorskip("xlwt")
    wb = xlwt.Workbook()
    ws = wb.add_sheet("인구")
    ws.write_merge(0, 0, 0, 2, "표 1. 시도별 인구")
    for c, v in enumerate(["지역", "남자", "여자"]):
        ws.write(1, c, v)
    for c, v in enumerate(["서울", 4774302.0, 4934181]):
        ws.write(2, c, v)
    ws.write(3, 0, "기준일")
    ws.write(3, 1, datetime.datetime(2026, 11, 1), xlwt.easyxf(num_format_str="YYYY-MM-DD"))
    wb.save(str(tmp_path / "인구.xls"))

    res = ingest(tmp_path / "인구.xls")
    assert res.doc.engine == "xls" and res.report.ok
    assert [b.text for b in res.doc.blocks if b.kind == "text"] == ["표 1. 시도별 인구"]
    table = next(b.text for b in res.doc.blocks if b.kind == "table")
    assert "| 서울 | 4774302 | 4934181 |" in table and "| 기준일 | 2026-11-01 |  |" in table


def test_langchain_loader_and_cli(sample_hwpx, tmp_path, capsys):
    pytest.importorskip("syhwp")
    docs = KoragLoader(sample_hwpx).load()
    assert docs and docs[0].metadata["source"].endswith("문서규정.hwpx")
    out = tmp_path / "chunks.jsonl"
    assert main(["ingest", str(sample_hwpx), "-o", str(out)]) == 0
    first = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
    assert first["meta"]["heading_path"] == ["제1조(목적)"]
    assert main(["doctor"]) == 0 and "syhwp" in capsys.readouterr().out


def test_eval_report(sample_hwpx, tmp_path):
    pytest.importorskip("syhwp")
    cases = [{"file": str(sample_hwpx), "expect": ["문서 처리", "없는 문구"], "same_row": [["영업이익", "210"], ["매출", "210"]]}]
    f = tmp_path / "cases.json"
    f.write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
    report = evalset.run(f)
    assert report.text_recall == 0.5 and report.row_accuracy == 0.5
    assert "없는 문구" in report.table()
