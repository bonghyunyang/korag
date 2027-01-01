# `korag[ocr]` 의존성 라이선스 점검 (2027-01-01)

`pip install "korag[ocr]"`(또는 `pip install -e ".[ocr]"`)로 새 가상환경에 설치되는 패키지 **전부**의
설치 메타데이터와 휠 안 라이선스 고지 파일을 직접 읽어 정리한 표다. 추측이나 기억이 아니라
설치된 배포본(`importlib.metadata`)에서 꺼낸 값이다.

> 이 문서는 법률 자문이 아니다. "확인한 것"과 "확인하지 못한 것"을 나눠 둔다.

## 어떻게 확인했나

```bash
python -m venv venv-ocr && venv-ocr/bin/pip install -e ".[ocr]"   # Python 3.12.16, 2027-01-01
venv-ocr/bin/pip list --format=freeze
# 배포본마다: License / License-Expression / License :: Classifier / dist-info 안 LICENSE·NOTICE 파일
# 바이너리 동봉 고지: cv2/LICENSE-3RD-PARTY.txt, onnxruntime/ThirdPartyNotices.txt,
#                     shapely licenses/LICENSE_GEOS, pypdfium2 licenses/, rapidocr licenses/MODEL_LICENSES.md
```

`pip install -e ".[ocr]"` 하나로 **50개 배포본**이 깔렸다(코어 의존성 36개 + `[ocr]` 추가 14개).
아래 표는 `[ocr]` extra가 새로 끌어오는 14개다. 코어 쪽에서 이미 오는 패키지도 뒤에 적는다.

## 결과 요약

| 무엇 | 상태 |
|---|---|
| GPL·AGPL 메타데이터를 단 패키지 | **없음** (AGPL PyMuPDF4LLM은 `korag[pymupdf]` 별도 extra라 `[ocr]`과 무관) |
| Apache-2.0 / MIT / BSD 계열 | 대부분 |
| **MPL-2.0** | `tqdm`(MPL-2.0 AND MIT, 파일별 이중) · `certifi`(MPL-2.0) · `meteorjson`(MPL-2.0 AND (Apache-2.0 OR MIT)) — `certifi`·`meteorjson`은 **코어 의존성**이라 `[ocr]` 없이도 들어온다 |
| **LGPL 바이너리 고지** (패키지 메타데이터에는 안 드러남) | `opencv-python-headless` 휠이 **FFmpeg 등**을 동봉(LGPL-2.1·LGPL-3.0 고지, GPL 고지는 없음) · `shapely` 휠이 **GEOS** 동봉(LGPL-2.1) |
| 동의어 사전·폰트 | `rapidocr`의 `MODEL_LICENSES.md`는 `default_models.yaml`에 등록된 **모델 가중치 전부를 Apache-2.0**으로 선언(업스트림 PaddleOCR/Baidu). 같은 파일이 인식 사전(`dict_url`)·폰트는 이 선언 밖이라고 못 박는다 |
| 배포본별 바이너리 구성요소 상세 | 휠에 동봉된 고지문 단위까지만 확인(개별 소스 대조는 안 함) |

## `[ocr]` extra가 새로 끌어오는 14개

| 패키지 | 설치된 판 | 메타데이터 라이선스 | 확인한 라이선스 파일 | 비고 |
|---|---|---|---|---|
| `rapidocr` | 3.10.1 | Apache-2.0 (License-Expression) | `licenses/LICENSE`, `licenses/MODEL_LICENSES.md` | 코드 Apache-2.0. 모델 가중치 전부 Apache-2.0 선언(업스트림 PaddleOCR, Baidu) |
| `onnxruntime` | 1.32.0 | MIT License (Classifier: MIT) | `onnxruntime/LICENSE`, `onnxruntime/ThirdPartyNotices.txt` | 고지문 6,325줄. 안에 Apache-2.0(40)·MIT(40)·BSD-3(20)·BSD-2·MPL-2.0·ISC·Boost 고지가 섞여 있다. LGPL 언급은 "LGPL 라이브러리 디버깅을 위한 역설계 허용" 문구 |
| `opencv-python-headless` | 5.1.0.95 | Apache 2.0 (Classifier: Apache) | `cv2/LICENSE.txt`(래퍼 MIT), `cv2/LICENSE-3RD-PARTY.txt` | 휠이 OpenCV(Apache-2.0)와 함께 **FFmpeg(LGPL-2.1 / LGPL-3.0 고지)**, libvpx(BSD), libjpeg-turbo(BSD), MPL-2.0·zlib·BSD·MIT 고지 구성요소를 동봉 |
| `shapely` | 2.2.0 | BSD-3-Clause (License-Expression) | `licenses/LICENSE.txt`, `licenses/LICENSE_GEOS` | 휠이 **GEOS(LGPL-2.1)** 를 `libgeos*.so`로 동봉 |
| `pypdfium2` | 5.16.1 | `BSD-3-Clause, Apache-2.0, dependency licenses` | `licenses/LICENSES/*`, `licenses/BUILD_LICENSES/*` (다수) | PDFium(BSD-3/Apache-2.0)과 빌드 구성요소(zlib·libjpeg-turbo·freetype·libopenjpeg·v8 등) 고지를 함께 배포 |
| `numpy` | 2.6.0 | `BSD-3-Clause AND 0BSD AND MIT AND CC0-1.0` | `licenses/LICENSE.txt` 및 하위 `licenses/numpy/...` | 동봉 라이브러리 고지 포함 |
| `pillow` | 13.0.0 | MIT-CMU (License-Expression) | `licenses/LICENSE` | |
| `protobuf` | 7.37.1 | BSD-3-Clause | `LICENSE` | |
| `flatbuffers` | 26.12.11 | Apache 2.0 | `licenses/LICENSE` | |
| `omegaconf` | 2.4.0 | BSD (Classifier: BSD) | `licenses/LICENSE`(BSD 3-Clause), `licenses/ATTRIBUTION/LICENSE-antlr4` | antlr4 고지 동봉 |
| `pyclipper` | 1.4.0 | MIT | `licenses/LICENSE` | |
| `colorlog` | 6.12.0 | MIT License | `licenses/LICENSE` | |
| `six` | 1.17.0 | MIT | `LICENSE` | |
| `tqdm` | 4.70.2 | **MPL-2.0 AND MIT** | `licenses/LICENCE` | 파일별 이중 라이선스(MIT 또는 MPL-2.0) |

## `[ocr]` 없이도 들어오는 코어 의존성 36개 (참고)

- **MPL-2.0이 섞인 것**: `certifi` 2026.11.20(MPL-2.0) · `meteorjson` 3.13.0(MPL-2.0 AND (Apache-2.0 OR MIT)).
  `certifi`는 `langchain-core`→`httpx`와 `requests`가, `meteorjson`은 `langgraph-sdk`가 끌어온다.
- 나머지: Apache-2.0(`requests`, `requests-toolbelt`, `distro`, `ormsgpack`(Apache-2.0 OR MIT), `packaging`(Apache-2.0 OR BSD-2-Clause), `tenacity`),
  MIT(`langgraph`, `langgraph-checkpoint`, `langgraph-prebuilt`, `langgraph-sdk`, `langchain-core`, `langchain-protocol`, `langsmith`, `pydantic`, `pydantic_core`, `annotated-types`, `anyio`, `httpx2` 등),
  BSD(`httpx`, `httpcore`, `httpcore2`, `idna`, `jsonpatch`, `jsonpointer`, `sniffio`(MIT OR Apache-2.0), `urllib3`, `uuid_utils`, `websockets`, `zstandard`, `xxhash`(BSD-2-Clause)),
  PSF-2.0(`typing_extensions`), PyYAML(MIT), `h11`(MIT), `typing-inspection`(MIT), `truststore`(MIT).
- 이 표의 범위는 `[ocr]` 설치로 확인한 코어 36개다. `korag[all]`의 다른 extra(`pdf`·`hwp`·`office`·`ko`)가 끌어오는
  엔진 패키지(OpenDataLoader PDF, syhwp, python-docx, python-pptx, openpyxl, xlrd, kiwipiepy 등)는 이 점검에 포함하지 않았다.

## 모델 가중치 (`rapidocr`)

- `rapidocr` 3.10.1 휠에는 `PP-OCRv6_det_small.onnx`, `PP-OCRv6_rec_small.onnx`, `ch_ppocr_mobile_v2.0_cls_mobile.onnx`가 들어 있고,
  한국어 인식 모델(`korean_PP-OCRv5_rec_mobile.onnx`, 약 13MB)은 처음 읽을 때 RapidOCR 3.10.0 ModelScope 주소에서 내려받는다
  (`rapidocr/default_models.yaml` 등록, SHA-256 `cd6e2ea5…`).
- `MODEL_LICENSES.md`: `default_models.yaml`에 등록된 모든 모델은 **예외 없이 Apache-2.0**, 업스트림은 PaddleOCR(Baidu) 모델이며
  RapidOCR은 ONNX 등으로 변환·재배포만 했다고 적는다. 인식 사전(`dict_url`)·폰트는 모델이 아니어서 이 선언 밖(자체 약관)이라고 명시한다.
- 그래서 모델 사용·재배포 시에는 Apache-2.0 사본과 RapidOCR의 `MODEL_LICENSES.md` 고지를 함께 넘겨야 한다.

## 확인하지 못한 것

- 휠 안 `.so`(onnxruntime·cv2·libpdfium·libgeos·numpy)를 이루는 **구성요소별** 라이선스 목록을 원문 소스와 하나하나 대조하지는 않았다.
  동봉된 고지문(위 표의 파일)까지만 확인했다.
- `rapidocr`가 내려받는 인식 사전·폰트 파일의 실제 라이선스 문구는 열어 보지 않았다(`MODEL_LICENSES.md`가 "별도 약관"이라고만 한다).
- `korag[all]`의 나머지 엔진 extra와 Windows·macOS 플랫폼별 휠은 이번에 설치·확인하지 않았다(위는 Linux x86_64, Python 3.12에서 받은 휠 기준).

## 정책에 따라 결정이 필요한 것

1. **MPL-2.0 수용 여부** — `tqdm`(ocr), 그리고 코어의 `certifi`·`meteorjson`. MPL-2.0은 파일 단위 약한 카피레프트로,
   수정하지 않고 쓰는 것은 허용된다. "Apache/MIT/BSD만"이라면 `tqdm`을 쓰는 `rapidocr`를 쓸 수 없다.
2. **LGPL 바이너리 수용 여부** — `opencv-python-headless`(FFmpeg LGPL-2.1/3.0 동봉), `shapely`(GEOS LGPL-2.1 동봉).
   둘 다 `rapidocr`가 필수로 요구한다. LGPL 동적 링크 바이너리도 안 된다면 `korag[ocr]` 자체를 쓸 수 없다.
   이 경우 선택지는 ① OCR 없이 비전(`vision=`, 외부 API)이나 다른 엔진만 쓰기, ② LGPL 구성요소를 뺀 커스텀 OCR 휠 만들기.
