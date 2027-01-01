"""OCR 엔진 규격과 등록부, 그리고 OCR을 PDF 엔진처럼 쓰게 해 주는 OcrParser.

OCR 엔진은 "쪽 그림(PNG 바이트)을 받아 글(str)을 돌려주는 것"이면 된다.

    ocr="auto"          설치된 OCR 엔진 중 첫 번째 (없으면 조용히 끔) — 기본값
    ocr="rapidocr"      이름으로 고르기 (등록돼 있지만 설치가 안 됐으면 오류)
    ocr=MyEngine()      name·available()·read(png)를 갖춘 객체
    ocr=my_fn           png 바이트 -> str 함수
    ocr=False / "none"  끄기

PDF에서 시도 순서는 opendataloader → pymupdf → pypdfium2 → ocr → vision, PPTX에서는 pptx → ocr → vision 이다.
OCR은 검수에 걸린 쪽만 그림으로 떠서(PPTX는 장에 든 그림을) 읽고, 그래도 남은 쪽만 비전 모델이 맡는다.
무거운 라이브러리(rapidocr 등)는 실제로 읽을 때 처음 불러온다 → `import korag`는 가볍다.
"""

from __future__ import annotations

import importlib.util
import io
import re
from typing import Any, Callable, NamedTuple, Protocol, runtime_checkable

from .. import pdfutil
from ..markdown import grid_to_markdown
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
        return _join_ocr_lines(layout_lines(items, image.width))


# 읽는 순서를 가르는 기준. 상자 높이(h)에 견준 비율과 상자 수다.
_GAP_X = 0.5  # 단 사이 틈이 글자 높이의 절반 이상이면 다른 단으로 본다
_GAP_Y = 0.25  # 줄 띠 사이 빈 줄이 글자 높이의 1/4 이상이면 다른 띠로 본다
_MIN_COLUMN_BOXES = 3  # 한 단이 여러 줄 쌓인 글로 보이려면 상자가 이만큼은 있어야 한다
_SPAN_WIDTH = 0.5  # 영역 너비의 절반을 넘고
_SPAN_MEDIAN_WIDTH = 1.8  # 보통 상자보다 1.8배는 넓어야 가로지르는 제목·각주 후보로 본다
_SPAN_OVERLAP = 0.1  # 후보가 단마다 너비의 10% 넘게 걸치면 그 단을 가로지른 것
_MAX_LINE_GAP = 0.15  # 한 줄을 잇다가 쪽 너비의 15% 넘게 비면 다른 줄로 본다

# 표 되살리기 기준. 상자 높이(h)에 견준 비율과 글자 수다.
_TBL_MIN_ROWS = 3  # 머리행을 포함해 이만큼의 행이 모여야 표로 본다
_TBL_ALIGN = 0.6  # 같은 열의 왼쪽(또는 오른쪽) 끝이 글자 높이의 이 비율 안에서 맞아야 한다
_TBL_GUTTER = 0.5  # 열 사이의 틈이 글자 높이의 이 비율 이상이어야 다른 칸으로 본다
_TBL_CELL_MAX = 24  # 칸 하나 글자 수 상한 — 이보다 길면 문단 줄로 본다
_TBL_CELL_MEAN = 16.0  # 한 행 칸들의 평균 글자 수 상한
_TBL_PROSE_ENDS = (".", "?", "!", "。")  # 이렇게 끝나는 칸이 1/4을 넘으면 문장이다


class _Table(NamedTuple):
    rows: list[list[tuple]]  # 행별 상자 (왼쪽→오른쪽)
    top: float
    bottom: float


def _join_ocr_lines(lines: list[str]) -> str:
    """줄들을 빈 줄로 이어 붙이되, 표 줄(|로 시작)은 한 덩어리로 붙인다.

    OcrParser는 빈 줄로 문단을 나누고, 한 문단이 머리·구분선·행을 갖춘 파이프 표면 표 블록으로
    받는다. 표 줄을 빈 줄로 갈라 놓으면 한 줄씩 글 블록이 되어 표가 사라진다.
    """
    groups: list[tuple[bool, list[str]]] = []
    for line in lines:
        is_table = line.startswith("|")
        if groups and groups[-1][0] == is_table:
            groups[-1][1].append(line)
        else:
            groups.append((is_table, [line]))
    return "\n\n".join(("\n" if is_table else "\n\n").join(g) for is_table, g in groups)


def layout_lines(items: list[tuple], width: float) -> list[str]:
    """OCR 상자들을 읽는 순서의 줄로 묶는다. items = (위 y, 왼 x, 오른 x, 높이, 글).

    상자 사이 빈 틈을 따라 영역을 나눠 읽는다.
    - 왼오른쪽 틈이 있고 양쪽에 글이 여러 줄 쌓였으면 단으로 나눠 단째로 읽는다 (2단·3단 카드·계단 배치)
    - 전체 너비를 가로지르는 제목·각주는 위아래 띠로 떼어 제자리에 끼운다
    - 좌표가 뚜렷한 표(여러 행·열이 맞고 칸이 짧은 것)는 마크다운 표로 되살린다. 애매하면 평문 그대로 둔다
    - 더 나눌 데가 없으면 y로 줄을 묶고 줄 안에서는 x 순서로 잇는다
    """
    if not items:
        return []
    table = _find_table(items)
    if table is None:
        return _plain_lines(items, width)
    ids = {id(t) for row in table.rows for t in row}
    mid = lambda t: t[0] + max(1.0, t[3]) / 2
    if any(id(t) not in ids and t[4].strip() and table.top < mid(t) < table.bottom for t in items):
        return _plain_lines(items, width)  # 표 옆에 글이 나란히 있으면 읽는 순서를 가를 수 없다 → 평문
    above = [t for t in items if id(t) not in ids and mid(t) <= table.top]
    below = [t for t in items if id(t) not in ids and mid(t) >= table.bottom]
    grid = [[cell[4].strip() for cell in row] for row in table.rows]
    return [*_plain_lines(above, width), *grid_to_markdown(grid).splitlines(), *_plain_lines(below, width)]


def _plain_lines(items: list[tuple], width: float) -> list[str]:
    lines: list[str] = []
    for group in _reading_blocks(list(items)):
        lines.extend(_sort_lines(group, width))
    return lines


def _median(values: list[float]) -> float:
    s = sorted(values)
    return s[len(s) // 2] if s else 0.0


def _rows_by_y(items: list[tuple]) -> list[list[tuple]]:
    """y가 겹치는 상자를 한 줄로 묶는다 (_sort_lines의 줄 묶기와 같은 기준)."""
    rows: list[list[tuple]] = []
    for it in sorted(items, key=lambda t: (t[0], t[1])):
        if rows and abs(rows[-1][0][0] - it[0]) < max(it[3], rows[-1][0][3]) * 0.6:
            rows[-1].append(it)
        else:
            rows.append([it])
    return rows


def _cells_short(rows: list[list[tuple]]) -> bool:
    """칸이 짧은 항목인가. 길거나 문장으로 끝나는 칸이 많으면 문단으로 본다."""
    lens = [len(c[4].strip()) for r in rows for c in r]
    if max(lens) > _TBL_CELL_MAX or sum(lens) / len(lens) > _TBL_CELL_MEAN:
        return False
    prose = sum(1 for r in rows for c in r if c[4].strip().endswith(_TBL_PROSE_ENDS))
    return prose * 4 < len(lens)


def _columns_aligned(rows: list[list[tuple]], k: int, h: float) -> bool:
    """열마다 왼쪽 끝 또는 오른쪽 끝이 맞고, 열 사이 틈이 또렷한가."""
    for j in range(k):
        left = max(r[j][1] for r in rows) - min(r[j][1] for r in rows)
        right = max(r[j][2] for r in rows) - min(r[j][2] for r in rows)
        if min(left, right) > _TBL_ALIGN * h:
            return False
    return all(min(r[j + 1][1] - r[j][2] for r in rows) >= _TBL_GUTTER * h for j in range(k - 1))


def _is_justified_prose(rows: list[list[tuple]], k: int, h: float) -> bool:
    """모든 열이 같은 너비의 꽉 찬 줄이면 양끝 맞춤 문단이다 (2단 본문을 표로 잘못 읽지 않게)."""
    for j in range(k):
        widths = [r[j][2] - r[j][1] for r in rows]
        med = _median(widths)
        if med < 4 * h or max(widths) - min(widths) > 0.15 * med:
            return False
    return True


def _find_table(items: list[tuple]) -> _Table | None:
    """좌표가 뚜렷한 표 하나를 찾는다. 없으면 None (평문으로 둔다)."""
    filled = [t for t in items if t[4].strip()]
    if len(filled) < _TBL_MIN_ROWS * 2:
        return None
    rows = [sorted(r, key=lambda t: (t[1], t[2])) for r in _rows_by_y(filled)]
    best: _Table | None = None
    i = 0
    while i < len(rows):
        k = len(rows[i])
        j = i
        while j < len(rows) and len(rows[j]) == k:
            j += 1
        run = rows[i:j]
        if k >= 2 and len(run) >= _TBL_MIN_ROWS:
            h = _median([t[3] for r in run for t in r])
            if (_cells_short(run) and _columns_aligned(run, k, h) and not _is_justified_prose(run, k, h)):
                cand = _Table(run, min(r[0][0] for r in run), max(r[0][0] + r[0][3] for r in run))
                if best is None or len(run) * k > len(best.rows) * len(best.rows[0]):
                    best = cand
        i = j
    return best


def _reading_blocks(items: list[tuple]) -> list[list[tuple]]:
    """읽는 순서대로 나눈 상자 묶음. 더 나눌 수 없을 때까지 단·띠로 나눈다."""
    if len(items) <= 1:
        return [items] if items else []
    h = _median_height(items)
    gap_x, gap_y = _GAP_X * h, _GAP_Y * h
    cols = _x_groups(items, gap_x)
    if cols is not None:
        return [g for col in cols for g in _reading_blocks(col)]
    spanning = _split_spanning(items, gap_x)
    if spanning is not None:
        return spanning
    bands = _y_bands(items, gap_y)
    if len(bands) > 1:
        # 가장 넓은 빈 줄 하나로만 나눈다. 여러 빈 줄로 한꺼번에 나누면
        # 제목 아래 여러 단이 줄마다 잘려 단을 찾지 못한다.
        gaps = [min(t[0] for t in bands[i + 1]) - max(t[0] + t[3] for t in bands[i])
                for i in range(len(bands) - 1)]
        k = max(range(len(gaps)), key=lambda i: gaps[i])
        top = [t for band in bands[:k + 1] for t in band]
        bottom = [t for band in bands[k + 1:] for t in band]
        return _reading_blocks(top) + _reading_blocks(bottom)
    return [items]


def _median_height(items: list[tuple]) -> float:
    hs = sorted(max(1.0, t[3]) for t in items)
    return hs[len(hs) // 2]


def _x_groups(items: list[tuple], gap_x: float) -> list[list[tuple]] | None:
    """x 틈으로 나눈 단 목록. 단이 둘 이상이고 저마다 글이 3개 이상 쌓였을 때만 단으로 본다.

    짧게 튀어나온 표시(예: 카드 모서리의 "+1점")는 가까운 단에 붙인다.
    """
    ordered = sorted(items, key=lambda t: (t[1], t[2]))
    runs: list[list[tuple]] = [[ordered[0]]]
    edge = ordered[0][2]
    for it in ordered[1:]:
        if it[1] - edge >= gap_x:
            runs.append([it])
        else:
            runs[-1].append(it)
        edge = max(edge, it[2])
    big = [run for run in runs if len(run) >= _MIN_COLUMN_BOXES]
    if len(big) < 2:
        return None
    bounds = [(min(t[1] for t in r), max(t[2] for t in r)) for r in big]
    for run in runs:
        if len(run) >= _MIN_COLUMN_BOXES:
            continue
        a, b = min(t[1] for t in run), max(t[2] for t in run)
        dist = [max(0.0, max(a, x) - min(b, y)) for x, y in bounds]
        big[dist.index(min(dist))].extend(run)
    return big


def _y_bands(items: list[tuple], gap_y: float) -> list[list[tuple]]:
    """y로 겹치는 상자를 한 띠로 묶는다. 띠 사이 간격이 gap_y 이상이면 다른 띠."""
    ordered = sorted(items, key=lambda t: (t[0], t[1]))
    bands: list[list[tuple]] = [[ordered[0]]]
    bottom = ordered[0][0] + ordered[0][3]
    for it in ordered[1:]:
        if it[0] - bottom >= gap_y:
            bands.append([it])
        else:
            bands[-1].append(it)
        bottom = max(bottom, it[0] + it[3])
    return bands


def _split_spanning(items: list[tuple], gap_x: float) -> list[list[tuple]] | None:
    """여러 단을 가로지르는 상자(전체 너비 제목·각주)를 떼어 제자리에 끼운 순서를 돌려준다.

    단일 수 없으면 None. 가로지르는 상자를 뺀 나머지가 단이 아니면(긴 한 줄이 단 틈을 막은 경우)
    가로지름으로 치지 않는다.
    """
    span = max(t[2] for t in items) - min(t[1] for t in items)
    if span <= 0:
        return None
    widths = sorted(t[2] - t[1] for t in items)
    wide_min = max(_SPAN_WIDTH * span, _SPAN_MEDIAN_WIDTH * widths[len(widths) // 2])
    wide = [i for i, t in enumerate(items) if t[2] - t[1] >= wide_min]
    if not wide:
        return None
    wide_set = set(wide)
    core = [t for i, t in enumerate(items) if i not in wide_set]
    core_cols = _x_groups(core, gap_x)
    if core_cols is None:
        return None
    bounds = [(min(t[1] for t in c), max(t[2] for t in c)) for c in core_cols]
    spanning_idx = set()
    for i in wide:
        t = items[i]
        w = max(1.0, t[2] - t[1])
        hit = sum(1 for a, b in bounds if min(t[2], b) - max(t[1], a) >= _SPAN_OVERLAP * w)
        if hit >= 2:
            spanning_idx.add(i)
    if not spanning_idx:
        return None
    rest = [t for i, t in enumerate(items) if i not in spanning_idx]
    if not rest or _x_groups(rest, gap_x) is None:
        return None
    # 가로지르는 상자끼리 y로 겹치면 한 띠로 묶는다 (예: 두 줄 제목)
    bands: list[list[tuple]] = []
    for t in sorted((items[i] for i in spanning_idx), key=lambda t: (t[0], t[1])):
        if bands and t[0] < max(x[0] + x[3] for x in bands[-1]):
            bands[-1].append(t)
        else:
            bands.append([t])
    out: list[list[tuple]] = []
    remaining = rest
    for band in bands:
        mid = (min(t[0] for t in band) + max(t[0] + t[3] for t in band)) / 2
        before = [t for t in remaining if t[0] + t[3] / 2 < mid]
        remaining = [t for t in remaining if t[0] + t[3] / 2 >= mid]
        out.extend(_reading_blocks(before))
        out.extend(_reading_blocks(band))
    out.extend(_reading_blocks(remaining))
    return out


def _sort_lines(items: list[tuple], width: float | None = None) -> list[str]:
    """y로 줄을 묶고 줄 안에서는 x 순서로 잇는다. 한 줄 가운데가 크게 비면 다른 줄로 본다."""
    limit = (width or 0.0) * _MAX_LINE_GAP
    lines: list[list[tuple]] = []
    for it in sorted(items, key=lambda t: (t[0], t[1])):
        if lines and _same_line(lines[-1], it, limit):
            lines[-1].append(it)
        else:
            lines.append([it])
    return [" ".join(t[4] for t in sorted(line, key=lambda t: t[1])) for line in lines]


def _same_line(line: list[tuple], it: tuple, limit: float) -> bool:
    """줄에 붙일 상자인가: 윗선이 거의 같고, 줄의 끝과 쪽 너비 limit 이상 떨어져 있지 않은가."""
    first = line[0]
    if abs(first[0] - it[0]) >= max(it[3], first[3]) * 0.6:
        return False
    if limit:
        lo = min(t[1] for t in line)
        hi = max(t[2] for t in line)
        gap = it[1] - hi if it[1] >= hi else (lo - it[2] if it[2] <= lo else 0.0)
        if gap > limit:
            return False
    return True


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

_PIPE_SEP = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?$")


def _is_pipe_table(para: str) -> bool:
    """머리행 · 구분선 · 같은 칸 수의 행을 갖춘 파이프 표 한 덩어리인가."""
    lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
    if len(lines) < 3 or not all(ln.startswith("|") for ln in lines) or not _PIPE_SEP.match(lines[1]):
        return False
    return len({ln.count("|") for ln in lines}) == 1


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
            # OCR 글은 마크다운이 아니다. 줄 앞 기호(#, -, |)는 제목·표로 오해하지 않고 글 블록으로 둔다.
            # 다만 좌표로 되살린 표처럼 머리행·구분선·같은 칸 수를 갖춘 파이프 표만 표 블록으로 받는다.
            out: list[Block] = []
            for para in re.split(r"\n\s*\n", text):
                para = para.strip()
                if not para:
                    continue
                out.append(Block("table" if _is_pipe_table(para) else "text", para, page=page))
            return out

        blocks, errors = read_pages(path, pages, self.scale, self.engine.read, to_blocks)
        return ParsedDoc(source=str(path), engine=self.name, blocks=blocks,
                         meta={"ocr": self.engine.name, "page_errors": errors})


register_ocr(RapidOcrEngine())

__all__ = [
    "OcrEngine", "FunctionOcr", "RapidOcrEngine", "OcrParser", "OCR_FIXES", "AUTO_ORDER",
    "register_ocr", "get_ocr", "ocr_status", "resolve_ocr", "layout_lines",
]
