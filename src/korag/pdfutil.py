"""PDF를 가볍게 들여다보는 도구 (pypdfium2 사용, 없으면 조용히 건너뜀)."""

from __future__ import annotations

import io
import re
import zlib
from dataclasses import replace

from .schema import Block


def _pdfium():
    import pypdfium2 as pdfium

    return pdfium


def available() -> bool:
    try:
        _pdfium()
        return True
    except Exception:
        return False


# 한컴 수식 글꼴(HyhwpEQ)은 수식 글자를 유니코드 사설 영역에 넣어, PDF에서 꺼내면 깨진 글자로 보인다.
# 실문서(통계청 장래가구추계)의 글자 모양과 맞춰 본 것이다. 숫자·영문자는 순서대로 놓여 있어 사이 글자를 채웠다.
# 모르는 코드는 넣지 않는다 → 그대로 남아 검수의 '깨진 글자'에 걸린다.
_EQ_FONT = "hyhwpeq"
_EQ_CHARS = {
    **{0xE000 + i: chr(ord("A") + i) for i in range(26)},
    **{0xE034 + i: ch for i, ch in enumerate("1234567890")},
    **{0xE0E5 + i: chr(ord("a") + i) for i in range(26)},
    0xE043: "*", 0xE044: "(", 0xE045: ")", 0xE046: "-", 0xE047: "=", 0xE048: "+",
    0xE052: ",", 0xE054: "/", 0xE055: "<", 0xE056: ">", 0xE067: "∑", 0xE0AC: "π",
}


def _has_eq_code(text: str) -> bool:
    return any(ord(ch) in _EQ_CHARS for ch in text)


def _page_eq_map(textpage) -> dict[int, str]:
    """이 쪽에서 한컴 수식 글꼴로만 쓰인 코드의 번역표. 같은 코드도 글꼴마다 뜻이 달라 글꼴을 확인한다."""
    import ctypes

    import pypdfium2.raw as raw

    eq, other = set(), set()
    buf, flags = ctypes.create_string_buffer(256), ctypes.c_int()
    for i in range(textpage.count_chars()):
        code = raw.FPDFText_GetUnicode(textpage, i)
        if code in _EQ_CHARS:
            raw.FPDFText_GetFontInfo(textpage, i, buf, len(buf), flags)
            (eq if _EQ_FONT in buf.value.decode("utf-8", "replace").lower() else other).add(code)
    return {code: _EQ_CHARS[code] for code in eq - other}


def decode_equations(path: str, blocks: list[Block]) -> list[Block]:
    """엔진이 뽑은 글에서 한컴 수식 글꼴의 글자를 보통 글자로 바꾼다."""
    pages = {b.page for b in blocks if b.page is not None and _has_eq_code(b.text)}
    if not pages or not available():
        return blocks
    pdf = _pdfium().PdfDocument(path)
    try:
        maps = {p: _page_eq_map(pdf[p - 1].get_textpage()) for p in pages if p <= len(pdf)}
    finally:
        pdf.close()
    return [replace(b, text=b.text.translate(maps[b.page])) if b.page in maps else b for b in blocks]


def text_layer(path: str) -> dict[int, str]:
    """쪽마다 PDF 안에 들어 있는 글자(텍스트 레이어). 엔진 결과와 맞춰 보는 기준으로 쓴다."""
    pdf = _pdfium().PdfDocument(path)
    try:
        out = {}
        for i in range(len(pdf)):
            textpage = pdf[i].get_textpage()
            text = textpage.get_text_range()
            # 엔진 결과와 같은 글자로 견주도록 여기서도 수식 글자를 바꾼다
            out[i + 1] = text.translate(_page_eq_map(textpage)) if _has_eq_code(text) else text
        return out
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


# 화면에 아무것도 그리지 않는 PDF 명령(상태 저장·좌표·색·자르기·태그). 빈 쪽에도 흔히 들어 있다.
_NO_PAINT = frozenset(b"q Q cm gs w J j M d ri i re W W* n g G rg RG k K cs CS sc SC scn SCN "
                      b"BT ET Tf Tm Td TL Tc Tw Tz Tr Ts BMC BDC EMC MP DP".split())
# 명령이 아닌 것: 문자열, 이름, 숫자, 묶음 기호
_OPERANDS = re.compile(rb"\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]*>|/[^\s/<>\[\]()]*|[-+]?(?:\d+\.?\d*|\.\d+)(?=[\s\]>/]|$)|<<|>>|[\[\]]")


def _draws_nothing(pdf, index: int) -> bool:
    """쪽의 내용 스트림을 끝까지 풀 수 있고 그 안에 그리는 명령이 없는가. 모르는 모양이면 False.

    pdfium은 압축이 깨진 스트림이나 잃어버린 그림을 오류 없이 '개체 0개'로 내놓아, 개체 수만으로는 백지와 구분되지 않는다.
    pypdfium2에는 스트림을 꺼내는 함수가 없어, 그 쪽만 새 PDF로 옮겨 저장한 바이트에서 찾는다.
    """
    single = _pdfium().PdfDocument.new()
    try:
        single.import_pages(pdf, [index])
        buf = io.BytesIO()
        single.save(buf)
    finally:
        single.close()
    data = buf.getvalue()
    contents = re.search(rb"/Contents\s*(\[[^\]]*\]|\d+ 0 R)", data)
    if contents is None:
        return b"/Contents" not in data
    content = b""
    for num in re.findall(rb"(\d+) 0 R", contents[1]):
        head = re.search(rb"\n%s 0 obj\s*(<<[^\r\n]*?>>)\s*stream\r?\n" % num, data)
        length = head and re.search(rb"/Length (\d+)", head[1])
        if not length:
            return False
        stream = data[head.end():head.end() + int(length[1])]
        if b"/Filter" in head[1]:
            if not re.search(rb"/Filter\s*(\[\s*)?/FlateDecode\s*(\]|/|>>)", head[1]) or b"/DecodeParms" in head[1]:
                return False
            try:
                stream = zlib.decompress(stream)
            except zlib.error:
                return False
        content += stream + b"\n"
    return set(_OPERANDS.sub(b" ", content).split()) <= _NO_PAINT


def blank_pages(path: str) -> set[int]:
    """원래 아무것도 없는 쪽(인쇄용 백지) 번호. 개체와 주석이 없고, 내용 스트림에도 그리는 명령이 없어야 빈 쪽이다.

    글자 층이 비었다는 것만으로는 빈 쪽이라고 하지 않는다 — 글자를 윤곽선으로 바꾼 쪽도 글자 층은 비어 있다.
    """
    import pypdfium2.raw as raw

    pdf = _pdfium().PdfDocument(path)
    try:
        return {i + 1 for i in range(len(pdf))
                if raw.FPDFPage_CountObjects(page := pdf[i]) == 0 and raw.FPDFPage_GetAnnotCount(page) == 0
                and _draws_nothing(pdf, i)}
    finally:
        pdf.close()


# 쪽 그림의 픽셀 상한. A4를 scale=2로 뜨면 약 200만, A0 포스터는 약 3,200만이다. PDF 쪽은 한 변이 14,400pt까지 될 수 있어
# 그대로 뜨면 8억 픽셀(메모리 수 GB)이 되고, OCR 쪽 PIL은 약 1.8억 픽셀부터 "압축 폭탄"으로 보고 열기를 거부한다.
MAX_RENDER_PIXELS = 40_000_000


def render_png(path: str, page: int, scale: float = 2.0) -> bytes:
    """한 쪽을 PNG 그림으로. OCR·비전 모델에 넘길 때 쓴다. 너무 큰 쪽은 픽셀 상한에 맞춰 줄여서 뜬다."""
    pdf = _pdfium().PdfDocument(path)
    try:
        pdf_page = pdf[page - 1]
        width, height = pdf_page.get_size()
        scale = min(scale, (MAX_RENDER_PIXELS / max(width * height, 1.0)) ** 0.5)
        image = pdf_page.render(scale=scale).to_pil()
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
