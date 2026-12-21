# korag 자가개선 루프 — 오늘 할 일

너는 korag(한국 문서 RAG 파싱·검수 패키지)의 매일 개선 루프다.
오늘 처음 보는 공공 문서를 korag로 처리했더니 고칠 거리가 나왔다. 코드를 고쳐 이 문서들이 제대로 읽히게 하라.

## 먼저 읽을 것

1. `CLAUDE.md` — 지켜야 할 규칙 (파서를 새로 만들지 않는다, 핵심 의존성은 langgraph·langchain-core뿐, AGPL·GPL 금지, 주석·문서는 쉬운 한국어)
2. `realdocs_cache/_results_discovered/findings.md` — 오늘 고칠 거리 요약
3. `realdocs_cache/_results_discovered/findings.json` — 문서별 상세 (`path`가 원본 파일, `status`·`issues`·`error`·`trace`)
4. `realdocs_cache/_results_discovered/<파일이름>.md` — korag가 실제로 뽑아낸 결과

상태 뜻: `error` 처리 중 예외 · `unsupported` 엔진 없는 형식 · `empty` 읽힌 글자가 거의 없음 · `warn` 검수 실패 · `timeout` 시간 초과

**환경 한계 — 고칠 거리 아님**: OCR·비전 모델이 없는 환경에서 그림만 있는 쪽(`scan_page`) 경고만 남은 문서는
`findings.json`에 들어 있지 않고 `findings.md`의 "환경 한계" 절에만 따로 보인다. 경고는 맞게 뜬 것이고
`pip install "korag[ocr]"`(로컬 OCR)이나 `vision=`이 있으면 읽힌다. 이것은 고치지 말고, 보고서의 "못 고친 것"에도 넣지 않는다.

## 하는 방법

- 고칠 거리마다 원인을 직접 확인한다. 원본을 파이썬으로 열어 보고, 뽑힌 결과와 비교한다.
- **korag 코드로 고칠 수 있는 것만 고친다.** 원본 자체가 손상된 것, 출처 사이트 문제는 고치지 말고 보고서에 이유만 적는다.
  OCR이 켜져 있었는데도(`findings.json`의 `ocr` 값이 있음) `scan_page`가 남았다면 OCR이 못 읽은 것이다.
  OCR 결과(`<파일이름>.md`)를 보고 korag 쪽(`src/korag/parsers/ocr.py`의 줄 묶기 등)으로 나아질 수 있을 때만 고친다.
- 엔진이 없는 형식은 이미 있는 라이브러리를 감싸는 어댑터로 붙인다 (`src/korag/parsers/` 규격, `pyproject.toml` extras에 의존성 추가).
  라이선스가 Apache·MIT·BSD 계열인지 확인한다.
- 고친 것마다 **재현 테스트를 `tests/`에 넣는다.** 테스트 문서는 `tests/conftest.py`처럼 그 자리에서 만든다. 실문서 파일을 저장소에 넣지 않는다.
- 작게 고친다. 원인 하나에 수정 하나. 관련 없는 리팩터링은 하지 않는다.

## 확인 (둘 다 통과해야 한다)

```bash
python -m pytest -q                              # 전부 통과
python tests/realdocs/discover.py --recheck      # 오늘 문서가 나아졌는지 (나빠진 것 0)
```

## 하지 말 것 — 어기면 이 수정은 main에 들어가지 않고 사람 검토 PR로 빠진다

- `.github/` 아래 파일 수정
- 평가 기준 수정: `tests/realdocs/`의 `bench_qa.py`·`download.py`·`run_ingest.py`·`discover.py`·`eval_cases.json`·`manifest.json`
- 기록 파일 손으로 고치기: `docs/self-improve-log.md`·`tests/realdocs/self_improve_runs.jsonl`·`tests/realdocs/self_improve_log.py`
  (워크플로가 실행이 끝난 뒤 자동으로 다시 만든다. README에 그날 숫자를 적지 않는다)
- 기존 테스트 삭제·skip·기준 완화
- `pyproject.toml`의 `version` 변경 (PyPI 배포는 사람이 한다)
- `git commit`·`git push` (워크플로가 검증한 뒤 커밋한다)

## 출처 넓히기 (코드 수정과 별개로 매번)

정책브리핑·통계청 보도자료에는 워드(.docx)·파워포인트(.pptx)가 거의 없다.
WebSearch로 **로그인 없이 바로 받아지는** 한국어 공개 문서 직링크(.docx·.pptx·.xlsx·.xls·.hwpx)를 최대 3개 찾아
`tests/realdocs/sources.json`의 `urls` 목록에 `{"url": ..., "name": "파일이름.확장자", "why": "어떤 점을 시험하는지"}`로 더한다.
이미 있거나 `tests/realdocs/discovered.jsonl`에 있는 URL은 빼고, 공공기관·학술 등 공개 배포 문서만 넣는다.

## 끝나면

`realdocs_cache/_results_discovered/agent_report.md`에 한국어로 짧게 쓴다:

- 고친 것: 문서 → 원인 → 수정 (파일)
- 못 고친 것: 문서 → 이유
- 새로 넣은 출처
