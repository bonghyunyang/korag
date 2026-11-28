"""조각 보강: 표에 요약문을 붙여 검색에 잘 걸리게 한다 (모델이 있을 때만)."""

from __future__ import annotations

from typing import Any

from .schema import Chunk

TABLE_PROMPT = (
    "다음은 한국어 문서에서 뽑은 표입니다. 이 표가 무엇을 담고 있는지, "
    "검색에 걸리기 좋게 핵심 항목 이름과 눈에 띄는 숫자를 넣어 2~3문장으로 요약하세요. "
    "표에 없는 내용은 쓰지 마세요.\n\n{table}"
)


def _ask(model: Any, prompt: str) -> str:
    if hasattr(model, "invoke"):
        out = model.invoke(prompt)
        content = getattr(out, "content", out)
        if isinstance(content, list):
            content = "".join(c.get("text", "") if isinstance(c, dict) else str(c) for c in content)
        return str(content).strip()
    return str(model(prompt)).strip()


def summarize_tables(chunks: list[Chunk], model: Any) -> list[Chunk]:
    """표 조각마다 `[표 요약]` 문단을 덧붙인다. 원본 표는 그대로 둔다."""
    for c in chunks:
        if c.meta.get("kind") != "table" or c.meta.get("summary"):
            continue
        summary = _ask(model, TABLE_PROMPT.format(table=c.text))
        if summary:
            c.meta["summary"] = summary
            c.text = f"{c.text}\n\n[표 요약] {summary}"
    return chunks
