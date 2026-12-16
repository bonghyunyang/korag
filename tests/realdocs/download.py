# -*- coding: utf-8 -*-
"""manifest.json의 실문서를 realdocs_cache/로 내려받는다. 실행: python tests/realdocs/download.py
형식별 매직으로 검증하므로 PDF 외에 docx·pptx·hwpx URL도 manifest에 추가할 수 있다."""
import json
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
CACHE = HERE.parent.parent / "realdocs_cache"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) korag-eval/0.1"}


# 확장자별 파일 시그니처 — HTML 에러 페이지가 문서인 척 저장되는 것을 막는다
_ZIP, _OLE = b"PK\x03\x04", b"\xd0\xcf\x11\xe0"
MAGIC = {".pdf": [b"%PDF"], ".docx": [_ZIP], ".pptx": [_ZIP], ".xlsx": [_ZIP], ".odt": [_ZIP],
         ".hwpx": [_ZIP], ".hwp": [_OLE, b"<?xml"], ".hml": [b"<?xml"],
         ".doc": [_OLE], ".xls": [_OLE], ".ppt": [_OLE]}


def fetch(url: str, dest: Path) -> str:
    if dest.exists() and dest.stat().st_size > 1024:
        return "cached"
    req = urllib.request.Request(url, headers=HEADERS)
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=60, context=ctx) as r:
            data = r.read()
    except (ssl.SSLError, urllib.error.URLError) as e:
        # 인증서 오류는 URLError로 감싸여 오기도 한다 (보건복지부 등)
        if not isinstance(getattr(e, "reason", e), ssl.SSLError):
            raise
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # 평가용 공공문서 한정. 내용은 받아서 직접 검증한다
        with urllib.request.urlopen(req, timeout=60, context=ctx) as r:
            data = r.read()
    sigs = MAGIC.get(dest.suffix.lower(), [b""])
    if not any(s in data[:1024] for s in sigs):
        return f"형식 불일치 ({len(data)}B, 시작: {data[:40]!r})"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return f"OK {len(data) / 1024:.0f}KB"


def main() -> int:
    manifest = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    ok = []
    for d in manifest["docs"]:
        dest = CACHE / d["domain"] / d["file"]
        try:
            msg = fetch(d["url"], dest)
        except Exception as e:
            msg = f"실패 ({type(e).__name__}: {e})"
        status = "O" if msg.startswith(("OK", "cached")) else "X"
        if status == "O":
            ok.append(d["id"])
        print(f"{status} {d['id']}: {msg}")
    print(f"\n{len(ok)}/{len(manifest['docs'])} 확보")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
