# korag 개발 안내 (사람·코딩 에이전트 공용)

한국 문서(HWP·HWPX·PDF·PPTX·DOCX)를 RAG용으로 읽고 → 검수하고 → 고치고 → 자르는 LangGraph 패키지.
배경·결정·할 일은 `docs/PROJECT_NOTES.md`에 있다. 먼저 읽을 것.

## 준비와 실행

```bash
uv python install 3.11 3.12 3.13
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e ".[dev]" pymupdf4llm   # pymupdf4llm은 AGPL이라 따로 설치 (테스트에 필요)
uv venv .venv-py311 --python 3.11 && uv pip install --python .venv-py311/bin/python -e ".[dev]" pymupdf4llm
uv venv .venv-py313 --python 3.13 && uv pip install --python .venv-py313/bin/python -e ".[dev]" pymupdf4llm
.venv/bin/korag doctor               # 엔진 설치 상태 확인
.venv/bin/pytest -q                  # 18개 통과해야 함 (.venv-py311, .venv-py313도 같이)
```

- 파이썬 3.11 이상(3.11~3.13에서 시험). 개발 환경은 uv로만 만든다. 시스템 기본 파이썬이 3.14 이후면 kiwipiepy 휠이 없을 수 있으니 쓰지 않는다
- PDF 기본 엔진은 자바 11 이상 필요
- 테스트용 문서는 `tests/conftest.py`가 그 자리에서 만든다. 저장소에 문서 파일을 넣지 않는다

## 구조

```
src/korag/
  schema.py        Block, ParsedDoc, QualityReport, Chunk (전체가 공유하는 모양)
  markdown.py      마크다운 ↔ Block 변환, 표 다루기
  pdfutil.py       PDF 텍스트 레이어·그림 유무·쪽 그림 뜨기 (pypdfium2)
  parsers/         엔진 어댑터. base.py에 규격과 시도 순서(DEFAULT_ORDER)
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
- 핵심 의존성은 `langgraph`, `langchain-core`뿐. 엔진은 전부 선택 설치(extras)로 둔다
- AGPL·GPL 라이브러리는 기본 설치에 넣지 않는다
- 쪽 번호는 1부터. 쪽 개념이 없는 형식은 `page=None`
- 모델 없이(폐쇄망) 도는 것이 기본. 모델은 `vision=`, `llm=`으로 넘길 때만 쓴다
- 엔진 어댑터는 `name`, `suffixes`, `available()`, `parse(path, pages=None)`만 구현한다
- 새 검수 규칙·청킹 규칙에는 테스트를 함께 넣는다
- 주석·문서·로그는 한국어, 쉬운 말로
- 실제 문서로 확인하지 않은 것을 README에 "된다"고 쓰지 않는다

## 다음 작업

`docs/PROJECT_NOTES.md` 7번 참고. 가장 급한 것은 실제 한국 문서 10개로 돌려 보고 깨지는 곳을 찾는 일.
