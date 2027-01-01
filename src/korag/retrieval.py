"""작은 하이브리드 검색기: 한국어 형태소 BM25 + (선택) 벡터 검색을 RRF로 합친다.

수천 조각까지의 시험·데모용이다. 운영에서는 조각을 쓰던 벡터DB에 넣으면 된다.
검색어는 `query_terms`로 다듬어 쓴다 — 주제와 무관한 기능어·의문 표현은 빼고, 같은 뜻의
일반 동의어(인터넷↔온라인 등)는 같은 무게로 더한다. 그래서 질문이 '인터넷 서비스 이용률'이라
써도 문서에 '온라인 … 이용'이라 적힌 조각이 검색된다.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Callable, Sequence

from .schema import Chunk

_kiwi = None
_WORD = re.compile(r"[A-Za-z]+|\d[\d,.]*\d|\d|[가-힣]+")


def tokenize_ko(text: str) -> list[str]:
    """kiwipiepy가 있으면 형태소(명사·동사·숫자·영어)로, 없으면 두 글자씩 잘라서."""
    global _kiwi
    if _kiwi is None:
        try:
            from kiwipiepy import Kiwi

            _kiwi = Kiwi()
        except Exception:
            _kiwi = False
    if _kiwi:
        keep = ("N", "V", "SL", "SN", "SH", "XR", "MA")
        return [t.form.lower() for t in _kiwi.tokenize(text) if t.tag.startswith(keep)]
    tokens: list[str] = []
    for w in _WORD.findall(text):
        if "가" <= w[0] <= "힣" and len(w) > 2:
            tokens.extend(w[i : i + 2] for i in range(len(w) - 1))
        else:
            tokens.append(w.lower())
    return tokens


# 질문에 흔히 나오지만 주제를 가리키지 않는 말.
# 기능어(조사가 형태소로 남은 것·의존명사·경량동사)와 의문 표현은 빠진다고 뜻이 달라지지 않는다.
_STOPWORDS = frozenset({
    "것", "수", "등", "때", "이", "그", "저", "위", "및", "되", "하", "있", "없", "않", "어떻", "때문", "경우",
    "이것", "저것", "그것", "무엇", "어떤", "어디", "언제", "누구", "얼마", "어느", "왜",
})
# 같은 뜻을 다른 낱말로 쓴 질문을 잇는 일반 동의어. 특정 문서·주제의 낱말은 넣지 않는다.
_SYNONYMS: dict[str, tuple[str, ...]] = {
    "인터넷": ("온라인", "웹"),
    "온라인": ("인터넷",),
    "이용": ("사용", "활용"),
    "사용": ("이용",),
    "종류": ("유형", "항목", "분류", "구분"),
    "비율": ("점유율", "비중"),
    "방법": ("방식",),
    "금액": ("비용", "가격"),
    "문의": ("질문",),
}
_SYNONYM_WEIGHT = 1.0  # 같은 뜻이므로 원래 낱말과 같은 무게로 더한다


def query_terms(text: str, tokenizer: Callable[[str], list[str]] = tokenize_ko) -> Counter:
    """검색어를 BM25에 넣을 (낱말 → 무게) 짝으로 바꾼다.

    기능어·의문 표현은 빼고, 동의어는 원래 낱말과 같은 무게로 더한다.
    """
    terms: Counter = Counter()
    for t in tokenizer(text):
        if t in _STOPWORDS:
            continue
        terms[t] += 1.0
        for s in _SYNONYMS.get(t, ()):
            terms[s] += _SYNONYM_WEIGHT
    return terms


class HybridIndex:
    def __init__(
        self,
        chunks: Sequence[Chunk],
        embed: Callable[[list[str]], list[list[float]]] | None = None,
        tokenizer: Callable[[str], list[str]] = tokenize_ko,
    ) -> None:
        self.chunks = list(chunks)
        self.tokenizer = tokenizer
        self.embed = embed
        self._tf = [Counter(tokenizer(c.text)) for c in self.chunks]
        self._len = [sum(tf.values()) for tf in self._tf]
        self._avg = (sum(self._len) / len(self._len)) if self._len else 0.0
        df = Counter(t for tf in self._tf for t in tf)
        n = len(self.chunks)
        self._idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}
        self._vecs = embed([c.text for c in self.chunks]) if embed and self.chunks else None

    def _expand_oov(self, terms: Counter) -> Counter:
        """색인에 아예 없는 합성명사를 2음절 조각으로 풀어, 색인에 있는 조각만 더한다.

        형태소 분석기는 같은 낱말도 문맥따라 다르게 잘랐다 — '점심시간'은 한 낱말, '점심시간은'은
        '점심'+'시간'이다. 질문이 붙여 쓴 낱말로 색인에 없으면 문서는 조각으로 갖고 있으므로,
        색인에 없는 한글 낱말(3음절 이상)만 조각으로 되돌려 이 어색함을 뺀다.
        """
        out: Counter = Counter()
        for t, weight in terms.items():
            out[t] += weight
            if t in self._idf or len(t) < 3 or not all("가" <= ch <= "힣" for ch in t):
                continue
            for i in range(len(t) - 1):
                piece = t[i : i + 2]
                if piece in self._idf:
                    out[piece] += weight
        return out

    def _bm25(self, query: str, k1: float = 1.5, b: float = 0.75) -> list[float]:
        q = self._expand_oov(query_terms(query, self.tokenizer))
        scores = []
        for tf, length in zip(self._tf, self._len):
            s = 0.0
            for t, weight in q.items():
                f = tf.get(t, 0)
                if f:
                    s += weight * self._idf.get(t, 0.0) * f * (k1 + 1) / (f + k1 * (1 - b + b * length / (self._avg or 1)))
            scores.append(s)
        return scores

    @staticmethod
    def _cos(a: Sequence[float], b: Sequence[float]) -> float:
        dot = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a)) or 1.0
        nb = math.sqrt(sum(x * x for x in b)) or 1.0
        return dot / (na * nb)

    def search(self, query: str, k: int = 5) -> list[tuple[Chunk, float]]:
        rankings: list[list[int]] = []
        bm = self._bm25(query)
        rankings.append([i for i in sorted(range(len(bm)), key=lambda i: -bm[i]) if bm[i] > 0])
        if self._vecs is not None and self.embed is not None:
            qv = self.embed([query])[0]
            sims = [self._cos(qv, v) for v in self._vecs]
            rankings.append(sorted(range(len(sims)), key=lambda i: -sims[i]))
        fused: dict[int, float] = {}
        for ranking in rankings:
            for pos, i in enumerate(ranking):
                fused[i] = fused.get(i, 0.0) + 1.0 / (60 + pos + 1)
        top = sorted(fused.items(), key=lambda kv: -kv[1])[:k]
        return [(self.chunks[i], score) for i, score in top]
