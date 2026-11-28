"""가장 짧은 사용 예. `python examples/quickstart.py 문서.hwpx "질문"`"""

import sys

from korag import HybridIndex, ingest

path, question = sys.argv[1], sys.argv[2]

result = ingest(path)  # 읽기 → 검수 → 고치기 → 자르기
print("\n".join(result.log))

index = HybridIndex(result.chunks)  # 형태소 기반 키워드 검색 (임베딩 함수를 주면 하이브리드)
for chunk, score in index.search(question, k=3):
    print(f"\n--- 점수 {score:.3f} · {chunk.meta['pages'] or ''} ---\n{chunk.text[:400]}")
