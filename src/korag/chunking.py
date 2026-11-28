"""한국 문서 구조에 맞춘 청킹.

- 제N장·제N절·제N조 같은 법령·규정 계층을 제목으로 인식한다.
- □ ○ - 같은 개조식 기호에서 끊는다. (문장 중간에서 자르지 않는다)
- 표는 통째로 한 조각으로 두고, 너무 길면 머리행을 반복하며 행 단위로 나눈다.
- 조각마다 "[문서 > 장 > 조]" 경로를 앞에 붙여 검색될 때 맥락이 따라오게 한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .schema import Block, Chunk, ParsedDoc

_LEGAL = [
    (1, re.compile(r"^제\s*\d+\s*편(?=\s|$)")),
    (2, re.compile(r"^제\s*\d+\s*장(?=\s|$)")),
    (3, re.compile(r"^제\s*\d+\s*절(?=\s|$)")),
]
_ARTICLE = re.compile(r"^(제\s*\d+\s*조(?:의\s*\d+)?)\s*(\([^)]{1,40}\))?(?=\s|$)")
_STRONG = re.compile(r"^[□■◆◇▣❍]|^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+\.?\s|^\d{1,2}\.\s")
_MID = re.compile(r"^[○●◦ㅇ▶▷]|^[가-하]\.\s|^\d{1,2}\)\s|^\(\d{1,2}\)|^[①-⑳]")
_SOFT = re.compile(r"^[-·*※▪∙•]|^\([가-하]\)")
_CAPTION = re.compile(r"^[<\[(〈【]?\s*(표|그림|도표|Table|Fig)\s*\.?\s*\d+", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?。])\s+|\n")


@dataclass
class _Unit:
    text: str
    kind: str  # text | table
    page: int | None
    path: tuple[str, ...]
    rank: int  # 1 = 강한 경계(□), 2 = 중간(○), 3 = 약함(-), 9 = 경계 아님


def _rank(line: str) -> int:
    if _STRONG.match(line):
        return 1
    if _MID.match(line):
        return 2
    if _SOFT.match(line):
        return 3
    return 9


class _Path:
    """마크다운 제목 + 법령 계층(편·장·절·조)을 합친 현재 위치."""

    def __init__(self) -> None:
        self.md: list[tuple[int, str]] = []
        self.legal: dict[int, str] = {}

    def heading(self, level: int, title: str) -> None:
        self.md = [(lv, t) for lv, t in self.md if lv < level] + [(level, title)]
        self.legal = {}

    def legal_heading(self, level: int, title: str) -> None:
        self.legal = {lv: t for lv, t in self.legal.items() if lv < level}
        self.legal[level] = title

    def current(self) -> tuple[str, ...]:
        return tuple(t for _, t in self.md) + tuple(self.legal[k] for k in sorted(self.legal))


def _units(doc: ParsedDoc) -> list[_Unit]:
    path = _Path()
    units: list[_Unit] = []

    def legal_line(line: str) -> str | None:
        """법령 제목 줄이면 경로를 갱신하고, 제목 뒤에 남는 본문을 돌려준다. 아니면 None."""
        for level, pat in _LEGAL:
            if pat.match(line) and len(line) <= 60:
                path.legal_heading(level, line)
                return ""
        m = _ARTICLE.match(line)
        if m and (m.group(2) or len(line) <= 40 or not re.match(r"\s*제\s*\d", line[m.end():])):
            path.legal_heading(4, re.sub(r"\s+", "", m.group(1)) + (m.group(2) or ""))
            return line[m.end():].strip()
        return None

    for b in doc.blocks:
        if b.kind == "heading":
            if legal_line(b.text) is None:
                path.heading(b.level or 1, b.text)
            continue
        if b.kind == "table":
            units.append(_Unit(b.text, "table", b.page, path.current(), 1))
            continue
        if b.kind == "image":
            if b.text and not b.meta.get("placeholder"):
                units.append(_Unit(f"[그림: {b.text}]", "text", b.page, path.current(), 3))
            continue
        first = True  # 이어 붙이기는 같은 문단 안에서만 한다
        for line in b.text.splitlines():
            line = line.strip()
            if not line:
                continue
            attach, first = not first, False
            rest = legal_line(line)
            if rest is not None:
                if rest:
                    units.append(_Unit(rest, "text", b.page, path.current(), 9))
                continue
            rank = _rank(line)
            last = units[-1] if units else None
            if attach and rank == 9 and not _CAPTION.match(line) and last and last.kind == "text" and last.path == path.current() and last.page == b.page and last.rank != 9:
                last.text += "\n" + line  # 기호 없이 이어지는 줄은 앞 항목에 붙인다
            else:
                units.append(_Unit(line, "text", b.page, path.current(), rank))
    return units


def _split_long(text: str, max_chars: int) -> list[str]:
    pieces, cur = [], ""
    for sent in (s for s in _SENTENCE.split(text) if s and s.strip()):
        while len(sent) > max_chars:
            if cur:
                pieces.append(cur)
                cur = ""
            pieces.append(sent[:max_chars])
            sent = sent[max_chars:]
        if cur and len(cur) + len(sent) + 1 > max_chars:
            pieces.append(cur)
            cur = sent
        else:
            cur = f"{cur} {sent}".strip()
    if cur:
        pieces.append(cur)
    return pieces


def _split_table(table: str, max_chars: int) -> list[str]:
    lines = table.splitlines()
    if len(table) <= max_chars or len(lines) < 4 or not lines[0].lstrip().startswith("|"):
        return [table]
    header, body = lines[:2], lines[2:]
    out, cur = [], list(header)
    for row in body:
        if len(cur) > 2 and sum(len(x) + 1 for x in cur) + len(row) > max_chars:
            out.append("\n".join(cur))
            cur = list(header)
        cur.append(row)
    out.append("\n".join(cur))
    return out


def chunk(
    doc: ParsedDoc,
    *,
    max_chars: int = 1200,
    min_chars: int = 300,
    max_table_chars: int = 4000,
    breadcrumb: bool = True,
) -> list[Chunk]:
    title = Path(doc.source).stem
    chunks: list[Chunk] = []
    cur: list[_Unit] = []

    def emit(text: str, kind: str, path: tuple[str, ...], pages: list[int]) -> None:
        crumbs = " > ".join((title,) + path)
        body = f"[{crumbs}]\n{text}" if breadcrumb else text
        chunks.append(
            Chunk(
                body,
                {
                    "source": doc.source,
                    "title": title,
                    "kind": kind,
                    "heading_path": list(path),
                    "pages": pages,
                    "engine": doc.engine,
                    "index": len(chunks),
                },
            )
        )

    def flush() -> None:
        if cur:
            pages = sorted({u.page for u in cur if u.page is not None})
            emit("\n".join(u.text for u in cur), "text", cur[0].path, pages)
            cur.clear()

    for u in _units(doc):
        if u.kind == "table":
            caption = ""
            if cur and _CAPTION.match(cur[-1].text) and len(cur[-1].text) <= 80:
                caption = cur.pop().text + "\n"
            flush()
            for part in _split_table(u.text, max_table_chars):
                emit(caption + part, "table", u.path, [u.page] if u.page is not None else [])
            continue
        size = sum(len(x.text) + 1 for x in cur)
        if cur and (u.path != cur[0].path or size + len(u.text) > max_chars or (u.rank == 1 and size >= min_chars)):
            flush()
        if len(u.text) > max_chars:
            flush()
            for piece in _split_long(u.text, max_chars):
                emit(piece, "text", u.path, [u.page] if u.page is not None else [])
        else:
            cur.append(u)
    flush()
    return chunks
