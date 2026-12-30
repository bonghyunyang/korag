"""엔진(파서) 공통 규격과 등록부."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Protocol, runtime_checkable

from .. import pdfutil
from ..schema import Block, ParsedDoc
from .office import SlideReader


@runtime_checkable
class Parser(Protocol):
    name: str
    suffixes: tuple[str, ...]

    def available(self) -> bool:
        """필요한 라이브러리가 깔려 있는가."""

    def parse(self, path: str, pages: set[int] | None = None) -> ParsedDoc:
        """문서를 읽는다. `pages`를 주면 그 쪽만(쪽 개념이 있는 형식에서)."""


class NoEngineError(RuntimeError):
    pass


_REGISTRY: dict[str, Parser] = {}

# 확장자별 기본 시도 순서. 앞 엔진이 검수에서 떨어지면 다음 엔진이 고친다.
# PDF·PPTX의 "ocr"(로컬 OCR, `ocr=`)과 "vision"(비전 모델, `vision=`)은 ingest에 넘긴 것으로 채워진다.
# 무료 로컬 OCR이 먼저 고치고, 그래도 남은 쪽만 비전 모델이 맡는다(비용 절감).
# PDF의 pypdfium2는 자바(opendataloader)·AGPL(pymupdf) 없이 글자만 읽는 글자 fallback이다.
DEFAULT_ORDER: dict[str, list[str]] = {
    ".pdf": ["opendataloader", "pymupdf", "pypdfium2", "ocr", "vision"],
    ".hwp": ["syhwp", "hwpml"],  # 법령정보센터 등의 "HWP 저장"은 사실 XML(HWPML)이라 syhwp가 거부한다
    ".hwpx": ["syhwp"],
    ".hml": ["hwpml"],
    ".docx": ["docx"],
    ".pptx": ["pptx", "ocr", "vision"],
    ".xlsx": ["xlsx"],
    ".xls": ["xls"],
    ".md": ["text"],
    ".markdown": ["text"],
    ".txt": ["text"],
}


def register(parser: Parser, *, order: dict[str, int] | None = None) -> None:
    """엔진을 등록한다. `order={'.pdf': 0}`처럼 주면 그 확장자의 시도 순서에 끼워 넣는다."""
    _REGISTRY[parser.name] = parser
    for suffix, pos in (order or {}).items():
        names = DEFAULT_ORDER.setdefault(suffix, [])
        if parser.name in names:
            names.remove(parser.name)
        names.insert(pos, parser.name)


def get(name: str) -> Parser:
    if name not in _REGISTRY:
        raise NoEngineError(f"등록되지 않은 엔진: {name}")
    return _REGISTRY[name]


MAX_PAGE_FAILURES = 2  # 이만큼 실패하면 엔진 자체의 문제(한도 초과·서버 다운)로 보고 나머지 쪽은 시도하지 않는다


def read_pages(
    path: str,
    pages: set[int] | None,
    scale: float,
    read: Callable[[bytes], str],
    to_blocks: Callable[[str, int], list[Block]],
) -> tuple[list[Block], list[str]]:
    """쪽을 그림으로 보고 `read`로 읽는다(OCR·비전 공용). (블록, 실패 기록)을 돌려준다.

    PDF는 쪽을 통째로 그림으로 뜬다. PPTX는 그려 주는 엔진이 없어 슬라이드에 든 그림만 읽어 그 자리에 넣고,
    그림에 안 나오는 제목·글상자·표·노트는 그대로 둔다.

    - `pages`를 준 경우(검수에 걸린 쪽 고치기): 한 쪽이 실패해도 읽은 쪽은 살린다. 실패가 MAX_PAGE_FAILURES번 쌓이면
      그만둔다 (비전 API는 실패 한 번에 재시도 대기만 1분이라 끝까지 두드리면 안 된다).
      실패는 호출한 쪽이 반드시 로그에 남긴다. 한 쪽도 못 읽었으면 첫 예외를 그대로 올린다.
    - 문서 전체를 읽는 경우: 빠진 쪽이 있는 문서를 "읽기 완료"로 내놓지 않도록 첫 실패에서 예외를 올린다.
    """
    notes: list[str] = []
    if Path(path).suffix.lower() == ".pptx":
        slides = SlideReader(path, pages)
        count = slides.count

        def read_page(page: int) -> list[Block]:
            return slides.read(page, read, to_blocks, notes)
    else:
        count = 0 if pages else pdfutil.page_count(path)

        def read_page(page: int) -> list[Block]:
            return to_blocks(read(pdfutil.render_png(path, page, scale)) or "", page)

    targets = sorted(pages) if pages else list(range(1, count + 1))
    done: dict[int, list[Block]] = {}
    errors: list[str] = []
    first: Exception | None = None
    for i, page in enumerate(targets):
        try:
            done[page] = read_page(page)
        except Exception as e:
            if not pages:
                raise
            first = first or e
            errors.append(f"실패 ({type(e).__name__}: {e}) — {page}쪽")
            if len(errors) >= MAX_PAGE_FAILURES:
                if targets[i + 1:]:
                    errors[-1] += f", 남은 {targets[i + 1:]}쪽은 시도하지 않음"
                break
    if first is not None and not done:
        raise first
    return [b for blocks in done.values() for b in blocks], notes + errors


def engines_for(path: str, extra: dict[str, Parser] | None = None) -> list[Parser]:
    """이 파일에 쓸 수 있는(설치된) 엔진을 시도 순서대로."""
    suffix = Path(path).suffix.lower()
    pool = {**_REGISTRY, **(extra or {})}
    out = []
    for name in DEFAULT_ORDER.get(suffix, []):
        p = pool.get(name)
        if p is not None and suffix in p.suffixes and p.available():
            out.append(p)
    return out


def status() -> dict[str, bool]:
    return {name: p.available() for name, p in sorted(_REGISTRY.items())}
