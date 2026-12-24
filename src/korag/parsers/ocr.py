"""OCR 엔진 규격과 등록부, 그리고 OCR을 PDF 엔진처럼 쓰게 해 주는 OcrParser.

OCR 엔진은 "쪽 그림(PNG 바이트)을 받아 글(str)을 돌려주는 것"이면 된다.

    ocr="auto"          설치된 OCR 엔진 중 첫 번째 (없으면 조용히 끔) — 기본값
    ocr="rapidocr"      이름으로 고르기 (등록돼 있지만 설치가 안 됐으면 오류)
    ocr=MyEngine()      name·available()·read(png)를 갖춘 객체
    ocr=my_fn           png 바이트 -> str 함수
    ocr=False / "none"  끄기

PDF에서 시도 순서는 opendataloader → pymupdf → ocr → vision, PPTX에서는 pptx → ocr → vision 이다.
OCR은 검수에 걸린 쪽만 그림으로 떠서(PPTX는 장에 든 그림을) 읽고, 그래도 남은 쪽만 비전 모델이 맡는다.
무거운 라이브러리(rapidocr 등)는 실제로 읽을 때 처음 불러온다 → `import korag`는 가볍다.
"""

from __future__ import annotations

import importlib.util
import io
import re
from typing import Any, Callable, Protocol, runtime_checkable

from .. import pdfutil
from ..quality import broken_ratio
from ..schema import Block, ParsedDoc, QualityReport
from .base import NoEngineError, read_pages
from .office import is_deck, picture_only_slides


@runtime_checkable
class OcrEngine(Protocol):
    """OCR 엔진 규격. 이 셋만 있으면 korag에 끼울 수 있다."""

    name: str

    def available(self) -> bool:
        """필요한 라이브러리가 깔려 있는가 (가볍게 확인만, 모델을 올리지 않는다)."""

    def read(self, png: bytes) -> str:
        """쪽 그림 한 장을 읽어 글로 돌려준다. 줄은 줄바꿈으로 나눈다."""


class FunctionOcr:
    """`png 바이트 -> str` 함수를 OCR 엔진으로 감싼다."""

    def __init__(self, fn: Callable[[bytes], str], name: str | None = None) -> None:
        self.fn = fn
        self.name = name or getattr(fn, "__name__", None) or "custom"
        if self.name == "<lambda>":
            self.name = "custom"

    def available(self) -> bool:
        return True

    def read(self, png: bytes) -> str:
        return self.fn(png)


def _installed(*modules: str) -> bool:
    try:
        return all(importlib.util.find_spec(m) is not None for m in modules)
    except (ImportError, ValueError):
        return False


class RapidOcrEngine:
    """RapidOCR (Apache-2.0) + onnxruntime, 한국어 인식 모델(PP-OCRv5 mobile).

    torch 없이 돈다. 모델 파일은 처음 읽을 때 rapidocr가 내려받는다(폐쇄망이면 미리 받아 둘 것).
    `params`로 rapidocr 설정을 덮어쓸 수 있다. 예: `RapidOcrEngine(params={"Global.text_score": 0.6})`
    """

    name = "rapidocr"

    def __init__(self, params: dict | None = None) -> None:
        self.params = params or {}
        self._engine = None

    def available(self) -> bool:
        return _installed("rapidocr", "onnxruntime")

    def _get(self):
        if self._engine is None:
            from rapidocr import EngineType, LangRec, ModelType, OCRVersion, RapidOCR

            base = {
                "Global.use_cls": False,  # 방향 분류를 켜면 가로 한글 줄을 뒤집어 읽는 일이 있었다(실측)
                "Global.log_level": "error",
                "Rec.engine_type": EngineType.ONNXRUNTIME,
                "Rec.lang_type": LangRec.KOREAN,
                "Rec.model_type": ModelType.MOBILE,
            }
            last: Exception | None = None
            for version in (OCRVersion.PPOCRV5, OCRVersion.PPOCRV4):  # 옛 rapidocr엔 v5 한국어 모델이 없다
                try:
                    self._engine = RapidOCR(params={**base, "Rec.ocr_version": version, **self.params})
                    break
                except Exception as e:  # 설정이 안 맞으면 다음 판으로
                    last = e
            if self._engine is None:
                raise RuntimeError(f"RapidOCR 준비 실패: {last}")
        return self._engine

    def read(self, png: bytes) -> str:
        import numpy as np
        from PIL import Image

        image = Image.open(io.BytesIO(png)).convert("RGB")
        result = self._get()(np.array(image))
        boxes, txts = getattr(result, "boxes", None), getattr(result, "txts", None)
        if boxes is None or txts is None or len(boxes) == 0:
            return ""
        items = []
        for box, text in zip(boxes, txts):
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            items.append((min(ys), min(xs), max(xs), max(ys) - min(ys), str(text)))
        return "\n\n".join(layout_lines(items, image.width))


def layout_lines(items: list[tuple], width: float) -> list[str]:
    """OCR 상자들을 읽는 순서의 줄로 묶는다. items = (위 y, 왼 x, 오른 x, 높이, 글).

    2단 조판이면(양쪽 반에 글이 충분하고 가운데를 가로지르는 글이 적으면) 왼쪽 단을 먼저 읽는다.
    """
    mid = width / 2
    left = [t for t in items if t[2] < mid * 1.05]
    right = [t for t in items if t[1] > mid * 0.95]
    spanning = len(items) - len(left) - len(right)
    if len(left) >= 3 and len(right) >= 3 and spanning <= len(items) * 0.2:
        return _sort_lines(left) + _sort_lines(right)
    return _sort_lines(items)


def _sort_lines(items: list[tuple]) -> list[str]:
    """y로 줄을 묶고 줄 안에서는 x 순서로 잇는다."""
    lines: list[list[tuple]] = []
    for it in sorted(items, key=lambda t: (t[0], t[1])):
        if lines and abs(lines[-1][0][0] - it[0]) < max(it[3], lines[-1][0][3]) * 0.6:
            lines[-1].append(it)
        else:
            lines.append([it])
    return [" ".join(t[4] for t in sorted(line, key=lambda t: t[1])) for line in lines]


# ── 등록부 ─────────────────────────────────────────────────────

_OCR: dict[str, OcrEngine] = {}
AUTO_ORDER: list[str] = []  # ocr="auto"일 때 시도하는 순서


def register_ocr(engine: Any, *, name: str | None = None, auto: bool = True, position: int | None = None) -> OcrEngine:
    """OCR 엔진을 등록한다. 함수(`png -> str`)를 주면 `name`으로 감싼다.

    auto=True면 `ocr="auto"` 후보에 넣는다 (position으로 순서 지정, 기본은 맨 뒤).
    """
    eng = _as_engine(engine, name)
    if name:
        eng.name = name
    _OCR[eng.name] = eng
    if eng.name in AUTO_ORDER:
        AUTO_ORDER.remove(eng.name)
    if auto:
        AUTO_ORDER.insert(len(AUTO_ORDER) if position is None else position, eng.name)
    return eng


def get_ocr(name: str) -> OcrEngine:
    if name not in _OCR:
        raise NoEngineError(f"등록되지 않은 OCR 엔진: {name} (등록된 것: {', '.join(sorted(_OCR)) or '없음'})")
    return _OCR[name]


def ocr_status() -> dict[str, bool]:
    return {name: _safe_available(e) for name, e in sorted(_OCR.items())}


def _safe_available(engine: Any) -> bool:
    try:
        return bool(engine.available())
    except Exception:
        return False


def _as_engine(spec: Any, name: str | None = None) -> OcrEngine:
    if callable(getattr(spec, "read", None)) and hasattr(spec, "available"):
        if not getattr(spec, "name", None):
            spec.name = name or type(spec).__name__
        return spec
    if callable(spec):
        return FunctionOcr(spec, name)
    raise TypeError(f"OCR 엔진으로 쓸 수 없는 값: {spec!r} (name·available()·read(png)를 갖추거나 png -> str 함수여야 함)")


_OFF = {"", "none", "off", "false", "no", "0"}


def resolve_ocr(spec: Any) -> OcrEngine | None:
    """`ocr=` 인자를 실제 엔진으로 바꾼다. 끄면 None.

    - None·False·"none"·"off" → None
    - "auto"·True → 설치된 첫 엔진, 하나도 없으면 None (조용히)
    - 이름 → 그 엔진. 등록 안 됐거나 설치 안 됐으면 오류 (조용히 넘어가지 않는다)
    - 엔진 객체·함수 → 그대로 (함수는 감싼다). 객체도 `available()`이 거짓이면 오류
    """
    if spec is None or spec is False:
        return None
    if spec is True:
        spec = "auto"
    if isinstance(spec, str):
        key = spec.strip().lower()
        if key in _OFF:
            return None
        if key == "auto":
            for n in AUTO_ORDER:
                if n in _OCR and _safe_available(_OCR[n]):
                    return _OCR[n]
            return None
        eng = get_ocr(spec.strip())
    else:
        eng = _as_engine(spec)
    if not _safe_available(eng):
        hint = ' — pip install "korag[ocr]"' if eng.name == "rapidocr" else ""
        raise NoEngineError(f"OCR 엔진 '{eng.name}'이 설치되어 있지 않습니다{hint}")
    return eng


# ── 파서로 끼우기 ───────────────────────────────────────────────

# OCR이 맡는 문제: 글자를 아예 못 읽었거나 깨진 쪽. 표 모양만 어긋난 쪽(table_ragged)은
# 글을 잘 읽은 쪽이라 OCR로 바꾸면 표가 평문으로 납작해진다 → 맡지 않는다.
OCR_FIXES = frozenset({"scan_page", "empty", "low_coverage", "broken_chars", "jamo_split", "mojibake", "wrong_script"})
MOSTLY_BROKEN = 0.3  # 깨진 글자가 이만큼이면 표도 못 쓰는 것으로 보고 OCR에 넘긴다


class OcrParser:
    """OCR 엔진을 파서 규격(Parser)으로 감싼다. PDF는 쪽을 그림으로 떠서, PPTX는 장에 든 그림을 OCR에 넘긴다."""

    suffixes = (".pdf", ".pptx")

    def __init__(self, engine: Any, scale: float = 2.0) -> None:
        self.engine = _as_engine(engine)
        self.scale = scale
        self.name = f"ocr:{self.engine.name}"

    def available(self) -> bool:
        return _safe_available(self.engine) and pdfutil.available()

    def targets(self, doc: ParsedDoc, report: QualityReport) -> set[int | None]:
        """검수에 걸린 쪽 중 OCR이 맡을 쪽. repair는 이 쪽만 넘긴다.

        표가 있는 쪽이 글자 몇 개(수식·글머리 기호)만 깨졌으면 맡지 않는다. OCR 결과는 평문이라
        깨진 몇 글자를 고치려다 멀쩡한 표를 잃는다(실문서: 통계청 장래인구추계). 경고는 남고, 비전이 있으면 비전이 맡는다.
        """
        if is_deck(doc):
            return picture_only_slides(report)
        codes: dict[int | None, set[str]] = {}
        for i in report.issues:
            if i.severe:
                codes.setdefault(i.page, set()).add(i.code)
        out = set()
        for page, found in codes.items():
            blocks = doc.page_blocks(page)
            keeps_table = (any(b.kind == "table" for b in blocks) and found & OCR_FIXES == {"broken_chars"}
                           and broken_ratio("\n".join(b.text for b in blocks)) < MOSTLY_BROKEN)
            if found & OCR_FIXES and not keeps_table:
                out.add(page)
        return out

    def parse(self, path: str, pages: set[int] | None = None) -> ParsedDoc:
        def to_blocks(text: str, page: int) -> list[Block]:
            # OCR 글은 마크다운이 아니다. 줄 앞 기호(#, |, -)가 제목·표로 오해되지 않게 글 블록으로만 만든다
            return [Block("text", para.strip(), page=page) for para in re.split(r"\n\s*\n", text) if para.strip()]

        blocks, errors = read_pages(path, pages, self.scale, self.engine.read, to_blocks)
        return ParsedDoc(source=str(path), engine=self.name, blocks=blocks,
                         meta={"ocr": self.engine.name, "page_errors": errors})


register_ocr(RapidOcrEngine())

__all__ = [
    "OcrEngine", "FunctionOcr", "RapidOcrEngine", "OcrParser", "OCR_FIXES", "AUTO_ORDER",
    "register_ocr", "get_ocr", "ocr_status", "resolve_ocr", "layout_lines",
]
