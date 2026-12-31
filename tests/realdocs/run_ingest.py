# -*- coding: utf-8 -*-
"""실문서 전체에 korag ingest를 돌리고 결과를 요약한다.

실행: python tests/realdocs/run_ingest.py              # OCR(설치돼 있으면) + Gemini 비전(GOOGLE_API_KEY 있으면)
      python tests/realdocs/run_ingest.py --no-vision  # 비전 없이 (주간 로컬 기준선)

OCR은 ingest 기본값(ocr="auto")이 맡는다. summary.json row에 "vision"(쓴 경우만)과 "ocr"을 남긴다.
비전이 있으면 글이 있는 쪽의 차트·도표도 비전으로 설명해 붙인다(describe_images=True, --no-describe-images로 끔).
"""
import argparse
import json
import sys
import time
import traceback
from pathlib import Path

from korag import ingest
from korag.parsers import resolve_ocr

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import vision_env  # noqa: E402

CACHE = HERE.parent.parent / "realdocs_cache"
OUT = CACHE / "_results"


def pick_vision(no_vision: bool):
    """--no-vision이면 None, 아니면 키가 있을 때만 비전 함수."""
    return None if no_vision else vision_env.auto_vision()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-vision", action="store_true", help="비전 모델 없이 (로컬 전용 기준선)")
    ap.add_argument("--no-describe-images", action="store_true",
                    help="비전이 있어도 글이 있는 쪽의 차트·도표 설명(describe_images)은 끈다 (비용 절약)")
    a = ap.parse_args(argv)
    vision = pick_vision(a.no_vision)
    # 글자 검수를 통과했지만 차트·도표가 있는 쪽의 숫자까지 검색되게 — 비전이 있을 때 기본으로 켠다
    describe = vision is not None and not a.no_describe_images
    ocr = resolve_ocr("auto")  # ingest 기본값과 같은 OCR (없으면 None)
    print(f"비전: {vision_env.NAME if vision else '없음'} · OCR: {ocr.name if ocr else '없음'}"
          f" · 그림 설명: {'켜짐' if describe else '꺼짐'}")

    manifest = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for d in manifest["docs"]:
        path = CACHE / d["domain"] / d["file"]
        if not path.exists():
            print(f"건너뜀 {d['id']}: 파일 없음 ({path.name})")
            continue
        t0 = time.time()
        try:
            res = ingest(path, vision=vision, describe_images=describe)
            dt = time.time() - t0
            codes = sorted({i.code for i in res.report.issues})
            bad = sorted(p for p in res.report.bad_pages if p is not None)
            row = {
                "id": d["id"], "pages": d["pages"], "engine": res.doc.engine,
                "score": res.report.score, "ok": res.report.ok,
                "issues": codes, "bad_pages": bad,
                "blocks": len(res.doc.blocks), "chunks": len(res.chunks),
                "tables": sum(1 for c in res.chunks if c.meta.get("kind") == "table"),
                "sec": round(dt, 1), "log": res.log,
            }
            if ocr:
                row["ocr"] = ocr.name
            if vision:
                row["vision"] = vision_env.NAME
            if describe:
                row["describe_images"] = True
            rows.append(row)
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
