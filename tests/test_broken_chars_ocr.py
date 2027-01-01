"""글자 층이 깨진(broken_chars) PDF에서 OCR 복구가 실제로 도는지 확인하는 회귀 테스트.

화면에는 한글 스캔 그림이 멀쩡히 보이지만 글자 층(ToUnicode)이 사설 영역(PUA) 글자로 풀리는 PDF를 만든다.
- 글자만 읽는 엔진(pypdfium2)은 그 글자 때문에 broken_chars로 검수에 걸린다
- 다음 차례인 OCR이 쪽을 그림으로 떠서 읽고, 한글 본문으로 갈아 끼워 검수를 통과한다
- RapidOCR이 설치돼 있으면 실제 엔진으로 끝까지 확인한다(미설치 환경은 skip — CI tests 잡은 [ocr]을 안 깔아 skip)
"""

import pytest

from korag import ingest
from korag.parsers import OcrParser, get
from korag.parsers.ocr import RapidOcrEngine

pytest.importorskip("pypdfium2")

SCAN_LINES = [
    "2026년 10월 산업활동동향",
    "전산업생산은 전월 대비 2.1% 감소했다.",
    "소매판매는 4.2% 감소, 설비투자는 0.9% 줄었다.",
    "광공업 생산은 자동차와 반도체가 줄어 1.5% 감소하였다.",
]
GOOD_TEXT = "\n\n".join(SCAN_LINES)


def _broken_scan_pdf(path):
    """화면은 한글 스캔 그림, 글자 층은 사설 영역으로 풀리는 PDF."""
    pymupdf = pytest.importorskip("pymupdf")

    src = pymupdf.open()
    page = src.new_page(width=595, height=842)
    for i, line in enumerate(SCAN_LINES):
        page.insert_text((60, 100 + i * 32), line, fontname="korea", fontsize=20 if i == 0 else 14)
    pix = page.get_pixmap(dpi=150)
    img, w, h = pix.tobytes("jpeg"), pix.width, pix.height

    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ" * 3  # 보이는 글자 78개 → ToUnicode가 사설 영역으로 보낸다
    cmap = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /X def /CMapType 2 def "
            b"1 begincodespacerange <00> <FF> endcodespacerange "
            b"1 beginbfrange <41> <5A> <F041> endbfrange endcmap end end")
    content = (f"q 595 0 0 842 0 0 cm /Im1 Do Q\nBT /F1 10 Tf 30 25 Td ({letters}) Tj ET").encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> /XObject << /Im1 7 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 6 0 R >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(cmap), cmap),
        b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB /BitsPerComponent 8 "
        b"/Filter /DCTDecode /Length %d >>\nstream\n%s\nendstream" % (w, h, len(img), img),
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)
    path.write_bytes(out)
    return path


def test_broken_font_layer_fails_inspection_and_ocr_repairs_page(tmp_path):
    path = _broken_scan_pdf(tmp_path / "깨진글꼴_스캔.pdf")

    before = ingest(path, engines=[get("pypdfium2")])
    assert [i.code for i in before.report.issues] == ["broken_chars"]
    assert not before.report.ok and before.report.score == 0.0
    assert sum("\ue000" <= c <= "\uf8ff" for c in before.doc.markdown()) >= 30

    def fake_ocr(png: bytes) -> str:
        assert png.startswith(b"\x89PNG")  # 쪽을 그림으로 떠서 넘겼다
        return GOOD_TEXT

    after = ingest(path, engines=[get("pypdfium2"), OcrParser(fake_ocr)])
    assert after.doc.engine == "pypdfium2+ocr:fake_ocr"
    assert after.report.ok and after.report.score == 1.0, after.log
    text = after.doc.markdown()
    assert "산업활동동향" in text and "2.1%" in text
    assert not any("\ue000" <= c <= "\uf8ff" for c in text)  # 깨진 글자가 사라졌다
    assert any(line.startswith("OCR(fake_ocr): 1쪽 읽어 1쪽 고침") for line in after.log), after.log


@pytest.mark.skipif(not RapidOcrEngine().available(), reason='rapidocr·onnxruntime 미설치 (pip install "korag[ocr]")')
def test_real_rapidocr_restores_korean_from_broken_layer_scan(tmp_path):
    path = _broken_scan_pdf(tmp_path / "깨진글꼴_스캔_실제OCR.pdf")
    res = ingest(path, engines=[get("pypdfium2"), OcrParser(RapidOcrEngine())])
    assert "ocr:rapidocr" in res.doc.engine, res.log
    assert res.report.ok, res.log
    text = res.doc.markdown()
    for phrase in ("2026년 10월 산업활동동향", "전산업생산", "2.1%", "소매판매", "설비투자"):
        assert phrase in text, text
    assert not any("\ue000" <= c <= "\uf8ff" for c in text)


def test_symbol_only_text_layer_is_not_used_as_inspection_reference():
    """글꼴이 깨져 글자 층이 기호('·')만으로 꺼내지는 쪽은 기준으로 삼지 않는다.

    그런 층을 기준으로 삼으면 OCR이 한글을 제대로 읽어도 '누락'이 걸려 영영 통과하지 못한다.
    """
    from korag.quality import inspect
    from korag.schema import Block, ParsedDoc

    good = "2026년 10월 산업활동동향 전산업생산은 전월 대비 2.1% 감소했다."
    recovered = ParsedDoc("x", "ocr", [Block("text", good, page=1)])
    assert inspect(recovered, raw_text={1: "·" * 120}).ok
    # 빈 결과는 기호 층이라도 여전히 걸린다
    empty = ParsedDoc("x", "e", [])
    assert "empty" in {i.code for i in inspect(empty, raw_text={1: "·" * 120}).issues}
    # 깨진 글자 코드로 잡히는 층(PUA 등)은 기존 계산 그대로다 — 일부만 읽었으면 누락으로 걸린다
    partial = ParsedDoc("x", "e", [Block("text", good[:8], page=1)])
    assert "low_coverage" in {i.code for i in inspect(partial, raw_text={1: "\ue000" * 80}).issues}
