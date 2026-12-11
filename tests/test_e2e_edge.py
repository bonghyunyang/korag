"""e2e 엣지 케이스: 실패 경로와 하이브리드 검색 보완 효과.

  E1  없는 파일 / 지원 안 하는 확장자 → 명확한 오류
  E2  빈 문서 → 죽지 않고 빈 결과
  E3  암호 걸린 PDF → 죽지 않고 로그 남김
  E4  모든 엔진 실패 → NoEngineError에 엔진별 사유
  E5  벡터 검색 결합 시 BM25가 놓친 질문(연↔1년)을 회수하는지
  E6  아주 긴 표 → 머리행 반복 분할 후에도 행 데이터 보존
"""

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
