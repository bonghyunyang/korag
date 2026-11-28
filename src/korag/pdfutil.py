"""PDF를 가볍게 들여다보는 도구 (pypdfium2 사용, 없으면 조용히 건너뜀)."""

from __future__ import annotations

import io


def _pdfium():
    import pypdfium2 as pdfium

    return pdfium


def available() -> bool:
    try:
        _pdfium()
        return True
    except Exception:
        return False


def text_layer(path: str) -> dict[int, str]:
    """쪽마다 PDF 안에 들어 있는 글자(텍스트 레이어). 엔진 결과와 맞춰 보는 기준으로 쓴다."""
    pdf = _pdfium().PdfDocument(path)
    try:
        return {i + 1: pdf[i].get_textpage().get_text_range() for i in range(len(pdf))}
    finally:
        pdf.close()


def image_pages(path: str) -> set[int]:
    """그림이 하나라도 들어 있는 쪽 번호."""
    pdfium = _pdfium()
    import pypdfium2.raw as raw

    pdf = pdfium.PdfDocument(path)
    try:
        found = set()
        for i in range(len(pdf)):
            if any(True for _ in pdf[i].get_objects(filter=(raw.FPDF_PAGEOBJ_IMAGE,), max_depth=3)):
                found.add(i + 1)
        return found
    finally:
        pdf.close()


def render_png(path: str, page: int, scale: float = 2.0) -> bytes:
    """한 쪽을 PNG 그림으로. 비전 모델에 넘길 때 쓴다."""
    pdf = _pdfium().PdfDocument(path)
    try:
        image = pdf[page - 1].render(scale=scale).to_pil()
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        return buf.getvalue()
    finally:
        pdf.close()


def page_count(path: str) -> int:
    pdf = _pdfium().PdfDocument(path)
    try:
        return len(pdf)
    finally:
        pdf.close()
