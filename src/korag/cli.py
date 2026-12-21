"""명령줄 도구: korag parse | ingest | eval | doctor"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="korag", description="한국 문서를 RAG용으로 읽고 검수하고 자른다")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ocr_help = 'PDF 스캔 쪽을 읽을 로컬 OCR: auto(기본, 설치된 것) · none(끄기) · 엔진 이름(예: rapidocr)'

    p = sub.add_parser("parse", help="문서를 마크다운으로 바꾼다")
    p.add_argument("file")
    p.add_argument("-o", "--out")
    p.add_argument("--ocr", default="auto", help=ocr_help)

    p = sub.add_parser("ingest", help="문서를 조각(JSONL)으로 만든다")
    p.add_argument("file")
    p.add_argument("-o", "--out")
    p.add_argument("--max-chars", type=int, default=1200)
    p.add_argument("--ocr", default="auto", help=ocr_help)

    p = sub.add_parser("eval", help="평가 파일로 파싱 정확도를 잰다")
    p.add_argument("cases")

    sub.add_parser("doctor", help="설치된 엔진을 확인한다")
    args = ap.parse_args(argv)

    if args.cmd == "doctor":
        from .parsers import ocr_status, resolve_ocr, status

        for name, ok in status().items():
            print(f"{'O' if ok else 'X'}  {name}")
        for name, ok in ocr_status().items():
            hint = "" if ok else '  (pip install "korag[ocr]")' if name == "rapidocr" else ""
            print(f"{'O' if ok else 'X'}  ocr:{name}{hint}")
        auto = resolve_ocr("auto")
        print(f"-  ocr=\"auto\" → {auto.name if auto else '없음 (스캔 쪽은 경고만 남는다)'}")
        print("-  vision (모델을 넘기면 사용: ingest(path, vision=모델))")
        return 0

    if args.cmd == "eval":
        from . import evalset

        print(evalset.run(args.cases).table())
        return 0

    from .graph import ingest

    options: dict = {"ocr": args.ocr}
    if args.cmd == "ingest":
        options["chunk_options"] = {"max_chars": args.max_chars}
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


if __name__ == "__main__":
    raise SystemExit(main())
