"""실문서 평가용 파일을 내려받고 sha256을 확인한다 (표준 라이브러리만 사용).

    python scripts/fetch_realdocs.py eval/realdocs/sources.json [--dest .realdocs] [--write-sha]

- 이미 받은 파일은 다시 받지 않고 sha256만 확인한다.
- sources.json의 sha256이 null이면 계산해 보여 준다. --write-sha를 주면 sources.json에 적는다.
- 받지 못하면 직접 받을 수 있게 page_url과 저장할 이름을 알려 준다.
- "manual": true인 파일(법령처럼 브라우저 버튼으로만 받을 수 있는 것)은 내려받기를 시도하지 않는다.
  없으면 문서의 manual_steps대로 직접 받으라고 안내하고, sha가 다르면 판이 바뀌었을 수 있다고 알려 준다.
- 종료 코드: 모두 성공이면 0, 받지 못한 파일이나 sha 불일치가 하나라도 있으면 1.

파일 자체는 저장소에 넣지 않는다(.realdocs/는 .gitignore). 저장소에는 주소와 sha만 둔다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import urllib.request
from pathlib import Path


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def download(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "korag-fetch/1.0"})
    tmp = dest.with_name(dest.name + ".part")
    with urllib.request.urlopen(req, timeout=60) as r, tmp.open("wb") as f:
        shutil.copyfileobj(r, f)
    tmp.replace(dest)


def _manual_help(doc: dict, target: Path) -> str:
    lines = [f"  페이지: {doc.get('page_url') or '-'}"]
    lines += [f"  - {s}" for s in doc.get("manual_steps") or []]
    lines.append(f"  저장할 곳: {target}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="실문서 평가 파일 받기")
    ap.add_argument("sources")
    ap.add_argument("--dest", default=".realdocs")
    ap.add_argument("--write-sha", action="store_true", help="sha256이 비어 있는 항목에 계산한 값을 적는다")
    args = ap.parse_args(argv)

    sources_path = Path(args.sources)
    data = json.loads(sources_path.read_text(encoding="utf-8"))
    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)

    failed = 0
    wrote = False
    for doc in data.get("documents", []):
        for f in doc.get("files", []):
            target = dest / f["filename"]
            manual = bool(f.get("manual"))
            if not target.is_file() and manual:
                failed += 1
                print(f"직접 받기: {f['filename']}\n{_manual_help(doc, target)}", file=sys.stderr)
                continue
            if not target.is_file():
                try:
                    download(f["url"], target)
                    print(f"받음: {target}")
                except Exception as e:
                    failed += 1
                    print(
                        f"실패: {f['filename']} ({type(e).__name__}: {e})\n"
                        f"  직접 받아서 {target} 로 저장하세요: {doc.get('page_url') or f['url']}",
                        file=sys.stderr,
                    )
                    continue
            actual = sha256(target)
            want = f.get("sha256")
            if want is None:
                print(f"sha 없음: {f['filename']} = {actual}")
                if args.write_sha:
                    f["sha256"] = actual
                    wrote = True
            elif want != actual:
                failed += 1
                print(f"sha 불일치: {f['filename']} (기대 {want}, 실제 {actual})", file=sys.stderr)
                if manual:
                    print("  판(시행일)이 바뀌었을 수 있습니다. 정답표와 같은 판인지 확인하세요.\n"
                          + _manual_help(doc, target), file=sys.stderr)
            else:
                print(f"확인: {f['filename']}")
    if wrote:
        sources_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"sha256 기록: {sources_path}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
