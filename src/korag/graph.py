"""LangGraph 수집 그래프.

    route → parse → inspect ─┬─(통과 또는 남은 엔진 없음)→ chunk → [enrich] → 끝
                 ▲           └─(문제 있는 쪽 있음)→ repair ─┐
                 └──────────────────────────────────────────┘

repair는 문제 있는 쪽만 다음 엔진으로 다시 읽고, 나아진 쪽만 갈아 끼운다.

PDF 엔진 순서와 `ocr`·`vision`·`engines` 정책:
  - 기본: opendataloader → pymupdf → pypdfium2 → ocr(로컬 OCR) → vision(비전 모델). 설치·지정된 것만 쓴다
  - pypdfium2는 자바·AGPL 없이 PDF의 글자만 읽는 fallback이다(표는 평문). 스캔 쪽은 ocr·vision으로 넘어간다
  - ocr="auto"(기본)는 설치된 OCR 엔진이 있을 때만 끼운다. 없으면 예전과 똑같이 scan_page 경고로 끝난다
  - OCR이 먼저 고치고, 그래도 남은 쪽만 비전 모델이 맡는다 (비용 절감)
  - PPTX도 같다: pptx → ocr → vision. 글 없이 그림만 있는 장의 그림을 읽는다
  - engines=를 직접 주면 그 목록만 그대로 쓴다 (ocr·vision을 덧붙이지 않는다). OCR도 쓰려면
    목록에 OcrParser(엔진)를 넣는다
"""

from __future__ import annotations

import operator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Annotated, Any, Iterable, TypedDict

from langgraph.graph import END, START, StateGraph

from . import pdfutil
from .chunking import chunk as chunk_doc
from .enrich import summarize_tables
from .parsers import NoEngineError, VisionParser, engines_for
from .parsers.ocr import OcrParser, resolve_ocr
from .parsers.base import Parser
from .parsers.office import PptxParser, picture_slides
from .quality import inspect
from .schema import Block, Chunk, ParsedDoc, QualityReport


class IngestState(TypedDict, total=False):
    path: str
    queue: list[Any]  # 아직 안 써 본 엔진들
    facts: dict  # PDF 텍스트 레이어 등 검수 기준
    doc: ParsedDoc
    report: QualityReport
    chunks: list[Chunk]
    vision_pages: list[int]  # 고치기 단계에서 비전이 이미 통째로 읽은 쪽 (그림 설명에서 또 부르지 않는다)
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
    ocr: Any = "auto",
    llm: Any = None,
    engines: list[Parser] | None = None,
    min_coverage: float = 0.7,
    describe_images: bool = False,
    chunk_options: dict | None = None,
):
    """수집 그래프를 만든다.

    vision: 그림을 읽을 수 있는 채팅 모델(또는 `(png, prompt) -> str` 함수). 주면 마지막 수단으로 쓴다.
    ocr: 로컬 OCR. "auto"(기본, 설치된 것 중 첫 번째·없으면 끔) · 이름("rapidocr") · 엔진 객체 ·
        `png -> str` 함수 · False/"none"(끄기). PDF·PPTX에서 검수에 걸린 쪽만 읽고, 비전보다 먼저 쓴다.
    llm: 표 요약용 채팅 모델. 주면 표 조각에 요약을 붙인다.
    engines: 시도할 엔진을 직접 지정(순서대로). 안 주면 설치된 엔진에서 자동 선택.
    describe_images: True면 글이 있으면서 그림도 있는 PDF 쪽의 차트·도표를 비전 모델로 설명해 붙인다.
        (글자 검수를 통과한 쪽의 그림 속 숫자까지 검색되게 할 때. 그림 있는 쪽마다 비전 호출 = 비용 증가)
    """
    chunk_options = chunk_options or {}
    ocr_engine = resolve_ocr(ocr)  # 잘못된 이름은 여기서 바로 오류

    def route(state: IngestState) -> dict:
        path = state["path"]
        if not Path(path).is_file():
            raise FileNotFoundError(path)
        extra: dict[str, Parser] = {}
        if ocr_engine is not None:
            extra["ocr"] = OcrParser(ocr_engine)
        if vision is not None:
            extra["vision"] = VisionParser(vision)
        queue = list(engines) if engines else engines_for(path, extra)
        if not queue:
            raise NoEngineError(
                f"{Path(path).suffix} 파일을 읽을 엔진이 없습니다. `korag doctor`로 설치 상태를 확인하세요."
            )
        facts: dict = {}
        log = ["엔진 순서: " + " → ".join(p.name for p in queue)]
        suffix = Path(path).suffix.lower()
        if suffix == ".pptx" and PptxParser().available():
            try:
                facts = {"image_pages": picture_slides(path)}
            except Exception as e:  # 손상된 파일 등
                return {"queue": queue, "facts": facts, "log": [f"슬라이드 그림 확인 실패: {e}"]}
        if suffix == ".pdf" and pdfutil.available():
            try:
                facts = {"raw_text": pdfutil.text_layer(path), "image_pages": pdfutil.image_pages(path),
                         "blank_pages": pdfutil.blank_pages(path)}
                if facts["blank_pages"]:
                    log.append(f"원본이 빈 쪽: {sorted(facts['blank_pages'])} (그려진 것이 없음)")
            except Exception as e:  # 암호 걸린 PDF 등
                facts = {}
                return {"queue": queue, "facts": facts, "log": [f"텍스트 레이어 확인 실패: {e}"]}
        return {"queue": queue, "facts": facts, "log": log}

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
        if isinstance(parser, (OcrParser, VisionParser)):  # 그림으로 읽어서 나아질 쪽만 스스로 고른다
            bad = parser.targets(doc, report)
            if not bad:
                return {"queue": queue, "log": [f"{parser.name}: 맡을 쪽 없음 (그림으로 다시 읽어 고칠 문제가 아니다)"]}
        try:
            def _also_done(out: dict, pages: set[int]) -> dict:
                """비전이 다시 읽은 쪽을 기록한다 → 그림 설명(describe)이 같은 쪽을 또 비전에 넘기지 않게."""
                if isinstance(parser, VisionParser) and pages:
                    out["vision_pages"] = sorted(set(state.get("vision_pages") or []) | pages)
                return out

            if None in bad:  # 쪽 개념이 없는 문서는 통째로 다시 읽는다
                cand = parser.parse(state["path"])
                cand_report = inspect(cand, min_coverage=min_coverage, **facts)
                if cand_report.score > report.score:
                    pages = {b.page for b in cand.blocks if b.page is not None}
                    return _also_done({"doc": cand, "queue": queue, "log": [f"{parser.name}: 문서 전체를 다시 읽어 교체"]}, pages)
                return {"queue": queue, "log": [f"{parser.name}: 다시 읽었지만 나아지지 않아 유지"]}
            pages = {p for p in bad if p is not None}
            cand = parser.parse(state["path"], pages=pages)
            cand_report = inspect(cand, pages=pages, min_coverage=min_coverage, **facts)

            def _nchars(d: ParsedDoc, p: int) -> int:
                return sum(len(t) for b in d.page_blocks(p) for t in b.content.split())

            # 아무것도 못 읽은 쪽은 '문제 없음'으로 나와도 고친 것이 아니다 — 갈아 끼우면 있던 글이 사라진다
            fixed = {p for p in pages - cand_report.bad_pages if _nchars(cand, p)}
            # 완전히 통과하지 못해도, 깨짐 없이 내용이 늘었으면 부분 개선으로 받아들인다.
            # (예: 글이 거의 없는 그림 표지를 비전이 읽으면 제목 한 줄만 나온다 — 없는 것보다 낫다)
            broken = {"broken_chars", "jamo_split", "mojibake", "wrong_script"}
            improved = set()
            for p in pages - fixed:
                codes = {i.code for i in cand_report.issues if i.page == p and i.severe}
                if not (codes & broken) and _nchars(cand, p) > _nchars(doc, p):
                    improved.add(p)
            msg = f"{parser.name}: {sorted(pages)}쪽 다시 읽음 → {sorted(fixed) or '없음'}쪽 교체"
            if improved:
                msg += f", {sorted(improved)}쪽 부분 개선"
            log = [msg] + [f"{parser.name}: {e}" for e in cand.meta.get("page_errors", [])]
            if isinstance(parser, OcrParser):
                log.append(f"OCR({parser.engine.name}): {len(pages)}쪽 읽어 {len(fixed | improved)}쪽 고침")
            return _also_done({"doc": doc.replace_pages(cand, fixed | improved), "queue": queue, "log": log}, fixed | improved)
        except Exception as e:
            return {"queue": queue, "log": [f"{parser.name}: 실패 ({type(e).__name__}: {e})"]}

    IMAGE_PROMPT = (
        "이 문서 쪽에 있는 차트·그래프·도표·인포그래픽만 설명해 주세요.\n"
        "- 각 그림마다: 제목(문항이면 'Q. …'까지)과 무엇을 조사·비교한 것인지(대상과 지표: 예: 이용률·비율·순위·금액)를 한 문장으로 적습니다.\n"
        "- 그림 안의 항목 이름·수치·단위·순위를 빠짐없이 적고, 표는 마크다운 표로 옮깁니다. 합쳐진 칸은 값을 칸마다 채웁니다.\n"
        "- 본문 텍스트는 옮기지 않습니다. 로고·장식은 무시합니다.\n"
        "- 설명할 그림이 없으면 '없음' 한 단어만 출력합니다."
    )

    def describe(state: IngestState) -> dict:
        """글자 검수는 통과했지만 그림도 있는 쪽: 차트 속 숫자를 비전으로 뽑아 image 블록으로 붙인다."""
        doc = state["doc"]
        image_pages = state.get("facts", {}).get("image_pages") or set()
        if not image_pages or Path(state["path"]).suffix.lower() != ".pdf" or not pdfutil.available():
            return {"log": []}
        vp = VisionParser(vision, prompt=IMAGE_PROMPT)
        blocks = list(doc.blocks)
        added, stopped = [], []
        already = set(state.get("vision_pages") or [])  # 고치기 단계에서 비전이 이미 읽은 쪽
        for p in sorted(image_pages):
            if p in already:
                continue
            page_blocks = doc.page_blocks(p)
            text_n = sum(len(t) for b in page_blocks for t in b.text.split())
            if text_n < 20:  # 스캔·빈 쪽은 repair(전체 비전)의 몫
                continue
            if any(b.kind == "image" and b.text for b in page_blocks):  # 이미 설명 있음
                continue
            try:
                desc = vp._read(pdfutil.render_png(state["path"], p, 2.0)).strip()
            except Exception as e:
                stopped = [f"그림 설명 중단 ({type(e).__name__}: {e}) — {p}쪽부터"]  # 앞에서 얻은 설명은 살린다
                break
            if desc and not desc.startswith("없음"):
                idx = max(i for i, b in enumerate(blocks) if b.page == p)
                blocks.insert(idx + 1, Block("image", desc, page=p))
                added.append(p)
        if not added:
            return {"log": stopped or ["그림 설명: 추가할 쪽 없음"]}
        return {"doc": replace(doc, blocks=blocks), "log": [f"그림 설명 추가: {added}쪽"] + stopped}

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
    if describe_images and vision is not None:
        g.add_node("describe", describe)
        g.add_conditional_edges("inspect", decide, {"repair": "repair", "chunk": "describe"})
        g.add_edge("describe", "chunk")
    else:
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


@dataclass
class BatchResult:
    """대량 수집 결과. 실패를 조용히 버리지 않는 게 요점이다."""

    results: list[IngestResult]              # 읽힌 문서 (경고 포함 — report.ok로 구분)
    failures: list[tuple[str, Exception]]    # (경로, 예외) — 문서 단위로 격리된 실패
    skipped: list[str] = field(default_factory=list)  # 폴더 모드에서 지원 외 확장자

    @property
    def chunks(self) -> list[Chunk]:
        """전체 조각 — 그대로 인덱스·벡터DB에 넣으면 된다."""
        return [c for r in self.results for c in r.chunks]

    def summary(self) -> str:
        ok = sum(1 for r in self.results if r.report.ok)
        warned = len(self.results) - ok
        head = f"문서 {len(self.results) + len(self.failures)}개: 통과 {ok} · 경고 {warned} · 실패 {len(self.failures)}"
        if self.skipped:
            head += f" · 건너뜀 {len(self.skipped)}(지원 외 형식)"
        lines = [head]
        lines += [f"  실패 {p}: {type(e).__name__}: {e}" for p, e in self.failures]
        lines += [f"  경고 {r.doc.source}: {r.report.summary()}" for r in self.results if not r.report.ok]
        return "\n".join(lines)


def ingest_many(src: str | Path | Iterable[str | Path], **options: Any) -> BatchResult:
    """폴더(하위 폴더 포함)나 파일 하나, 경로 목록을 전부 수집한다.

    한 파일의 실패가 전체를 멈추지 않고, 실패·경고가 요약(summary)에 모인다.
    폴더 모드에서는 지원 외 확장자를 건너뛰고(skipped에 기록), 경로를 직접 준 목록에서는
    전부 시도해 안 읽히면 failures에 남는다. 그래프는 한 번만 만들어 재사용한다.
    """
    from .parsers.base import DEFAULT_ORDER

    skipped: list[str] = []
    if isinstance(src, (str, Path)) and Path(src).is_dir():
        paths = []
        for p in sorted(Path(src).rglob("*")):
            if p.is_file():
                (paths if p.suffix.lower() in DEFAULT_ORDER else skipped).append(p)
        skipped = [str(p) for p in skipped]
    else:  # 경로 하나(문자열)를 그대로 돌면 글자마다 파일로 여긴다
        paths = [Path(p) for p in ([src] if isinstance(src, (str, Path)) else src)]

    graph = build_ingest_graph(**options)
    results: list[IngestResult] = []
    failures: list[tuple[str, Exception]] = []
    for p in paths:
        try:
            out = graph.invoke({"path": str(p), "log": []})
            results.append(IngestResult(doc=out["doc"], report=out["report"], chunks=out["chunks"], log=out["log"]))
        except Exception as e:  # 파일 단위 격리 — 무엇이 왜 실패했는지는 반드시 남는다
            failures.append((str(p), e))
    return BatchResult(results, failures, skipped)
