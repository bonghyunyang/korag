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
- 스캔 문서 분석 (떨어진 쪽만 다시 읽음 — 무료 로컬 OCR 먼저, 남은 쪽만 비전. 비전으로 92쪽 중 1쪽만 보낸 실측)

**쓰지 마세요**:

- 영어 PDF만 다루면 → docling·LlamaParse가 더 큼
- 일회성 작업이면 → 그냥 ChatGPT에 붙여넣기
- 내장 검색기로 운영까지 → 데모용임

## 설치와 사용

```bash
pip install "korag[all]"   # PDF(OpenDataLoader + pypdfium2)·HWP·Office·한국어 형태소 — AGPL 없음
pip install "korag[ocr]"   # 선택: 스캔 쪽을 읽는 무료 로컬 한국어 OCR (torch 없음)
pip install "korag[pymupdf]"  # 선택: PyMuPDF4LLM (유일한 AGPL-3.0, all에는 안 들어감)
korag doctor               # 엔진·OCR 준비 상태 확인 (PDF 기본 엔진은 자바 11+ 필요)
```

`korag[all]`의 의존성은 Apache-2.0 / MIT / BSD가 중심이고 MPL-2.0(`certifi`·`meteorjson`)이 일부 섞여 있습니다. AGPL-3.0인 PyMuPDF4LLM은 `korag[pymupdf]`로 따로 설치할 때만 들어옵니다. `korag[ocr]`은 여기에 더해 `opencv-python-headless`(FFmpeg LGPL 고지 동봉)·`shapely`(GEOS LGPL-2.1 동봉)·`tqdm`(MPL-2.0 AND MIT)을 끌어옵니다 — 설치된 배포본에서 확인한 패키지별 표는 [`docs/ocr-licenses.md`](docs/ocr-licenses.md)에 있습니다.

```python
from korag import ingest

result = ingest("사업계획서.hwpx")
print(result.report.summary())          # 검수 결과
for chunk in result.chunks: ...          # RAG에 넣을 조각

# 스캔본·차트가 있으면 (LangChain 채팅 모델 아무거나)
result = ingest("스캔공문.pdf", vision=chat_model)                      # 떨어진 쪽만 재독
result = ingest("보고서.pdf", vision=chat_model, describe_images=True)  # 차트 속 숫자까지
```

`describe_images`는 글 검수는 통과했지만 그림이 있는 쪽에만 비전 설명을 붙이고, 고치기 단계에서 비전이 이미 다시 읽은 쪽은 두 번 부르지 않습니다. 실문서 OCR·비전 검증에서는 기본으로 켭니다.

### 모델 없이 스캔 쪽 읽기: 로컬 OCR (`korag[ocr]`)

```python
result = ingest("보도자료.pdf")                 # 기본 ocr="auto": 설치된 OCR이 있으면 씀
result = ingest("보도자료.pdf", ocr="rapidocr")  # 이름으로 (없으면 오류)
result = ingest("보도자료.pdf", ocr=False)       # 끄기
```

- 검수에 걸린 쪽(그림만 있는 쪽·깨진 글자·누락 등)만 그림으로 떠서 OCR로 읽습니다. 통과한 쪽은 건드리지 않고,
  표 칸만 어긋난 쪽과 표가 있으면서 글자 몇 개만 깨진 쪽은 OCR에 넘기지 않습니다(표가 평문으로 납작해지므로).
  경고는 남고, `vision=`을 주면 비전이 맡습니다.
- 실문서로 확인한 것은 **그림만 있는 쪽**입니다(아래 표). 깨진 글자 쪽 복구는 글자 층이 사설 영역으로 풀리는 PDF(화면은 한글 스캔 그림)를 만들어 실제 RapidOCR로 확인했고(`tests/test_broken_chars_ocr.py`), 실제 깨진 글꼴 스캔 문서로는 아직 확인하지 못했습니다.
- 로그에 어떤 OCR이 몇 쪽을 고쳤는지 남습니다: `OCR(rapidocr): 1쪽 읽어 1쪽 고침`
- OCR 상자는 상자 사이 틈으로 쪽을 나눠 읽습니다 — 2~3단 카드·계단 배치와 여러 단을 가로지르는 제목·각주를 제자리에 둡니다. 행정안전부 실제 PPTX의 RapidOCR 상자 좌표로 회귀 테스트 12개(`tests/test_ocr_layout.py`)
- OCR 패키지가 없으면 예전과 똑같이 `scan_page` 경고만 남습니다.
- 한국어 인식 모델(약 13MB)은 처음 읽을 때 rapidocr가 내려받습니다. 폐쇄망에 들고 가기 전에 인터넷 되는 곳에서 한 번 돌려 두세요.

실측 (정부 보도자료 PDF 2개, 그림 한 장짜리 쪽이 하나씩):

| 문서 | OCR 끔 | `ocr="auto"` |
|---|---|---|
| 2026년 10월 산업활동동향 | 0.989 · p.5 `scan_page` · 한글 15,872자 | **1.00** · 문제 없음 · 15,973자 |
| 2021년 일자리행정통계 임금근로자 부채 | 0.983 · p.3 `scan_page` · 14,646자 | **1.00** · 문제 없음 · 14,844자 |

**OCR 갈아 끼우기** — `name`·`available()`·`read(png) -> str`만 있으면 되고, 함수 하나도 됩니다:

```python
from korag import ingest, register_ocr

def my_ocr(png: bytes) -> str:          # 예: 사내 OCR 서버 호출
    return requests.post(OCR_URL, data=png).text

ingest("스캔.pdf", ocr=my_ocr)            # 한 번만
register_ocr(my_ocr, name="inhouse")     # 등록하면 ocr="inhouse", ocr="auto"로도 고름
```

**순서 정책** (PDF에서 검수에 걸린 쪽): `opendataloader → pymupdf → pypdfium2 → ocr(무료·로컬) → vision(유료 모델, 마지막)`

- `pypdfium2`(Apache-2.0 / BSD-3-Clause, 이미 `korag[pdf]`에 포함)는 자바 없이, AGPL(PyMuPDF4LLM) 없이 글자 PDF를 평문으로 읽습니다(표는 칸 구분 없는 평문). 스캔 쪽은 아무것도 못 읽어 그대로 `ocr → vision`으로 넘어갑니다.
- OCR이 먼저 고치고 남은 쪽만 비전이 맡습니다(비용 절감). OCR이 설치돼 있지 않으면 `vision=`만 줘도 예전과 똑같습니다.
  OCR이 설치돼 있는데 스캔 쪽을 비전 모델로 읽히고 싶으면(차트·배치는 비전이 낫다) OCR을 끕니다: `ingest(경로, vision=모델, ocr=False)`
- `engines=[...]`를 직접 주면 그 목록만 씁니다(ocr·vision을 덧붙이지 않음). OCR을 넣으려면 `korag.parsers.OcrParser(엔진)`을 목록에 넣습니다.
- 명령줄: `korag parse 문서.pdf --ocr none` (기본 `auto`)

LangChain에서는 `KoragLoader("문서.hwpx").load()`로 바로.
폴더 통째로는 `ingest_many("폴더/")` — 한 파일 실패가 전체를 안 멈추고,
실패·경고·건너뜀이 `summary()`에 전부 남습니다 (조용한 누락 0 원칙의 대량판).

## 실측 숫자 (2026-12)

2026-12-11 수동 검증 — 실제 공공·기업 문서 21개(PDF 8 + HWP계열 13), allganize 실질문 26개:

| 측정 | 수치 |
|---|---|
| 문구 재현율 / 표 같은 행 정확도 | 100% / 100% |
| 검색 정답 쪽 recall@5 | **100%** (비전+그림설명+임베딩 하이브리드) / 96.2% (비전) / 92.3% (로컬만) |
| HWP5·HWPX·HWPML 파싱 | 13/13 |
| 검수 오탐 | 0건 |

2026-12-31 CI 고정 코퍼스 최신 실행:

| 실행 | 코퍼스 | recall@1 | recall@3 | recall@5 |
|---|---|---|---|---|
| 주간 기준선, 로컬 전용 — run 52891818250 | 문서 6개 / 조각 168개, 질문 25개 | 22/25 (88.0%) | 24/25 (96.0%) | 24/25 (96.0%) |
| 수동 `with_ocr_vision`, OCR+Gemini 비전+그림 설명 — run 52784403707 | 문서 8개 / 조각 250개, 질문 32개 | 27/32 (84.4%) | 30/32 (93.8%) | 31/32 (96.9%) |
| PR #7 브랜치 수동 실행, 로컬 전용 — run 52794361291 | 문서 8개 / 조각 266개, 질문 36개 | 30/36 (83.3%) | 35/36 (97.2%) | 35/36 (97.2%) |

- 파싱 예외는 세 실행 모두 0건. OCR·비전 실행은 문서 8개 모두 검수 점수 1.00 통과, 놓친 질문 1개는 MezzoMedia p.11 차트.
- OCR·비전이 없으면 그림만 있는 PDF 2개(`Kafm015-11-15.pdf`, `kr-im-new-luxury-business-trends-20220520.pdf`)는 조각이 0개라 질문에서 뺍니다(검색 miss로 세지 않음). 주간 기준선은 manifest URL 11개 중 8개만 받아졌습니다(2곳은 GitHub 러너에 차단 페이지, 1개는 배포 종료 — `tests/realdocs/manifest.json` note). PR #7 실행은 10개를 받아 질문 수가 달라집니다.
- 선택 단계인 Gemini 임베딩 하이브리드는 `continue-on-error`이고, run 52891818250에서는 HTTP 429로 멈춰 위 수치는 BM25만입니다.

질문은 최신 실행 기준 25~36개로 적은 표본 맞습니다 — 공개 QA셋(allganize)과 실제로 받아지는 문서의 교집합이고,
재현 하네스와 문서 URL 목록이 `tests/realdocs/`에 있어 누구나 같은 숫자를 다시 낼 수
있습니다. 평가 확대가 로드맵 1번입니다.

그리고 일회성 측정이 아닙니다 — **CI가 매주 문서를 새로 내려받아 다시 재고**
(`realdocs.yml`), 파싱 예외·질문 20개 미만·로컬 전용 recall@5 90% 미달이면 배지가 빨간불이 켜집니다.
예약 실행은 로컬 전용 기준선이고, Actions 수동 실행에서 `with_ocr_vision`을 체크하면 같은 코퍼스·게이트를
Java 21 + OpenDataLoader + `korag[ocr]` + Gemini 비전(`vision=`, `describe_images=True`; `GOOGLE_API_KEY`가 없으면 OCR만)으로 다시 잽니다.

여기에 더해 **매일 자가개선 루프**(`self-improve.yml`)가 처음 보는 문서를 새로 골라 처리합니다
(정책브리핑·통계청 보도자료의 PDF·HWP·HWPX·XLSX·XLS + `tests/realdocs/sources.json`).
깨지는 곳이 나오면 Claude가 코드를 고치고 재현 테스트를 넣고, 전체 테스트·그날 고칠 거리 재처리·위 고정 게이트를
모두 통과할 때만 main에 커밋됩니다. 못 넘으면 PR로 남습니다. 처리한 문서는 `tests/realdocs/discovered.jsonl`에 쌓입니다.

루프 러너는 로컬 한국어 OCR(`korag[ocr]`, `ocr="auto"`)과 Gemini 비전(`vision=`, 저장소 시크릿 `GOOGLE_API_KEY`가 있을 때)을
켜고 처리·검증합니다. OCR이 검수에 걸린 쪽을 먼저 읽고 남은 쪽만 비전이 읽으며, 루프 안의 고정 실문서 게이트도 같은 방식으로 돕니다.
고칠 거리마다 `ocr`·`vision`·그래프 `log`가 남아서, OCR·비전을 켜고도 남은 `scan_page`는 고칠 거리로 다룹니다
(로그에 비전 API 오류가 찍혔으면 코드를 고치지 않고 일시 오류로 보고). 주간 고정 코퍼스 측정은 기준선으로 로컬 전용(`--no-vision`) 그대로이고, OCR·비전 경로는 위 수동 `with_ocr_vision` 잡이 잽니다.

**날짜별 실행 기록**(처리 문서 수·상태·문제·고친 것·새 출처·테스트 수)은 이 README에 매번 적지 않고 자동으로 만들어지는
한 페이지에 쌓입니다: **[docs/self-improve-log.md](https://github.com/bonghyunyang/korag/blob/main/docs/self-improve-log.md)**

지금까지 루프가 고친 것(git 이력의 루프 보고 기준): 파워포인트 표 칸 안 줄바꿈(`\v`)에서 표가 깨지던 것,
한컴 전용 기호의 UTF-16 반쪽 두 개 때문에 HWP 처리가 죽던 것, PDF의 한컴 수식 글꼴(`HyhwpEQ`) 글자가 깨진 글자로
나오던 것, 그리고 루프 보고를 보고 사람이 고친 `URLError`로 감싸인 인증서 오류 재시도. 루프는 매일 출처도 넓힙니다
(공공기관·학회의 DOCX·PPTX·XLSX 직링크를 `tests/realdocs/sources.json`에 추가). 스캔 쪽 경고가 "고칠 거리"가 아니라
"환경 한계"로 따로 집계되는 것은 OCR도 비전도 없는 환경일 때뿐입니다.

## 한계 (정직하게)

- 검수는 규칙 기반 — 아는 실패 유형만 잡음. 쓰면서 규칙이 늘어나는 구조
- HWP·PPTX 병합 셀은 병합이 덮은 칸마다 값을 채워 넣습니다(엑셀과 같은 규칙, 마크다운 표에는 칸 병합이 없으므로). 덕분에 병합이 많은 표의 `table_sparse` 거짓 경고는 사라졌지만 진짜 병합 표가 아니라 채운 격자입니다 (병합셀 1,343개 문서 교차 커버리지 95.3% 실측)
- 스캔 쪽은 로컬 OCR(`korag[ocr]`)로 읽히지만 작은 모바일 모델이라 한계가 있음 — 저화질 2단 스캔은 검색에 쓸 만큼
  안 나왔고(이전 실측), 복잡한 인포그래픽은 읽는 순서가 거칠고 색 바탕의 흰 제목을 놓치기도 함. 다단·카드·계단 배치는
  상자 틈으로 단을 나눠 읽도록 고쳤고(실제 PPTX OCR 상자로 테스트), OCR 결과가 검수를 통과하면
  비전으로 넘어가지 않으므로, 이런 문서는 `vision=모델, ocr=False`
- HWP·DOCX·엑셀 안의 그림 내용은 안 읽음. OCR·비전은 PDF와, 글 없이 그림만 있는 PPTX 슬라이드에만 씀
- law.go.kr은 HWPX 저장보다 **.hwp 저장이 더 완전** (부칙·별표 — 원본 차이)
- v0.1, 유지보수자 1명. 대신 소스 ~50KB라 하루면 다 읽히고 Apache-2.0이라 포크 가능

## 라이선스

Apache-2.0

의존성 라이선스 점검표: [`docs/ocr-licenses.md`](docs/ocr-licenses.md)
