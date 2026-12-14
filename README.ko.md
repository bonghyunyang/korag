# korag — 한국어 요약

> 전체 문서는 [README.md](README.md) (영어) 참고. 이 문서는 핵심만 간단히.

**AI가 틀리는 진짜 이유는 입력에서 생깁니다.** korag은 한국 문서(HWP·HWPX·PDF·PPTX·DOCX·XLSX·XLS)가
AI에 들어가기 전에 "제대로 읽혔는가"를 쪽마다 검수하고, 문제 있는 쪽만 다른 엔진으로
다시 읽고, 그래도 안 되면 정직하게 표시하는 **파싱·검수 레이어**입니다 (LangGraph 기반).

실제 사례: 한국어 스캔 문서를 어떤 파서가 `豆量 召望章礼` 같은 한자 쓰레기로 읽었는데,
검수가 없으면 이게 "이상 없음"으로 벡터DB에 들어갑니다. korag은 이걸 잡아 자동으로
다른 엔진으로 교체했습니다. 이런 **조용한 실패**를 막는 게 이 도구의 존재 이유입니다.

## 쓰세요 / 쓰지 마세요

**쓰세요** — "한국 문서 + RAG + 반복 운영" 세 조건이 겹칠 때:

- 사내 문서 챗봇 (깨진 파싱이 조용히 들어가는 사고 차단)
- 공공기관·폐쇄망 (HWP5·HWPX·HWPML, 모델 없이 전부 동작)
- 리걸테크 (제N조의M 조문 청킹 + `[문서 > 장 > 조]` 경로)
- 스캔 문서 분석 (떨어진 쪽만 비전 호출 — 92쪽 중 1쪽 실측)

**쓰지 마세요**:

- 영어 PDF만 다루면 → docling·LlamaParse가 더 큼
- 일회성 작업이면 → 그냥 ChatGPT에 붙여넣기
- 내장 검색기로 운영까지 → 데모용임

## 설치와 사용

```bash
pip install "korag[all]"   # 필요한 것만: pdf, hwp, office, ko
korag doctor               # 엔진 준비 상태 확인 (PDF 기본 엔진은 자바 11+ 필요)
```

```python
from korag import ingest

result = ingest("사업계획서.hwpx")
print(result.report.summary())          # 검수 결과
for chunk in result.chunks: ...          # RAG에 넣을 조각

# 스캔본·차트가 있으면 (LangChain 채팅 모델 아무거나)
result = ingest("스캔공문.pdf", vision=chat_model)                      # 떨어진 쪽만 재독
result = ingest("보고서.pdf", vision=chat_model, describe_images=True)  # 차트 속 숫자까지
```

LangChain에서는 `KoragLoader("문서.hwpx").load()`로 바로.
폴더 통째로는 `ingest_many("폴더/")` — 한 파일 실패가 전체를 안 멈추고,
실패·경고·건너뜀이 `summary()`에 전부 남습니다 (조용한 누락 0 원칙의 대량판).

## 실측 숫자 (2026-12)

실제 공공·기업 문서 21개(PDF 8 + HWP계열 13), allganize 실질문 26개:

| 측정 | 수치 |
|---|---|
| 문구 재현율 / 표 같은 행 정확도 | 100% / 100% |
| 검색 정답 쪽 recall@5 | **100%** (비전+그림설명+임베딩) / 92.3% (로컬만) |
| HWP5·HWPX·HWPML 파싱 | 13/13 |
| 검수 오탐 | 0건 |

질문 26개는 적은 표본 맞습니다 — 공개 QA셋(allganize)과 보유 문서의 교집합 전부이고,
재현 하네스와 문서 URL 목록이 `tests/realdocs/`에 있어 누구나 같은 숫자를 다시 낼 수
있습니다. 평가 확대가 로드맵 1번입니다.

그리고 일회성 측정이 아닙니다 — **CI가 매주 문서를 새로 내려받아 다시 재고**
(`realdocs.yml`), 파싱 예외·코퍼스 축소·recall@5 90% 미달이면 배지가 빨간불이 켜집니다.

여기에 더해 **매일 자가개선 루프**(`self-improve.yml`)가 처음 보는 문서를 새로 골라 처리합니다
(정책브리핑·통계청 보도자료의 PDF·HWP·HWPX·XLSX·XLS + `tests/realdocs/sources.json`).
깨지는 곳이 나오면 Claude가 코드를 고치고 재현 테스트를 넣고, 전체 테스트·그날 문서 재처리·위 고정 게이트를
모두 통과할 때만 main에 커밋됩니다. 못 넘으면 PR로 남습니다. 처리한 문서는 `tests/realdocs/discovered.jsonl`에 쌓입니다.

## 한계 (정직하게)

- 검수는 규칙 기반 — 아는 실패 유형만 잡음. 쓰면서 규칙이 늘어나는 구조
- HWP 병합 셀은 칸이 밀릴 수 있음 (병합셀 1,343개 문서에서 95.3% 실측)
- HWP·오피스 안의 그림 내용은 안 읽음 (비전은 현재 PDF만)
- law.go.kr은 HWPX 저장보다 **.hwp 저장이 더 완전** (부칙·별표 — 원본 차이)
- v0.1, 유지보수자 1명. 대신 소스 ~50KB라 하루면 다 읽히고 Apache-2.0이라 포크 가능

## 라이선스

Apache-2.0
