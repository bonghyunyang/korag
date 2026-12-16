"""마크다운 글을 Block 목록으로 바꾼다. 여러 엔진이 마크다운을 내놓기 때문에 공용으로 쓴다."""

from __future__ import annotations

import re

from .schema import Block

_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_IMAGE = re.compile(r"^!\[([^\]]*)\]\(([^)]*)\)\s*$")
_SEPARATOR_ROW = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?$")


def markdown_to_blocks(md: str, page: int | None = None) -> list[Block]:
    blocks: list[Block] = []
    para: list[str] = []
    lines = md.splitlines()

    def flush() -> None:
        if para:
            blocks.append(Block("text", "\n".join(para), page))
            para.clear()

    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s:
            flush()
            i += 1
            continue
        m = _HEADING.match(s)
        if m:
            flush()
            blocks.append(Block("heading", m.group(2), page, level=len(m.group(1))))
            i += 1
            continue
        if s.startswith("|"):
            flush()
            j = i
            while j < len(lines) and lines[j].strip().startswith("|"):
                j += 1
            blocks.append(Block("table", "\n".join(x.strip() for x in lines[i:j]), page))
            i = j
            continue
        if s.lower().startswith("<table"):
            flush()
            j = i
            while j < len(lines) and "</table>" not in lines[j].lower():
                j += 1
            j = min(j + 1, len(lines))
            blocks.append(Block("table", "\n".join(lines[i:j]), page))
            i = j
            continue
        m = _IMAGE.match(s)
        if m:
            flush()
            blocks.append(Block("image", m.group(1), page, meta={"src": m.group(2)}))
            i += 1
            continue
        para.append(s)
        i += 1
    flush()
    return blocks


def split_row(line: str) -> list[str]:
    """`| a | b |` 한 줄을 칸 목록으로."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]


def table_rows(table_md: str) -> list[list[str]]:
    """파이프 표에서 구분선(---)을 뺀 행 목록. HTML 표면 빈 목록."""
    rows = []
    for line in table_md.splitlines():
        s = line.strip()
        if not s.startswith("|") or _SEPARATOR_ROW.match(s):
            continue
        rows.append(split_row(s))
    return rows


def grid_to_markdown(grid: list[list[str]]) -> str:
    if not grid:
        return ""
    width = max(len(r) for r in grid)
    # 표를 다시 읽을 때 splitlines()로 행을 나누므로, 같은 기준의 줄바꿈을 모두 없앤다.
    # (파워포인트는 칸 안 줄바꿈이 \n이 아니라 \v로 온다)
    norm = [[" ".join((c or "").splitlines()).replace("|", "\\|").strip() for c in r] + [""] * (width - len(r))
            for r in grid]
    lines = ["| " + " | ".join(norm[0]) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(r) + " |" for r in norm[1:]]
    return "\n".join(lines)
