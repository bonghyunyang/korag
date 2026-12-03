# korag

한국 문서를 RAG에 바로 쓸 수 있게 **읽고 → 검수하고 → 고치고 → 잘라 주는** LangGraph 기반 파이프라인입니다.

HWP·HWPX·PDF·PPTX·DOCX·마크다운을 같은 방식으로 다룹니다.

> 상태: v0.1 (뼈대). 만든 샘플 문서로만 검증했습니다. 실제 공문서·보고서로 돌려 본 결과는 아직 없습니다.

## 왜 만드나

한국 문서는 표와 그림이 많고, HWP처럼 해외 도구가 못 읽는 형식이 섞여 있습니다.
좋은 파서는 이미 여럿 있지만, 실제로 써 보면 이런 일이 생깁니다.

- 파서가 **조용히** 본문을 빼먹거나 표를 망가뜨려도 알아챌 방법이 없다
- 문서마다 잘 맞는 파서가 달라서 매번 손으로 바꿔 끼워야 한다
- 「제3조」나 「□ ○ -」 같은 한국 문서 구조를 무시하고 글자 수로만 자른다

korag은 파서를 새로 만들지 않습니다. 좋은 파서들을 **골라 쓰고, 결과를 검수하고, 문제 있는 쪽만 다른 엔진으로 다시 읽습니다.**

## 설치

```bash
pip install "korag[all]"        # PDF·HWP·오피스·한국어 형태소까지 전부
pip install "korag[hwp]"        # 필요한 것만 골라서도 됩니다: pdf, hwp, office, ko
korag doctor                    # 어떤 엔진이 준비됐는지 확인
```

PDF 기본 엔진(OpenDataLoader PDF)은 자바 11 이상이 필요합니다.

## 쓰는 법

```python
from korag import ingest

result = ingest("사업계획서.pdf")

print("\n".join(result.log))     # 무슨 일이 있었는지
print(result.report.summary())   # 검수 결과
for chunk in result.chunks:      # RAG에 넣을 조각
    print(chunk.text, chunk.meta)
```

실제 출력 예 (기본 엔진이 본문을 놓친 2쪽짜리 PDF):

```
엔진 순서: opendataloader → pymupdf
opendataloader: 읽기 완료 (블록 2개)
검수: 점수 0.00 · p.1 원문 글자의 57%만 읽힘 / p.2 원문 글자의 57%만 읽힘
pymupdf: [1, 2]쪽 다시 읽음 → [1, 2]쪽 교체
검수: 점수 1.00 · 문제 없음
청킹: 조각 4개
```

조각은 이렇게 나옵니다. 어느 문서의 어느 장인지가 앞에 붙고, 표는 통째로 남습니다.

```
[사업계획서 > 제1장 사업 개요]
|구분|2025년|2026년|
|---|---|---|
|매출|1,200|1,560|
|영업이익|130|210|
```

### LangChain에서

```python
from korag.integrations import KoragLoader

docs = KoragLoader("공고문.hwpx").load()   # 쓰던 벡터DB에 그대로 넣으면 됩니다
```

### 스캔본·복잡한 표: 비전 모델 붙이기

```python
result = ingest("스캔된_공문.pdf", vision=chat_model, llm=chat_model)
```

- `vision`: 검수에서 떨어진 쪽만 그림으로 떠서 모델이 다시 읽습니다. 전체를 모델에 넣지 않으니 비용이 적게 듭니다.
- `llm`: 표마다 검색용 요약문을 붙입니다. 원본 표는 그대로 둡니다.

LangChain 채팅 모델이면 어느 회사 것이든 됩니다. 모델 없이도(폐쇄망) 나머지는 전부 동작합니다.

### 명령줄

```bash
korag parse 문서.hwpx -o 문서.md        # 마크다운으로
korag ingest 문서.pdf -o 조각.jsonl     # 조각으로
korag eval 평가.json                    # 파싱 정확도 재기
```

## 어떻게 동작하나

```
route → parse → inspect ─┬─ 통과 ───────────→ chunk → (표 요약) → 끝
              ▲          └─ 문제 있는 쪽 ─→ repair ─┐
              └─────────────────────────────────────┘
```

| 단계 | 하는 일 |
|---|---|
| route | 파일 종류를 보고 쓸 엔진 순서를 정한다 |
| parse | 첫 엔진으로 읽는다 |
| inspect | 쪽마다 검수한다 (아래 표) |
| repair | 문제 있는 쪽만 다음 엔진으로 다시 읽고, 나아진 쪽만 갈아 끼운다 |
| chunk | 한국 문서 구조에 맞춰 자른다 |

### 검수 항목 (모델 없이 도는 빠른 규칙)

| 항목 | 잡아내는 것 |
|---|---|
| 누락 | PDF 안에 든 글자와 비교해 70% 미만만 읽힌 쪽 |
| 스캔본 | 글자 없이 그림만 있는 쪽 |
| 깨진 글자 | `�`, `(cid:12)`, 사용자 정의 영역 글자 |
| 자모 분리 | `ㅎㅏㄴㄱㅡㄹ`처럼 풀려 나온 한글 |
| 인코딩 | `¹®¼­`처럼 깨진 글 |
| 표 어긋남 | 행마다 칸 수가 다른 표 |

### 청킹 규칙

- `제N편·장·절·조`를 제목으로 인식해 조문 단위로 자릅니다. 본문 속 「제1조에 따른」은 제목으로 착각하지 않습니다.
- `□ ■ ○ - ※ 1. 가. ①` 같은 개조식 기호에서 끊습니다. 문장 중간에서 자르지 않습니다.
- 표는 한 조각으로 두고, 너무 길면 머리행을 반복하며 행 단위로 나눕니다. 「<표 1> …」 제목은 표에 붙입니다.
- 조각마다 `[문서 > 장 > 조]` 경로를 붙입니다.

## 엔진

| 형식 | 엔진 | 라이선스 | 비고 |
|---|---|---|---|
| PDF | OpenDataLoader PDF | Apache-2.0 | 기본. 자바 필요 |
| PDF | PyMuPDF4LLM | **AGPL-3.0** | 선택 설치: `pip install "korag[pymupdf]"` |
| PDF | 비전 모델 | - | `vision=`으로 넘길 때만 |
| HWP·HWPX | syhwp | MIT | PDF로 바꾸지 않고 원본을 읽음 |
| DOCX·PPTX | python-docx, python-pptx | MIT | PPTX는 슬라이드 = 쪽, 발표자 노트 포함 |

엔진 추가는 `parse(path, pages)` 하나만 구현하면 됩니다.

```python
from korag.parsers import register
register(MyParser(), order={".pdf": 0})   # PDF에서 가장 먼저 시도
```

## 평가

"잘 읽혔나"를 눈으로 보지 않고 숫자로 냅니다.

```json
[{ "file": "사업계획서.pdf",
   "expect": ["추진 배경", "총사업비"],
   "same_row": [["영업이익", "210"]] }]
```

- `expect`: 결과에 있어야 하는 문구
- `same_row`: 표의 **같은 행**에 함께 있어야 하는 값 (표 구조가 살아 있는지 확인)

```bash
korag eval 평가.json
```

## 아직 안 되는 것

- HWP 표의 **합쳐진 칸**(병합 셀)은 엔진이 풀어 주지 않아 칸이 밀릴 수 있습니다.
- HWP·DOCX·PPTX 안의 **그림 내용**은 읽지 않습니다(자리만 표시). 지금은 PDF 쪽만 비전 모델로 읽습니다.
- HWP·DOCX는 쪽 번호가 없습니다.
- 내장 검색기(`HybridIndex`)는 시험·데모용입니다.

## 앞으로

1. 실제 한국 문서 평가 세트 (공공 보고서, 사업계획서, IR, 규정집) 와 엔진별 점수표
2. Upstage Document Parse, Docling 엔진 추가
3. HWP·오피스 문서의 그림을 뽑아 비전 모델로 설명 붙이기
4. HWPX 병합 셀 처리
5. 질의응답 그래프(검색 → 답변 → 출처 표시) 예제

## 개발

파이썬 3.11 이상이 필요합니다(3.11~3.13에서 시험). 개발 환경은 [uv](https://docs.astral.sh/uv/)로 만듭니다.

```bash
uv python install 3.11 3.12 3.13
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e ".[dev]" pymupdf4llm   # pymupdf4llm은 AGPL이라 따로 설치(테스트용)
.venv/bin/pytest -q
```

3.11·3.13에서도 확인하려면 `.venv-py311`, `.venv-py313`을 같은 방법으로 만들어 `pytest`를 돌립니다.

## 라이선스

Apache-2.0
