# -*- coding: utf-8 -*-
"""RapidOCR(한국어)을 korag 비전 엔진으로 감싼다 — API 키 없는 폐쇄망용 대안.

korag VisionParser는 (png_bytes, prompt) -> str 함수를 받으므로 그대로 끼울 수 있다.
실행(단독 시험): python tests/realdocs/ocr_vision.py <pdf> <쪽>
"""
import io
import sys

from korag.parsers.ocr import layout_lines

_engine = None


def _get_engine():
    global _engine
    if _engine is None:
        from rapidocr import EngineType, LangRec, ModelType, OCRVersion, RapidOCR

        # torch 엔진 + PP-OCRv4. 내장 OCR(korag[ocr], onnxruntime + PP-OCRv5)과 견주는 용도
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
    return "\n\n".join(layout_lines(items, pil.width))


if __name__ == "__main__":
    from korag import pdfutil

    pdf, page = sys.argv[1], int(sys.argv[2])
    print(ocr_vision(pdfutil.render_png(pdf, page, scale=2.5), ""))
