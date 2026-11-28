"""LangGraph 수집 그래프.

    route → parse → inspect ─┬─(통과 또는 남은 엔진 없음)→ chunk → [enrich] → 끝
                 ▲           └─(문제 있는 쪽 있음)→ repair ─┐
                 └──────────────────────────────────────────┘

repair는 문제 있는 쪽만 다음 엔진으로 다시 읽고, 나아진 쪽만 갈아 끼운다.
"""

from __future__ import annotations

import operator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from . import pdfutil
from .chunking import chunk as chunk_doc
from .enrich import summarize_tables
from .parsers import NoEngineError, VisionParser, engines_for
from .parsers.base import Parser
from .quality import inspect
from .schema import Chunk, ParsedDoc, QualityReport


class IngestState(TypedDict, total=False):
    path: str
    queue: list[Any]  # 아직 안 써 본 엔진들
    facts: dict  # PDF 텍스트 레이어 등 검수 기준
    doc: ParsedDoc
    report: QualityReport
    chunks: list[Chunk]
    log: Annotated[list[str], operator.add]


@dataclass
class IngestResult:
    doc: ParsedDoc
    report: QualityReport
    chunks: list[Chunk]
    log: list[str] = field(default_factory=list)


def build_ingest_graph(
    *,
    vision: Any = None,
    llm: Any = None,
    engines: list[Parser] | None = None,
    min_coverage: float = 0.7,
    chunk_options: dict | None = None,
):
    """수집 그래프를 만든다.

    vision: 그림을 읽을 수 있는 채팅 모델(또는 `(png, prompt) -> str` 함수). 주면 마지막 수단으로 쓴다.
    llm: 표 요약용 채팅 모델. 주면 표 조각에 요약을 붙인다.
    engines: 시도할 엔진을 직접 지정(순서대로). 안 주면 설치된 엔진에서 자동 선택.
    """
    chunk_options = chunk_options or {}

    def route(state: IngestState) -> dict:
        path = state["path"]
        if not Path(path).is_file():
            raise FileNotFoundError(path)
        extra = {"vision": VisionParser(vision)} if vision is not None else {}
        queue = list(engines) if engines else engines_for(path, extra)
        if not queue:
            raise NoEngineError(
                f"{Path(path).suffix} 파일을 읽을 엔진이 없습니다. `korag doctor`로 설치 상태를 확인하세요."
            )
        facts: dict = {}
        if Path(path).suffix.lower() == ".pdf" and pdfutil.available():
            try:
                facts = {"raw_text": pdfutil.text_layer(path), "image_pages": pdfutil.image_pages(path)}
            except Exception as e:  # 암호 걸린 PDF 등
                facts = {}
                return {"queue": queue, "facts": facts, "log": [f"텍스트 레이어 확인 실패: {e}"]}
        return {"queue": queue, "facts": facts, "log": ["엔진 순서: " + " → ".join(p.name for p in queue)]}

    def parse(state: IngestState) -> dict:
        queue = list(state["queue"])
        log: list[str] = []
        while queue:
            parser = queue.pop(0)
            try:
                doc = parser.parse(state["path"])
                log.append(f"{parser.name}: 읽기 완료 (블록 {len(doc.blocks)}개)")
                return {"doc": doc, "queue": queue, "log": log}
            except Exception as e:
                log.append(f"{parser.name}: 실패 ({type(e).__name__}: {e})")
        raise NoEngineError("모든 엔진이 실패했습니다.\n" + "\n".join(log))

    def check(state: IngestState) -> dict:
        report = inspect(state["doc"], min_coverage=min_coverage, **state.get("facts", {}))
        return {"report": report, "log": ["검수: " + report.summary()]}

    def decide(state: IngestState) -> str:
        return "repair" if (not state["report"].ok and state["queue"]) else "chunk"

    def repair(state: IngestState) -> dict:
        queue = list(state["queue"])
        parser = queue.pop(0)
        doc, report, facts = state["doc"], state["report"], state.get("facts", {})
        bad = report.bad_pages
        try:
            if None in bad:  # 쪽 개념이 없는 문서는 통째로 다시 읽는다
                cand = parser.parse(state["path"])
                cand_report = inspect(cand, min_coverage=min_coverage, **facts)
                if cand_report.score > report.score:
                    return {"doc": cand, "queue": queue, "log": [f"{parser.name}: 문서 전체를 다시 읽어 교체"]}
                return {"queue": queue, "log": [f"{parser.name}: 다시 읽었지만 나아지지 않아 유지"]}
            pages = {p for p in bad if p is not None}
            cand = parser.parse(state["path"], pages=pages)
            cand_report = inspect(cand, pages=pages, min_coverage=min_coverage, **facts)
            fixed = pages - {p for p in cand_report.bad_pages if p is not None}
            msg = f"{parser.name}: {sorted(pages)}쪽 다시 읽음 → {sorted(fixed) or '없음'}쪽 교체"
            return {"doc": doc.replace_pages(cand, fixed), "queue": queue, "log": [msg]}
        except Exception as e:
            return {"queue": queue, "log": [f"{parser.name}: 실패 ({type(e).__name__}: {e})"]}

    def make_chunks(state: IngestState) -> dict:
        chunks = chunk_doc(state["doc"], **chunk_options)
        log = [f"청킹: 조각 {len(chunks)}개"]
        if not state["report"].ok:
            log.append("주의: 검수를 통과하지 못한 쪽이 남아 있습니다 → " + state["report"].summary())
        return {"chunks": chunks, "log": log}

    def enrich(state: IngestState) -> dict:
        chunks = summarize_tables(state["chunks"], llm)
        n = sum(1 for c in chunks if c.meta.get("summary"))
        return {"chunks": chunks, "log": [f"표 요약 {n}개 추가"]}

    g = StateGraph(IngestState)
    g.add_node("route", route)
    g.add_node("parse", parse)
    g.add_node("inspect", check)
    g.add_node("repair", repair)
    g.add_node("chunk", make_chunks)
    g.add_edge(START, "route")
    g.add_edge("route", "parse")
    g.add_edge("parse", "inspect")
    g.add_conditional_edges("inspect", decide, {"repair": "repair", "chunk": "chunk"})
    g.add_edge("repair", "inspect")
    if llm is not None:
        g.add_node("enrich", enrich)
        g.add_edge("chunk", "enrich")
        g.add_edge("enrich", END)
    else:
        g.add_edge("chunk", END)
    return g.compile()


def ingest(path: str | Path, **options: Any) -> IngestResult:
    """파일 하나를 읽고 → 검수하고 → 고치고 → 잘라서 돌려준다."""
    out = build_ingest_graph(**options).invoke({"path": str(path), "log": []})
    return IngestResult(doc=out["doc"], report=out["report"], chunks=out["chunks"], log=out["log"])
