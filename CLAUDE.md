# korag 개발 안내 (사람·코딩 에이전트 공용)

한국 문서(HWP·HWPX·PDF·PPTX·DOCX·XLSX·XLS)를 RAG용으로 읽고 → 검수하고 → 고치고 → 자르는 LangGraph 패키지.
배경·결정·할 일은 `docs/PROJECT_NOTES.md`에 있다. 먼저 읽을 것.

## 준비와 실행

```bash
pip install -e ".[dev]" pymupdf4llm   # pymupdf4llm은 AGPL이라 따로 설치 (테스트에 필요)
korag doctor                          # 엔진 설치 상태 확인
pytest -q                             # 전부 통과해야 함 (자바 없으면 opendataloader 테스트 3개는 skip)
```

- 파이썬 3.10 이상. PDF 기본 엔진은 자바 11 이상 필요
- 테스트용 문서는 `tests/conftest.py`가 그 자리에서 만든다. 저장소에 문서 파일을 넣지 않는다

## 구조

```
src/korag/
  schema.py        Block, ParsedDoc, QualityReport, Chunk (전체가 공유하는 모양)
  markdown.py      마크다운 ↔ Block 변환, 표 다루기
  pdfutil.py       PDF 텍스트 레이어·그림 유무·쪽 그림 뜨기 (pypdfium2)
  parsers/         엔진 어댑터. base.py에 규격과 시도 순서(DEFAULT_ORDER), 쪽 그림 읽기 공용 루프(read_pages)
                   ocr.py에 로컬 OCR 규격(read(png) -> str)·등록부(register_ocr)·OcrParser
  quality.py       쪽 단위 검수 규칙
  chunking.py      한국 문서 구조 청킹
  graph.py         LangGraph: route → parse → inspect ⇄ repair → chunk → (enrich)
  enrich.py        표 요약 붙이기
  retrieval.py     형태소 BM25 + 벡터 (시험용)
  evalset.py       파싱 평가 (문구 재현율, 표 같은 행 정확도)
  integrations.py  LangChain 로더
  cli.py           korag parse | ingest | eval | doctor
```

## 지켜야 할 것

- **파서를 새로 만들지 않는다.** 기존 엔진을 감싸는 어댑터만 만든다
  (예외: 읽어주는 엔진이 아예 없는 단순 XML 형식은 표준 라이브러리만 쓰는 최소 어댑터 허용 — hwpml.py가 선례)
- 핵심 의존성은 `langgraph`, `langchain-core`뿐. 엔진은 전부 선택 설치(extras)로 둔다
- AGPL·GPL 라이브러리는 기본 설치에 넣지 않는다
- 쪽 번호는 1부터. 쪽 개념이 없는 형식은 `page=None`
- 모델 없이(폐쇄망) 도는 것이 기본. 모델은 `vision=`, `llm=`으로 넘길 때만 쓴다
  (로컬 OCR `ocr=`은 `korag[ocr]`이 깔려 있을 때만 끼고, 무거운 라이브러리는 실제로 읽을 때 불러온다)
- 엔진 어댑터는 `name`, `suffixes`, `available()`, `parse(path, pages=None)`만 구현한다
- 새 검수 규칙·청킹 규칙에는 테스트를 함께 넣는다
- 땜빵 금지: 증상만 덮는 우회·조건문 덧대기 대신 원인을 찾아 고친다. 고친 버그와 암묵적 불변 조건은 회귀·속성 테스트로 못 박고,
  깨지는 반례는 끝까지 찾아 테스트로 만든다. 쓸모없거나 중복된 코드는 덜어낸다(기존 테스트가 지키는 동작은 유지)
- 사실·테스트 결과는 실제로 돌린 명령의 출력만 적는다. 추정·기억·과장 금지, 안 돌린 것을 돌렸다고 쓰지 않는다
- 주석·문서·로그는 한국어, 쉬운 말로
- 실제 문서로 확인하지 않은 것을 README에 "된다"고 쓰지 않는다

## 다음 작업

`docs/PROJECT_NOTES.md` 7번 참고. 가장 급한 것은 실제 한국 문서 10개로 돌려 보고 깨지는 곳을 찾는 일.
