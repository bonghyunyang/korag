"""명령줄 도구: korag parse | ingest | eval | doctor"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="korag", description="한국 문서를 RAG용으로 읽고 검수하고 자른다")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("parse", help="문서를 마크다운으로 바꾼다")
    p.add_argument("file")
    p.add_argument("-o", "--out")

    p = sub.add_parser("ingest", help="문서를 조각(JSONL)으로 만든다")
    p.add_argument("file")
    p.add_argument("-o", "--out")
    p.add_argument("--max-chars", type=int, default=1200)

    p = sub.add_parser("eval", help="평가 파일로 파싱 정확도를 잰다")
    p.add_argument("cases")
    p.add_argument("--json", help="결과를 JSON으로 저장할 경로")
    p.add_argument("--report", help="--gate일 때 실패 보고서(마크다운)를 저장할 경로")
    p.add_argument("--gate", action="store_true", help="사람이 검토한 정답표로 진행/멈춤을 판정 (0=진행, 1=멈춤, 2=입력 오류)")
    p.add_argument("--min-recall", type=float)
    p.add_argument("--min-row", type=float)
    p.add_argument("--min-pass", type=int)

    sub.add_parser("doctor", help="설치된 엔진을 확인한다")
    args = ap.parse_args(argv)

    if args.cmd == "doctor":
        from .parsers import status

        for name, ok in status().items():
            print(f"{'O' if ok else 'X'}  {name}")
        print("-  vision (모델을 넘기면 사용: ingest(path, vision=모델))")
        return 0

    if args.cmd == "eval":
        return _eval(args)

    from .graph import ingest

    options = {"chunk_options": {"max_chars": args.max_chars}} if args.cmd == "ingest" else {}
    res = ingest(args.file, **options)
    for line in res.log:
        print(line, file=sys.stderr)
    if args.cmd == "parse":
        text = res.doc.markdown(page_marks=True)
    else:
        text = "\n".join(json.dumps({"text": c.text, "meta": c.meta}, ensure_ascii=False) for c in res.chunks)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(f"저장: {args.out}", file=sys.stderr)
    else:
        print(text)
    return 0


def _eval(args: argparse.Namespace) -> int:
    """종료 코드: --gate면 0=진행, 1=멈춤, 2=입력 오류·예상 못 한 오류. 아니면 0=성공, 2=오류."""
    from dataclasses import replace

    from . import evalset

    gate = evalset.Gate()
    overrides = {"min_recall": args.min_recall, "min_row": args.min_row, "min_pass_docs": args.min_pass}
    gate = replace(gate, **{k: v for k, v in overrides.items() if v is not None})
    try:
        report = evalset.run(args.cases, gate=gate if args.gate else None)
        env = evalset.env_info() if (args.json or args.report) else {}
    except evalset.GateInputError as e:
        print(f"입력 오류: {e}", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"오류: {type(e).__name__}: {e}", file=sys.stderr)
        return 2

    print(report.table(gate if args.gate else None))
    if args.gate and gate != evalset.Gate():
        print("주의: 합의된 기본 기준이 아닌 값으로 판정했습니다. 0단계 공식 판정으로 쓰지 마세요.", file=sys.stderr)
    if args.json:
        data = report.to_dict(gate, env)
        if not args.gate:
            data.pop("verdict")
        Path(args.json).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"저장: {args.json}", file=sys.stderr)
    if args.gate and args.report:
        Path(args.report).write_text(report.failure_report(gate, env) + "\n", encoding="utf-8")
        print(f"저장: {args.report}", file=sys.stderr)
    if not args.gate:
        return 0
    return 0 if report.verdict(gate) == "go" else 1


if __name__ == "__main__":
    raise SystemExit(main())
