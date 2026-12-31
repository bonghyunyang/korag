"""고치기(repair)의 불변 조건: 있던 글을 잃지 않는다, 읽은 쪽은 버리지 않는다, 실패는 로그에 남는다."""

import io
import random

import pytest

from korag import ingest, ingest_many, pdfutil
from korag.parsers import NoEngineError, OcrParser, VisionParser, base, get, resolve_ocr
from korag.quality import inspect
from korag.schema import Block, ParsedDoc

pymupdf = pytest.importorskip("pymupdf")

GOOD = "시행일은 2026년 12월 22일이며 각 부서장은 소관 업무에 반영하여 주시기 바랍니다. 붙임 문서를 참고한다."
PUA = "\uf001\uf002\uf003\uf004"


class Fake:
    """쪽마다 정해 둔 글을 내놓는 엔진."""

    suffixes = (".pdf",)

    def __init__(self, name, pages):
        self.name, self.pages = name, pages

    def available(self):
        return True

    def parse(self, path, pages=None):
        blocks = [Block("text", t, page=p) for p, t in self.pages.items() if t and (pages is None or p in pages)]
        return ParsedDoc(str(path), self.name, blocks)


def _pdf(path, n=1, *, image=False, text=None):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 50, 50))
    pix.clear_with(200)
    doc = pymupdf.open()
    for _ in range(n):
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text, fontname="korea", fontsize=9)
        if image:
            page.insert_image(pymupdf.Rect(72, 200, 200, 300) if text else page.rect, pixmap=pix)
    doc.save(path)
    return path


def _fail_on(*bad, text=GOOD):
    """몇 번째 호출에서 실패할지 정한 가짜 모델. 호출 수를 calls에 센다."""
    def fn(png, prompt=None):
        fn.calls += 1
        if fn.calls in bad:
            raise RuntimeError(f"HTTP 429 #{fn.calls}")
        return text

    fn.calls = 0
    return fn


# ---------- 빈 결과로 갈아 끼우지 않는다 ----------

@pytest.mark.parametrize("readable", [True, False])  # False: 텍스트 레이어를 못 여는 PDF (검수 기준이 없음)
def test_empty_candidate_never_replaces_text(tmp_path, readable):
    path = tmp_path / "문서.pdf"
    _pdf(path) if readable else path.write_bytes(b"%PDF-1.4 broken")
    body = f"본문 {PUA} 매출 1,200억원 영업이익 210억원 확정"
    res = ingest(path, engines=[Fake("a", {1: body}), Fake("b", {})])
    assert "영업이익" in res.doc.markdown() and res.chunks
    assert not res.report.ok, "아무것도 못 고쳤는데 통과로 바뀌었다"


def test_repair_never_empties_a_page_property(tmp_path):
    """무작위 엔진 조합: 첫 엔진이 글을 읽은 쪽은 무엇을 이어 돌려도 글이 남는다."""
    rng = random.Random(20261222)
    path = _pdf(tmp_path / "문서.pdf", 4)
    pool = ["", GOOD, PUA * 5, f"짧은 글 {PUA}", "가", "豆量召望章礼" * 3]
    for _ in range(40):
        engines = [Fake(f"e{i}", {p: rng.choice(pool) for p in range(1, 5)}) for i in range(rng.randint(2, 4))]
        had = {p for p, t in engines[0].pages.items() if t}
        res = ingest(path, engines=engines)
        assert had <= {b.page for b in res.doc.blocks if b.text.strip()}, [e.pages for e in engines]


# ---------- 중간에 실패해도 읽은 쪽은 살린다 ----------

@pytest.mark.parametrize("kind", ["vision", "ocr"])
def test_one_failed_page_keeps_the_others(tmp_path, kind):
    path = _pdf(tmp_path / "스캔.pdf", 4, image=True)
    fn = _fail_on(2)
    parser = VisionParser(fn) if kind == "vision" else OcrParser(fn)
    res = ingest(path, engines=[get("pymupdf"), parser])
    assert fn.calls == 4
    assert {b.page for b in res.doc.blocks if b.text} == {1, 3, 4}
    assert res.report.bad_pages == {2}
    assert f"{parser.name}: 실패 (RuntimeError: HTTP 429 #2) — 2쪽" in res.log


def test_repeated_failures_stop_early_and_are_logged(tmp_path):
    """한도 초과처럼 계속 실패하면 끝까지 두드리지 않는다. 앞에서 읽은 쪽은 남는다."""
    path = _pdf(tmp_path / "스캔.pdf", 6, image=True)
    fn = _fail_on(2, 3, 4, 5, 6)
    res = ingest(path, vision=fn, ocr=False, engines=[get("pymupdf"), VisionParser(fn)])
    assert fn.calls == 1 + base.MAX_PAGE_FAILURES
    assert res.report.bad_pages == {2, 3, 4, 5, 6}
    assert any("남은 [4, 5, 6]쪽은 시도하지 않음" in line for line in res.log), res.log


def test_all_pages_failed_is_engine_failure(tmp_path):
    path = _pdf(tmp_path / "스캔.pdf", 3, image=True)
    res = ingest(path, engines=[get("pymupdf"), VisionParser(_fail_on(1, 2, 3))])
    assert "vision: 실패 (RuntimeError: HTTP 429 #1)" in res.log  # 자가개선 프롬프트가 이 모양으로 일시 오류를 가린다


def test_whole_document_read_does_not_hide_missing_page(tmp_path):
    """첫 엔진으로 문서 전체를 읽다 실패하면, 쪽이 빠진 채 '읽기 완료'가 되지 않는다."""
    path = _pdf(tmp_path / "스캔.pdf", 3, image=True)
    with pytest.raises(NoEngineError, match="429"):
        ingest(path, engines=[VisionParser(_fail_on(2))])


def test_ocr_failed_page_goes_to_vision(tmp_path):
    path = _pdf(tmp_path / "스캔.pdf", 3, image=True)
    vision = _fail_on()
    res = ingest(path, engines=[get("pymupdf"), OcrParser(_fail_on(2)), VisionParser(vision)])
    assert vision.calls == 1 and res.report.ok


def test_describe_images_keeps_descriptions_before_failure(tmp_path):
    path = _pdf(tmp_path / "차트.pdf", 3, image=True, text=GOOD)
    res = ingest(path, engines=[get("pymupdf")], vision=_fail_on(2, text="막대그래프: 매출 1,200억원"), describe_images=True)
    assert [b.page for b in res.doc.blocks if b.kind == "image" and "막대그래프" in b.text] == [1]
    assert any(line.startswith("그림 설명 중단 (RuntimeError") and "2쪽부터" in line for line in res.log), res.log


def test_describe_skips_pages_vision_already_repaired(tmp_path):
    """고치기 단계에서 비전이 통째로 읽은 쪽은 그림 설명(describe)이 또 부르지 않는다."""
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 50, 50))
    pix.clear_with(200)
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((72, 72), GOOD, fontname="korea", fontsize=9)
    p1.insert_image(pymupdf.Rect(72, 200, 200, 300), pixmap=pix)  # 글 + 차트
    p2 = doc.new_page()
    p2.insert_image(p2.rect, pixmap=pix)                            # 그림만 (스캔 쪽)
    path = tmp_path / "혼합.pdf"
    doc.save(path)

    calls = []

    def vision(png, prompt=None):
        calls.append(prompt)
        if "인포그래픽만" in (prompt or ""):  # 그림 설명(describe) 호출
            return "차트: 매출 1,200억원 (1위)"
        return GOOD + " " + GOOD  # 쪽 전체를 읽는 고치기 호출

    res = ingest(path, vision=vision, ocr=False, describe_images=True,
                 engines=[get("pymupdf"), VisionParser(vision)])
    assert res.report.ok, res.report.summary()
    assert len(calls) == 2  # 2쪽 고치기 1번 + 1쪽 그림 설명 1번 (2쪽은 다시 부르지 않는다)
    described = [b.page for b in res.doc.blocks if b.kind == "image" and "매출 1,200억원" in b.text]
    assert described == [1]
    assert any(line.startswith("그림 설명 추가: [1]쪽") for line in res.log), res.log


# ---------- 잘린 답 ----------

@pytest.mark.parametrize("meta, ok", [
    ({"finish_reason": "stop"}, True), ({"stop_reason": "end_turn"}, True), ({}, True),
    ({"finish_reason": "length"}, False), ({"stop_reason": "max_tokens"}, False), ({"finish_reason": "MAX_TOKENS"}, False),
])
def test_truncated_vision_answer_is_not_accepted(tmp_path, meta, ok):
    from langchain_core.messages import AIMessage

    class Model:
        def invoke(self, messages):
            return AIMessage(content=GOOD, response_metadata=meta)

    res = ingest(_pdf(tmp_path / "스캔.pdf", image=True), engines=[get("pymupdf"), VisionParser(Model())])
    assert res.report.ok is ok
    assert ok or any("잘렸습니다" in line for line in res.log)


# ---------- 글자 층이 깨진 PDF ----------

def _broken_tounicode_pdf(path, letters):
    """화면에는 멀쩡하지만 글자표(ToUnicode)가 사설 영역을 가리켜, 꺼내면 깨진 글자가 나오는 PDF."""
    cmap = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /X def /CMapType 2 def "
            b"1 begincodespacerange <00> <FF> endcodespacerange "
            b"1 beginbfrange <41> <5A> <F041> endbfrange endcmap end end")
    content = f"BT /F1 12 Tf 40 700 Td ({letters}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 6 0 R >>",
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(cmap), cmap)]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)
    path.write_bytes(out)
    return path


def test_ocr_recovers_page_with_broken_text_layer(tmp_path):
    """깨진 글자 층을 기준으로 재면 OCR이 제대로 읽은 결과가 '누락'으로 버려졌다."""
    path = _broken_tounicode_pdf(tmp_path / "깨진글자층.pdf", "ABCDEFGHIJKLMNOPQRSTUVWXYZ" * 2)
    layer = pdfutil.text_layer(str(path))[1]
    assert sum("\ue000" <= c <= "\uf8ff" for c in layer) >= 30, repr(layer)
    before = ingest(path, engines=[get("pymupdf")])
    assert {i.code for i in before.report.issues} & {"broken_chars", "low_coverage"}
    res = ingest(path, engines=[get("pymupdf"), OcrParser(lambda png: GOOD)])
    assert res.report.ok, res.log
    assert "소관 업무" in res.doc.markdown() and res.doc.engine == "pymupdf+ocr:custom"


BROKEN_LAYERS = {
    "사설 영역": "".join(chr(0xF000 + i) for i in range(len(GOOD))),
    "cid": "".join(f"(cid:{i})" for i in range(len(GOOD))),
    "자모": "".join(c for ch in GOOD for c in __import__("unicodedata").normalize("NFD", ch)),
    "cp949→latin1": GOOD.encode("cp949").decode("latin1"),
    "utf8→latin1": GOOD.encode("utf-8").decode("latin1"),
}


@pytest.mark.parametrize("layer", BROKEN_LAYERS.values(), ids=BROKEN_LAYERS.keys())
def test_broken_layer_accepts_good_text_but_not_missing_text(layer):
    def codes(text):
        doc = ParsedDoc("x", "e", [Block("text", text, page=1)] if text else [])
        return {i.code for i in inspect(doc, raw_text={1: layer}, pages={1}).issues}

    assert codes(GOOD) == set()
    assert "low_coverage" in codes("")            # 빈 결과·일부만 읽은 결과는 그대로 걸린다
    assert "low_coverage" in codes(GOOD[:8])
    assert codes(layer), "깨진 글자 층을 그대로 옮긴 결과가 통과했다"


def test_partly_broken_layer_still_checks_healthy_text():
    healthy = "매출 1,200억원 영업이익 210억원 당기순이익 95억원 부채비율 48.5퍼센트 확정 공시"
    layer = healthy + PUA * 5
    other = "전혀 다른 내용으로 길게 채운 글입니다 " * 5
    doc = ParsedDoc("x", "e", [Block("text", other, page=1)])
    assert [i.code for i in inspect(doc, raw_text={1: layer}).issues] == ["low_coverage"]


@pytest.mark.parametrize("broken, ocr_reads", [(1, False), (60, True)])
def test_ocr_does_not_flatten_table_for_a_few_broken_glyphs(tmp_path, broken, ocr_reads):
    """표가 있는 쪽은 글자 몇 개만 깨졌으면 표를 지킨다. 대부분 깨졌으면 표도 못 쓰므로 OCR이 읽는다."""

    class Table(Fake):
        def parse(self, path, pages=None):
            table = f"| 구분 | 금액 |\n|---|---|\n| 매출 {PUA[0] * broken} | 1,200 |\n| 영업이익 | 210 |"
            return ParsedDoc(str(path), "t", [Block("table", table, page=1)])

    path = _pdf(tmp_path / "표.pdf")
    ocr, vision = _fail_on(), _fail_on(text="| 구분 | 금액 |\n|---|---|\n| 매출 | 1,200 |")
    res = ingest(path, engines=[Table("t", {}), OcrParser(ocr)])
    assert bool(ocr.calls) is ocr_reads
    assert any(b.kind == "table" for b in res.doc.blocks) is not ocr_reads
    assert res.report.ok is ocr_reads  # 표를 지킨 쪽은 경고가 남는다 (조용히 넘어가지 않는다)
    if not ocr_reads:  # 표를 만들 수 있는 비전은 그대로 맡는다
        res = ingest(path, engines=[Table("t", {}), OcrParser(ocr), VisionParser(vision)])
        assert vision.calls == 1 and res.report.ok and any(b.kind == "table" for b in res.doc.blocks)


# ---------- 쪽 그림 크기·OCR 객체·경로 하나 ----------

@pytest.mark.parametrize("w, h", [(595, 842), (14400, 14400), (200, 14400)])
def test_render_png_caps_pixels(tmp_path, monkeypatch, w, h):
    from PIL import Image

    monkeypatch.setattr(pdfutil, "MAX_RENDER_PIXELS", 3_000_000)  # 시험은 작은 상한으로 가볍게
    doc = pymupdf.open()
    doc.new_page(width=w, height=h)
    path = tmp_path / "큰쪽.pdf"
    doc.save(path)
    size = Image.open(io.BytesIO(pdfutil.render_png(str(path), 1))).size
    assert size[0] * size[1] <= 3_000_000 * 1.01
    assert size[0] / size[1] == pytest.approx(w / h, rel=0.02)
    if w == 595:
        assert size == (1190, 1684)  # 보통 쪽은 그대로


def test_unavailable_ocr_object_is_an_error():
    class Off:
        name = "off1"

        def available(self):
            return False

        def read(self, png):
            return ""

    with pytest.raises(NoEngineError, match="off1"):
        resolve_ocr(Off())


def test_ingest_many_accepts_single_file(tmp_path):
    path = tmp_path / "메모.md"
    path.write_text("# 제목\n\n본문입니다.", encoding="utf-8")
    for src in (path, str(path)):
        batch = ingest_many(src)
        assert len(batch.results) == 1 and not batch.failures
    assert len(ingest_many(str(tmp_path / "없음.pdf")).failures) == 1
