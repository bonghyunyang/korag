"""pypdfium2(PDFium) 글자 파서 — 자바·AGPL 없이 PDF 글자 쪽을 읽는 fallback."""

import pytest

from korag import ingest, pdfutil
from korag.parsers import (
    DEFAULT_ORDER, OcrParser, OpenDataLoaderParser, PyMuPDFParser, engines_for, get,
)
from korag.parsers.pdf import PypdfiumParser, _page_paragraphs
from korag.quality import inspect

pytest.importorskip("pypdfium2")

TEXT = "스캔된 공문서 본문입니다. 수신: 각 부서장. 시행일: 2026년 12월 21일."


def _fake_ocr(text: str = TEXT, name: str = "fake"):
    calls = []

    def fn(png: bytes) -> str:
        assert png.startswith(b"\x89PNG")
        calls.append(len(png))
        return text

    fn.__name__ = name
    fn.calls = calls
    return fn


@pytest.fixture
def mixed_pdf(tmp_path):
    """1쪽은 글자, 2쪽은 그림만(스캔) 있는 혼합 PDF."""
    pymupdf = pytest.importorskip("pymupdf")
    src = pymupdf.open()
    page = src.new_page()
    page.insert_text((72, 100), "감사 결과 주요 지적사항", fontname="korea", fontsize=18)
    pix = page.get_pixmap(dpi=100)
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((72, 80), "제1장 감사 개요", fontname="korea", fontsize=16)
    p1.insert_text((72, 110), "□ 감사 기간: 2026년 1월부터 3월까지 실시하였다.", fontname="korea", fontsize=11)
    p1.insert_text((72, 130), "□ 감사 대상: 본청 및 소속기관 전체를 대상으로 한다.", fontname="korea", fontsize=11)
    p2 = doc.new_page()
    p2.insert_image(p2.rect, pixmap=pix)
    path = tmp_path / "혼합.pdf"
    doc.save(path)
    return path


def test_page_paragraphs_normalizes_line_endings_and_whitespace():
    raw = "  첫 줄  \r\n둘째 줄\r\n\r\n\r\n 다음 문단\u00a0 입니다. \r"
    assert _page_paragraphs(raw) == ["첫 줄\n둘째 줄", "다음 문단 입니다."]
    assert _page_paragraphs(" \r\n\t ") == []


def test_pypdfium2_parses_all_pages_and_page_subset(sample_pdf):
    parser = PypdfiumParser()
    assert parser.available() and parser.name == "pypdfium2"

    doc = parser.parse(str(sample_pdf))
    assert doc.engine == "pypdfium2"
    assert doc.pages == [1, 2]
    assert all(b.kind == "text" and b.page in (1, 2) for b in doc.blocks)
    md = doc.markdown()
    assert "제1장 사업 개요" in md and "제2장 사업 개요" in md and "영업이익" in md
    # 줄바꿈·앞뒤 공백이 정리되고 \r이 남지 않는다
    assert "\r" not in md and "\u00a0" not in md
    assert all(line == line.strip() for b in doc.blocks for line in b.text.split("\n"))
    # 텍스트 레이어와 맞춰 보는 검수를 그대로 통과한다
    report = inspect(doc, raw_text=pdfutil.text_layer(str(sample_pdf)), image_pages=pdfutil.image_pages(str(sample_pdf)))
    assert report.ok, report.summary()

    only2 = parser.parse(str(sample_pdf), pages={2})
    assert only2.pages == [2]
    assert "제2장" in only2.markdown() and "제1장" not in only2.markdown()
    assert all(b.page == 2 for b in only2.blocks)


def test_pypdfium2_fallback_without_java_and_pymupdf(sample_pdf, monkeypatch):
    """자바(opendataloader)도 AGPL(pymupdf)도 없는 환경에서 pypdfium2가 글자 PDF를 읽는다."""
    monkeypatch.setattr(OpenDataLoaderParser, "available", lambda self: False)
    monkeypatch.setattr(PyMuPDFParser, "available", lambda self: False)
    assert not OpenDataLoaderParser().available() and not PyMuPDFParser().available()
    assert [e.name for e in engines_for(str(sample_pdf))] == ["pypdfium2"]

    res = ingest(sample_pdf, ocr=False)  # NoEngineError 없이 끝까지 돌아야 한다
    assert res.doc.engine == "pypdfium2"
    assert res.report.ok, res.report.summary()
    assert "추진 배경" in res.doc.markdown() and "영업이익" in res.doc.markdown()
    assert any(line == "엔진 순서: pypdfium2" for line in res.log), res.log


def test_default_pdf_order_keeps_existing_priority(sample_pdf, monkeypatch):
    assert DEFAULT_ORDER[".pdf"] == ["opendataloader", "pymupdf", "pypdfium2", "ocr", "vision"]

    class Ready:
        suffixes = (".pdf",)

        def __init__(self, name):
            self.name = name

        def available(self):
            return True

    extra = {n: Ready(n) for n in ("opendataloader", "pymupdf", "pypdfium2", "ocr", "vision")}
    assert [e.name for e in engines_for(str(sample_pdf), extra)] == DEFAULT_ORDER[".pdf"]

    # 자바가 없는 환경에서도 pymupdf가 깔려 있으면 pypdfium2보다 pymupdf가 먼저다
    monkeypatch.setattr(OpenDataLoaderParser, "available", lambda self: False)
    if PyMuPDFParser().available():
        assert [e.name for e in engines_for(str(sample_pdf))][:2] == ["pymupdf", "pypdfium2"]
        assert ingest(sample_pdf, ocr=False).doc.engine == "pymupdf"


def test_pypdfium2_scanned_page_is_flagged_and_goes_to_ocr(scan_pdf):
    res = ingest(scan_pdf, engines=[get("pypdfium2")])
    assert res.doc.engine == "pypdfium2"
    assert not res.report.ok and {i.code for i in res.report.issues} == {"scan_page"}

    fn = _fake_ocr()
    res = ingest(scan_pdf, engines=[get("pypdfium2"), OcrParser(fn)])
    assert len(fn.calls) == 1
    assert res.doc.engine == "pypdfium2+ocr:fake"
    assert res.report.ok, res.report.summary()
    assert TEXT in res.doc.markdown()


def test_pypdfium2_mixed_pdf_only_scanned_page_goes_to_ocr(mixed_pdf):
    fn = _fake_ocr()
    res = ingest(mixed_pdf, engines=[get("pypdfium2"), OcrParser(fn)])
    assert len(fn.calls) == 1  # 스캔 쪽(2쪽)만 다시 읽는다
    assert res.report.ok, res.report.summary()
    assert res.doc.engine == "pypdfium2+ocr:fake"
    p1 = "\n".join(b.text for b in res.doc.page_blocks(1))
    p2 = "\n".join(b.text for b in res.doc.page_blocks(2))
    assert "감사 기간" in p1 and TEXT in p2


def test_pypdfium2_decodes_hancom_equation_font(tmp_path):
    """다른 PDF 엔진처럼 결과를 내놓기 전에 한컴 수식 글꼴(HyhwpEQ) 글자를 바꾼다."""
    from test_units import _eq_pdf

    path, _ = _eq_pdf(tmp_path, "ABCDEF+HyhwpEQ")
    doc = PypdfiumParser().parse(path)
    assert [b.text for b in doc.blocks] == ["m(x,t)=2015\ue06d"]
