"""e2e 시나리오 테스트: 실제 사용 흐름을 처음부터 끝까지 돌려 본다.

시나리오 목록
  S1  텍스트 PDF: 읽기 → 검수 통과 → 표 보존 청킹
  S2  스캔본 PDF: 자동 판별 → 비전 모델 없으면 경고, 있으면 복구
  S3  혼합 PDF(텍스트 쪽 + 스캔 쪽): 문제 쪽만 비전으로 다시 읽기
  S4  깨진 엔진(자모 분리) → 검수가 잡고 다음 엔진이 쪽 단위 교체
  S5  법령 HWPX → 조문 청킹 → 검색까지 (문서 수집 전체 흐름)
  S6  멀티 포맷 일괄 수집(PDF·HWPX·DOCX·PPTX·MD) → 하나의 인덱스
  S7  CLI: parse / ingest / eval / doctor
  S8  평가셋: 문구 재현율·표 행 정확도 숫자 산출
  S9  답변 품질 측정: 질문 → 검색 → 근거 포함률(검색 recall) 산출
"""

import json

import pytest

from korag import ingest
from korag import evalset
from korag.chunking import chunk
from korag.cli import main
from korag.parsers import PyMuPDFParser, VisionParser, get
from korag.retrieval import HybridIndex
from korag.schema import Block, ParsedDoc

pytest.importorskip("pymupdf")


# ---------- 공용 재료 ----------

def _fake_vision(md: str):
    """쪽 그림을 받아 정해진 마크다운을 돌려주는 가짜 비전 모델."""
    calls = []

    def fn(png: bytes, prompt: str) -> str:
        assert png.startswith(b"\x89PNG")
        calls.append(len(png))
        return md

    fn.calls = calls
    return fn


@pytest.fixture
def mixed_pdf(tmp_path):
    """1쪽은 텍스트, 2쪽은 그림만(스캔) 있는 혼합 PDF."""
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
    path = tmp_path / "감사보고서.pdf"
    doc.save(path)
    return path


class _JamoEngine:
    """자모가 풀린 결과를 내는 고장난 엔진 (검수가 잡아야 한다)."""

    name = "broken"
    suffixes = (".pdf",)

    def available(self):
        return True

    def parse(self, path, pages=None):
        import pypdfium2 as pdfium

        n = len(pdfium.PdfDocument(path))
        blocks = [Block("text", "ㅈㅔ1ㅈㅏㅇ ㅅㅏㅇㅓㅂ ㄱㅐㅇㅛ ㅊㅜㅈㅣㄴ ㅂㅐㄱㅕㅇ", page=p) for p in range(1, n + 1)]
        return ParsedDoc(source=str(path), engine=self.name, blocks=blocks)


# ---------- S1 텍스트 PDF ----------

def test_s1_text_pdf_full_pipeline(sample_pdf):
    res = ingest(sample_pdf, engines=[get("pymupdf")])
    assert res.report.ok, res.report.summary()
    assert res.doc.pages == [1, 2]
    md = res.doc.markdown()
    assert "추진 배경" in md and "영업이익" in md
    # 표가 통째로 살아 있고 메타에 출처가 붙는다
    tables = [c for c in res.chunks if c.meta["kind"] == "table"]
    assert tables and "1,560" in tables[0].text
    assert all("source" in c.meta and "pages" in c.meta for c in res.chunks)


# ---------- S2 스캔본 PDF ----------

def test_s2_scan_pdf_flagged_without_vision(scan_pdf):
    res = ingest(scan_pdf, engines=[get("pymupdf")])
    assert not res.report.ok
    # rapidocr이 깔려 있으면 pymupdf가 내부 OCR(중국어 모델)을 돌려 scan_page 대신
    # wrong_script/broken으로 걸릴 수 있다. 어느 쪽이든 "조용한 통과"만 아니면 된다.
    codes = {i.code for i in res.report.issues}
    assert codes & {"scan_page", "wrong_script", "broken_chars", "empty"}, codes
    assert any("검수를 통과하지 못한" in line for line in res.log)


def test_s2_scan_pdf_recovered_by_vision(scan_pdf):
    vision = _fake_vision("# 공문서\n\n스캔된 공문서 본문입니다. 수신: 각 부서장.")
    res = ingest(scan_pdf, engines=[get("pymupdf"), VisionParser(vision)])
    assert res.report.ok, res.report.summary()
    assert vision.calls, "비전 모델이 호출되지 않았다"
    assert "스캔된 공문서 본문" in res.doc.markdown()
    assert "vision" in res.doc.engine


# ---------- S3 혼합 PDF: 문제 쪽만 비전으로 ----------

def test_s3_mixed_pdf_only_bad_page_goes_to_vision(mixed_pdf):
    vision = _fake_vision("감사 결과 주요 지적사항은 다음과 같다. 예산 집행 부적정 3건.")
    res = ingest(mixed_pdf, engines=[get("pymupdf"), VisionParser(vision)])
    assert res.report.ok, res.report.summary()
    # 비전은 스캔 쪽(2쪽) 하나만 읽어야 한다 (비용 절약의 핵심 주장)
    assert len(vision.calls) == 1
    # 1쪽은 pymupdf 결과가 그대로, 2쪽은 비전 결과
    p1 = "\n".join(b.text for b in res.doc.page_blocks(1))
    p2 = "\n".join(b.text for b in res.doc.page_blocks(2))
    assert "감사 기간" in p1 and "지적사항" in p2
    assert res.doc.engine == "pymupdf+vision"


# ---------- S10 비전이 짧은 글만 읽어도 부분 개선으로 받아들인다 ----------

class _EmptyEngine:
    """아무것도 못 읽는 엔진 (스캔본에서 흔한 상황)."""

    name = "empty"
    suffixes = (".pdf",)

    def available(self):
        return True

    def parse(self, path, pages=None):
        return ParsedDoc(source=str(path), engine=self.name, blocks=[])


def test_s10_short_vision_output_accepted_as_partial_improvement(scan_pdf):
    """그림뿐인 섹션 표지를 비전이 제목 한 줄로 읽으면(20자 미만),
    검수는 여전히 경고하되 내용은 버리지 않고 받아들여야 한다 (실문서 mezzo 사례)."""
    vision = _fake_vision("표지: 공문서")
    res = ingest(scan_pdf, engines=[_EmptyEngine(), VisionParser(vision)])
    assert "표지: 공문서" in res.doc.markdown()
    assert any("부분 개선" in line for line in res.log), res.log
    assert not res.report.ok  # 정직한 플래그는 유지된다


# ---------- S11 글이 있는 쪽의 차트를 비전 설명으로 보강 ----------

def test_s11_describe_images_adds_chart_text(tmp_path):
    """글자 검수는 통과하지만 차트가 있는 쪽(mezzo p.11 사례): describe_images로 그림 설명을 붙인다."""
    import pymupdf

    chart_src = pymupdf.open()
    cp = chart_src.new_page()
    cp.insert_text((100, 100), "CHART", fontsize=30)
    pix = cp.get_pixmap(dpi=72)

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 80), "제1장 이용 현황", fontname="korea", fontsize=14)
    page.insert_text((72, 110), "□ 조사 개요: 인터넷 서비스 이용률을 조사하였다. 수치는 아래 그림과 같다.", fontname="korea", fontsize=11)
    page.insert_image(pymupdf.Rect(72, 150, 300, 330), pixmap=pix)
    path = tmp_path / "이용률.pdf"
    doc.save(path)

    calls = []

    def vision(png, prompt):
        assert png.startswith(b"\x89PNG") and "차트" in prompt
        calls.append(1)
        return "인터넷 서비스 이용률 순위 차트: 1위 메신저 98%, 2위 이메일 86%"

    res = ingest(path, engines=[get("pymupdf")], vision=vision, describe_images=True)
    assert res.report.ok and len(calls) == 1
    assert any("그림 설명 추가" in line for line in res.log), res.log
    text = "\n".join(c.text for c in res.chunks)
    assert "메신저 98%" in text
    # 꾰지 않은 쪽(없음)은 describe 대상이 아니고, 기존 본문도 그대로
    assert "조사 개요" in text


# ---------- S4 깨진 엔진 → 쪽 단위 교체 ----------

def test_s4_jamo_split_detected_and_repaired(sample_pdf):
    res = ingest(sample_pdf, engines=[_JamoEngine(), get("pymupdf")])
    assert res.report.ok, res.report.summary()
    assert "broken" in res.doc.engine and "pymupdf" in res.doc.engine
    md = res.doc.markdown()
    assert "추진 배경" in md and "ㅈㅔ1ㅈㅏㅇ" not in md


# ---------- S5 법령 HWPX → 청킹 → 검색 ----------

def test_s5_hwpx_regulation_to_search(sample_hwpx):
    pytest.importorskip("syhwp")
    res = ingest(sample_hwpx)
    assert res.report.ok
    index = HybridIndex(res.chunks)
    top, _ = index.search("이 규정의 목적이 뭐야?", k=1)[0]
    assert "제1조(목적)" in "".join(top.meta["heading_path"]) or "목적" in top.text


# ---------- S6 멀티 포맷 일괄 수집 ----------

def test_s6_multi_format_batch_into_one_index(sample_pdf, sample_hwpx, tmp_path):
    pytest.importorskip("syhwp")
    docx = pytest.importorskip("docx")
    pptx = pytest.importorskip("pptx")

    d = docx.Document()
    d.add_heading("출장 규정", level=1)
    d.add_paragraph("□ 출장비는 사전에 결재를 받아야 지급한다.")
    d.save(tmp_path / "출장규정.docx")

    prs = pptx.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "보안 교육"
    slide.notes_slide.notes_text_frame.text = "비밀번호는 분기마다 변경한다."
    prs.save(tmp_path / "교육.pptx")

    (tmp_path / "안내.md").write_text("# 휴가 안내\n\n연차 휴가는 입사 1년 후 15일이 생긴다.", encoding="utf-8")

    files = [sample_pdf, sample_hwpx, tmp_path / "출장규정.docx",
             tmp_path / "교육.pptx", tmp_path / "안내.md"]
    all_chunks = []
    for f in files:
        r = ingest(f, engines=[get("pymupdf")] if str(f).endswith(".pdf") else None)
        all_chunks.extend(r.chunks)

    sources = {c.meta["source"] for c in all_chunks}
    assert len(sources) == 5

    index = HybridIndex(all_chunks)
    top, _ = index.search("출장비 지급 조건", k=1)[0]
    assert "출장비" in top.text
    top, _ = index.search("2026년 영업이익 전망", k=1)[0]
    assert "210" in top.text
    top, _ = index.search("비밀번호 변경 주기", k=1)[0]
    assert "분기마다" in top.text  # PPTX 발표자 노트까지 검색된다


# ---------- S7 CLI ----------

def test_s7_cli_all_commands(sample_pdf, tmp_path, capsys, monkeypatch):
    # opendataloader가 없는 환경이므로 pymupdf를 PDF 1순위로
    from korag.parsers import base

    monkeypatch.setitem(base.DEFAULT_ORDER, ".pdf", ["pymupdf"])

    md_out = tmp_path / "out.md"
    assert main(["parse", str(sample_pdf), "-o", str(md_out)]) == 0
    assert "추진 배경" in md_out.read_text(encoding="utf-8")

    jsonl_out = tmp_path / "out.jsonl"
    assert main(["ingest", str(sample_pdf), "-o", str(jsonl_out), "--max-chars", "800"]) == 0
    rows = [json.loads(line) for line in jsonl_out.read_text(encoding="utf-8").splitlines()]
    assert rows and all("text" in r and "meta" in r for r in rows)

    cases = tmp_path / "cases.json"
    cases.write_text(
        json.dumps([{"file": str(sample_pdf), "expect": ["추진 배경"], "same_row": [["영업이익", "210"]]}], ensure_ascii=False),
        encoding="utf-8",
    )
    assert main(["eval", str(cases)]) == 0
    out = capsys.readouterr().out
    assert "100.0%" in out

    assert main(["doctor"]) == 0
    assert "pymupdf" in capsys.readouterr().out


# ---------- S8 평가셋: 파싱 품질 숫자 ----------

def test_s8_evalset_numbers(sample_pdf, sample_hwpx, tmp_path, monkeypatch):
    pytest.importorskip("syhwp")
    from korag.parsers import base

    monkeypatch.setitem(base.DEFAULT_ORDER, ".pdf", ["pymupdf"])
    cases = [
        {"file": str(sample_pdf), "expect": ["제1장 사업 개요", "추진 배경", "표와 이미지"],
         "same_row": [["영업이익", "130", "210"], ["매출", "1,200", "1,560"]]},
        {"file": str(sample_hwpx), "expect": ["제1조(목적)", "문서 처리", "업무에 쓰는 모든 기록"],
         "same_row": [["영업이익", "130", "210"]]},
    ]
    f = tmp_path / "cases.json"
    f.write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
    report = evalset.run(f)
    print("\n" + report.table())
    assert report.text_recall == 1.0, report.table()
    assert report.row_accuracy == 1.0, report.table()


# ---------- S9 답변 품질 측정 (검색 근거 포함률) ----------

REGULATIONS = """제1장 총칙
제1조(목적) 이 규정은 임직원의 복무에 필요한 사항을 정한다.
제2장 근태
제2조(근무시간) 근무시간은 9시부터 18시까지로 한다. 점심시간은 12시부터 1시간이다.
제3조(연차휴가) 연차 휴가는 입사 1년 후 15일이 생기고, 2년마다 1일씩 늘어난다.
제4조(병가) 병가는 연 60일 한도로 하며 진단서를 내야 한다.
제3장 경비
제5조(출장비) 출장비는 사전에 결재를 받아야 지급하며, 국내 일비는 하루 5만원이다.
제6조(법인카드) 법인카드는 주말과 공휴일에 사용할 수 없다. 경조사비는 예외로 한다.
제7조(경조금) 본인 결혼 시 경조금 50만원과 휴가 5일을 준다.
제4장 보안
제8조(비밀유지) 임직원은 재직 중 알게 된 비밀을 퇴직 후에도 누설해서는 안 된다.
제9조(외부강의) 외부 강의는 주 1회를 넘지 않는 범위에서 사전 신고 후 할 수 있다."""

QA_CASES = [
    ("연차 휴가는 며칠부터 시작해?", "15일"),
    ("점심시간은 언제야?", "12시"),
    ("병가는 1년에 며칠까지 쓸 수 있어?", "60일"),
    ("국내 출장 일비는 얼마야?", "5만원"),
    ("법인카드 주말에 써도 돼?", "주말"),
    ("결혼하면 경조금 얼마 받아?", "50만원"),
    ("퇴직한 뒤에도 비밀을 지켜야 해?", "퇴직 후"),
    ("외부 강의는 얼마나 자주 할 수 있어?", "주 1회"),
]


def test_s9_answer_quality_via_retrieval_recall():
    doc = ParsedDoc("복무규정.hwpx", "test", [Block("text", REGULATIONS)])
    chunks = chunk(doc, min_chars=0)
    assert len(chunks) >= 8, "조문 단위로 잘려야 한다"
    index = HybridIndex(chunks)

    hit_at_1 = hit_at_3 = 0
    misses = []
    for q, evidence in QA_CASES:
        results = index.search(q, k=3)
        texts = [c.text for c, _ in results]
        if texts and evidence in texts[0]:
            hit_at_1 += 1
        if any(evidence in t for t in texts):
            hit_at_3 += 1
        else:
            misses.append((q, evidence))

    n = len(QA_CASES)
    print(f"\n검색 근거 포함률: recall@1 {hit_at_1}/{n} ({hit_at_1 / n:.0%}), recall@3 {hit_at_3}/{n} ({hit_at_3 / n:.0%})")
    if misses:
        print("놓친 질문:", misses)
    # 답변 품질의 상한 = 검색이 근거를 가져오는 비율. 96% 목표라면 여기가 먼저 96%를 넘어야 한다.
    assert hit_at_3 / n >= 0.8, f"recall@3 {hit_at_3}/{n} — 놓친 질문: {misses}"
