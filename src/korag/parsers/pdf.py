"""PDF 엔진: OpenDataLoader PDF(기본), PyMuPDF4LLM(선택), pypdfium2(자바·AGPL 없이 글자만), 비전 모델(마지막 수단)."""

from __future__ import annotations

import base64
import contextlib
import io
import re
import tempfile
from pathlib import Path
from typing import Any, Callable

from .. import pdfutil
from ..markdown import markdown_to_blocks
from ..schema import Block, ParsedDoc, QualityReport
from .base import read_pages
from .office import is_deck, picture_only_slides

_PAGE_MARK = re.compile(r"<!-- korag-page (\d+) -->")


class OpenDataLoaderParser:
    """한컴 OpenDataLoader PDF (Apache-2.0, 자바 11 이상 필요).

    `convert_options`는 `opendataloader_pdf.convert`에 그대로 넘어간다.
    예: `OpenDataLoaderParser(hybrid="docling-fast")`
    """

    name = "opendataloader"
    suffixes = (".pdf",)

    def __init__(self, **convert_options: Any) -> None:
        self.convert_options = convert_options

    def available(self) -> bool:
        import shutil

        try:
            import opendataloader_pdf  # noqa: F401
        except Exception:
            return False
        return shutil.which("java") is not None

    def parse(self, path: str, pages: set[int] | None = None) -> ParsedDoc:
        import opendataloader_pdf

        with tempfile.TemporaryDirectory() as out:
            opendataloader_pdf.convert(
                path,
                output_dir=out,
                format="markdown",
                quiet=True,
                markdown_page_separator="\n<!-- korag-page %page-number% -->\n",
                **self.convert_options,
            )
            md_files = list(Path(out).rglob("*.md"))
            md = md_files[0].read_text(encoding="utf-8") if md_files else ""
        blocks: list[Block] = []
        parts = _PAGE_MARK.split(md)
        # parts = [머리말, '1', 1쪽 내용, '2', 2쪽 내용, ...]
        if len(parts) == 1:
            blocks = markdown_to_blocks(md, page=1)
        for n, body in zip(parts[1::2], parts[2::2]):
            page = int(n)
            if pages is None or page in pages:
                blocks.extend(markdown_to_blocks(body, page=page))
        return ParsedDoc(source=str(path), engine=self.name, blocks=pdfutil.decode_equations(path, blocks))


class PyMuPDFParser:
    """PyMuPDF4LLM. 빠르고 표도 잘 읽지만 AGPL 라이선스라 선택 설치다."""

    name = "pymupdf"
    suffixes = (".pdf",)

    def available(self) -> bool:
        try:
            import pymupdf4llm  # noqa: F401

            return True
        except Exception:
            return False

    def parse(self, path: str, pages: set[int] | None = None) -> ParsedDoc:
        import pymupdf4llm

        kwargs: dict[str, Any] = {"page_chunks": True, "show_progress": False}
        if pages:
            kwargs["pages"] = sorted(p - 1 for p in pages)
        import pymupdf

        pymupdf.set_messages(pylogging=True)  # 안내 문구를 화면 대신 logging으로 보낸다
        # pymupdf4llm은 OCR 라이브러리(rapidocr 등)가 깔려 있으면 그림 쪽을 몰래 영어·중국어 OCR로 읽는다.
        # 한국어 스캔이 "2010 2.1." 같은 쓰레기로 나와 검수를 통과해 버린 일이 있었다(실측, pymupdf4llm 2.3).
        # 그래서 여기서는 끄고, 스캔 쪽은 검수에 걸리게 둔다 → korag의 한국어 OCR(`ocr=`)·비전이 맡는다.
        kwargs["use_ocr"] = False
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                result = pymupdf4llm.to_markdown(path, **kwargs)
            except TypeError:  # use_ocr를 모르는 옛 판
                kwargs.pop("use_ocr")
                result = pymupdf4llm.to_markdown(path, **kwargs)
        blocks: list[Block] = []
        order = sorted(pages) if pages else None
        for i, item in enumerate(result):
            meta = item.get("metadata", {})
            page = meta.get("page") or meta.get("page_number") or (order[i] if order else i + 1)
            blocks.extend(markdown_to_blocks(item.get("text", ""), page=int(page)))
        return ParsedDoc(source=str(path), engine=self.name, blocks=pdfutil.decode_equations(path, blocks))


_PARA_BREAK = re.compile(r"\n\s*\n+")
_SPACES = re.compile(r"[ \t]+")


def _page_paragraphs(text: str) -> list[str]:
    """PDF 텍스트 레이어 글을 문단으로 나눈다. 줄바꿈은 \\r\\n으로 오고, 빈 줄이 문단 경계다."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    lines = [_SPACES.sub(" ", line).strip() for line in text.split("\n")]
    cleaned = "\n".join(lines).strip()
    if not cleaned:
        return []
    return [para for para in (part.strip() for part in _PARA_BREAK.split(cleaned)) if para]


class PypdfiumParser:
    """pypdfium2(PDFium)로 PDF의 글자(텍스트 레이어)를 쪽마다 꺼낸다 — 자바 없이, AGPL 없이.

    `korag[pdf]`에 이미 들어 있는 pypdfium2(Apache-2.0 / BSD-3-Clause)를 쓴다.
    - 자바(OpenDataLoader)도 AGPL(PyMuPDF4LLM)도 없는 기업·제한 환경용 글자 fallback이다.
    - 표는 칸 구분 없이 평문으로 나온다. 표 구조까지 필요하면 opendataloader를 쓴다.
    - 글자가 없는 스캔 쪽은 아무것도 읽지 못해 검수(`scan_page`·`low_coverage`)에 걸리고,
      다음 차례인 ocr → vision이 그 쪽만 다시 읽는다.
    """

    name = "pypdfium2"
    suffixes = (".pdf",)

    def available(self) -> bool:
        return pdfutil.available()

    def parse(self, path: str, pages: set[int] | None = None) -> ParsedDoc:
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(path)
        blocks: list[Block] = []
        try:
            count = len(pdf)
            targets = range(1, count + 1) if pages is None else sorted(p for p in pages if 1 <= p <= count)
            for page in targets:
                text = pdf[page - 1].get_textpage().get_text_range()
                blocks.extend(Block("text", para, page=page) for para in _page_paragraphs(text))
        finally:
            pdf.close()
        return ParsedDoc(source=str(path), engine=self.name, blocks=pdfutil.decode_equations(path, blocks))


VISION_PROMPT = (
    "이 문서 한 쪽을 마크다운으로 그대로 옮겨 주세요.\n"
    "- 제목은 #, 표는 마크다운 표로 적습니다. 합쳐진 칸은 값을 칸마다 반복해서 채웁니다.\n"
    "- 그림·차트·도장은 [그림: 무엇을 보여 주는지 한두 문장, 숫자가 있으면 숫자 포함] 으로 적습니다.\n"
    "- 읽는 순서를 지키고, 보이지 않는 내용은 지어내지 않습니다.\n"
    "- 설명이나 머리말 없이 마크다운만 출력합니다."
)


class VisionParser:
    """쪽을 그림으로 떠서(PPTX는 장에 든 그림을) 비전 모델에게 읽힌다. 스캔본·복잡한 표의 마지막 수단.

    `model`은 LangChain 채팅 모델(그림 입력 지원)이거나
    `(png_bytes, prompt) -> markdown` 꼴의 함수면 된다.
    """

    name = "vision"
    suffixes = (".pdf", ".pptx")

    def __init__(self, model: Any, prompt: str = VISION_PROMPT, scale: float = 2.0) -> None:
        self.model = model
        self.prompt = prompt
        self.scale = scale

    def available(self) -> bool:
        return self.model is not None and pdfutil.available()

    def targets(self, doc: ParsedDoc, report: QualityReport) -> set[int | None]:
        """검수에 걸린 쪽 중 비전이 맡을 쪽. repair는 이 쪽만 넘긴다."""
        return picture_only_slides(report) if is_deck(doc) else report.bad_pages

    def _read(self, png: bytes) -> str:
        if hasattr(self.model, "invoke"):
            from langchain_core.messages import HumanMessage

            url = "data:image/png;base64," + base64.b64encode(png).decode()
            msg = HumanMessage(
                content=[
                    {"type": "text", "text": self.prompt},
                    {"type": "image_url", "image_url": {"url": url}},
                ]
            )
            out = self.model.invoke([msg])
            meta = getattr(out, "response_metadata", None) or {}
            reason = str(meta.get("finish_reason") or meta.get("stop_reason") or "")
            if reason.lower() in ("length", "max_tokens"):  # 스캔 쪽은 견줄 원문이 없어, 잘린 글도 검수를 통과해 버린다
                raise RuntimeError(f"비전 모델의 답이 길이 제한에서 잘렸습니다 ({reason})")
            content = getattr(out, "content", out)
            if isinstance(content, list):  # 블록 목록으로 답하는 모델
                content = "".join(c.get("text", "") if isinstance(c, dict) else str(c) for c in content)
            return str(content)
        fn: Callable[[bytes, str], str] = self.model
        return fn(png, self.prompt)

    def parse(self, path: str, pages: set[int] | None = None) -> ParsedDoc:
        def to_blocks(md: str, page: int) -> list[Block]:
            return markdown_to_blocks(re.sub(r"^```(?:markdown)?\s*|\s*```$", "", md.strip()), page=page)

        blocks, errors = read_pages(path, pages, self.scale, self._read, to_blocks)
        return ParsedDoc(source=str(path), engine=self.name, blocks=blocks, meta={"page_errors": errors})
