# -*- coding: utf-8 -*-
"""매일 처음 보는 공공 문서를 찾아 korag로 처리하고, 고칠 거리(findings)를 뽑는다.

실행: python tests/realdocs/discover.py              # 새 문서 찾기 → 받기 → 처리 → 기록
      python tests/realdocs/discover.py --n 6 --seed 20261214
      python tests/realdocs/discover.py --recheck    # 오늘 고칠 거리만 다시 처리 (코드 고친 뒤 확인용)

- 출처: 정책브리핑 보도자료(korea.kr), 통계청 보도자료(kostat.go.kr), tests/realdocs/sources.json의 추가 URL
- 이미 처리한 URL은 tests/realdocs/discovered.jsonl에 남겨 두고 다시 고르지 않는다 → 매일 새 문서
- 문서 하나는 별도 프로세스에서 제한 시간 안에 처리한다 (멈추거나 죽어도 나머지는 계속)
- 결과: realdocs_cache/_results_discovered/ (findings.json, findings.md, 문서별 .md)
- 읽는 도구: 로컬 OCR(ingest 기본값 ocr="auto", korag[ocr]이 깔려 있을 때)과 Gemini 비전
  (GOOGLE_API_KEY가 있을 때, vision_env.auto_vision). 결과 row의 "ocr"·"vision"에 무엇을 켰는지 남긴다
- 환경 한계: OCR도 비전도 없는 환경에서 그림만 있는 쪽(scan_page) 경고만 남은 문서는 korag 코드로 고칠 일이 아니다.
  discovered.jsonl에는 사실대로(warn) 남기되 env_limit 표시를 붙이고, 고칠 거리에서는 뺀다.
  OCR이나 비전을 켜고도 scan_page가 남았으면 고칠 거리다
"""
import argparse
import datetime as dt
import html
import json
import os
import random
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import vision_env  # noqa: E402
from download import fetch  # noqa: E402

CACHE = HERE.parent.parent / "realdocs_cache"
OUT = CACHE / "_results_discovered"
LOG = HERE / "discovered.jsonl"
EXTRA = HERE / "sources.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) korag-eval/0.1"}

# 고르는 형식. 아직 엔진이 없는 옛 형식(.doc·.xls·.ppt)도 넣어 둔다 — 지원이 필요한지 드러나게
TARGET = (".pdf", ".hwp", ".hwpx", ".docx", ".xlsx", ".pptx", ".hml", ".doc", ".xls", ".ppt")
# 내려받는 파일 크기 상한. 40~49MB 짜리 파워포인트(인사혁신처 적극행정 자료 등)까지 받는다 —
# 30MB 상한 때는 이런 파일이 '상한 초과'로 빠졌다. 처리 시간은 PER_DOC_TIMEOUT(5분)이 끊고,
# 파서는 슬라이드 글자와 그림 한 장씩만 올리므로 60MB는 러너 메모리(호스티드 7GB)에서 충분하다.
MAX_BYTES = 60 * 1024 * 1024
PER_DOC_TIMEOUT = 300
MAX_REQUESTS = 60


def over_size_limit(size: int) -> bool:
    """받은 파일이 처리 상한을 넘는가."""
    return size > MAX_BYTES


class Web:
    """요청 수를 세는 단순 HTTP 읽기. 공공 사이트에 부담을 주지 않도록 상한을 둔다."""

    def __init__(self, limit: int) -> None:
        self.left = limit

    def get(self, url: str) -> str:
        if self.left <= 0:
            raise RuntimeError("요청 상한 도달")
        self.left -= 1
        req = urllib.request.Request(url, headers=HEADERS)
        ctx = ssl.create_default_context()
        try:
            with urllib.request.urlopen(req, timeout=30, context=ctx) as r:
                return r.read().decode("utf-8", "replace")
        except (ssl.SSLError, urllib.error.URLError) as e:
            if not isinstance(getattr(e, "reason", e), ssl.SSLError):  # 인증서 오류는 URLError로 감싸여 오기도 한다
                raise
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE  # 공공 사이트 인증서 문제 대비 (읽기만 함)
            with urllib.request.urlopen(req, timeout=30, context=ctx) as r:
                return r.read().decode("utf-8", "replace")


# ── 출처별 후보 수집 ─────────────────────────────────────────────
# 후보: {"source", "post", "url", "name"} — post가 같은 파일은 하루에 하나만 고른다

_KOREA_FILE = re.compile(
    r'<a href="/common/download\.do\?fileId=(\d+)&(?:amp;)?tblKey=(\w+)">\s*<img[^>]*>\s*([^<]+?)\s*</a>')


def korea_kr(web: Web, rng: random.Random, posts: int) -> list[dict]:
    """정책브리핑 보도자료: 모든 부처 보도자료 첨부(pdf·hwp·hwpx 위주)."""
    page = rng.randint(1, 150)
    listing = web.get(f"https://www.korea.kr/briefing/pressReleaseList.do?pageIndex={page}")
    ids = list(dict.fromkeys(re.findall(r"pressReleaseView\.do\?newsId=(\d+)", listing)))
    rng.shuffle(ids)
    out = []
    for nid in ids[:posts]:
        view = web.get(f"https://www.korea.kr/briefing/pressReleaseView.do?newsId={nid}")
        for fid, key, name in _KOREA_FILE.findall(view):
            out.append({"source": "korea.kr", "post": f"korea.kr/{nid}",
                        "url": f"https://www.korea.kr/common/download.do?fileId={fid}&tblKey={key}",
                        "name": html.unescape(html.unescape(name))})  # 이중 이스케이프(&amp;#039;)로 오는 이름이 있다
    return out


_KOSTAT_FILE = re.compile(r'class="bvf_name" href="(/boardDownload\.es\?[^"]+)">([^<]+)</a>')


# 국가데이터처(옛 통계청) 보도자료 게시판들. 목록은 kostat.go.kr/menu.es?mid=a10301000000 에서 뽑았다
KOSTAT_BOARDS = ("246", "203", "11113", "207", "208", "11815", "218")


def kostat(web: Web, rng: random.Random, posts: int) -> list[dict]:
    """통계청 보도자료: hwp·hwpx·pdf와 통계표 xlsx."""
    base = f"https://kostat.go.kr/board.es?mid=a10301010000&bid={rng.choice(KOSTAT_BOARDS)}"
    first = web.get(base)
    last = max(map(int, re.findall(r"goPage\('(\d+)'\)", first)), default=1)
    page = rng.randint(1, last)
    listing = first if page == 1 else web.get(f"{base}&nPage={page}")
    ids = list(dict.fromkeys(re.findall(r"act=view&list_no=(\d+)", listing)))
    rng.shuffle(ids)
    out = []
    for no in ids[:posts]:
        view = web.get(f"{base}&act=view&list_no={no}&nPage={page}")
        for href, name in _KOSTAT_FILE.findall(view):
            out.append({"source": "kostat.go.kr", "post": f"kostat/{no}",
                        "url": "https://kostat.go.kr" + html.unescape(href), "name": html.unescape(name).strip()})
    return out


def extra_sources() -> list[dict]:
    """sources.json에 사람이나 개선 루프가 적어 둔 직접 URL (워드·파워포인트처럼 위 출처에 드문 형식 보충용)."""
    if not EXTRA.exists():
        return []
    items = json.loads(EXTRA.read_text(encoding="utf-8")).get("urls", [])
    return [{"source": "sources.json", "post": it["url"], "url": it["url"],
             "name": it.get("name") or Path(urllib.parse.urlparse(it["url"]).path).name} for it in items]


# ── 고르기 ─────────────────────────────────────────────────────

def ext_of(name: str) -> str:
    return Path(name).suffix.lower()


MAX_DOWNLOAD_TRIES = 3


def seen_urls() -> set[str]:
    """다시 고르지 않을 URL. 받기에 실패한 것은 처리한 적이 없으므로 MAX_DOWNLOAD_TRIES번까지 다시 고른다."""
    if not LOG.exists():
        return set()
    rows = [json.loads(line) for line in LOG.read_text(encoding="utf-8").splitlines() if line.strip()]
    failed = Counter(r["url"] for r in rows if r.get("status") == "download")
    return {r["url"] for r in rows if r.get("status") != "download" or failed[r["url"]] >= MAX_DOWNLOAD_TRIES}


def pick(cands: list[dict], n: int, seen: set[str], rng: random.Random) -> list[dict]:
    """처음 보는 것만, 게시물당 하나, 형식을 돌아가며 골라 형식이 고르게 섞이게 한다."""
    by_ext: dict[str, list[dict]] = {}
    for c in cands:
        if c["url"] not in seen and ext_of(c["name"]) in TARGET:
            by_ext.setdefault(ext_of(c["name"]), []).append(c)
    for v in by_ext.values():
        rng.shuffle(v)
    # 드문 형식부터 (워드·엑셀이 pdf·hwpx에 밀리지 않게)
    order = sorted(by_ext, key=lambda e: (len(by_ext[e]), e))
    chosen, posts = [], set()
    while len(chosen) < n and any(by_ext.values()):
        for e in order:
            while by_ext[e]:
                c = by_ext[e].pop()
                if c["post"] not in posts:
                    chosen.append(c)
                    posts.add(c["post"])
                    break
            if len(chosen) >= n:
                break
    return chosen


# ── 처리 ───────────────────────────────────────────────────────

NON_SEVERE = {"table_sparse"}  # 검수에서 경고만 하는 문제 (quality.py의 severe=False)


def env_limit(row: dict) -> bool:
    """OCR도 비전도 없어 그림만 있는 쪽을 못 읽은 것뿐인가 → 환경 한계 (고칠 거리 아님).

    OCR이나 비전을 넘겼는데도 scan_page가 남았으면 그것들이 못 읽은 것이므로 고칠 거리로 둔다
    (비전 API 일시 오류인지는 row의 log에 남은 "vision: 실패 (...)"로 가린다).
    """
    # 모든 쪽이 스캔이면 읽힌 글이 없어 warn이 아니라 empty로 온다
    if row.get("status") not in ("warn", "empty") or row.get("ocr") or row.get("vision"):
        return False
    return set(row.get("issues") or []) - NON_SEVERE == {"scan_page"}


def readable_chars(doc) -> int:
    """읽힌 한글·영문 글자 수. 쪽 표시·그림 자리표시와 숫자·기호는 세지 않는다 (영문 문서도 읽힌 것으로 본다)."""
    return sum(1 for b in doc.blocks if b.kind != "image"
               for ch in b.text if "가" <= ch <= "힣" or (ch.isascii() and ch.isalpha()))


def process_one(path: str) -> dict:
    """문서 하나를 korag로 처리하고 결과를 요약한다 (자식 프로세스에서 실행)."""
    import traceback

    from korag import ingest
    from korag.parsers import NoEngineError, resolve_ocr

    p = Path(path)
    t0 = time.time()
    ocr = resolve_ocr("auto")  # ingest 기본값과 같은 OCR (없으면 None)
    vision = vision_env.auto_vision()  # GOOGLE_API_KEY가 있을 때만 Gemini 비전 (없으면 None)
    try:
        res = ingest(p, vision=vision)
    except NoEngineError as e:
        msg = str(e)
        status = "unsupported" if "엔진이 없습니다" in msg else "error"
        return {"status": status, "error": msg[:2000], "sec": round(time.time() - t0, 1)}
    except Exception as e:
        return {"status": "error", "error": f"{type(e).__name__}: {e}"[:500],
                "trace": traceback.format_exc()[-3000:], "sec": round(time.time() - t0, 1)}
    md = res.doc.markdown(page_marks=True)
    hangul = sum(1 for ch in md if "가" <= ch <= "힣")
    if not res.chunks or (readable_chars(res.doc) < 20 and p.stat().st_size > 20_000):
        status = "empty"
    elif not res.report.ok:
        status = "warn"
    else:
        status = "ok"
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{p.stem[:60]}.md").write_text(md, encoding="utf-8")
    return {
        "status": status, "engine": res.doc.engine, "score": res.report.score,
        "issues": sorted({i.code for i in res.report.issues}),
        "issue_detail": [str(i) for i in res.report.issues][:20],
        "bad_pages": sorted(x for x in res.report.bad_pages if x is not None),
        "chunks": len(res.chunks), "tables": sum(1 for c in res.chunks if c.meta.get("kind") == "table"),
        "hangul_chars": hangul, "log": res.log[-20:], "sec": round(time.time() - t0, 1),
        "ocr": ocr.name if ocr else None,
        "vision": vision_env.NAME if vision else None,
    }


def run_isolated(path: Path) -> dict:
    try:
        r = subprocess.run([sys.executable, __file__, "--one", str(path)], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=PER_DOC_TIMEOUT,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "error": f"{PER_DOC_TIMEOUT}초 안에 끝나지 않음"}
    lines = [x for x in r.stdout.splitlines() if x.startswith("RESULT ")]
    if r.returncode != 0 or not lines:
        return {"status": "error", "error": f"프로세스 비정상 종료 (code {r.returncode})",
                "trace": (r.stderr or "")[-3000:]}
    return json.loads(lines[-1][len("RESULT "):])


def safe_name(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "_", name).strip("_")[:120] or "doc"


def write_reports(rows: list[dict], title: str, notes: list[str] | None = None) -> list[dict]:
    for r in rows:
        if env_limit(r):
            r["env_limit"] = True
    findings = [r for r in rows if r["status"] != "ok" and not r.get("env_limit")]
    limits = [r for r in rows if r.get("env_limit")]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "findings.json").write_text(json.dumps(findings, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "all.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = [f"## {title}", "", f"처리 {len(rows)}건 · 고칠 거리 {len(findings)}건 · 환경 한계 {len(limits)}건(고칠 거리 아님)", "",
             "| 상태 | 형식 | 출처 | 파일 | 엔진 | 조각 | 문제 |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        prob = ",".join(r.get("issues") or []) or (r.get("error") or "")[:80].replace("|", "/")
        status = r["status"] + (" (환경 한계)" if r.get("env_limit") else "")
        lines.append(f"| {status} | {r['ext']} | {r['source']} | {r['name'][:50]} | "
                     f"{r.get('engine', '-')} | {r.get('chunks', '-')} | {prob or '-'} |")
    if limits:
        lines += ["", "### 환경 한계 — 고칠 거리 아님", "",
                  "OCR도 비전 모델도 켜지지 않은 환경이라 그림만 있는 쪽(scan_page)을 못 읽었다. 경고는 맞게 뜬 것이다.",
                  '`pip install "korag[ocr]"`(로컬 OCR)이나 GOOGLE_API_KEY(Gemini 비전)가 있으면 읽힌다. 코드로 고칠 일이 아니다.',
                  "OCR이나 비전을 켜고도 남은 scan_page는 여기가 아니라 고칠 거리에 들어간다.", ""]
        lines += [f"- {r['name'][:80]} — {r.get('bad_pages') or ''}쪽 scan_page" for r in limits]
    if notes:
        lines += ["", "### 출처·받기 문제 — 코드로 고칠 일이 아님", ""] + [f"- {n}" for n in notes]
    md = "\n".join(lines) + "\n"
    (OUT / "findings.md").write_text(md, encoding="utf-8")
    print(md)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md)
    return findings


def set_output(**kv) -> None:
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def discover(n: int, seed: int) -> int:
    rng = random.Random(seed)
    web = Web(MAX_REQUESTS)
    cands: list[dict] = list(extra_sources())
    failed = []
    for fn, posts in ((korea_kr, 12), (kostat, 8)):
        try:
            found = fn(web, rng, posts)
            if not found:  # 사이트 구조가 바뀌면 예외 없이 0건이 된다
                raise RuntimeError("첨부를 하나도 못 찾음 (게시판이 비었거나 페이지 구조가 바뀜)")
            cands += found
        except Exception as e:  # 출처 하나가 막혀도 나머지로 계속
            failed.append(f"출처 {fn.__name__}: {type(e).__name__}: {e}")
            print(f"[출처 실패] {failed[-1]}")
    chosen = pick(cands, n, seen_urls(), rng)
    print(f"후보 {len(cands)}개 중 새 문서 {len(chosen)}개 선택")
    if not chosen:
        # 조용히 '0건 처리'로 통과하지 않는다. 정책브리핑·통계청은 해외 IP(GitHub 호스티드 러너)를 끊는다
        print(f"새 문서를 하나도 못 골랐다 (실패한 출처: {', '.join(failed) or '없음'}). "
              "국내 IP에서 돌고 있는지 확인할 것")
        return 1

    day = dt.date.today().isoformat()
    folder = CACHE / "discovered" / day
    rows = []
    for i, c in enumerate(chosen, start=1):
        dest = folder / f"{i:02d}_{safe_name(c['name'])}"
        try:
            msg = fetch(c["url"], dest)
        except Exception as e:
            msg = f"실패 ({type(e).__name__}: {e})"
        row = {"date": day, "source": c["source"], "url": c["url"], "name": c["name"],
               "ext": ext_of(c["name"]), "path": str(dest)}
        if not msg.startswith(("OK", "cached")):
            row.update(status="download", error=msg)
        elif over_size_limit(dest.stat().st_size):
            row.update(status="skipped", error=f"{dest.stat().st_size // 2**20}MB — 상한 초과")
        else:
            row.update(run_isolated(dest))
        print(f"[{row['status']:>11}] {row['ext']:6} {c['name'][:60]}")
        rows.append(row)

    # 다운로드 실패·크기 초과는 korag가 고칠 일이 아니다 → 고칠 거리에서 뺀다
    handled = [r for r in rows if r["status"] not in ("download", "skipped")]
    notes = failed + [f"{r['status']} {r['name'][:80]}: {r['error']}" for r in rows if r not in handled]
    findings = write_reports(handled, f"새 문서 처리 결과 ({day})", notes)
    if not handled:
        print("고른 문서를 하나도 처리하지 못했다 (전부 받기 실패·크기 초과) → 기록하지 않고 실패로 끝낸다")
        return 1
    with LOG.open("a", encoding="utf-8", newline="\n") as f:
        for r in rows:
            keep = {k: r.get(k) for k in ("date", "source", "url", "name", "ext", "status", "engine", "issues", "error",
                                          "ocr", "vision", "env_limit")}
            f.write(json.dumps({k: v for k, v in keep.items() if v not in (None, [])}, ensure_ascii=False) + "\n")
    set_output(processed=len(handled), findings=len(findings), env_limit=sum(1 for r in rows if r.get("env_limit")))
    return 0


def recheck() -> int:
    """고친 뒤: 오늘의 고칠 거리를 같은 방식으로 다시 처리해 나아졌는지 센다."""
    before = json.loads((OUT / "findings.json").read_text(encoding="utf-8"))
    rank = {"ok": 0, "warn": 1, "empty": 2, "unsupported": 2, "timeout": 3, "error": 3}
    fixed, worse, rows = 0, 0, []
    for b in before:
        a = {**b, **run_isolated(Path(b["path"]))}
        a.pop("env_limit", None)
        if env_limit(a):  # 고칠 수 있는 문제는 다 고치고 스캔 쪽 경고만 남았다 → 고친 것으로 센다
            a["env_limit"] = True
        rows.append(a)
        fixed += a["status"] == "ok" or bool(a.get("env_limit"))
        worse += rank[a["status"]] > rank[b["status"]]
        print(f"{b['status']:>11} → {a['status']:<11} {b['name'][:60]}")
    (OUT / "recheck.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n고침 {fixed}/{len(before)} · 나빠짐 {worse}")
    set_output(fixed=fixed, worse=worse, remaining=len(before) - fixed)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=12, help="하루에 처리할 새 문서 수")
    ap.add_argument("--seed", type=int, default=int(dt.date.today().strftime("%Y%m%d")))
    ap.add_argument("--recheck", action="store_true")
    ap.add_argument("--one", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.one:
        print("RESULT " + json.dumps(process_one(a.one), ensure_ascii=False))
        return 0
    return recheck() if a.recheck else discover(a.n, a.seed)


if __name__ == "__main__":
    sys.exit(main())
