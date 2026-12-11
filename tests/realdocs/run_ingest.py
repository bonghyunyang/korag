# -*- coding: utf-8 -*-
"""실문서 전체에 korag ingest를 돌리고 결과를 요약한다. 실행: python tests/realdocs/run_ingest.py"""
import json
import time
import traceback
from pathlib import Path

from korag import ingest

HERE = Path(__file__).parent
CACHE = HERE.parent.parent / "realdocs_cache"
OUT = CACHE / "_results"


def main() -> None:
    manifest = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for d in manifest["docs"]:
        path = CACHE / d["domain"] / d["file"]
        if not path.exists():
            continue
        t0 = time.time()
        try:
            res = ingest(path)
            dt = time.time() - t0
            codes = sorted({i.code for i in res.report.issues})
            bad = sorted(p for p in res.report.bad_pages if p is not None)
            rows.append({
                "id": d["id"], "pages": d["pages"], "engine": res.doc.engine,
                "score": res.report.score, "ok": res.report.ok,
                "issues": codes, "bad_pages": bad,
                "blocks": len(res.doc.blocks), "chunks": len(res.chunks),
                "tables": sum(1 for c in res.chunks if c.meta.get("kind") == "table"),
                "sec": round(dt, 1), "log": res.log,
            })
            (OUT / f"{d['id']}.md").write_text(res.doc.markdown(page_marks=True), encoding="utf-8")
            (OUT / f"{d['id']}.chunks.jsonl").write_text(
                "\n".join(json.dumps({"text": c.text, "meta": c.meta}, ensure_ascii=False) for c in res.chunks),
                encoding="utf-8")
        except Exception as e:
            rows.append({"id": d["id"], "error": f"{type(e).__name__}: {e}"})
            traceback.print_exc()

    print(f"{'문서':24} {'쪽':>4} {'엔진':10} {'점수':>5} {'검수':4} {'조각':>4} {'표':>3} {'초':>6}  문제")
    for r in rows:
        if "error" in r:
            print(f"{r['id']:24} 오류: {r['error']}")
            continue
        issues = ",".join(r["issues"]) or "-"
        bad = f" (쪽 {r['bad_pages']})" if r["bad_pages"] else ""
        print(f"{r['id']:24} {r['pages']:>4} {r['engine']:10} {r['score']:>5.2f} "
              f"{'통과' if r['ok'] else '실패'} {r['chunks']:>4} {r['tables']:>3} {r['sec']:>6.1f}  {issues}{bad}")
    (OUT / "summary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n상세: {OUT}")


if __name__ == "__main__":
    main()
