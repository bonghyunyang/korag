"""자가개선 루프 도구: 환경 한계(scan_page) 분류와 기록 페이지 생성."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "realdocs"))
import discover  # noqa: E402
import self_improve_log as sil  # noqa: E402


def _row(status="warn", issues=("scan_page",), **kw):
    return {"date": "2026-12-22", "source": "x", "url": f"u{id(kw)}{status}{issues}", "name": "문서.pdf",
            "ext": ".pdf", "status": status, "issues": list(issues), **kw}


# ---------- 환경 한계 분류 ----------

def test_env_limit_only_scan_page_without_ocr():
    assert discover.env_limit(_row())
    assert discover.env_limit(_row(issues=("scan_page", "table_sparse")))  # 경고뿐인 문제는 무시
    assert not discover.env_limit(_row(issues=("scan_page", "broken_chars")))  # 고칠 거리가 섞이면 고칠 거리
    assert not discover.env_limit(_row(status="ok", issues=()))
    assert not discover.env_limit(_row(status="error", issues=()))
    assert not discover.env_limit(_row(ocr="rapidocr"))  # OCR이 있었는데도 못 읽었으면 고칠 거리


def test_write_reports_keeps_env_limit_out_of_findings(tmp_path, monkeypatch):
    monkeypatch.setattr(discover, "OUT", tmp_path)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    rows = [_row(), _row(issues=("broken_chars",)), _row(status="ok", issues=())]
    findings = discover.write_reports(rows, "시험")
    assert [r["issues"] for r in findings] == [["broken_chars"]]
    assert json.loads((tmp_path / "findings.json").read_text(encoding="utf-8")) == findings
    md = (tmp_path / "findings.md").read_text(encoding="utf-8")
    assert "고칠 거리 1건 · 환경 한계 1건" in md
    assert "### 환경 한계 — 고칠 거리 아님" in md
    assert rows[0]["env_limit"] is True and "env_limit" not in rows[1]


def test_recheck_counts_env_limit_as_fixed(tmp_path, monkeypatch, capsys):
    """고친 뒤 스캔 쪽 경고(환경 한계)만 남으면 고친 것으로 센다. 다른 문제가 남거나 나빠지면 아니다."""
    before = [_row(issues=("broken_chars", "scan_page")), _row(issues=("broken_chars",)), _row(status="warn", issues=("table_ragged",))]
    for i, r in enumerate(before):
        r["path"] = f"doc{i}.pdf"
    (tmp_path / "findings.json").write_text(json.dumps(before, ensure_ascii=False), encoding="utf-8")
    after = {"doc0.pdf": {"status": "warn", "issues": ["scan_page"]},       # 깨짐은 고치고 스캔 쪽만 남음 → 고침
             "doc1.pdf": {"status": "warn", "issues": ["broken_chars"]},    # 그대로 → 안 고침
             "doc2.pdf": {"status": "error", "issues": []}}                  # 나빠짐
    monkeypatch.setattr(discover, "OUT", tmp_path)
    monkeypatch.setattr(discover, "run_isolated", lambda p: after[str(p)])
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    discover.recheck()
    assert capsys.readouterr().out.strip().endswith("고침 1/3 · 나빠짐 1")
    saved = json.loads((tmp_path / "recheck.json").read_text(encoding="utf-8"))
    assert saved[0]["env_limit"] is True and "env_limit" not in saved[1]


# ---------- 기록 페이지 ----------

REPORT = """# 보고

## 고친 것

- **가.pdf** (warn → ok)
  - 원인: 무엇
- 남은 한계 같은 덧말

## 못 고친 것

없음.

## 확인

- `python -m pytest -q`: 70 passed
"""


def test_report_items_and_tests():
    assert sil.report_items(REPORT, "고친 것") == ["가.pdf (warn → ok)"]
    assert sil.report_items(REPORT, "못 고친 것") == []
    assert sil.tests_passed(REPORT) == 70
    assert sil.tests_passed("테스트 45개 전부 통과") == 45
    assert sil.tests_passed("검증: 테스트=skipped") is None


def test_new_sources_diff():
    before = json.dumps({"urls": [{"url": "a", "name": "a.docx"}]})
    after = json.dumps({"urls": [{"url": "a", "name": "a.docx"}, {"url": "b", "name": "b.pptx"}]})
    assert sil.new_sources(before, after) == ["b.pptx"]
    assert sil.new_sources("", after) == ["a.docx", "b.pptx"]


def test_render_is_reproducible_and_classifies(tmp_path, monkeypatch):
    docs = tmp_path / "discovered.jsonl"
    runs = tmp_path / "runs.jsonl"
    rows = [_row(), _row(status="ok", issues=("table_sparse",)), _row(issues=("broken_chars",)),
            {**_row(status="error", issues=()), "error": "ValueError: 깨짐"}, _row(status="download", issues=())]
    rows.append({**_row(date="2026-12-21"), "date": "2026-12-21", "status": "ok", "issues": []})
    docs.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    runs.write_text(json.dumps({"date": "2026-12-22", "outcome": "main", "verify": "테스트=success",
                                "recheck": "고침 1/2 · 나빠짐 0", "tests": 70, "tests_status": "passed",
                                "fixed": ["가.pdf (warn → ok)"], "unfixed": [], "sources": ["b.pptx"]},
                               ensure_ascii=False) + "\n", encoding="utf-8")
    monkeypatch.setattr(sil, "DISCOVERED", docs)
    monkeypatch.setattr(sil, "RUNS", runs)
    page = sil.render()
    assert page == sil.render()  # 같은 입력 → 같은 결과
    assert "| 2026-12-22 | 5 | 1 | 1 | 1 | 1 | 1 | 코드 수정 main 반영 | 70개 통과 |" in page
    assert page.index("### 2026-12-22") < page.index("### 2026-12-21")  # 최신 날짜가 위
    assert "환경 한계 (고칠 거리 아님):" in page and "[warn] 문서.pdf — broken_chars" in page
    assert "새 출처:" in page and "b.pptx" in page

