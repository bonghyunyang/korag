# -*- coding: utf-8 -*-
"""자가개선 루프 기록 페이지(docs/self-improve-log.md)를 만든다.

README에 날마다 숫자를 고쳐 쓰지 않고, 이 페이지 하나에 날짜별 기록을 쌓는다.
페이지는 아래 두 파일만 보고 만든다 → 같은 입력이면 언제 돌려도 같은 결과.

  tests/realdocs/discovered.jsonl        문서마다 한 줄 (discover.py가 씀)
  tests/realdocs/self_improve_runs.jsonl 루프 실행마다 한 줄 (워크플로가 `record`로 씀)

실행:
  python tests/realdocs/self_improve_log.py render                  # 페이지 다시 만들기
  python tests/realdocs/self_improve_log.py record --date 2026-12-22 --outcome log \\
      --verify "..." --recheck "..." --tests 67 --tests-status skipped --report agent_report.md
  python tests/realdocs/self_improve_log.py seed                    # (한 번만) git 이력에서 실행 기록 채우기
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
from discover import env_limit  # noqa: E402  (고칠 거리·환경 한계 판정은 discover.py 한 곳에서)

DISCOVERED = HERE / "discovered.jsonl"
RUNS = HERE / "self_improve_runs.jsonl"
SOURCES = HERE / "sources.json"
PAGE = ROOT / "docs" / "self-improve-log.md"
SKIP = ("download", "skipped")  # 받기 실패·크기 초과: korag가 고칠 일이 아님
KST = dt.timezone(dt.timedelta(hours=9))
OUTCOME = {"main": "코드 수정 main 반영", "pr": "코드 수정 PR로 보냄(검증 미통과)", "log": "기록만",
           "manual": "루프 보고를 보고 사람이 고침"}


def _jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# ── 보고서 글에서 뽑기 ────────────────────────────────────────────

def _section(md: str, title: str) -> str:
    """'## 고친 것' 같은 절의 본문. 없으면 빈 글."""
    m = re.search(rf"^##+\s*{re.escape(title)}\s*$(.*?)(?=^##?\s|\Z)", md, re.M | re.S)
    return m.group(1) if m else ""


def report_items(md: str, title: str) -> list[str]:
    """절 안의 맨 윗단 글머리표만 한 줄씩 (굵은 글씨 표시는 걷어 낸다). '없음'은 빈 목록."""
    lines = [ln[2:] for ln in _section(md, title).splitlines() if re.match(r"^- \S", ln)]
    named = [ln for ln in lines if ln.startswith("**")]  # 문서 이름을 굵게 쓴 항목이 있으면 그것만 (남은 한계 같은 덧말 제외)
    items = []
    for line in named or lines:
        text = re.sub(r"\*\*|`", "", line).strip()
        if text and not text.startswith("없음"):
            items.append(text[:200])
    return items


def tests_passed(text: str) -> int | None:
    for pat in (r"(\d+) passed", r"테스트 (\d+)개 (?:전부 )?통과"):
        m = re.search(pat, text)
        if m:
            return int(m.group(1))
    return None


def _source_names(raw: str) -> dict[str, str]:
    try:
        items = json.loads(raw).get("urls", [])
    except (ValueError, AttributeError):
        return {}
    return {it["url"]: it.get("name") or it["url"] for it in items if "url" in it}


def _git(*args: str) -> str:
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout if r.returncode == 0 else ""


def new_sources(before: str, after: str) -> list[str]:
    old = _source_names(before)
    return [name for url, name in _source_names(after).items() if url not in old]


# ── 실행 기록 쓰기 ───────────────────────────────────────────────

def _write_runs(rows: list[dict]) -> None:
    RUNS.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8", newline="\n")


def record(a: argparse.Namespace) -> int:
    report = Path(a.report).read_text(encoding="utf-8") if a.report and Path(a.report).exists() else ""
    before = _git("show", "HEAD:tests/realdocs/sources.json")
    after = SOURCES.read_text(encoding="utf-8") if SOURCES.exists() else ""
    row = {
        "date": a.date, "outcome": a.outcome, "verify": a.verify or "", "recheck": a.recheck or "",
        "tests": a.tests, "tests_status": a.tests_status,
        "fixed": report_items(report, "고친 것"), "unfixed": report_items(report, "못 고친 것"),
        "sources": new_sources(before, after),
    }
    rows = _jsonl(RUNS)
    if a.run_id:  # 같은 실행을 두 번 적으면 바꿔 쓴다. 하루에 여러 번 도는 것은 정상이라 내용이 같아도 실행 번호가 다르면 따로 남긴다
        row["run"] = a.run_id
        rows = [r for r in rows if r.get("run") != a.run_id]
    _write_runs(rows + [row])
    print(f"실행 기록: {a.date} ({OUTCOME.get(a.outcome, a.outcome)})")
    return 0


_RUN_SUBJECT = re.compile(r"^(fix|chore)\(self-improve\): \d{4}-\d{2}-\d{2} ")
_MANUAL_FIX = re.compile(r"^fix\([^)]*\): .*자가개선 루프 보고")  # 루프가 못 고친 것을 사람이 고친 커밋


def seed(_: argparse.Namespace) -> int:
    """git 이력의 자가개선 커밋에서 실행 기록을 만든다. 처음 한 번만 쓴다 (기록이 이미 있으면 거부한다).

    날짜는 커밋 제목의 날짜가 아니라 커밋한 때의 한국 날짜다. 제목 날짜는 UTC라 하루 늦은 날이 있었고,
    discovered.jsonl의 날짜(한국 시간)와 맞춰야 한다.
    """
    if _jsonl(RUNS):
        print(f"{RUNS.name}에 이미 기록이 있다 → 덮어쓰지 않는다")
        return 1
    out = _git("log", "--reverse", "--format=%x1e%H%x1f%cI%x1f%s%x1f%b")
    rows = []
    for entry in out.split("\x1e"):
        if not entry.strip():
            continue
        sha, when, subject, body = (entry.split("\x1f") + ["", "", "", ""])[:4]
        date = dt.datetime.fromisoformat(when.strip()).astimezone(KST).date().isoformat()
        if _MANUAL_FIX.match(subject):
            rows.append({"date": date, "outcome": "manual", "fixed": [subject.split(": ", 1)[1]]})
            continue
        if not _RUN_SUBJECT.match(subject):
            continue
        verify = next((ln.split("검증:", 1)[1].strip() for ln in body.splitlines() if ln.startswith("검증:")), "")
        recheck = next((ln.strip() for ln in body.splitlines() if ln.startswith("고침 ")), "")
        outcome = "main" if subject.startswith("fix") else ("pr" if "failure" in verify else "log")
        before = _git("show", f"{sha}~1:tests/realdocs/sources.json")
        after = _git("show", f"{sha}:tests/realdocs/sources.json")
        n = tests_passed(body)
        rows.append({
            "date": date, "outcome": outcome, "verify": verify, "recheck": recheck,
            "tests": n, "tests_status": "passed" if n else ("skipped" if "테스트=skipped" in verify else None),
            "fixed": report_items(body, "고친 것"), "unfixed": report_items(body, "못 고친 것"),
            "sources": new_sources(before, after),
        })
    _write_runs(rows)
    print(f"실행 기록 {len(rows)}건을 git 이력에서 만들었다 → {RUNS.relative_to(ROOT)}")
    return 0


# ── 페이지 만들기 ────────────────────────────────────────────────

def _status_of(r: dict) -> str:
    if r.get("status") in SKIP:
        return "받기 실패"
    if r.get("env_limit") or env_limit(r):
        return "환경 한계"
    return {"ok": "통과", "warn": "경고"}.get(r.get("status"), "오류")


def _count(rows: list[dict]) -> Counter:
    return Counter(_status_of(r) for r in rows)


def _fmt_counter(c: Counter, order: list[str] | None = None) -> str:
    keys = order or [k for k, _ in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))]
    return " · ".join(f"{k} {c[k]}" for k in keys if c.get(k))


def _cell(text: str) -> str:
    return text.replace("|", "/").replace("\n", " ")


def render() -> str:
    docs = _jsonl(DISCOVERED)
    runs = _jsonl(RUNS)
    by_day: dict[str, list[dict]] = {}
    for r in docs:
        by_day.setdefault(r["date"], []).append(r)
    runs_by_day: dict[str, list[dict]] = {}
    for r in runs:
        runs_by_day.setdefault(r["date"], []).append(r)
    days = sorted(set(by_day) | set(runs_by_day), reverse=True)
    order = ["통과", "경고", "오류", "환경 한계", "받기 실패"]
    total = _count(docs)
    fmt = Counter(r.get("ext") or "?" for r in docs)

    out = [
        "# korag 자가개선 루프 기록",
        "",
        "> 이 페이지는 자동으로 만들어집니다. 손으로 고치지 마세요.",
        "> 원천: [`tests/realdocs/discovered.jsonl`](../tests/realdocs/discovered.jsonl)(문서마다 한 줄),",
        "> [`tests/realdocs/self_improve_runs.jsonl`](../tests/realdocs/self_improve_runs.jsonl)(실행마다 한 줄).",
        "> 다시 만들기: `python tests/realdocs/self_improve_log.py render`",
        "",
        "매일 처음 보는 공공 문서(정책브리핑·통계청 보도자료와 `sources.json`)를 korag로 읽고,",
        "고칠 거리가 있으면 코드를 고친 뒤 테스트·재처리·고정 실문서 검증을 모두 통과해야 main에 반영합니다.",
        "",
        "상태 뜻: **통과** 검수 통과 · **경고** 검수에 걸림(고칠 거리) · **오류** 처리 중 예외·엔진 없음·시간 초과 ·",
        "**환경 한계** OCR·비전이 없어 그림만 있는 쪽을 못 읽음(경고는 맞게 뜬 것, 고칠 거리 아님) · **받기 실패** 출처 문제",
        "",
        "## 누적",
        "",
        f"- 처리한 문서 {len(docs)}건 ({len(by_day)}일): {_fmt_counter(total, order)}",
        f"- 형식: {_fmt_counter(fmt)}",
        f"- 루프 실행 {sum(1 for r in runs if r.get('outcome') != 'manual')}번: "
        + _fmt_counter(Counter(OUTCOME.get(r.get('outcome'), '?') for r in runs if r.get("outcome") != "manual")),
        f"- 루프 보고를 보고 사람이 고친 것: {sum(1 for r in runs if r.get('outcome') == 'manual')}건",
        "",
        "## 날짜별 한눈에",
        "",
        "| 날짜 | 처리 | 통과 | 경고 | 오류 | 환경 한계 | 고친 것 | 반영 | 테스트 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for day in days:
        c = _count(by_day.get(day, []))
        rs = runs_by_day.get(day, [])
        fixed = sum(len(r.get("fixed") or []) for r in rs)
        outcome = ", ".join(dict.fromkeys(OUTCOME.get(r.get("outcome"), "?") for r in rs)) or "-"
        tests = [r["tests"] for r in rs if r.get("tests") and r.get("tests_status") == "passed"]
        out.append(f"| {day} | {len(by_day.get(day, []))} | {c['통과']} | {c['경고']} | {c['오류']} | "
                   f"{c['환경 한계']} | {fixed} | {outcome} | {f'{max(tests)}개 통과' if tests else '-'} |")

    out += ["", "## 날짜별 자세히", ""]
    for day in days:
        rows = by_day.get(day, [])
        rs = runs_by_day.get(day, [])
        out += [f"### {day}", ""]
        if rows:
            out.append(f"- 처리 {len(rows)}건: {_fmt_counter(_count(rows), order)}")
            out.append(f"- 형식: {_fmt_counter(Counter(r.get('ext') or '?' for r in rows))}")
            issues = Counter(code for r in rows for code in (r.get("issues") or []))
            if issues:
                out.append(f"- 검수에 나온 문제: {_fmt_counter(issues)}")
            bad = [r for r in rows if _status_of(r) in ("경고", "오류")]
            limits = [r for r in rows if _status_of(r) == "환경 한계"]
            if bad:
                out.append("- 고칠 거리:")
                for r in bad:
                    why = ", ".join(r.get("issues") or []) or (r.get("error") or "")[:100]
                    out.append(f"  - [{r.get('status')}] {_cell(r['name'])} — {_cell(why)}")
            if limits:
                out.append("- 환경 한계 (고칠 거리 아님):")
                out += [f"  - {_cell(r['name'])} — 그림만 있는 쪽(scan_page), OCR·비전 없음" for r in limits]
        loop_total = sum(1 for r in rs if r.get("outcome") != "manual")
        i = 0
        for r in rs:
            if r.get("outcome") == "manual":
                out += [f"- 사람이 고침 (루프 보고 반영): {_cell(x)}" for x in r.get("fixed") or []]
                continue
            i += 1
            head = f"- 루프 실행{f' {i}' if loop_total > 1 else ''}: {OUTCOME.get(r.get('outcome'), r.get('outcome'))}"
            if r.get("recheck"):
                head += f" · 재처리 {r['recheck']}"
            if r.get("tests") and r.get("tests_status") == "passed":
                head += f" · 테스트 {r['tests']}개 통과"
            out.append(head)
            if r.get("verify"):
                out.append(f"  - 검증: {_cell(r['verify'])}")
            for label, key in (("고친 것", "fixed"), ("못 고친 것", "unfixed"), ("새 출처", "sources")):
                if r.get(key):
                    out.append(f"  - {label}:")
                    out += [f"    - {_cell(x)}" for x in r[key]]
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("render")
    sub.add_parser("seed")
    r = sub.add_parser("record")
    r.add_argument("--date", required=True)
    r.add_argument("--outcome", choices=sorted(OUTCOME), required=True)
    r.add_argument("--verify")
    r.add_argument("--recheck")
    r.add_argument("--tests", type=int)
    r.add_argument("--tests-status", choices=["passed", "failed", "skipped"])
    r.add_argument("--report", help="그날 agent_report.md (없으면 고친 것·못 고친 것은 비움)")
    r.add_argument("--run-id", default=os.environ.get("GITHUB_RUN_ID"), help="실행 번호 (Actions에서는 자동)")
    a = ap.parse_args()
    if a.cmd == "seed":
        return seed(a)
    if a.cmd == "record":
        return record(a)
    PAGE.parent.mkdir(parents=True, exist_ok=True)
    PAGE.write_text(render(), encoding="utf-8", newline="\n")
    print(f"기록 페이지: {PAGE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
