"""파싱 평가: "이 문서에서 이 내용이 제대로 읽혔는가"를 숫자로 낸다.

평가 파일(JSON) 예:
[
  {
    "file": "samples/사업계획서.pdf",
    "expect": ["추진 배경", "총사업비"],            // 결과 어딘가에 있어야 하는 문구
    "same_row": [["영업이익", "210"]]               // 표의 같은 행에 함께 있어야 하는 값들
  }
]
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .graph import ingest
from .markdown import table_rows
from .schema import ParsedDoc


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s)


def _row_hit(doc: ParsedDoc, values: list[str]) -> bool:
    want = [_norm(v) for v in values]
    for b in doc.blocks:
        if b.kind != "table":
            continue
        rows = table_rows(b.text) or [[line] for line in b.text.splitlines()]
        for row in rows:
            cells = [_norm(c) for c in row]
            joined = "".join(cells)
            if all(any(w == c for c in cells) or (len(cells) == 1 and w in joined) for w in want):
                return True
    return False


@dataclass
class CaseResult:
    file: str
    engine: str
    quality: float
    text_hit: int
    text_total: int
    row_hit: int
    row_total: int
    missed: list[str] = field(default_factory=list)


@dataclass
class EvalReport:
    cases: list[CaseResult]

    @property
    def text_recall(self) -> float:
        total = sum(c.text_total for c in self.cases)
        return sum(c.text_hit for c in self.cases) / total if total else 1.0

    @property
    def row_accuracy(self) -> float:
        total = sum(c.row_total for c in self.cases)
        return sum(c.row_hit for c in self.cases) / total if total else 1.0

    def table(self) -> str:
        lines = ["| 파일 | 엔진 | 검수 점수 | 문구 | 표 같은 행 | 놓친 것 |", "|---|---|---|---|---|---|"]
        for c in self.cases:
            lines.append(
                f"| {Path(c.file).name} | {c.engine} | {c.quality:.2f} | {c.text_hit}/{c.text_total} "
                f"| {c.row_hit}/{c.row_total} | {', '.join(c.missed) or '-'} |"
            )
        lines.append(f"\n문구 재현율 {self.text_recall:.1%} · 표 행 정확도 {self.row_accuracy:.1%}")
        return "\n".join(lines)


def run(cases_file: str | Path, **ingest_options: Any) -> EvalReport:
    cases_file = Path(cases_file)
    cases = json.loads(cases_file.read_text(encoding="utf-8"))
    results = []
    for case in cases:
        path = (cases_file.parent / case["file"]).resolve()
        res = ingest(path, **ingest_options)
        body = _norm(res.doc.markdown())
        missed = []
        text_hit = 0
        for phrase in case.get("expect", []):
            if _norm(phrase) in body:
                text_hit += 1
            else:
                missed.append(phrase)
        row_hit = 0
        for values in case.get("same_row", []):
            if _row_hit(res.doc, values):
                row_hit += 1
            else:
                missed.append(" + ".join(values))
        results.append(
            CaseResult(
                file=str(path),
                engine=res.doc.engine,
                quality=res.report.score,
                text_hit=text_hit,
                text_total=len(case.get("expect", [])),
                row_hit=row_hit,
                row_total=len(case.get("same_row", [])),
                missed=missed,
            )
        )
    return EvalReport(results)
