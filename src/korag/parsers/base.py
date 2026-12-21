"""엔진(파서) 공통 규격과 등록부."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from ..schema import ParsedDoc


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
# PDF의 "ocr"(로컬 OCR, `ocr=`)과 "vision"(비전 모델, `vision=`)은 ingest에 넘긴 것으로 채워진다.
# 무료 로컬 OCR이 먼저 고치고, 그래도 남은 쪽만 비전 모델이 맡는다(비용 절감).
DEFAULT_ORDER: dict[str, list[str]] = {
    ".pdf": ["opendataloader", "pymupdf", "ocr", "vision"],
    ".hwp": ["syhwp", "hwpml"],  # 법령정보센터 등의 "HWP 저장"은 사실 XML(HWPML)이라 syhwp가 거부한다
    ".hwpx": ["syhwp"],
    ".hml": ["hwpml"],
    ".docx": ["docx"],
    ".pptx": ["pptx"],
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
