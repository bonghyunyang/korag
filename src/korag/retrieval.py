"""작은 하이브리드 검색기: 한국어 형태소 BM25 + (선택) 벡터 검색을 RRF로 합친다.

수천 조각까지의 시험·데모용이다. 운영에서는 조각을 쓰던 벡터DB에 넣으면 된다.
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

    def _bm25(self, query: str, k1: float = 1.5, b: float = 0.75) -> list[float]:
        q = self.tokenizer(query)
        scores = []
        for tf, length in zip(self._tf, self._len):
            s = 0.0
            for t in q:
                f = tf.get(t, 0)
                if f:
                    s += self._idf.get(t, 0.0) * f * (k1 + 1) / (f + k1 * (1 - b + b * length / (self._avg or 1)))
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
