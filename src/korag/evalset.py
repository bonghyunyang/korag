"""파싱 평가: "이 문서에서 이 내용이 제대로 읽혔는가"를 숫자로 낸다.

두 가지 평가 파일을 받는다.

1) 간단한 목록 (예전 형식, `korag eval 파일.json`)
[
  {
    "file": "samples/사업계획서.pdf",
    "expect": ["추진 배경", "총사업비"],            // 결과 어딘가에 있어야 하는 문구
    "same_row": [["영업이익", "210"]]               // 표의 같은 행에 함께 있어야 하는 값들
  }
]

2) 판정용 정답표 (`korag eval cases.json --gate`)
{
  "reviewed_by": "검토한 사람", "reviewed_at": "2026-12-05", "normalization": "nfkc-dot-ws-v1",
  "documents": [
    {"doc": "press-01", "category": "보도자료", "has_table": true,
     "files": ["../../.realdocs/press-01.hwpx", "../../.realdocs/press-01.pdf"],
     "expect": ["…"], "same_row": [["항목", "값"]], "note": "메모"}
  ]
}
- 사람이 검토한 정답표만 받는다. 이름이 *.draft.json이거나 검토자 정보가 없으면 거부한다.
- 한 문서에 파일이 둘(HWPX+PDF 쌍)이면 두 파일이 모두 통과해야 그 문서가 통과한다.
- "놓친 실패": 정답표로 보면 실패인데 검수(report.ok)는 통과라고 한 파일. 파일 단위로 센다.
"""

from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from .graph import ingest
from .markdown import table_rows
from .schema import ParsedDoc

NORMALIZATION = "nfkc-dot-ws-v1"

# 가운뎃점처럼 보이는 글자들을 U+00B7 하나로 맞춘다.
# U+318D(ㆍ)는 NFKC를 거치면 U+119E가 되므로 둘 다 넣고, NFKC 앞뒤로 두 번 바꾼다.
_DOT = str.maketrans(
    {
        "\u318d": "\u00b7",
        "\u119e": "\u00b7",
        "\u2027": "\u00b7",
        "\u30fb": "\u00b7",
        "\u2219": "\u00b7",
        "\u22c5": "\u00b7",
        "\uff65": "\u00b7",
    }
)
_WS = re.compile(r"\s+")
_JAMO = re.compile(r"[\u1100-\u11ff]")


def normalize_text(s: str) -> str:
    """정답표와 엔진 결과를 비교하기 전에 양쪽에 똑같이 적용하는 정규화(nfkc-dot-ws-v1).

    전각 숫자·괄호·㈜ 같은 호환 문자를 NFKC로 통일하고, 가운뎃점 변형을 ·로 맞추고, 공백을 지운다.
    """
    return _WS.sub("", unicodedata.normalize("NFKC", s.translate(_DOT)).translate(_DOT))


def _row_hit(doc: ParsedDoc, values: list[str]) -> bool:
    want = [normalize_text(v) for v in values]
    for b in doc.blocks:
        if b.kind != "table":
            continue
        rows = table_rows(b.text) or [[line] for line in b.text.splitlines()]
        for row in rows:
            cells = [normalize_text(c) for c in row]
            joined = "".join(cells)
            if all(any(w == c for c in cells) or (len(cells) == 1 and w in joined) for w in want):
                return True
    return False


# ---------------------------------------------------------------- 판정 기준


@dataclass(frozen=True)
class Gate:
    """0단계 진행/멈춤 판정 기준. 기본값이 합의된 기준이다."""

    min_recall: float = 0.9
    min_row: float = 0.8
    min_pass_docs: int = 7
    expected_docs: int = 10
    expected_files: int = 13
    max_missed_failures: int = 0
    expect_range: tuple[int, int] = (5, 10)
    same_row_range_if_table: tuple[int, int] = (2, 3)


class GateInputError(ValueError):
    """판정용 정답표가 형식에 맞지 않는다. 채점하지 않는다."""


def load_gate_cases(path: str | Path, gate: Gate = Gate()) -> list[dict]:
    """사람이 검토한 판정용 정답표를 읽고 검사한다. 어긋나면 GateInputError."""
    path = Path(path)
    if path.name.endswith(".draft.json"):
        raise GateInputError(f"{path.name}: draft 정답표는 채점하지 않습니다. 사람이 검토한 cases.json을 쓰세요.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise GateInputError(f"{path}: 읽을 수 없습니다 ({e})") from e
    if not isinstance(data, dict) or not isinstance(data.get("documents"), list):
        raise GateInputError(f"{path.name}: 'documents' 목록이 있는 판정용 형식이 아닙니다.")
    for key in ("reviewed_by", "reviewed_at"):
        if not str(data.get(key) or "").strip():
            raise GateInputError(f"{path.name}: '{key}'가 비어 있습니다. 사람이 검토한 뒤 채워야 합니다.")
    if data.get("normalization") != NORMALIZATION:
        raise GateInputError(f"{path.name}: normalization은 '{NORMALIZATION}'이어야 합니다.")

    docs = data["documents"]
    errors: list[str] = []
    seen_ids: set[str] = set()
    seen_files: set[str] = set()
    n_files = 0
    lo, hi = gate.expect_range
    rlo, rhi = gate.same_row_range_if_table
    for i, d in enumerate(docs):
        name = str(d.get("doc") or f"#{i + 1}")
        if not d.get("doc"):
            errors.append(f"{name}: 'doc'가 없습니다")
        elif name in seen_ids:
            errors.append(f"{name}: 같은 doc 이름이 두 번 있습니다")
        seen_ids.add(name)
        files = d.get("files")
        if not isinstance(files, list) or not files:
            errors.append(f"{name}: 'files'가 비어 있습니다")
            files = []
        for f in files:
            n_files += 1
            resolved = str((path.parent / f).resolve())
            if resolved in seen_files:
                errors.append(f"{name}: 파일이 중복됩니다 ({f})")
            seen_files.add(resolved)
            if not Path(resolved).is_file():
                errors.append(f"{name}: 파일이 없습니다 ({f})")
        expect = d.get("expect") or []
        if not lo <= len(expect) <= hi:
            errors.append(f"{name}: expect는 {lo}~{hi}개여야 합니다 (지금 {len(expect)}개)")
        if not isinstance(d.get("has_table"), bool):
            errors.append(f"{name}: has_table(true/false)이 없습니다")
        else:
            rows = d.get("same_row") or []
            if d["has_table"] and not rlo <= len(rows) <= rhi:
                errors.append(f"{name}: 표가 있으면 same_row는 {rlo}~{rhi}개여야 합니다 (지금 {len(rows)}개)")
            if not d["has_table"] and rows:
                errors.append(f"{name}: has_table=false인데 same_row가 있습니다")
    if len(docs) != gate.expected_docs:
        errors.append(f"문서 수가 {len(docs)}개입니다. {gate.expected_docs}개여야 합니다")
    if n_files != gate.expected_files:
        errors.append(f"파일 수가 {n_files}개입니다. {gate.expected_files}개여야 합니다")
    if errors:
        raise GateInputError(f"{path.name}: 정답표가 형식에 맞지 않습니다\n- " + "\n- ".join(errors))
    return docs


# ---------------------------------------------------------------- 결과


@dataclass
class CaseResult:
    file: str  # 평가 파일 기준 상대경로
    engine: str
    quality: float
    text_hit: int
    text_total: int
    row_hit: int
    row_total: int
    missed: list[str] = field(default_factory=list)
    doc: str = ""
    ok: bool = False  # 최종 검수 결과(report.ok)
    summary: str = ""
    error: str | None = None  # 읽다가 난 예외. 있으면 실패로 센다
    bad_pages: list[int | None] = field(default_factory=list)
    missed_pages: dict[str, list[int]] = field(default_factory=dict)  # 놓친 문구 → 텍스트 레이어상의 쪽(PDF만)
    jamo_in_output: bool = False  # 출력에 조합형 자모가 있음 → 정규화로만 맞았을 수 있음(참고)
    log: list[str] = field(default_factory=list)

    @property
    def text_rate(self) -> float:
        return self.text_hit / self.text_total if self.text_total else 1.0

    @property
    def row_rate(self) -> float | None:
        return self.row_hit / self.row_total if self.row_total else None

    @property
    def overlap_pages(self) -> list[int]:
        """놓친 문구가 있는 쪽 중 검수도 문제라고 본 쪽(참고용, 판정에는 쓰지 않는다)."""
        missed = {p for pages in self.missed_pages.values() for p in pages}
        return sorted(missed & {p for p in self.bad_pages if p is not None})

    def passed(self, gate: Gate) -> bool:
        if self.error is not None or self.text_rate < gate.min_recall:
            return False
        return self.row_rate is None or self.row_rate >= gate.min_row

    def missed_failure(self, gate: Gate) -> bool:
        return not self.passed(gate) and self.ok and self.error is None


@dataclass
class DocResult:
    doc: str
    files: list[CaseResult]
    passed: bool


@dataclass
class EvalReport:
    cases: list[CaseResult]
    meta: dict = field(default_factory=dict)  # reviewed_by 등 정답표 머리 정보

    @property
    def text_recall(self) -> float:
        total = sum(c.text_total for c in self.cases)
        return sum(c.text_hit for c in self.cases) / total if total else 1.0

    @property
    def row_accuracy(self) -> float:
        total = sum(c.row_total for c in self.cases)
        return sum(c.row_hit for c in self.cases) / total if total else 1.0

    def doc_results(self, gate: Gate) -> list[DocResult]:
        order: list[str] = []
        groups: dict[str, list[CaseResult]] = {}
        for c in self.cases:
            key = c.doc or c.file
            if key not in groups:
                order.append(key)
                groups[key] = []
            groups[key].append(c)
        return [DocResult(k, groups[k], all(c.passed(gate) for c in groups[k])) for k in order]

    def missed_failures(self, gate: Gate) -> list[CaseResult]:
        return [c for c in self.cases if c.missed_failure(gate)]

    def verdict(self, gate: Gate) -> Literal["go", "no-go"]:
        passed = sum(1 for d in self.doc_results(gate) if d.passed)
        missed = len(self.missed_failures(gate))
        return "go" if passed >= gate.min_pass_docs and missed <= gate.max_missed_failures else "no-go"

    def to_dict(self, gate: Gate, env: dict | None = None) -> dict:
        docs = self.doc_results(gate)
        return {
            "verdict": self.verdict(gate),
            "passed_docs": sum(1 for d in docs if d.passed),
            "total_docs": len(docs),
            "missed_failures": len(self.missed_failures(gate)),
            "total_files": len(self.cases),
            "gate": asdict(gate),
            "gate_is_default": gate == Gate(),  # 합의된 기준 그대로 판정했는지(K2)
            "normalization": NORMALIZATION,
            "cases_meta": self.meta,
            "env": env or {},
            "documents": [
                {
                    "doc": d.doc,
                    "passed": d.passed,
                    "files": [
                        {
                            "file": c.file,
                            "engine": c.engine,
                            "ok": c.ok,
                            "quality": round(c.quality, 4),
                            "summary": c.summary,
                            "error": c.error,
                            "text_hit": c.text_hit,
                            "text_total": c.text_total,
                            "text_rate": round(c.text_rate, 4),
                            "row_hit": c.row_hit,
                            "row_total": c.row_total,
                            "row_rate": None if c.row_rate is None else round(c.row_rate, 4),
                            "passed": c.passed(gate),
                            "missed_failure": c.missed_failure(gate),
                            "missed": c.missed,
                            "missed_pages": c.missed_pages,
                            "bad_pages": c.bad_pages,
                            "overlap_pages": c.overlap_pages,
                            "jamo_in_output": c.jamo_in_output,
                            "log": c.log,
                        }
                        for c in d.files
                    ],
                }
                for d in docs
            ],
        }

    def table(self, gate: Gate | None = None) -> str:
        if gate is None:
            lines = ["| 파일 | 엔진 | 검수 점수 | 문구 | 표 같은 행 | 놓친 것 |", "|---|---|---|---|---|---|"]
            for c in self.cases:
                err = f" (오류: {c.error})" if c.error else ""
                lines.append(
                    f"| {Path(c.file).name} | {c.engine}{err} | {c.quality:.2f} | {c.text_hit}/{c.text_total} "
                    f"| {c.row_hit}/{c.row_total} | {', '.join(c.missed) or '-'} |"
                )
            lines.append(f"\n문구 재현율 {self.text_recall:.1%} · 표 행 정확도 {self.row_accuracy:.1%}")
            return "\n".join(lines)

        lines = [
            "| 문서 | 파일 | 엔진 | 검수 ok | 검수 점수 | 문구 | 같은 행 | 판정 | 놓친 실패 | 겹침 | 놓친 것 |",
            "|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for d in self.doc_results(gate):
            for c in d.files:
                row = "n/a" if c.row_rate is None else f"{c.row_hit}/{c.row_total}"
                engine = f"오류: {c.error}" if c.error else c.engine
                if c.jamo_in_output:
                    engine += " (자모 포함: 정규화로만 일치했을 수 있음)"
                lines.append(
                    f"| {d.doc} | {Path(c.file).name} | {engine} | {'O' if c.ok else 'X'} | {c.quality:.2f} "
                    f"| {c.text_hit}/{c.text_total} | {row} | {'통과' if c.passed(gate) else '실패'} "
                    f"| {'예' if c.missed_failure(gate) else '-'} | {', '.join(map(str, c.overlap_pages)) or '-'} "
                    f"| {', '.join(c.missed) or '-'} |"
                )
        docs = self.doc_results(gate)
        lines.append(
            f"\n통과 문서 {sum(1 for d in docs if d.passed)}/{len(docs)} · 놓친 실패 "
            f"{len(self.missed_failures(gate))}/{len(self.cases)} · 판정: {self.verdict(gate)}"
        )
        return "\n".join(lines)

    def failure_report(self, gate: Gate, env: dict | None = None) -> str:
        """멈춤(no-go)일 때 사람이 다음 계획을 정할 수 있게 실패를 정리한다. 자동으로 고치지 않는다."""
        env = env or {}
        docs = self.doc_results(gate)
        title = "진행 (go)" if self.verdict(gate) == "go" else "멈춤 (no-go)"
        env_line = " · ".join(f"{k} {v}" for k, v in env.items() if v)
        out = [
            f"# 0단계 결과: {title}",
            f"- 통과 문서 {sum(1 for d in docs if d.passed)}/{len(docs)} · 놓친 실패 "
            f"{len(self.missed_failures(gate))}/{len(self.cases)} · 정규화 {NORMALIZATION}",
        ]
        if env_line:
            out.append(f"- 판정 환경: {env_line}")
        if self.meta:
            out.append(f"- 정답표 검토: {self.meta.get('reviewed_by')} ({self.meta.get('reviewed_at')})")
        out += ["", "## 결과표", "", self.table(gate), "", "## 실패 목록"]
        kinds: dict[str, list[str]] = {}
        for d in docs:
            for c in d.files:
                if c.passed(gate):
                    continue
                types = []
                if c.error:
                    types.append("엔진 오류")
                if c.text_rate < gate.min_recall:
                    types.append("누락 문구")
                if c.row_rate is not None and c.row_rate < gate.min_row:
                    types.append("표 행 깨짐")
                if c.missed_failure(gate):
                    types.append("놓친 실패")
                for t in types:
                    kinds.setdefault(t, []).append(f"{d.doc}/{Path(c.file).name}")
                out.append(f"### {d.doc} / {Path(c.file).name} — 유형: {', '.join(types)}")
                if c.error:
                    out.append(f"- 오류: {c.error}")
                for m in c.missed:
                    pages = c.missed_pages.get(m)
                    where = f"p.{', '.join(map(str, pages))}" if pages else "쪽 정보 없음"
                    out.append(f"- 놓친 것: {m} ({where})")
                out.append(f"- 검수 결과: {'통과' if c.ok else '문제 있음'} · {c.summary}")
                out.append(f"- 엔진 기록: {' / '.join(c.log) or '-'}")
                out.append(f"- 재현: korag parse {c.file}")
        if not kinds:
            out.append("- 없음")
        out += ["", "## 깨진 유형 집계", "", "| 유형 | 건수 | 파일 |", "|---|---|---|"]
        for t, items in kinds.items():
            out.append(f"| {t} | {len(items)} | {', '.join(items)} |")
        return "\n".join(out)


# ---------------------------------------------------------------- 실행


def _rel(path: Path, base: Path) -> str:
    return unicodedata.normalize("NFC", Path(os.path.relpath(path, base)).as_posix())


def _missed_pages(path: Path, phrases: list[str]) -> dict[str, list[int]]:
    if path.suffix.lower() != ".pdf" or not phrases:
        return {}
    from . import pdfutil

    if not pdfutil.available():
        return {}
    try:
        layer = {p: normalize_text(t) for p, t in pdfutil.text_layer(str(path)).items()}
    except Exception:
        return {}
    out = {}
    for phrase in phrases:
        want = normalize_text(phrase)
        pages = sorted(p for p, t in layer.items() if want and want in t)
        if pages:
            out[phrase] = pages
    return out


def _clean_error(e: Exception, path: Path, rel: str) -> str:
    """결과 파일에 내 컴퓨터 절대경로가 남지 않게 하고, 표가 깨지지 않게 한 줄로 만든다."""
    msg = f"{type(e).__name__}: {e}".replace(str(path), rel)
    return " / ".join(line.strip() for line in msg.splitlines() if line.strip())


def _evaluate(path: Path, base: Path, doc: str, expect: list[str], same_row: list[list[str]], **opts: Any) -> CaseResult:
    rel = _rel(path, base)
    try:
        res = ingest(path, **opts)
    except Exception as e:  # 읽기 실패도 측정 결과의 일부다
        return CaseResult(
            file=rel, engine="-", quality=0.0, text_hit=0, text_total=len(expect), row_hit=0,
            row_total=len(same_row), missed=list(expect) + [" + ".join(v) for v in same_row],
            doc=doc, ok=False, error=_clean_error(e, path, rel),
        )
    raw = res.doc.markdown()
    body = normalize_text(raw)
    missed_text = [p for p in expect if normalize_text(p) not in body]
    missed_rows = [" + ".join(v) for v in same_row if not _row_hit(res.doc, v)]
    return CaseResult(
        file=rel,
        engine=res.doc.engine,
        quality=res.report.score,
        text_hit=len(expect) - len(missed_text),
        text_total=len(expect),
        row_hit=len(same_row) - len(missed_rows),
        row_total=len(same_row),
        missed=missed_text + missed_rows,
        doc=doc,
        ok=res.report.ok,
        summary=res.report.summary(),
        bad_pages=sorted(res.report.bad_pages, key=lambda p: (p is None, p or 0)),
        missed_pages=_missed_pages(path, missed_text),
        jamo_in_output=bool(_JAMO.search(raw)),
        log=list(res.log),
    )


def run(cases_file: str | Path, *, gate: Gate | None = None, **ingest_options: Any) -> EvalReport:
    """평가 파일로 채점한다. `gate`를 주면 판정용 정답표로 읽고 형식을 검사한다."""
    cases_file = Path(cases_file)
    base = cases_file.parent
    if gate is not None:
        docs = load_gate_cases(cases_file, gate)
        meta = json.loads(cases_file.read_text(encoding="utf-8"))
        meta = {k: meta.get(k) for k in ("reviewed_by", "reviewed_at", "normalization")}
        results = [
            _evaluate((base / f).resolve(), base, d["doc"], d.get("expect") or [], d.get("same_row") or [], **ingest_options)
            for d in docs
            for f in d["files"]
        ]
        return EvalReport(results, meta)

    cases = json.loads(cases_file.read_text(encoding="utf-8"))
    results = [
        _evaluate(
            (base / c["file"]).resolve(), base, Path(c["file"]).stem, c.get("expect") or [], c.get("same_row") or [],
            **ingest_options,
        )
        for c in cases
    ]
    return EvalReport(results)


def env_info() -> dict:
    """판정 환경을 결과에 남긴다(파이썬·korag 커밋·엔진 버전·자바)."""
    from importlib import metadata

    from . import __version__

    info: dict[str, Any] = {"python": platform.python_version(), "korag": __version__}
    try:
        info["korag_commit"] = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=Path(__file__).parent, capture_output=True, text=True,
            timeout=10, check=True,
        ).stdout.strip()
    except Exception:
        info["korag_commit"] = None
    for dist in ("opendataloader-pdf", "pymupdf4llm", "syhwp", "python-docx", "python-pptx", "kiwipiepy", "pypdfium2"):
        try:
            info[dist] = metadata.version(dist)
        except metadata.PackageNotFoundError:
            info[dist] = None
    try:
        out = subprocess.run(["java", "-version"], capture_output=True, text=True, timeout=20)
        info["java"] = (out.stderr or out.stdout).splitlines()[0].strip()
    except Exception:
        info["java"] = None
    return info
