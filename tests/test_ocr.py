"""로컬 OCR 플러그인: ocr= 해석, 등록, 스캔 쪽 복구, 우선순위(ocr → vision), 미설치 환경."""

import subprocess
import sys

import pytest

from korag import ingest
from korag.parsers import (
    FunctionOcr, NoEngineError, OcrParser, RapidOcrEngine, VisionParser, get, register_ocr, resolve_ocr,
)
from korag.parsers import base, ocr as ocr_mod
from korag.parsers.ocr import layout_lines
from korag.schema import Block, ParsedDoc

pytest.importorskip("pymupdf")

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
def clean_registry(monkeypatch):
    """테스트마다 OCR 등록부를 복사본으로 바꿔 서로 영향이 없게 한다."""
    monkeypatch.setattr(ocr_mod, "_OCR", dict(ocr_mod._OCR))
    monkeypatch.setattr(ocr_mod, "AUTO_ORDER", list(ocr_mod.AUTO_ORDER))
    return ocr_mod


@pytest.fixture
def pdf_order(monkeypatch):
    """자바 유무와 상관없이 같은 결과가 나오게 PDF 순서를 고정한다 (ocr·vision 자리는 그대로)."""
    monkeypatch.setitem(base.DEFAULT_ORDER, ".pdf", ["pymupdf", "ocr", "vision"])


@pytest.fixture
def mixed_pdf(tmp_path):
    """1쪽은 텍스트, 2쪽은 그림만(스캔) 있는 PDF."""
    import pymupdf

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


# ---------- ocr= 해석 ----------

def test_resolve_off_values():
    for v in (None, False, "none", "off", "NONE", ""):
        assert resolve_ocr(v) is None


def test_resolve_function_and_instance():
    fn = _fake_ocr(name="myocr")
    eng = resolve_ocr(fn)
    assert isinstance(eng, FunctionOcr) and eng.name == "myocr"
    assert eng.read(b"\x89PNG...") == TEXT
    assert resolve_ocr(lambda png: "x").name == "custom"

    class MyEngine:
        name = "mine"

        def available(self):
            return True

        def read(self, png):
            return "글"

    inst = MyEngine()
    assert resolve_ocr(inst) is inst


def test_resolve_bad_values(clean_registry):
    with pytest.raises(NoEngineError, match="등록되지 않은 OCR"):
        resolve_ocr("없는엔진")
    with pytest.raises(TypeError):
        resolve_ocr(123)

    class Missing:
        name = "missing"

        def available(self):
            return False

        def read(self, png):
            return ""

    register_ocr(Missing())
    with pytest.raises(NoEngineError, match="설치되어 있지 않습니다"):
        resolve_ocr("missing")


def test_resolve_auto(clean_registry, monkeypatch):
    monkeypatch.setattr(RapidOcrEngine, "available", lambda self: False)
    assert resolve_ocr("auto") is None  # 아무것도 없으면 조용히 끔
    assert resolve_ocr(True) is None
    fn = _fake_ocr(name="first")
    register_ocr(fn, name="first", position=0)
    assert resolve_ocr("auto").name == "first"
    register_ocr(_fake_ocr(name="hidden"), name="hidden", auto=False, position=0)
    assert resolve_ocr("auto").name == "first"  # auto=False는 이름으로만 고를 수 있다
    assert resolve_ocr("hidden").name == "hidden"


def test_register_ocr_extension_point(clean_registry, monkeypatch, scan_pdf, pdf_order):
    """README 예제 그대로: 함수 하나를 등록하면 ocr="이름"·ocr="auto"로 쓸 수 있다."""
    from korag import register_ocr as top_level  # 최상위에서도 꺼낼 수 있다

    monkeypatch.setattr(RapidOcrEngine, "available", lambda self: False)
    fn = _fake_ocr(name="my_ocr")
    top_level(fn, name="my_ocr")
    res = ingest(scan_pdf, ocr="my_ocr")
    assert fn.calls and res.report.ok and "ocr:my_ocr" in res.doc.engine
    res = ingest(scan_pdf)  # 기본 "auto"가 설치된 첫 엔진(my_ocr)을 고른다
    assert res.report.ok and "ocr:my_ocr" in res.doc.engine


# ---------- 스캔 쪽 복구 ----------

def test_ocr_recovers_scan_page(scan_pdf, pdf_order):
    fn = _fake_ocr()
    res = ingest(scan_pdf, ocr=fn)
    assert len(fn.calls) == 1
    assert res.report.ok, res.report.summary()
    assert "ocr:fake" in res.doc.engine
    assert "공문서" in res.doc.markdown()
    assert any(line.startswith("OCR(fake): 1쪽 읽어 1쪽 고침") for line in res.log), res.log
    assert any("→ ocr:fake" in line for line in res.log if line.startswith("엔진 순서"))


def test_ocr_reads_only_bad_page(mixed_pdf, pdf_order):
    fn = _fake_ocr("감사 결과 주요 지적사항은 다음과 같다. 예산 집행 부적정 3건.")
    res = ingest(mixed_pdf, ocr=fn)
    assert len(fn.calls) == 1, "검수를 통과한 쪽까지 OCR에 넘겼다"
    assert res.report.ok
    assert "감사 기간" in res.doc.markdown(page=1)  # 1쪽은 원래 엔진 결과 그대로
    assert "부적정" in res.doc.markdown(page=2)
    assert res.doc.engine == "pymupdf+ocr:fake"


def test_ocr_text_is_not_markdown(scan_pdf, pdf_order):
    """OCR 글 앞의 #·|는 제목·표가 아니다 — 글 블록으로만 들어간다."""
    res = ingest(scan_pdf, ocr=_fake_ocr("# 1. 개요 공문서 안내\n\n| 구분 | 금액 | 공문서 첨부"))
    kinds = {b.kind for b in res.doc.page_blocks(1)}
    assert kinds == {"text"}


def test_ocr_runs_before_vision(scan_pdf, mixed_pdf, pdf_order):
    """정책: OCR이 먼저 고치고, 고친 쪽은 비전 모델을 부르지 않는다."""
    calls = []

    def vision(png, prompt):
        calls.append(1)
        return "비전이 읽은 공문서 본문입니다. 수신: 각 부서장."

    res = ingest(scan_pdf, ocr=_fake_ocr(), vision=vision)
    assert res.report.ok and not calls
    assert "vision" not in res.doc.engine
    order = next(line for line in res.log if line.startswith("엔진 순서"))
    assert order.index("ocr:fake") < order.index("vision")

    # OCR이 못 읽은 쪽은 비전이 맡는다
    res = ingest(mixed_pdf, ocr=_fake_ocr(""), vision=vision)
    assert len(calls) == 1 and res.report.ok
    assert res.doc.engine == "pymupdf+vision"


def test_vision_only_still_works(scan_pdf, pdf_order):
    """vision=만 주고 OCR을 끄면 예전처럼 비전이 고친다."""
    res = ingest(scan_pdf, ocr=False, vision=lambda png, prompt: "비전이 읽은 공문서 본문입니다. 수신: 각 부서장.")
    assert res.report.ok and res.doc.engine.endswith("+vision")
    assert not any("ocr" in line for line in res.log)


def test_engines_argument_ignores_ocr(scan_pdf):
    """정책: engines=를 직접 주면 그 목록만 쓴다. ocr은 덧붙지 않는다(vision과 같은 규칙)."""
    fn = _fake_ocr()
    res = ingest(scan_pdf, engines=[get("pymupdf")], ocr=fn)
    assert not fn.calls and not res.report.ok
    # OCR을 쓰려면 목록에 직접 넣는다
    res = ingest(scan_pdf, engines=[get("pymupdf"), OcrParser(fn)])
    assert fn.calls and res.report.ok


def test_ocr_skips_table_only_pages(tmp_path):
    """표 칸 수만 어긋난 쪽은 글은 잘 읽은 쪽이다 → OCR로 바꾸면 표가 평문이 된다. 넘기지 않는다."""

    class Ragged:
        name = "ragged"
        suffixes = (".pdf",)

        def available(self):
            return True

        def parse(self, path, pages=None):
            table = "| 구분 | 금액 |\n|---|---|\n| 매출 | 1,200 | 남은칸 |"
            return ParsedDoc(str(path), "ragged", [Block("text", "본문 내용이 충분히 들어 있는 쪽입니다.", page=1),
                                                   Block("table", table, page=1)])

    path = tmp_path / "표.pdf"
    path.write_bytes(b"%PDF-1.4 fake")
    fn = _fake_ocr()
    res = ingest(path, engines=[Ragged(), OcrParser(fn)])
    assert not fn.calls
    assert any("맡을 쪽 없음" in line for line in res.log), res.log
    assert any(b.kind == "table" for b in res.doc.blocks)


# ---------- OCR이 없거나 꺼진 환경: 예전과 똑같이 ----------

def test_no_ocr_installed_keeps_scan_warning(scan_pdf, pdf_order, clean_registry, monkeypatch):
    monkeypatch.setattr(RapidOcrEngine, "available", lambda self: False)
    assert resolve_ocr("auto") is None
    res = ingest(scan_pdf)
    assert not res.report.ok
    assert not any("ocr" in line.lower() for line in res.log), res.log
    order = next(line for line in res.log if line.startswith("엔진 순서"))
    assert order == "엔진 순서: pymupdf"
    with pytest.raises(NoEngineError, match="korag\\[ocr\\]"):
        ingest(scan_pdf, ocr="rapidocr")  # 이름으로 콕 집었는데 없으면 조용히 넘어가지 않는다


def test_ocr_off_keeps_scan_warning(scan_pdf, pdf_order):
    res = ingest(scan_pdf, ocr=False)
    codes = {i.code for i in res.report.issues}
    assert not res.report.ok
    # rapidocr이 깔려 있으면 pymupdf가 내부 OCR(중국어 모델)을 돌려 scan_page 대신 다른 문제로 걸린다
    assert codes & {"scan_page", "wrong_script", "broken_chars", "empty"}, codes
    assert any("검수를 통과하지 못한" in line for line in res.log)


def test_import_korag_does_not_load_ocr_libraries():
    code = ("import sys, korag, korag.parsers; "
            "bad = [m for m in ('rapidocr', 'onnxruntime', 'cv2', 'torch') if m in sys.modules]; "
            "print(bad); sys.exit(1 if bad else 0)")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stdout + r.stderr


def test_cli_ocr_option_and_doctor(scan_pdf, pdf_order, capsys, tmp_path):
    from korag.cli import main

    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "ocr:rapidocr" in out and 'ocr="auto"' in out
    out_md = tmp_path / "out.md"
    assert main(["parse", str(scan_pdf), "--ocr", "none", "-o", str(out_md)]) == 0
    assert "엔진 순서: pymupdf\n" in capsys.readouterr().err  # --ocr none이면 OCR을 끼우지 않는다


def test_layout_lines_two_columns():
    # (위 y, 왼 x, 오른 x, 높이, 글) — 왼쪽 단 3줄, 오른쪽 단 3줄
    items = [(10 + i * 20, 10, 90, 10, f"왼{i}") for i in range(3)] + \
            [(10 + i * 20, 110, 190, 10, f"오{i}") for i in range(3)]
    assert layout_lines(items, 200) == ["왼0", "왼1", "왼2", "오0", "오1", "오2"]
    one = [(10, 10, 50, 10, "가"), (12, 60, 100, 10, "나"), (40, 10, 90, 10, "다")]
    assert layout_lines(one, 200) == ["가 나", "다"]


def test_pymupdf_does_not_run_hidden_ocr(long_scan_pdf):
    """pymupdf4llm 자체 OCR(영어·중국어)이 한국어 스캔을 쓰레기로 읽어 검수를 통과하면
    korag의 한국어 OCR이 아예 불리지 않는다. pymupdf 엔진은 글자 층만 읽어야 한다."""
    from korag.parsers import PyMuPDFParser

    if not PyMuPDFParser().available():
        pytest.skip("pymupdf4llm 미설치")
    doc = PyMuPDFParser().parse(str(long_scan_pdf))
    assert "".join(b.text for b in doc.blocks).strip() == ""


# ---------- 실제 OCR 엔진 (설치돼 있을 때만) ----------

@pytest.fixture
def long_scan_pdf(tmp_path):
    """검수를 통과할 만큼 글이 있는 한국어 스캔 쪽 (그림 한 장)."""
    import pymupdf

    src = pymupdf.open()
    page = src.new_page()
    page.insert_text((60, 100), "2026년 10월 산업활동동향", fontname="korea", fontsize=20)
    page.insert_text((60, 140), "전산업생산은 전월 대비 2.1% 감소했다.", fontname="korea", fontsize=14)
    page.insert_text((60, 170), "소매판매는 4.2% 감소, 설비투자는 0.9% 줄었다.", fontname="korea", fontsize=14)
    pix = page.get_pixmap(dpi=150)
    doc = pymupdf.open()
    out = doc.new_page()
    out.insert_image(out.rect, pixmap=pix)
    path = tmp_path / "스캔_보도자료.pdf"
    doc.save(path)
    return path


@pytest.mark.skipif(not RapidOcrEngine().available(), reason='rapidocr·onnxruntime 미설치 (pip install "korag[ocr]")')
def test_real_rapidocr_reads_korean_scan(long_scan_pdf, pdf_order):
    res = ingest(long_scan_pdf, ocr="rapidocr")
    text = res.doc.markdown()
    assert "ocr:rapidocr" in res.doc.engine, res.log
    for phrase in ("산업활동동향", "전산업생산", "2.1%", "소매판매"):
        assert phrase in text, text
    assert res.report.ok, res.report.summary()
    assert any(line.startswith("OCR(rapidocr): 1쪽 읽어 1쪽 고침") for line in res.log), res.log
