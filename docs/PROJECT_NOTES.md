# korag 프로젝트 정리 (2026-11-28 기준)

이 문서는 지금까지 논의한 내용과 결정을 한곳에 모은 것입니다. 이어서 개발할 때 이것부터 읽으면 됩니다.

## 1. 왜 시작했나

교육 현장에서 이런 질문을 계속 받습니다.

> "과정에서는 md 파일만 다루는데, 실무에서는 PDF·PPT 같은 문서를 어떻게 처리하나요? docling 같은 오픈소스를 쓰나요, 손으로 하나요?"

답은 "도구를 쓴다. 다만 한 가지 도구로 끝나지 않는다"입니다. 그리고 한국 문서는 표·그림이 많고 HWP가 섞여 있어서, 도구를 써도 데이터를 제대로 못 가져오는 경우가 많습니다.

그래서 **누구나 빠르게, 높은 품질로 한국 문서 RAG를 만들 수 있는 오픈소스 패키지**를 만들기로 했습니다.

## 2. 결정한 것

| 항목 | 결정 | 이유 |
|---|---|---|
| 공개 방식 | 오픈소스 (`pip install`로 쓰는 패키지) | 교육용·내부용이 아니라 누구나 쓰게 |
| 라이선스 | Apache-2.0 | 기업이 쓰기 편함 |
| 뼈대 | LangGraph | "검수 → 문제 있으면 다시 읽기" 분기가 핵심이라서 |
| 방향 | **파서를 새로 만들지 않는다** | 파서는 이미 경쟁이 치열함. 비어 있는 곳은 그 위(골라 쓰기·검수·청킹·평가) |
| 이름 | `korag` (임시) | PyPI에 같은 이름이 없어 보였으나 등록 전 재확인 필요 |
| 타깃 (2026-12-05 변경) | "누구나 빠르게" → **한국 문서 RAG를 만드는 개발자의 파싱·검수 레이어** | 초보자의 대안은 ChatGPT·관리형 API다. 이 제품의 강점(검수·재시도·HWP·폐쇄망)은 문제를 아는 개발자에게 꼂힌다. 실문서 검증(10번 항목)이 근거 |

## 3. 조사한 것: 이미 있는 도구

| 도구 | 무엇 | 라이선스 | korag에서 |
|---|---|---|---|
| OpenDataLoader PDF (한컴) | PDF → 마크다운. 쉬운 쪽은 로컬, 어려운 쪽만 AI로 넘기는 구조 | Apache-2.0 | PDF 기본 엔진 |
| PyMuPDF4LLM | PDF → 마크다운. 빠르고 표를 잘 읽음 | **AGPL-3.0** | 선택 설치 (기본에서 뺌) |
| syhwp | HWP·HWPX를 원본에서 바로 읽음 (문단·표·수식·그림 자리) | MIT | HWP 기본 엔진 |
| Docling (IBM) | PDF·DOCX·PPTX 등 → 통일된 구조. `langchain-docling` 있음 | MIT | 아직 안 붙임 (할 일) |
| Upstage Document Parse | 유료 API. HWP 포함, 표·그림 위치까지 | 유료 | 아직 안 붙임 (할 일) |
| 한컴 데이터로더 | 유료. HWP·HWPX 원본 직접 파싱 | 유료 | 참고만 |
| MarkItDown (MS) | 빠르고 가벼움. 깨끗한 문서용 | MIT | 참고만 |
| kordoc, openhanji | 한국 문서/HWPX 오픈소스 | - | 참고만 (경쟁/협력 후보) |

비어 있다고 본 곳:

- LangChain에 표준 HWP·HWPX 로더가 없다
- 파싱 결과가 맞는지 **자동으로 확인**해 주는 도구가 거의 없다
- 조·항·호·목, 개조식(□ ○ -) 같은 한국 문서 구조에 맞춘 청킹이 없다
- "한국 문서에서 표 정답률 몇 %"를 숫자로 보여 주는 공개 평가가 드물다

참고: 2026년 5월부터 정부 온나라 시스템이 HWPX 중심으로 바뀌고 있어, HWPX 지원의 중요성이 커지고 있습니다(한컴 블로그 기준).

## 4. 설계 (7단계)

1. **자동 분류**: 파일 종류를 보고 엔진 순서를 정한다
2. **엔진 교체식**: 무료 로컬 엔진이 기본, 필요하면 유료·비전 엔진을 끼운다
3. **검수 후 재시도**: 문제 있는 쪽만 다음 엔진으로 다시 읽는다 ← 차별점
4. **표·그림 처리**: 표는 통째로 두고 요약을 붙인다. 그림은 설명을 만든다
5. **한국어 청킹**: 조·항·호·목, 개조식 기호 기준
6. **한국어 검색**: 형태소 키워드 + 벡터를 섞는다
7. **평가 세트**: 어려운 한국 문서로 점수를 낸다 ← 차별점

## 5. 지금 만들어진 것 (v0.1)

테스트 18개 통과. **직접 만든 샘플 문서로만 검증**했고, 실제 공문서·보고서로는 아직 안 돌려 봤습니다.

| 단계 | 상태 | 파일 |
|---|---|---|
| 1 자동 분류 | 됨 | `parsers/base.py`, `graph.py` |
| 2 엔진 | PDF 3종, HWP·HWPX, DOCX, PPTX, XLSX·XLS, MD | `parsers/` |
| 3 검수·재시도 | 됨 (6가지 규칙) | `quality.py`, `graph.py` |
| 4 표·그림 | 표 요약만 됨. 그림은 PDF 쪽 전체를 비전으로 읽을 때만 | `enrich.py` |
| 5 청킹 | 됨 | `chunking.py` |
| 6 검색 | 시험용 수준 | `retrieval.py` |
| 7 평가 | 도구만 있음. 문서·정답표는 없음 | `evalset.py` |
| 기타 | LangChain 로더, 명령줄 도구 | `integrations.py`, `cli.py` |

개발 중 실제로 본 일: 2쪽짜리 샘플 PDF에서 기본 엔진이 본문 글자를 놓쳤고, 검수가 "원문 글자의 57%만 읽힘"으로 잡아 다음 엔진이 고쳤습니다. (글꼴이 파일에 들어 있지 않은 PDF였습니다.)

## 6. 알려진 한계

- HWP 표의 병합 셀은 엔진(syhwp)이 풀어 주지 않아 칸이 밀릴 수 있다. 지금 검수로는 못 잡는다
- HWP·DOCX·XLSX 안의 그림 내용은 읽지 않는다 (자리만 표시). PPTX는 글 없이 그림만 있는 장의 그림만 OCR·비전으로 읽고,
  글이 20자 이상 있는 장의 그림과 슬라이드 배경·도형 채우기로 넣은 그림은 읽지 않는다
- HWP·DOCX는 쪽 번호가 없다
- 검수의 "누락" 규칙은 PDF에만 있다 (비교 기준인 텍스트 레이어가 PDF에만 있어서)
- 내장 검색기는 시험·데모용이다
- README의 `pip install korag`는 PyPI에 올린 뒤에야 된다

## 7. 다음 할 일 (우선순위 순)

1. **실제 문서 10개로 돌려 보기** — 이게 가장 급함. 아래 8번에서 구한다
   - 보도자료 3개 (HWPX + PDF 쌍)
   - 법령 2개
   - 제안요청서 2개
   - 공공기관 보고서 3개
2. 깨지는 곳을 고치고, 문서별 정답표(`expect`, `same_row`)를 만든다
3. 엔진별 점수표를 README에 올린다 (홍보의 핵심)
4. Upstage Document Parse, Docling 엔진 추가
5. HWPX 병합 셀 처리 (HWPX는 zip + XML이라 직접 읽어 보완 가능)
6. HWP·오피스 문서의 그림을 뽑아 비전 모델로 설명 붙이기
7. 질의응답 그래프 예제 (검색 → 답변 → 출처 표시)
8. 이름 확정, GitHub 공개, PyPI 등록

## 8. 시험 문서 구할 곳

| 곳 | 무엇 | 쓸모 |
|---|---|---|
| 각 부처 누리집, 정책브리핑(korea.kr) | 보도자료 HWP·HWPX + PDF | 같은 문서를 두 형식으로 비교 |
| 국가법령정보센터(law.go.kr) | 법령 HWP, 별표 서식 | 조·항·호 청킹 시험 |
| 알리오(alio.go.kr) | 공공기관 경영공시·보고서 | 숫자 표 |
| 나라장터 | 제안요청서 HWP | 복잡한 병합 표 (가장 어려움) |
| DART(dart.fss.or.kr) | 사업보고서, IR | 기업 문서 |
| 허깅페이스 `allganize/RAG-Evaluation-Dataset-KO` | 질문·정답 딸린 평가 세트 (MIT) | PDF가 직접 들어 있는지는 확인 필요 |

저작권:

- 공공누리 **1유형**: 출처만 밝히면 상업적 이용·변형 가능. **3·4유형은 변형 금지**. 문서마다 마크 확인
- DART 기업 자료는 회사 저작물이라 저장소에 넣지 않는다
- **평가 세트는 파일 대신 "내려받는 주소 목록 + 정답표"만 저장소에 둔다**

## 9. 실문서 검증 1차 (2026-12-05)

allganize 평가셋의 공개 PDF 8개(세금제도 책자, 의학 학회지·스캔본, 커머스 리포트 등)를 내려받아 실측했다.
하네스: `tests/realdocs/` (manifest = 주소 목록만 저장, 파일은 `realdocs_cache/`로 gitignore).

**숫자** (자바 없는 환경 → pymupdf 경로):

| 측정 | 합성 문서 | 실문서 |
|---|---|---|
| 문구 재현율 (독립 추출 정답표) | 100% | **100%** (16문구/3문서) |
| 표 같은 행 | 100% | **100%** (2행, 설문 통계표) |
| 검색 recall@1 / @5 (실질문 26개, 정답 쪽 기준) | 92% / 100% (유사) | **80.8% / 92.3%** |
| 문단·표 질문만 recall@5 | - | **100%** (18/18) |

남은 miss 2건은 모두 그림 품질 한계(저화질 스캔 한 질문, 차트 이미지 한 질문) — 비전 LLM 영역.

**발견해서 고친 결함 2개** (둘 다 합성 테스트로는 안 나왔던 것):

1. **가짜 통과**: rapidocr 설치 시 pymupdf가 내부 OCR(중국어 모델)을 몰래 돌려 한국어 스캔을 한자 쓰레기로 읽었는데 검수가 1.00으로 통과시켰다 → `wrong_script` 규칙 추가(한자 > 한글이면 의심). 수정 후 같은 문서가 0.00으로 걸리고 한국어 OCR 엔진이 6쪽 전부 교체해 1.00 통과
2. **부분 개선 거부**: 글이 거의 없는 그림 표지를 비전이 제목 한 줄로 읽으면(20자 미만) 교체를 거부하고 버렸다 → 깨짐 없이 내용이 늘었으면 "부분 개선"으로 받아들이도록 repair 수정 (플래그는 유지 = 정직한 경고)

**확인된 한계** (한계로 문서화):

- 로컬 모바일 OCR(PP-OCRv4 korean)은 저화질 2단 스캔에서 검색 가능 수준의 품질이 안 나온다. 비전 LLM 필요
- 텍스트 레이어가 있는 쪽의 차트·인포그래픽 안 숫자는 못 읽는다 (mezzo p.11 사례)
- 정부 보도자료 URL 중 상당수가 게시판 링크라 직접 내려받기 어렵다 (11개 중 3개 404) — HWPX 검증은 수동 확보 필요

## 10. 실문서 검증 2차 (2026-12-11) — HWP·비전·기본 엔진

사용자가 직접 모은 HWP 계열 13개(`realdocs_cache/hwp/SOURCES.md` 참조) + Gemini 키 + 포터블 JDK로 실측.

**HWP 계열 13/13 파싱 성공**: 법령 본문(조문 heading_path 정확: "제1장 총칙 > 제2조의2(자율주행시스템의 종류)"까지),
별표 6개(병합셀 서식), 나라장터 RFP 2개, 보도자료 3개, 공시 표 1개.

**발견→수정: HWPML 지원 추가.** 법령정보센터 "HWP 저장"은 사실 XML(HWPML 2.1)이라 syhwp가 거부했다(2개 파일 전면 실패).
읽어주는 기존 엔진이 없는 단순 XML이라 표준 라이브러리만 쓰는 내장 어댑터(`parsers/hwpml.py`)를 추가했다(병합셀은 값 반복).
`.hwp` 순서: syhwp → hwpml 폴백.

**교차검증** (`tests/realdocs/cross_check.py`):

| 쌍 | 결과 |
|---|---|
| 보도자료 HWPX↔PDF 3쌍 | HWPX가 PDF 글자 95.3~99.4% 커버, PDF 파싱이 HWPX 99.0~99.3% 커버 |
| 병합셀 1,343개 문서(통계청) | 95.3%로 가장 낮음 — syhwp 병합셀 한계가 숫자로 확인됨 |
| 법령 HWPML↔HWPX 2쌍 | hwpml이 hwpx 내용 100% 포함. 역방향 도로교통법 92.1% — **syhwp가 HWPX에서 약 8% 누락 의심** (추적 필요) |

**Gemini 비전 실측** (REST 어댑터 `tests/realdocs/gemini_vision.py`, 무료 티어):

- 스캔 학회지 kafm: 로컬 OCR로는 검색 불가던 질문이 회복됨 → 실질문 26개 recall@5 **92.3% → 96.2%**
- 남은 miss 1건: 글이 있는 쪽의 차트 이미지(mezzo p.11) — 검수 통과 쪽은 비전이 안 돌아가는 설계 경계. 해결하려면 "그림 포함 쪽 전체 비전" 옵션이 필요(비용 트레이드오프, 할 일)

**기본 엔진 활성화**: 포터블 JDK 21로 opendataloader 활성화 → **전체 테스트 37개 통과, skip 0**.
실문서 PDF에서 기본 체인(opendataloader 첫 시도 1.00)도 확인.

**남은 한계**: ① syhwp 병합셀(통계청 95.3%) ② 표 안 긴 설문표의 table_sparse 경고 다수(RFP·통계청) — 경고일 뿐 내용은 있음

### 추가 점검 (같은 날, PyPI 올리기 전)

- **"syhwp 8% 누락 의심" 해소**: 도로교통법 HWPX 원본 zip을 직접 까보니 **부칙 모음과 [별표 목록]이 원본에 아예 없다**.
  law.go.kr의 HWPX 저장이 HWPML 저장보다 내용이 적은 것. syhwp 결함 아님. 실무 팁: **법령은 .hwp(HWPML) 저장이 더 완전**
- **describe_images 옵션 추가**(graph.py): 글은 있지만 그림도 있는 쪽의 차트·도표를 비전으로 설명해 image 블록으로 붙임.
  mezzo p.11 차트 질문이 이걸로 해소됨 (+합성 테스트 S11)
- **실질문 26개 최종**: BM25만 recall@5 92.3% → 비전으로 96.2% → 그림설명+Gemini 임베딩 하이브리드 **100% (26/26)**, recall@1 84.6%.
  교훈: 이미지 설명 조각이 늘면 BM25 단독 recall@1은 오히려 흔들림(80.8→76.9) — 좋은 임베딩과 섞어야 회복(84.6)
- **PyPI 점검**: 이름 `korag` 사용 가능(404) · build/twine 모두 PASSED · 휠에 패키지+LICENSE만 포함(깨끗) · 새 venv 설치 스모크 통과
- **혼합·손상 파일 퍼즈 커버(E7)**: 정상5형식+손상(.docx/.pdf/.hwpx 위조)+미지원(.xlsx/.jpg)+빈 파일을 씨드 셔플 배치로 —
  정상은 전부 조각, 손상·미지원은 전부 NoEngineError, 조용한 통과 0. 미지원 확장자 거부 메시지 실측 확인
- **ingest_many 추가**: "디렉터리 API 없음" 결정을 뒤집음 — 대량처리에서 사용자가 직접 루프를 짜면 `except: continue`로
  문서를 조용히 버리는 패턴이 필연적(제품 테제 위반). 폴더 재귀·실패 격리·summary 보고·그래프 1회 재사용. 병렬화는
  일부러 미포함(pymupdf 스레드 안전성 미검증 — 필요하면 프로세스 단위 샤딩이 정석). 테스트 E8
- **DOCX·PPTX 실문서 범위 편입 준비**: download.py를 형식별 매직 검증으로 일반화(PK/OLE/XML), run_hwp.py를 폴더 인자형으로 일반화
  (`run_hwp.py office`). 단, 공개 한국어 DOCX/PPTX는 안정 URL이 사실상 없음(공공기관은 HWP·PDF만 공개 — 이 희소성이 곱 korag의 시장 논거).
  검색엔진 3종 차단·HF 부재 확인(12-11) → HWP 2차처럼 사용자 실파일 방식(realdocs_cache/office/ + SOURCES.md)으로 진행

### 매일 자가개선 루프 (12-14)

- **엑셀 지원**: `parsers/office.py`에 XLSX(openpyxl)·XLS(xlrd) 어댑터. 시트=쪽, 병합셀 값 채움, 표 위아래 한 줄짜리(제목·단위·주석)는 글,
  통계표의 빈 행 간격은 표를 끊지 않고 버림, 묶음 첫 행에만 있는 행 이름은 아래로 채움. 통계청 실파일(사망원인 통계표 xlsx, 인구주택총조사 xls)로 확인
- **매주 고정 코퍼스 재측정은 처음 보는 문서를 만나지 못한다** → `self-improve.yml`(매일 03:00 KST) 추가.
  `tests/realdocs/discover.py`가 정책브리핑·통계청 보도자료(통계청 게시판 7개)와 `sources.json`에서 처음 보는 첨부를 형식이 섞이게 골라
  문서마다 별도 프로세스·5분 제한으로 처리, 고칠 거리(error·unsupported·empty·warn·timeout)를 뽑는다
- 고칠 거리가 있으면 러너 PC에 로그인된 Claude Code(`claude -p`, API 키 없이 구독 로그인)가 `.github/self-improve/prompt.md`대로 고치고 재현 테스트를 넣는다.
  워크플로가 직접 검증(테스트 개수 유지+전부 통과 · 그날 문서 재처리 나빠짐 0·고침 1 이상 · 고정 실문서 게이트 · 평가 기준 파일 불변)해
  통과하면 main 커밋, 아니면 PR. 처리 기록 `discovered.jsonl`은 매일 main에 커밋 → 다음 날 다른 문서. PyPI 배포는 사람이 한다
- 출처 실측: 정책브리핑 보도자료 80건 첨부 = pdf 78 · hwpx 72 · hwp 11 · docx/xlsx 0. 통계청은 hwp·pdf·hwpx·xlsx·xls.
  DOCX·PPTX는 여전히 공개 출처가 드물어 루프가 WebSearch로 `sources.json`에 보충하게 했다
- **실행 장소 (12-15)**: 정책브리핑·통계청이 GitHub 호스티드 러너 접속을 끊어(RemoteDisconnected) 유지보수자 PC의 셀프호스티드 러너로 옮김.
  `C:\actions-runner-korag` (이름 home-pc-korag, 라벨 korea), 저장소 변수 `SELF_IMPROVE_RUNNER=["self-hosted","korea"]`.
  로그온 시 시작프로그램 폴더의 `korag-runner.vbs` → `run-hidden.vbs`가 창 없이 띄운다. 함정 두 개:
  ① setup-python은 윈도우 셀프호스티드에서 UAC 창을 띄우고 멈춤 → PC 파이썬으로 venv
  ② `bash`가 WSL의 bash.exe로 잡힘 → run-hidden.vbs가 Git Bash를 PATH 앞에 둔다. 같은 PC의 `C:\actions-runner`는 pickle-calling용 별개 러너
- 미해결: 통계청 xls의 2줄 머리행(가로 병합 없이 가운데 정렬만 된 "인구 | | ") — 머리행 합치기는 아직 안 함

### 로컬 OCR fallback (12-21)

- "비전 없으면 반쪽짜리"라는 지적 → `parsers/ocr.py`에 OCR 규격(`name`·`available()`·`read(png) -> str`)과 등록부(`register_ocr`),
  OCR을 PDF 엔진처럼 끼우는 `OcrParser`. `ingest(ocr=...)`는 "auto"(기본)·이름·객체·함수·False를 받는다
- PDF 순서: opendataloader → pymupdf → **ocr** → vision. OCR이 먼저 고치고 남은 쪽만 비전. `engines=`를 주면 그대로(덧붙이지 않음)
- 엔진 선택: RapidOCR 3.10 + onnxruntime + 한국어 PP-OCRv5 mobile. **torch 불필요**(예전 하네스는 PP-OCRv4 torch를 썼다).
  `Global.use_cls`(방향 분류)를 켜면 가로 한글 줄을 뒤집어 읽어 쓰레기가 나와서 끈다. 새 venv 설치 약 316MB, 한국어 모델 13MB는 첫 사용 때 받음
- 함정 발견: rapidocr를 깔면 **pymupdf4llm이 자기 OCR(영어·중국어)을 몰래 돌린다.** 2.3판에서는 한국어 스캔이 `2010 2.1.`로 나와
  검수를 통과해 버렸고(한자가 없어 wrong_script에도 안 걸림) korag OCR까지 차례가 안 왔다 → `PyMuPDFParser`에서 `use_ocr=False`
- 표 칸만 어긋난 쪽(table_ragged)은 OCR에 넘기지 않는다 — 글은 잘 읽은 쪽이라 OCR로 바꾸면 표가 평문이 된다
- 실측(자바+opendataloader): 산업활동동향 0.989→1.00(p.5 인포그래픽), 일자리행정통계 부채 0.983→1.00(p.3 요약 그림)
- 자가개선 루프: OCR·비전 없는 환경의 scan_page만 남은 문서는 "환경 한계"로 따로 센다(discover.py `env_limit`).
  날짜별 기록은 `docs/self-improve-log.md`(자동 생성, 원천: discovered.jsonl + self_improve_runs.jsonl). README에는 고정 링크만
- 품질 기준(12-21): 땜빵 금지·고친 버그와 불변 조건은 회귀·속성 테스트로·반례 끝까지·중복 코드 덜기·실측 결과만 보고.
  `CLAUDE.md`와 루프 프롬프트(`.github/self-improve/prompt.md`) 둘 다에 넣었다

### 자가개선 루프에 OCR·비전 연결 (12-21)

- 결정: 러너 설치를 `pip install -e ".[dev,ocr]" pymupdf4llm`으로(러너에서만, `ocr`은 계속 선택 extras — `dev`·`all`에 넣지 않음).
  `[ocr]`이 끌어오는 `certifi`·`tqdm`(MPL-2.0)은 그대로 둔다
- 결정: "무조건 비전도" → 작업 env에 `GOOGLE_API_KEY` 시크릿. `tests/realdocs/vision_env.py`의 `auto_vision()`이 키(환경변수 → 레지스트리)가
  있으면 `gemini_vision`, 없으면 None. `discover.py`(찾기·`--recheck`의 `--one` 자식)와 `run_ingest.py`가 이것을 `ingest(vision=)`에 넘긴다.
  row에 `"vision": "gemini"`, `discovered.jsonl`에도 남긴다. 새 헬퍼·`gemini_vision.py`는 루프가 못 고치게 guarded 목록에 넣음
- 환경 한계의 뜻을 좁힘: OCR도 비전도 없을 때만. 켜고도 남은 `scan_page`는 고칠 거리 — 단 `log`에 `vision: 실패 (HTTPError ...)`면
  코드를 고치지 않고 일시 오류로 보고(프롬프트)
- 고정 게이트: 루프의 검증 3은 OCR·비전 포함, 주간 `realdocs.yml`은 기준선 유지를 위해 `run_ingest.py --no-vision`(·`[ocr]` 미설치)
- 고친 것: `gemini_vision._key()`가 리눅스·맥에서 `reg` 명령이 없어 FileNotFoundError로 죽던 것 → `find_key()`가 None을 돌려준다(테스트로 고정)
- 실측(PC, 2021 일자리행정통계 부채 PDF, 자바 없이 pymupdf): `ocr=False, vision=gemini`면 p.3 `vision: [3]쪽 다시 읽음 → [3]쪽 교체`,
  점수 0.983 → 1.000. 하네스 경로(`discover.py --one`)는 OCR이 먼저 p.3를 고쳐 비전 호출 없이 1.00

### OCR·비전 경로 점검 (12-22)

모의 엔진·만든 PDF·이미 받아 둔 실문서로만 점검했다(Gemini·OCR 실호출 없음). 고친 것마다 `tests/test_repair_safety.py`·`tests/test_self_improve.py`에 재현 테스트가 있다.

- **빈 결과가 글을 지우던 것**: 다음 엔진이 그 쪽에서 아무것도 못 읽으면 "문제 없음"으로 보여 갈아 끼웠다(점수 1.00, 조각 0개).
  불변 조건: 글이 없는 후보는 고친 것이 아니다
- **깨진 글자 층을 기준으로 재던 것**: 글자 층이 30% 넘게 깨진 쪽은 OCR이 제대로 읽을수록 "누락"으로 버려졌다.
  깨진 글자는 기준에서 빼고 글자 수로만 본다. `wrong_script`는 그대로 둔다(진짜 한자 문서를 한국어 OCR로 바꿀 위험)
- **표가 평문이 되던 것**: 장래인구추계 PDF는 15쪽이 2~24%만 깨졌는데 OCR이 쪽을 통째로 바꾸면 표 11개가 0개가 된다(이상적인 OCR을 흉내 내 확인).
  표가 있고 깨진 글자가 30% 미만이면 OCR에 넘기지 않는다
- **한 쪽 실패로 앞 쪽까지 버리던 것**: 읽은 쪽은 살리고 실패는 `엔진: 실패 (...) — n쪽`으로 남긴다. 2번 실패하면 그만둔다
- **잘린 비전 답**(MAX_TOKENS·length)은 예외로 올린다. 스캔 쪽은 견줄 원문이 없어 잘린 글도 통과했다
- 하네스: 출처 0건·받기 실패를 `findings.md`에 적고, 하나도 처리 못 하면 실패로 끝낸다. 받기 실패 URL은 3번까지 다시 고른다.
  `empty`는 한글이 아니라 한글+영문 글자 수로 본다(12-21 영문 보도자료 오판)

### 그림으로 된 파워포인트 (12-25)

행정안전부 안내 슬라이드 13장이 모두 그림 한 장뿐인데 점수 1.00, 조각 0개로 끝났다. 재현 테스트는 `tests/test_pptx_pictures.py`.

- **가짜 통과**: 그림 자리표시의 이름("Picture 1")을 읽은 글로 셌다. 불변 조건: 자리표시 이름은 글이 아니다(`Block.content`).
  발표자 노트도 화면에 없는 글이라, 노트가 길어도 그림만 있는 장은 `scan_page`다
- **읽을 엔진이 없던 것**: OCR·비전을 PPTX에도 끼운다. 슬라이드를 그려 주는 엔진이 없어 장에 든 그림을 꺼내 읽고 그 자리에 넣는다.
  불변 조건: 제목·글상자·표·노트는 그대로 남는다. 이 문서는 OCR만으로 13장 모두 읽었다(비전 호출 없음)
- 개체 틀에 넣은 그림은 블록조차 안 만들어지던 것도 함께 고쳤다
- **남은 일**: `layout_lines`는 1단·2단만 구분해, 3단 카드나 계단 모양 배치는 옆 칸 글이 섞인다.
  같은 문서 10쪽은 원본이 "4점 = 5만원"인데 "4점 7만원"으로 읽힌다. 검수는 이런 순서 오류를 못 잡는다

### OCR 읽는 순서·표 경고·자가개선 루프 점검 (12-30)

- **layout_lines 읽는 순서**: 12-25에 남긴 "3단 카드·계단 배치에서 옆 칸 글이 섞인다"를 고쳤다.
  - 기존: 화면 반을 기준으로 2단만 나눴고, 가운데 짧은 상자가 좌우 목록에 둘 다 세어져 `spanning`이 음수로 떨어졌다.
  - 수정: 상자 사이 x 틈으로 단을 나누고(단마다 3개 이상 쌓인 글), 여러 단을 가로지르는 제목·각주는 y 띠로 떼어 제자리에 끼우며,
    남은 영역은 가장 넓은 빈 줄 하나로 나눈 뒤 y로 줄을 묶는다 (`src/korag/parsers/ocr.py`).
  - 실문서(`행정안전부_2026년_적극행정_마일리지_제도_안내.pptx`) 2·4·7·8·9·10·11·13쪽의 RapidOCR 상자 좌표로 회귀 테스트
    `tests/test_ocr_layout.py` 12개를 넣었다. 10쪽은 `1점→1만원`, …, `5점→7만원`으로 붙어 읽힌다
- **table_sparse 거짓 양성**: 병합이 많은 통계표의 빈 칸 비율은 syhwp `Table.grid()`가 병합에 덮인 자리를 빈 칸으로 내놓아 부풀려진 값이었다.
  (2025년 신혼부부통계 hwp: 병합 413곳짜리 표가 실제 빈 칸 11%인데 69%로 잡힘). `parsers/hwp.py`가 `Table.cells`의 `row_span`·`col_span`으로 병합 칸을 채우고,
  `parsers/office.py`의 pptx 표도 python-pptx의 `is_merge_origin`·`span_height`·`span_width`로 채운다(엑셀과 같은 규칙).
  - 실문서 재처리(6개 hwp·hwpx): table_sparse 27건 → 2건(도형 표 t102 1건·격자 배치 상자 1건, 둘 다 실제로 빈 칸). 국민권익위 pptx 4x33 표의 table_sparse도 사라짐
  - 진짜 빈 표는 그대로 경고한다(테스트 `tests/test_units.py` 3개)
- **자가개선 루프**: `discover.py` 파일 상한을 30MB → 60MB로 올렸다(40~49MB 파워포인트가 빠지던 것; 처리 시간은 300초 제한이 끊는다).
  `sources.json`에 워드 직링크 3개(동아대 대학원 국문 학위논문 양식, 고려대 KNOM Review 게재최종·투고 양식)를 넣었다 —
  HTTP 200, python-docx로 열림, 한글 각 343·1530·673자 확인. 루프 프롬프트에 워드 후보 우선과 `layout_lines` 회귀 테스트 안내를 넣었다

### 자바·AGPL 없는 PDF 글자 fallback (12-30)

- 기업·제한 환경(자바 없음, AGPL `pymupdf4llm` 못 씀)을 위해 `PypdfiumParser`(이름 `pypdfium2`, 이미 `korag[pdf]`에 들어 있는 pypdfium2, Apache-2.0/BSD-3-Clause)를 추가했다.
  PDF 순서는 `opendataloader → pymupdf → pypdfium2 → ocr → vision` — 기존 동작은 그대로 두고, 앞 엔진이 없을 때 글자 PDF를 평문으로 읽는다(표는 평문, 표 구조는 opendataloader의 몫).
  글자 없는 스캔 쪽은 검수(`scan_page`)에 걸려 전과 같이 `ocr` → `vision`이 맡는다. 재현 테스트는 `tests/test_pypdfium_parser.py`

### PDF의 빈 쪽 (2027-01-02)

- 통계청 보도자료 PDF 두 개의 인쇄용 백지(p.2·6, p.4)를 검수가 `empty`로 걸어, 모든 엔진과 OCR·비전이 백지를 다시 읽고도 경고가 남았다.
  `pdfutil.blank_pages`가 원본에서 빈 쪽을 확인해 검수에 넘기고, 로그에 `원본이 빈 쪽: [..]`으로 남긴다. 테스트는 `tests/test_blank_pages.py`
- 불변 조건: 무엇이라도 그려진 쪽을 못 읽었으면 반드시 걸린다. pdfium은 압축이 깨진 쪽도 오류 없이 개체 0개로 내놓으므로,
  개체·주석이 0개이고 **내용 스트림이 온전히 풀리며 그리는 명령이 없을 때만** 빈 쪽이다. 모르는 모양이면 예전처럼 경고한다
- 문서 전체가 빈 쪽이면 조각이 0개라 그대로 경고한다

## 11. 참고 링크

- OpenDataLoader PDF: https://github.com/opendataloader-project/opendataloader-pdf
- syhwp: https://pypi.org/project/syhwp/
- Docling LangChain 연동: https://docs.langchain.com/oss/python/integrations/document_loaders/docling
- Upstage 로더: https://docs.langchain.com/oss/python/integrations/document_loaders/upstage
- 한컴 블로그 (HWP·HWPX 파싱과 RAG): https://blog.hancom.com/en/?p=1215
- 평가 세트: https://huggingface.co/datasets/allganize/RAG-Evaluation-Dataset-KO
- 공공누리 유형 안내: https://www.mcst.go.kr/kor/s_open/kogl/koglType.jsp
