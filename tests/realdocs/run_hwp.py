# -*- coding: utf-8 -*-
"""realdocs_cache/hwp/ 의 HWP·HWPX·HWPML 실문서 전체를 ingest하고 요약한다.
실행: python tests/realdocs/run_hwp.py"""
import json
import time
import traceback
from pathlib import Path

from korag import ingest

HERE = Path(__file__).parent
HWP_DIR = HERE.parent.parent / "realdocs_cache" / "hwp"
OUT = HERE.parent.parent / "realdocs_cache" / "_results_hwp"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    files = sorted(p for p in HWP_DIR.iterdir() if p.suffix.lower() in (".hwp", ".hwpx"))
    for path in files:
        t0 = time.time()
        try:
            res = ingest(path)
            dt = time.time() - t0
            codes = sorted({i.code for i in res.report.issues})
            md = res.doc.markdown()
            hangul = sum(1 for c in md if "가" <= c <= "힣")
            rows.append({
                "file": path.name, "engine": res.doc.engine, "score": res.report.score,
                "ok": res.report.ok, "issues": codes, "blocks": len(res.doc.blocks),
                "chunks": len(res.chunks),
                "tables": sum(1 for c in res.chunks if c.meta.get("kind") == "table"),
                "hangul_chars": hangul, "sec": round(dt, 1),
            })
            stem = path.stem[:40]
            (OUT / f"{stem}.md").write_text(md, encoding="utf-8")
            (OUT / f"{stem}.chunks.jsonl").write_text(
                "\n".join(json.dumps({"text": c.text, "meta": c.meta}, ensure_ascii=False) for c in res.chunks),
                encoding="utf-8")
        except Exception as e:
            rows.append({"file": path.name, "error": f"{type(e).__name__}: {str(e)[:120]}"})

    print(f"{'파일':44} {'엔진':8} {'점수':>5} {'조각':>4} {'표':>3} {'한글자':>7} {'초':>5}  문제")
    for r in rows:
        name = r["file"][:42]
        if "error" in r:
            print(f"{name:44} 오류: {r['error']}")
            continue
        issues = ",".join(r["issues"]) or "-"
        print(f"{name:44} {r['engine']:8} {r['score']:>5.2f} {r['chunks']:>4} {r['tables']:>3} "
              f"{r['hangul_chars']:>7} {r['sec']:>5.1f}  {issues}")
    (OUT / "summary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
