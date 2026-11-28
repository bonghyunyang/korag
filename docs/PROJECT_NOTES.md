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
| 2 엔진 | PDF 3종, HWP·HWPX, DOCX, PPTX, MD | `parsers/` |
| 3 검수·재시도 | 됨 (6가지 규칙) | `quality.py`, `graph.py` |
| 4 표·그림 | 표 요약만 됨. 그림은 PDF 쪽 전체를 비전으로 읽을 때만 | `enrich.py` |
| 5 청킹 | 됨 | `chunking.py` |
| 6 검색 | 시험용 수준 | `retrieval.py` |
| 7 평가 | 도구만 있음. 문서·정답표는 없음 | `evalset.py` |
| 기타 | LangChain 로더, 명령줄 도구 | `integrations.py`, `cli.py` |

개발 중 실제로 본 일: 2쪽짜리 샘플 PDF에서 기본 엔진이 본문 글자를 놓쳤고, 검수가 "원문 글자의 57%만 읽힘"으로 잡아 다음 엔진이 고쳤습니다. (글꼴이 파일에 들어 있지 않은 PDF였습니다.)

## 6. 알려진 한계

- HWP 표의 병합 셀은 엔진(syhwp)이 풀어 주지 않아 칸이 밀릴 수 있다. 지금 검수로는 못 잡는다
- HWP·DOCX·PPTX 안의 그림 내용은 읽지 않는다 (자리만 표시)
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

## 9. 참고 링크

- OpenDataLoader PDF: https://github.com/opendataloader-project/opendataloader-pdf
- syhwp: https://pypi.org/project/syhwp/
- Docling LangChain 연동: https://docs.langchain.com/oss/python/integrations/document_loaders/docling
- Upstage 로더: https://docs.langchain.com/oss/python/integrations/document_loaders/upstage
- 한컴 블로그 (HWP·HWPX 파싱과 RAG): https://blog.hancom.com/en/?p=1215
- 평가 세트: https://huggingface.co/datasets/allganize/RAG-Evaluation-Dataset-KO
- 공공누리 유형 안내: https://www.mcst.go.kr/kor/s_open/kogl/koglType.jsp
