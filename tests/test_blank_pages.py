"""원래 빈 쪽(인쇄용 백지)과 못 읽은 쪽을 가린다.

실문서: 통계청 보도자료 PDF 두 개는 표지·차례 뒤에 아무것도 그려져 있지 않은 쪽이 끼어 있는데, 검수가 "읽힌 내용이 없음"으로
걸어 모든 엔진과 OCR·비전이 백지를 다시 읽고도 경고가 남았다.
불변 조건: 빈 쪽은 문제로 세지 않는다. 무엇이라도 그려진 쪽을 못 읽었으면 반드시 문제로 남는다.
"""

import random
import zlib

import pytest

from korag import ingest, pdfutil
from korag.parsers import OcrParser, VisionParser, get
from korag.quality import inspect
from korag.schema import Block, ParsedDoc

pymupdf = pytest.importorskip("pymupdf")

BODY = "시행일은 2026년 12월 22일이며 각 부서장은 소관 업무에 반영하여 주시기 바랍니다."


def _draw(page, kind):
    if kind == "글":
        page.insert_text((72, 72), BODY, fontname="korea", fontsize=9)
    elif kind == "선":  # 글자를 윤곽선으로 바꾼 쪽: 글자 층도 그림도 없지만 내용은 있다
        page.draw_line((72, 72), (200, 90))
    elif kind == "주석":
        page.add_freetext_annot(pymupdf.Rect(72, 72, 300, 120), "memo")
    elif kind == "그림":
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 50, 50))
        pix.clear_with(200)
        page.insert_image(pymupdf.Rect(72, 200, 200, 300), pixmap=pix)
    elif kind == "묶음":  # 다른 PDF의 쪽을 통째로 얹은 것(Form XObject)
        src = pymupdf.open()
        src.new_page().draw_line((72, 72), (200, 90))
        page.show_pdf_page(page.rect, src, 0)
    else:
        assert kind == "빈 쪽"


def _pdf(path, kinds):
    doc = pymupdf.open()
    for kind in kinds:
        _draw(doc.new_page(), kind)
    doc.save(path)
    return str(path)


def _facts(path):
    return {"raw_text": pdfutil.text_layer(path), "image_pages": pdfutil.image_pages(path),
            "blank_pages": pdfutil.blank_pages(path)}


class Counter:
    def __init__(self):
        self.calls = 0

    def __call__(self, png, prompt=None):
        self.calls += 1
        return BODY


def test_blank_page_is_not_an_issue_and_is_not_reread(tmp_path):
    path = _pdf(tmp_path / "보도자료.pdf", ["글", "빈 쪽", "글"])
    ocr, vision = Counter(), Counter()
    res = ingest(path, engines=[get("pymupdf"), OcrParser(ocr), VisionParser(vision)])
    assert res.report.ok and res.report.score == 1.0, res.report.summary()
    assert (ocr.calls, vision.calls) == (0, 0), "백지를 OCR·비전에 넘겼다"
    assert res.doc.pages == [1, 3]
    assert any("빈 쪽" in line and "[2]" in line for line in res.log), res.log  # 건너뛴 쪽은 기록에 남는다


@pytest.mark.parametrize("kind, code", [("선", "empty"), ("주석", "empty"), ("묶음", "empty"), ("그림", "scan_page")])
def test_drawn_but_unread_page_stays_flagged(tmp_path, kind, code):
    path = _pdf(tmp_path / "문서.pdf", ["글", kind])
    assert pdfutil.blank_pages(path) == set()
    report = inspect(ParsedDoc(path, "e", [Block("text", BODY, page=1)]), **_facts(path))
    assert [(i.page, i.code) for i in report.issues] == [(2, code)]


def _raw_pdf(path, *streams, flate=True):
    """내용 스트림의 바이트를 그대로 정한 한 쪽짜리 PDF. flate면 압축 표시를 붙인다(바이트가 깨져 있어도)."""
    n = len(streams)
    refs = b" ".join(b"%d 0 R" % (4 + i) for i in range(n))
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents[%s]/Resources<</Font<</F1 %d 0 R>>>>>>" % (refs, 4 + n)]
    objs += [b"<<%s/Length %d>>\nstream\n%s\nendstream" % (b"/Filter/FlateDecode" if flate else b"", len(s), s) for s in streams]
    objs.append(b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>")
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)
    path.write_bytes(out)
    return str(path)


TEXT = zlib.compress(b"BT /F1 12 Tf 40 700 Td (HELLO WORLD) Tj ET " * 20)


@pytest.mark.parametrize("streams", [
    [b"\0\0\0\0" + TEXT[4:]], [TEXT[:12] + b"\xff" * 8 + TEXT[20:]], [TEXT[:10]],  # 앞·중간 손상, 잘림
    [zlib.compress(b""), TEXT[:10]],                                            # 여러 스트림 중 하나만 손상
    [zlib.compress(b"q /Im0 Do Q")],                                            # 가리키는 그림이 파일에 없음
])
def test_damaged_page_is_not_mistaken_for_blank(tmp_path, streams):
    """pdfium은 손상된 쪽도 오류 없이 '개체 0개'로 내놓는다. 빈 쪽으로 넘기면 내용이 조용히 사라진다."""
    path = _raw_pdf(tmp_path / "손상.pdf", *streams)
    assert pdfutil.text_layer(path) == {1: ""}
    assert pdfutil.blank_pages(path) == set()


@pytest.mark.parametrize("flate", [True, False])
@pytest.mark.parametrize("content", [
    b"", b" \n", b"q Q", b"q 1 0 0 1 0 0 cm 0 0 595 842 re W* n Q", b"/Artifact <</MCID 0 /T (a b) /H <FEFF>>> BDC EMC",
    b"BT /F1 12 Tf 1 0 0 1 72.5 -.5 Tm [] 0 d ET",
])
def test_page_with_only_state_commands_is_blank(tmp_path, content, flate):
    """편집기가 만든 백지에는 좌표·자르기·태그 명령만 들어 있곤 한다. 그리는 명령이 없으면 빈 쪽이다."""
    path = _raw_pdf(tmp_path / "백지.pdf", zlib.compress(content) if flate else content, flate=flate)
    assert pdfutil.blank_pages(path) == {1}


@pytest.mark.parametrize("n", [1, 3])
def test_document_of_only_blank_pages_is_still_flagged(tmp_path, n):
    """문서 전체가 비면 조각이 0개다. 빈 마크다운과 똑같이 경고해야 조용히 통과하지 않는다."""
    path = _pdf(tmp_path / "백지.pdf", ["빈 쪽"] * n)
    res = ingest(path, engines=[get("pymupdf")])
    assert not res.chunks
    assert {i.code for i in res.report.issues} == {"empty"} and not res.report.ok


def test_all_blank_rule_looks_at_whole_document_not_the_repaired_pages():
    """고치기 단계는 몇 쪽만 골라 검수한다. 고른 쪽이 다 빈 쪽이어도 문서에 다른 쪽이 있으면 경고하지 않는다."""
    facts = {"raw_text": {1: BODY, 2: ""}, "blank_pages": {2}}
    assert inspect(ParsedDoc("x", "e", []), pages={2}, **facts).ok


def test_broken_text_on_blank_page_is_still_checked():
    """엔진이 빈 쪽에서 깨진 글을 지어냈으면 그 글은 그대로 검수한다."""
    doc = ParsedDoc("x", "e", [Block("text", BODY, page=1), Block("text", "\uf001" * 20, page=2)])
    report = inspect(doc, raw_text={1: BODY, 2: ""}, blank_pages={2})
    assert [(i.page, i.code) for i in report.issues] == [(2, "broken_chars")]


def test_blank_and_unread_pages_property(tmp_path):
    """무작위 쪽 구성: 아무것도 못 읽은 결과에서 빈 쪽만 빠지고, 그려진 쪽은 하나도 빠짐없이 걸린다."""
    rng = random.Random(20270102)
    for n in range(20):
        kinds = ["글"] + [rng.choice(["글", "선", "주석", "그림", "묶음", "빈 쪽", "빈 쪽"]) for _ in range(rng.randint(1, 7))]
        rng.shuffle(kinds)
        path = _pdf(tmp_path / f"{n}.pdf", kinds)
        drawn = {i for i, kind in enumerate(kinds, start=1) if kind != "빈 쪽"}
        assert pdfutil.blank_pages(path) == set(range(1, len(kinds) + 1)) - drawn, kinds
        assert inspect(ParsedDoc(path, "e", []), **_facts(path)).bad_pages == drawn, kinds
