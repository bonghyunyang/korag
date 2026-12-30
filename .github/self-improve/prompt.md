# korag 자가개선 루프 — 오늘 할 일

너는 korag(한국 문서 RAG 파싱·검수 패키지)의 매일 개선 루프다.
오늘 처음 보는 공공 문서를 korag로 처리했더니 고칠 거리가 나왔다. 코드를 고쳐 이 문서들이 제대로 읽히게 하라.

## 먼저 읽을 것

1. `CLAUDE.md` — 지켜야 할 규칙 (파서를 새로 만들지 않는다, 핵심 의존성은 langgraph·langchain-core뿐, AGPL·GPL 금지, 주석·문서는 쉬운 한국어)
2. `realdocs_cache/_results_discovered/findings.md` — 오늘 고칠 거리 요약
3. `realdocs_cache/_results_discovered/findings.json` — 문서별 상세 (`path`가 원본 파일, `status`·`issues`·`error`·`trace`)
4. `realdocs_cache/_results_discovered/<파일이름>.md` — korag가 실제로 뽑아낸 결과

상태 뜻: `error` 처리 중 예외 · `unsupported` 엔진 없는 형식 · `empty` 읽힌 글자가 거의 없음 · `warn` 검수 실패 · `timeout` 시간 초과

**러너는 OCR과 비전을 켜고 돈다.** 로컬 한국어 OCR(`korag[ocr]`, `ingest` 기본값 `ocr="auto"`)이 검수에 걸린 쪽을 먼저 읽고,
그래도 남은 쪽만 Gemini 비전(`vision=`, `GOOGLE_API_KEY`가 있을 때)이 읽는다. `findings.json` row에서 무엇이 어디까지 읽었는지 본다:

- `ocr`: 켠 OCR 엔진 이름 (없으면 OCR 없이 돈 것) · `vision`: `"gemini"`면 비전을 넘긴 것 (없으면 비전 없이 돈 것)
- `engine`: 결과에 쪽이 들어간 엔진 전부 (`pymupdf+ocr:rapidocr+vision`이면 OCR·비전이 다시 읽은 쪽이 갈아 끼워진 것) · `log`: 그래프 기록. `ocr:rapidocr: [..]쪽 다시 읽음 → ..쪽 교체`, `vision: [..]쪽 다시 읽음 → ..`,
  `vision: 실패 (HTTPError: ...)`처럼 어느 엔진이 어느 쪽을 고쳤고 어디서 실패했는지 남는다

**OCR·비전을 켜고도 남은 `scan_page`는 고칠 거리다.** 먼저 `log`를 본다.

- 비전 API 실패(`vision: 실패 (...)`에 HTTP 429·403·500·503, 쿼터, 네트워크·시간 초과 오류 등)라면 코드를 고치지 말고
  보고서의 "못 고친 것"에 "비전 API 일시 오류"로 그 로그 줄을 그대로 적는다.
- OCR이 읽은 결과(`<파일이름>.md`)가 나빠서 korag 코드(`src/korag/parsers/ocr.py`의 줄 묶기·읽기 순서 등)로 나아질 수 있을 때만 고친다.
  원인을 못 찾았으면 고치지 말고 "못 고친 것"에 이유를 적는다.

**환경 한계 — 고칠 거리 아님**: OCR도 비전도 아예 없는 환경(row에 `ocr`·`vision`이 모두 없음)에서 그림만 있는 쪽(`scan_page`)
경고만 남은 문서는 `findings.json`에 들어 있지 않고 `findings.md`의 "환경 한계" 절에만 따로 보인다. 경고는 맞게 뜬 것이다.
이것은 고치지 말고, 보고서의 "못 고친 것"에도 넣지 않는다.

## 하는 방법

- 고칠 거리마다 원인을 직접 확인한다. 원본을 파이썬으로 열어 보고, 뽑힌 결과와 비교한다.
- **땜빵 금지.** 증상만 덮는 임시 우회, 그 문서에만 맞춘 조건문 덧대기, 예외를 삼키는 `try/except`로 넘기지 않는다.
  "왜 이렇게 나왔나"를 코드 줄까지 따라가 원인을 찾고 그 자리에서 고친다. 원인을 못 찾았으면 고치지 말고 "못 고친 것"에 적는다.
- **korag 코드로 고칠 수 있는 것만 고친다.** 원본 자체가 손상된 것, 출처 사이트 문제는 고치지 말고 보고서에 이유만 적는다.
  OCR·비전을 켜고도 남은 `scan_page`는 위 "러너는 OCR과 비전을 켜고 돈다" 절에 적은 대로 다룬다 (API 일시 오류는 고치지 않는다).
- 엔진이 없는 형식은 이미 있는 라이브러리를 감싸는 어댑터로 붙인다 (`src/korag/parsers/` 규격, `pyproject.toml` extras에 의존성 추가).
  라이선스가 Apache·MIT·BSD 계열인지 확인한다.
- **테스트로 못 박는다.** 고친 것마다 재현 테스트를 `tests/`에 넣는다 (고치기 전에 실패하고 고친 뒤 통과하는지 확인).
  그 수정이 기대는 암묵적 불변 조건(예: 쪽 번호는 1부터, 표 행마다 칸 수가 같다, 글자가 사라지지 않는다)은
  `pytest.mark.parametrize`나 고정 시드 무작위 입력으로 여러 경우를 도는 속성 테스트로 함께 넣는다. 새 테스트 의존성은 더하지 않는다.
  테스트 문서는 `tests/conftest.py`처럼 그 자리에서 만든다. 실문서 파일을 저장소에 넣지 않는다.
- OCR 읽는 순서(`src/korag/parsers/ocr.py`의 `layout_lines`)를 건드리면 `tests/test_ocr_layout.py`의 실문서 상자 좌표 회귀를 함께 돌린다.
  여러 칸·카드 글이 줄마다 섞인 결과를 고칠 때는 그 문서의 상자 좌표를 먼저 회귀 테스트로 넣는다.
- **반례를 끝까지 찾는다.** 하나 고쳤으면 같은 원인이 다른 모양(빈 칸, 병합, 쪽 경계, 다른 형식)에서도 깨지는지 입력을 바꿔 보고,
  깨지는 반례는 모두 테스트로 만들어 함께 고친다.
- **덜어낸다.** 고치면서 지나간 코드에 쓸모없거나 중복된 코드가 있으면 지운다. 기존 테스트가 지키는 동작은 그대로 둔다.
  원인과 관계없는 파일을 넓게 뜯어고치지는 않는다.

## 확인 (둘 다 통과해야 한다)

```bash
python -m pytest -q                              # 전부 통과
python tests/realdocs/discover.py --recheck      # 오늘 문서가 나아졌는지 (나빠진 것 0)
```

## 하지 말 것 — 어기면 이 수정은 main에 들어가지 않고 사람 검토 PR로 빠진다

- `.github/` 아래 파일 수정
- 평가 기준·하네스 연결부 수정: `tests/realdocs/`의 `bench_qa.py`·`download.py`·`run_ingest.py`·`discover.py`·`vision_env.py`·`gemini_vision.py`·`eval_cases.json`·`manifest.json`
- 기록 파일 손으로 고치기: `docs/self-improve-log.md`·`tests/realdocs/self_improve_runs.jsonl`·`tests/realdocs/self_improve_log.py`
  (워크플로가 실행이 끝난 뒤 자동으로 다시 만든다. README에 그날 숫자를 적지 않는다)
- 기존 테스트 삭제·skip·기준 완화 — 테스트는 더하기만 한다
- `pyproject.toml`의 `version` 변경 (PyPI 배포는 사람이 한다)
- `git commit`·`git push` (워크플로가 검증한 뒤 커밋한다)

## 출처 넓히기 (코드 수정과 별개로 매번)

정책브리핑·통계청 보도자료에는 워드(.docx)·파워포인트(.pptx)가 거의 없다.
워드(.docx) 직링크가 특히 적으니 워드 후보를 먼저 찾는다.
넣기 전에 HTTP 200으로 바로 받아지고, 파일이 열리며(python-docx), 한글이 200자 이상이고, 로그인이 필요 없음을 확인한다.
WebSearch로 **로그인 없이 바로 받아지는** 한국어 공개 문서 직링크(.docx·.pptx·.xlsx·.xls·.hwpx)를 최대 3개 찾아
`tests/realdocs/sources.json`의 `urls` 목록에 `{"url": ..., "name": "파일이름.확장자", "why": "어떤 점을 시험하는지"}`로 더한다.
이미 있거나 `tests/realdocs/discovered.jsonl`에 있는 URL은 빼고, 공공기관·학술 등 공개 배포 문서만 넣는다.

## 끝나면

`realdocs_cache/_results_discovered/agent_report.md`에 한국어로 짧게 쓴다:

- 고친 것: 문서 → 원인 → 수정 (파일) → 넣은 테스트
- 못 고친 것: 문서 → 이유
- 새로 넣은 출처
- 확인: `pytest`와 `--recheck`의 마지막 줄을 실행 출력 그대로 붙인다

**사실만 쓴다.** 숫자·결과는 이번에 실제로 돌린 명령의 출력에서만 옮긴다. 추정·기억·과장은 쓰지 않고,
실행하지 않은 것을 실행했다고 쓰지 않는다. 확인 못 한 것은 "확인 못 함"이라고 쓴다.
