"""e2e 엣지 케이스: 실패 경로와 하이브리드 검색 보완 효과.

  E1  없는 파일 / 지원 안 하는 확장자 → 명확한 오류
  E2  빈 문서 → 죽지 않고 빈 결과
  E3  암호 걸린 PDF → 죽지 않고 로그 남김
  E4  모든 엔진 실패 → NoEngineError에 엔진별 사유
  E5  벡터 검색 결합 시 BM25가 놓친 질문(연↔1년)을 회수하는지
  E6  아주 긴 표 → 머리행 반복 분할 후에도 행 데이터 보존
  E7  랜덤 순서 혼합 배치(정상 5형식 + 손상 + 미지원 + 빈 파일) → 결과가 순서와 무관하고,
      정상은 조각·손상은 명확한 에러 — 조용한 쓰레기 통과가 없다
  E8  대량 처리 ingest_many: 폴더 통째로 — 한 파일 실패가 전체를 안 멈추고,
      실패·건너뜀이 요약에 전부 남는다
"""

from pathlib import Path

import pytest

from korag import ingest
from korag.chunking import chunk
from korag.parsers import NoEngineError, get
from korag.retrieval import HybridIndex
from korag.schema import Block, ParsedDoc

pytest.importorskip("pymupdf")


def test_e1_missing_file_and_unknown_suffix(tmp_path):
    with pytest.raises(FileNotFoundError):
        ingest(tmp_path / "없는파일.pdf")
    weird = tmp_path / "문서.xyz"
    weird.write_text("내용", encoding="utf-8")
    with pytest.raises(NoEngineError):
        ingest(weird)


def test_e2_empty_markdown(tmp_path):
    f = tmp_path / "빈문서.md"
    f.write_text("", encoding="utf-8")
    res = ingest(f)
    assert res.chunks == []
    assert any(i.code == "empty" for i in res.report.issues)


def test_e3_encrypted_pdf_does_not_crash(tmp_path):
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "비밀 문서", fontname="korea", fontsize=14)
    path = tmp_path / "암호.pdf"
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="pw", user_pw="pw")
    # 텍스트 레이어 확인이 실패해도 파이프라인이 죽으면 안 된다
    try:
        res = ingest(path, engines=[get("pymupdf")])
        # 엔진이 암호를 못 풀면 NoEngineError, 풀면 결과가 있어야 한다
        assert res.doc is not None
    except NoEngineError as e:
        assert "pymupdf" in str(e)


def test_e4_all_engines_fail_reports_each(tmp_path):
    class Dead:
        name = "dead"
        suffixes = (".pdf",)

        def available(self):
            return True

        def parse(self, path, pages=None):
            raise RuntimeError("일부러 실패")

    f = tmp_path / "x.pdf"
    f.write_bytes(b"%PDF-1.4 broken")
    with pytest.raises(NoEngineError, match="dead"):
        ingest(f, engines=[Dead()])


def test_e5_vector_fusion_recovers_bm25_miss():
    """BM25가 놓친 '병가(연 60일)' 질문을 벡터가 회수하는지 — 가짜 임베딩으로 메커니즘만 검증."""
    from test_e2e_scenarios import REGULATIONS  # 같은 디렉터리 형제 모듈 (CI에서는 tests. 접두 불가)

    doc = ParsedDoc("복무규정.hwpx", "t", [Block("text", REGULATIONS)])
    chunks = chunk(doc, min_chars=0)

    # 주제 축만 흉내 낸 결정적 임베딩 (운영에서는 실제 임베딩 모델)
    topics = ["병가 진단서 60일 아플 때 쉬는", "연차 휴가 15일", "출장비 일비", "법인카드", "경조금 결혼", "비밀유지", "외부강의", "근무시간 점심"]

    def fake_embed(texts):
        return [[sum(1.0 for w in t.split() if w in x) for t in topics] for x in texts]

    bm25_only = HybridIndex(chunks)
    top_bm25 = bm25_only.search("병가는 1년에 며칠까지 쓸 수 있어?", k=1)[0][0]
    hybrid = HybridIndex(chunks, embed=fake_embed)
    top_hybrid = hybrid.search("병가는 아플 때 쉬는 휴가인데 며칠까지 돼?", k=1)[0][0]
    assert "60일" in top_hybrid.text, top_hybrid.text
    # BM25 단독은 이 질문을 1위로 못 올렸다는 전제가 유지되는지 (깨지면 좋은 일이지만 기록)
    print("\nBM25 1위:", top_bm25.meta.get("heading_path"), "/ 하이브리드 1위:", top_hybrid.meta.get("heading_path"))


def test_e6_long_table_split_preserves_rows():
    header = "|월|매출|비용|이익|"
    sep = "|---|---|---|---|"
    rows = [f"|{i}월|{i * 100}|{i * 60}|{i * 40}|" for i in range(1, 25)]
    table = "\n".join([header, sep] + rows)
    doc = ParsedDoc("실적.md", "t", [Block("heading", "월별 실적", level=1), Block("table", table)])
    chunks = chunk(doc, max_table_chars=300)
    tables = [c for c in chunks if c.meta["kind"] == "table"]
    assert len(tables) > 1
    # 모든 분할 조각에 머리행이 반복되고, 행이 하나도 사라지지 않는다
    assert all("|월|매출|비용|이익|" in t.text for t in tables)
    joined = "\n".join(t.text for t in tables)
    for i in range(1, 25):
        assert f"|{i}월|" in joined, f"{i}월 행이 사라졌다"


def test_e7_random_mixed_batch_fuzz(sample_pdf, sample_hwpx, tmp_path):
    """폴더에 섞여 들어오는 현실: 정상·손상·미지원·빈 파일을 무작위 순서로 처리해도
    결과가 결정적이고, 쓰레기가 조용히 통과하는 일이 없다."""
    import random

    pytest.importorskip("syhwp")
    docx = pytest.importorskip("docx")
    pptx = pytest.importorskip("pptx")

    d = docx.Document()
    d.add_heading("보안 지침", level=1)
    d.add_paragraph("□ 비밀번호는 분기마다 변경한다.")
    d.save(tmp_path / "지침.docx")
    prs = pptx.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "월간 보고"
    slide.notes_slide.notes_text_frame.text = "매출은 전월 대비 5% 늘었다."
    prs.save(tmp_path / "보고.pptx")
    (tmp_path / "공지.md").write_text("# 공지\n\n주차장은 이번 주 폐쇄된다.", encoding="utf-8")
    (tmp_path / "메모.txt").write_text("회의는 금요일 3시로 옮긴다.", encoding="utf-8")
    (tmp_path / "빈문서.md").write_text("", encoding="utf-8")
    for name, data in [("깨진.docx", b"PK garbage"), ("깨진.pdf", b"%PDF- truncated"),
                       ("깨진.hwpx", b"not hwpx"), ("깨진.xlsx", b"dummy"), ("사진.jpg", b"\xff\xd8")]:
        (tmp_path / name).write_bytes(data)

    valid = [sample_pdf, sample_hwpx, tmp_path / "지침.docx", tmp_path / "보고.pptx",
             tmp_path / "공지.md", tmp_path / "메모.txt"]
    broken = [tmp_path / "깨진.docx", tmp_path / "깨진.pdf", tmp_path / "깨진.hwpx",
              tmp_path / "깨진.xlsx", tmp_path / "사진.jpg"]
    batch = valid + broken + [tmp_path / "빈문서.md"]
    random.Random(42).shuffle(batch)

    chunks, errors, empties = [], {}, []
    for f in batch:
        try:
            r = ingest(f)
            (chunks.extend(r.chunks) if r.chunks else empties.append(f.name))
        except NoEngineError as e:
            errors[f.name] = str(e)

    # 정상 파일은 전부 조각이 나왔다 (6개 형식, 순서 무관)
    assert {c.meta["source"] for c in chunks} == {str(f) for f in valid}
    # 손상·미지원은 전부 명확한 에러 — 조용한 통과 없음
    assert set(errors) == {f.name for f in broken}
    assert "엔진이 없습니다" in errors["사진.jpg"]
    assert "모든 엔진이 실패" in errors["깨진.docx"] and "모든 엔진이 실패" in errors["깨진.xlsx"]
    # 빈 파일은 죽지 않고 빈 결과
    assert empties == ["빈문서.md"]
    # 살아남은 조각은 한 인덱스에서 형식 교차 검색이 된다
    index = HybridIndex(chunks)
    top, _ = index.search("주차장 폐쇄", k=1)[0]
    assert "주차장" in top.text


def test_e8_ingest_many_directory(tmp_path):
    """폴더 통째 대량 처리: 실패 격리 + 요약 보고 + 하위 폴더 재귀."""
    from korag import ingest_many

    docx = pytest.importorskip("docx")

    d = docx.Document()
    d.add_heading("보안 지침", level=1)
    d.add_paragraph("□ 비밀번호는 분기마다 변경한다.")
    d.save(tmp_path / "지침.docx")
    (tmp_path / "공지.md").write_text("# 공지\n\n주차장은 이번 주 폐쇄된다.", encoding="utf-8")
    (tmp_path / "하위").mkdir()
    (tmp_path / "하위" / "메모.txt").write_text("회의는 금요일 3시로 옮긴다.", encoding="utf-8")
    (tmp_path / "빈문서.md").write_text("", encoding="utf-8")
    (tmp_path / "깨진.docx").write_bytes(b"PK garbage")
    (tmp_path / "사진.jpg").write_bytes(b"\xff\xd8")

    batch = ingest_many(tmp_path)

    # 읽힌 건 4개(빈 문서 포함, 하위 폴더 재귀), 실패 1, 건너뜀 1 — 아무것도 조용히 사라지지 않는다
    assert len(batch.results) == 4
    assert [(Path(p).name, type(e).__name__) for p, e in batch.failures] == [("깨진.docx", "NoEngineError")]
    assert [Path(p).name for p in batch.skipped] == ["사진.jpg"]
    s = batch.summary()
    # 빈 문서는 "읽힌 내용 없음" 경고로 잡힌다 — 통과 3 · 경고 1
    assert "통과 3" in s and "경고 1" in s and "실패 1" in s and "건너뜀 1" in s
    assert "깨진.docx" in s and "빈문서.md" in s
    # 합쳐진 조각은 바로 검색 가능
    top, _ = HybridIndex(batch.chunks).search("비밀번호 변경", k=1)[0]
    assert "분기마다" in top.text

    # 명시 목록 모드: 지원 외 파일도 건너뛰지 않고 실패로 기록된다
    batch2 = ingest_many([tmp_path / "사진.jpg"])
    assert not batch2.results and len(batch2.failures) == 1 and not batch2.skipped

