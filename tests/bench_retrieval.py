# -*- coding: utf-8 -*-
"""종합 측정 스크립트: 멀티 문서 코퍼스에서 25문항 검색 recall을 잰다.

답변 품질의 상한 = 검색이 근거를 가져오는 비율이므로,
"96% 답변 품질" 목표의 현재 위치를 숫자로 낸다.

실행: python tests/bench_retrieval.py
"""
from korag.chunking import chunk
from korag.retrieval import HybridIndex
from korag.schema import Block, ParsedDoc

REG = """제1장 총칙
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

PLAN = """# 제1장 사업 개요
□ 추진 배경: 한국 문서는 표와 이미지가 많아 RAG 구축이 어렵다.
□ 사업 기간: 2026년 3월부터 2027년 2월까지 12개월간 수행한다.
□ 총사업비: 총 8억 5천만원이며 정부 지원금이 6억원이다.

# 제2장 재무 계획
|구분|2025년|2026년|2027년|
|---|---|---|---|
|매출|1,200|1,560|2,100|
|영업이익|130|210|340|
|인력|12|18|25|

# 제3장 추진 전략
□ 1단계: 파서 엔진 비교 평가를 상반기에 끝낸다.
□ 2단계: 공공기관 3곳에서 시범 운영을 한다."""

NOTICE = """# 입찰 공고
○ 공고명: 문서 처리 시스템 구축 용역
○ 입찰 마감: 2026년 12월 19일 금요일 18시까지 전자입찰로만 접수한다.
○ 예정 가격: 3억 2천만원 (부가세 포함)
○ 참가 자격: 소프트웨어사업자 신고를 마친 중소기업이어야 한다.
○ 제안서 평가: 기술 80점, 가격 20점으로 평가한다.
○ 문의: 재무과 031-123-4567"""

CASES = [
    ("연차 휴가 며칠부터 시작해?", "15일"),
    ("연차는 몇 년마다 늘어나?", "2년마다"),
    ("점심시간 언제야?", "12시"),
    ("근무시간이 몇 시까지야?", "18시"),
    ("병가 한도가 며칠이야?", "60일"),
    ("병가 쓰려면 뭐가 필요해?", "진단서"),
    ("출장 일비 얼마야?", "5만원"),
    ("출장비 받으려면 뭘 먼저 해야 해?", "결재"),
    ("법인카드 주말에 쓸 수 있어?", "주말"),
    ("법인카드 주말 사용 예외가 있어?", "경조사비"),
    ("결혼하면 경조금 얼마 나와?", "50만원"),
    ("결혼 휴가는 며칠이야?", "휴가 5일"),
    ("퇴직 후에도 비밀 지켜야 해?", "퇴직 후"),
    ("외부 강의 얼마나 자주 가능해?", "주 1회"),
    ("사업 기간이 언제까지야?", "2027년 2월"),
    ("총사업비 얼마야?", "8억 5천만원"),
    ("정부 지원금은 얼마야?", "6억원"),
    ("2026년 영업이익 전망은?", "210"),
    ("2027년 매출 목표는?", "2,100"),
    ("인력은 몇 명까지 늘릴 계획이야?", "25"),
    ("시범 운영은 어디서 해?", "공공기관 3곳"),
    ("입찰 마감이 언제야?", "12월 19일"),
    ("이 용역 예정 가격이 얼마야?", "3억 2천만원"),
    ("입찰 참가 자격이 뭐야?", "소프트웨어사업자"),
    ("제안서는 어떻게 평가해?", "기술 80점"),
]


def build_corpus():
    docs = [
        ParsedDoc("복무규정.hwpx", "t", [Block("text", REG)]),
        ParsedDoc("사업계획서.pdf", "t", [Block("text", PLAN)]),
        ParsedDoc("입찰공고.hwp", "t", [Block("text", NOTICE)]),
    ]
    chunks = []
    for d in docs:
        chunks.extend(chunk(d, min_chars=0))
    return chunks


def char_bigram_embed(texts):
    """결정적 문자 2-gram 임베딩 — 실제 임베딩 모델의 '하한' 근사."""
    def grams(s):
        s = "".join(s.split())
        return {s[i:i + 2] for i in range(len(s) - 1)}
    gsets = [grams(t) for t in texts]
    vocab = sorted(set().union(*gsets)) if gsets else []
    idx = {g: i for i, g in enumerate(vocab)}
    out = []
    for gs in gsets:
        v = [0.0] * len(vocab)
        for g in gs:
            if g in idx:
                v[idx[g]] = 1.0
        out.append(v)
    return out


def run(index, label):
    h1 = h3 = 0
    misses = []
    for q, ev in CASES:
        res = index.search(q, k=3)
        texts = [c.text for c, _ in res]
        if texts and ev in texts[0]:
            h1 += 1
        if any(ev in t for t in texts):
            h3 += 1
        else:
            top = res[0][0].meta.get("heading_path") if res else None
            misses.append((q, ev, top))
    n = len(CASES)
    print(f"[{label}] recall@1 {h1}/{n} ({h1 / n:.1%})  recall@3 {h3}/{n} ({h3 / n:.1%})")
    for m in misses:
        print("  놓침:", m)
    return h1 / n, h3 / n


if __name__ == "__main__":
    chunks = build_corpus()
    print(f"코퍼스: 문서 3개 -> 조각 {len(chunks)}개\n")
    run(HybridIndex(chunks), "BM25 단독 (형태소)")
    print()
    # 쿼리마다 전체 재임베딩을 피하려고 간단히 코퍼스 고정 vocab 사용
    base = char_bigram_embed([c.text for c in chunks])
    corpus_texts = [c.text for c in chunks]

    def embed(texts):
        if texts == corpus_texts:
            return base
        return char_bigram_embed(corpus_texts + texts)[len(corpus_texts):]

    run(HybridIndex(chunks, embed=embed), "하이브리드 (BM25 + 문자 2-gram 벡터)")
