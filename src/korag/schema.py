"""korag 전체가 공유하는 데이터 모양."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Literal

BlockKind = Literal["heading", "text", "table", "image"]


@dataclass
class Block:
    """문서의 한 덩어리. 제목, 본문, 표, 그림 중 하나."""

    kind: BlockKind
    text: str
    page: int | None = None  # 1부터 시작. 쪽 개념이 없는 형식(HWP 등)은 None
    level: int = 0  # 제목일 때만 사용 (1이 가장 큰 제목)
    meta: dict = field(default_factory=dict)

    @property
    def content(self) -> str:
        """문서에서 실제로 읽은 글. 아직 못 읽은 그림의 자리표시에 붙은 이름("Picture 1")은 읽은 글이 아니다."""
        return "" if self.meta.get("placeholder") else self.text

    def to_markdown(self) -> str:
        if self.kind == "heading":
            return "#" * max(1, min(self.level or 1, 6)) + " " + self.text
        if self.kind == "image":
            return f"[그림: {self.text}]" if self.text else "[그림]"
        return self.text


@dataclass
class ParsedDoc:
    """엔진 하나(또는 여러 개)가 읽어 낸 문서."""

    source: str
    engine: str
    blocks: list[Block] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    @property
    def pages(self) -> list[int]:
        return sorted({b.page for b in self.blocks if b.page is not None})

    def page_blocks(self, page: int | None) -> list[Block]:
        return [b for b in self.blocks if b.page == page]

    def markdown(self, page: int | None = None, page_marks: bool = False) -> str:
        out: list[str] = []
        last = object()
        for b in self.blocks:
            if page is not None and b.page != page:
                continue
            if page_marks and b.page is not None and b.page != last:
                out.append(f"<!-- page {b.page} -->")
                last = b.page
            md = b.to_markdown()
            if md.strip():
                out.append(md)
        return "\n\n".join(out)

    def replace_pages(self, other: "ParsedDoc", pages: set[int]) -> "ParsedDoc":
        """`pages`에 해당하는 쪽만 다른 엔진 결과로 갈아 끼운다."""
        if not pages:
            return self
        merged: list[Block] = []
        all_pages = sorted(set(self.pages) | set(pages))
        for p in all_pages:
            src = other if p in pages else self
            merged.extend(src.page_blocks(p))
        merged.extend(self.page_blocks(None))
        engines = self.engine.split("+")
        if other.engine not in engines:
            engines.append(other.engine)
        return replace(self, engine="+".join(engines), blocks=merged)


@dataclass
class Issue:
    code: str
    message: str
    page: int | None = None
    severe: bool = True


@dataclass
class QualityReport:
    score: float
    issues: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(i.severe for i in self.issues)

    @property
    def bad_pages(self) -> set[int | None]:
        return {i.page for i in self.issues if i.severe}

    def summary(self) -> str:
        if not self.issues:
            return f"점수 {self.score:.2f} · 문제 없음"
        parts = [f"{'p.' + str(i.page) + ' ' if i.page else ''}{i.message}" for i in self.issues]
        return f"점수 {self.score:.2f} · " + " / ".join(parts)


@dataclass
class Chunk:
    text: str
    meta: dict = field(default_factory=dict)
