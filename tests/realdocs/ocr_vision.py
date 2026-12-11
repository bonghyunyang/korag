# -*- coding: utf-8 -*-
"""RapidOCR(한국어)을 korag 비전 엔진으로 감싼다 — API 키 없는 폐쇄망용 대안.

korag VisionParser는 (png_bytes, prompt) -> str 함수를 받으므로 그대로 끼울 수 있다.
실행(단독 시험): python tests/realdocs/ocr_vision.py <pdf> <쪽>
"""
import io
import sys

_engine = None


def _get_engine():
    global _engine
    if _engine is None:
        from rapidocr import EngineType, LangRec, ModelType, OCRVersion, RapidOCR

        # 한국어 인식 모델은 torch 엔진(PP-OCRv4)에만 있다 (onnxruntime엔 없음)
        _engine = RapidOCR(params={
            "Rec.engine_type": EngineType.TORCH,
            "Rec.lang_type": LangRec.KOREAN,
            "Rec.ocr_version": OCRVersion.PPOCRV4,
            "Rec.model_type": ModelType.MOBILE,
            "Global.log_level": "error",
        })
    return _engine


def ocr_vision(png: bytes, prompt: str) -> str:
    """쪽 그림을 받아 줄 단위 텍스트로. (y좌표로 줄을 묶고 x좌표로 정렬)"""
    import numpy as np
    from PIL import Image

    pil = Image.open(io.BytesIO(png)).convert("RGB")
    img = np.array(pil)
    result = _get_engine()(img)
    if result is None or result.boxes is None or len(result.boxes) == 0:
        return ""
    items = []
    for box, text in zip(result.boxes, result.txts):
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        items.append((min(ys), min(xs), max(xs), (max(ys) - min(ys)), text))

    # 2단 조판 대응: 양쪽 반에 각각 충분히 글이 있고, 가운데를 가로지르는 글이 적으면 단을 나눈다
    mid = pil.width / 2
    left = [t for t in items if t[2] < mid * 1.05]
    right = [t for t in items if t[1] > mid * 0.95]
    spanning = len(items) - len(left) - len(right)
    if len(left) >= 3 and len(right) >= 3 and spanning <= len(items) * 0.2:
        ordered = _sort_lines(left) + _sort_lines(right)
    else:
        ordered = _sort_lines(items)
    return "\n\n".join(ordered)


def _sort_lines(items: list[tuple]) -> list[str]:
    """y로 줄을 묶고 x로 정렬해 줄 목록으로."""
    items = sorted(items, key=lambda t: (t[0], t[1]))
    lines: list[list[tuple]] = []
    for it in items:
        if lines and abs(lines[-1][0][0] - it[0]) < max(it[3], lines[-1][0][3]) * 0.6:
            lines[-1].append(it)
        else:
            lines.append([it])
    out = []
    for line in lines:
        line.sort(key=lambda t: t[1])
        out.append(" ".join(t[4] for t in line))
    return out


if __name__ == "__main__":
    from korag import pdfutil

    pdf, page = sys.argv[1], int(sys.argv[2])
    print(ocr_vision(pdfutil.render_png(pdf, page, scale=2.5), ""))
