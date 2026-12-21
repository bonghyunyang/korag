# -*- coding: utf-8 -*-
"""검수 실패 문서를 로컬 OCR 비전으로 다시 수집한다. 실행: python tests/realdocs/rerun_with_ocr.py"""
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

if "--gemini" in sys.argv:
    from gemini_vision import gemini_vision as vision_fn  # noqa: E402
else:
    from ocr_vision import ocr_vision as vision_fn  # noqa: E402

from korag import ingest  # noqa: E402

CACHE = HERE.parent.parent / "realdocs_cache"
OUT = CACHE / "_results"

TARGETS = ["medical_kafm", "law_tax_2024", "commerce_mezzo"]


def main() -> None:
    manifest = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    for d in manifest["docs"]:
        if d["id"] not in TARGETS:
            continue
        path = CACHE / d["domain"] / d["file"]
        t0 = time.time()
        res = ingest(path, vision=vision_fn, ocr=False)  # 내장 로컬 OCR이 먼저 고치지 않게 (이 하네스 자체를 재기 위해)
        dt = time.time() - t0
        print(f"\n== {d['id']} ({dt:.0f}초) ==")
        print("\n".join(res.log))
        print("최종:", res.doc.engine, "/", res.report.summary())
        (OUT / f"{d['id']}.md").write_text(res.doc.markdown(page_marks=True), encoding="utf-8")
        (OUT / f"{d['id']}.chunks.jsonl").write_text(
            "\n".join(json.dumps({"text": c.text, "meta": c.meta}, ensure_ascii=False) for c in res.chunks),
            encoding="utf-8")


if __name__ == "__main__":
    main()
