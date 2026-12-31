# -*- coding: utf-8 -*-
"""실문서 + 실질문(allganize 300문항 중 보유 문서분) 검색 벤치마크.

지표: 정답 쪽 적중률 — top-k 조각 중 (정답 문서, 정답 쪽)을 포함한 조각이 있는가.
실행: python tests/realdocs/bench_qa.py [--embed] [--min-recall5 0.9] [--min-cases 20]
_qa.csv가 없으면 manifest.json의 qa_source(허깅페이스, MIT)에서 내려받는다.
"""
import csv
import io
import json
from collections import defaultdict
from pathlib import Path

from korag.retrieval import HybridIndex
from korag.schema import Chunk

HERE = Path(__file__).parent
CACHE = HERE.parent.parent / "realdocs_cache"
RESULTS = CACHE / "_results"


def load_chunks():
    """조각 파일이 있는 문서를 모은다.

    조각이 0개인 문서(OCR·비전이 없는 환경에서 스캔본을 못 읽은 문서)는 코퍼스에서 빼고
    empty로 따로 돌려준다. 검색에 없는 문서의 질문을 검색 miss로 세면 환경 한계를 검색 품질로
    재는 꼴이 된다(예: OCR 없는 주간 잡에서 kafm·kpmg).
    """
    manifest = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    name_by_id = {d["id"]: d["file"] for d in manifest["docs"]}
    chunks, have, empty = [], {}, []
    for cid, fname in name_by_id.items():
        f = RESULTS / f"{cid}.chunks.jsonl"
        if not f.exists():
            continue
        rows = [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]
        if not rows:
            empty.append(fname)
            continue
        have[fname] = cid
        for row in rows:
            row["meta"]["file_name"] = fname
            chunks.append(Chunk(row["text"], row["meta"]))
    return chunks, have, empty


def _opt(argv, name, default=None, cast=float):
    return cast(argv[argv.index(name) + 1]) if name in argv else default


def main() -> None:
    import sys

    chunks, have, empty = load_chunks()
    qa_file = CACHE / "_qa.csv"
    if not qa_file.exists():
        import urllib.request

        url = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))["qa_source"]
        print(f"_qa.csv 없음 → 내려받기: {url}")
        qa_file.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=120) as r:
            qa_file.write_bytes(r.read())
    qa = list(csv.DictReader(io.StringIO(qa_file.read_text(encoding="utf-8-sig"))))
    cases = [r for r in qa if r["target_file_name"] in have]
    print(f"코퍼스: 문서 {len(have)}개, 조각 {len(chunks)}개 / 질문 {len(cases)}개 (전체 300 중)")
    if empty:
        print(f"조각 0개라 뺀 문서 {len(empty)}개 (이 환경에서 못 읽음 — 질문에서도 뺀다): {', '.join(empty)}")

    embed = None
    if "--embed" in sys.argv:  # Gemini 임베딩을 섞은 하이브리드
        sys.path.insert(0, str(HERE))
        from gemini_vision import gemini_embed

        embed = gemini_embed
        print("(BM25 + Gemini 임베딩 하이브리드)")
    index = HybridIndex(chunks, embed=embed)
    ks = (1, 3, 5)
    hit = {k: 0 for k in ks}
    by_type = defaultdict(lambda: {k: 0 for k in (*ks, "n")})
    by_doc = defaultdict(lambda: {k: 0 for k in (*ks, "n")})
    misses = []

    for r in cases:
        gold_file = r["target_file_name"]
        gold_pages = {int(p) for p in str(r["target_page_no"]).replace(";", ",").split(",") if p.strip().isdigit()}
        ctype = r.get("context_type") or "?"
        by_type[ctype]["n"] += 1
        by_doc[gold_file]["n"] += 1
        results = index.search(r["question"], k=max(ks))
        found_at = None
        for rank, (c, _) in enumerate(results, start=1):
            if c.meta.get("file_name") == gold_file and (
                not gold_pages or gold_pages & set(c.meta.get("pages") or [])
            ):
                found_at = rank
                break
        for k in ks:
            if found_at is not None and found_at <= k:
                hit[k] += 1
                by_type[ctype][k] += 1
                by_doc[gold_file][k] += 1
        if found_at is None or found_at > 5:
            misses.append((gold_file, sorted(gold_pages), ctype, r["question"][:60]))

    n = len(cases)
    print("\n== 전체 (정답 쪽 적중률) ==")
    for k in ks:
        print(f"  recall@{k}: {hit[k]}/{n} ({hit[k] / n:.1%})")
    print("\n== 근거 유형별 recall@5 ==")
    for t, v in sorted(by_type.items()):
        print(f"  {t:12} {v[5]}/{v['n']} ({v[5] / v['n']:.0%})")
    print("\n== 문서별 recall@5 ==")
    for f, v in sorted(by_doc.items()):
        print(f"  {f[:40]:42} {v[5]}/{v['n']} ({v[5] / v['n']:.0%})")
    print(f"\n== 놓친 질문 {len(misses)}개 ==")
    for m in misses:
        print(" ", m)

    # CI 게이트: 코퍼스가 쪼그라들거나 recall이 떨어지면 실패시킨다
    min_cases = _opt(sys.argv, "--min-cases", cast=int)
    min_r5 = _opt(sys.argv, "--min-recall5")
    if min_cases is not None and n < min_cases:
        sys.exit(f"게이트 실패: 질문 {n}개 < 최소 {min_cases}개 (문서 다운로드 누락 의심)")
    if min_r5 is not None and hit[5] / n < min_r5:
        sys.exit(f"게이트 실패: recall@5 {hit[5] / n:.1%} < 기준 {min_r5:.0%}")


if __name__ == "__main__":
    main()
