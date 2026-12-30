"""자가개선 루프 도구: 환경 한계(scan_page) 분류와 기록 페이지 생성."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "realdocs"))
import discover  # noqa: E402
import gemini_vision  # noqa: E402
import pytest  # noqa: E402
import run_ingest  # noqa: E402
import self_improve_log as sil  # noqa: E402
import vision_env  # noqa: E402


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


@pytest.mark.parametrize("ocr, vision, limit", [
    (None, None, True),           # OCR도 비전도 없음 → 환경 한계
    ("rapidocr", None, False),    # OCR만 켬 → 고칠 거리
    (None, "gemini", False),      # 비전만 켬 → 고칠 거리
    ("rapidocr", "gemini", False),  # 둘 다 켬 → 고칠 거리
])
@pytest.mark.parametrize("issues", [("scan_page",), ("scan_page", "table_sparse")])
def test_env_limit_only_when_neither_ocr_nor_vision(ocr, vision, limit, issues):
    row = _row(issues=issues, **{k: v for k, v in (("ocr", ocr), ("vision", vision)) if v})
    assert discover.env_limit(row) is limit


def test_env_limit_on_logged_rows_with_vision(tmp_path, monkeypatch):
    """기록 페이지도 discover.env_limit 하나로 판정한다 → 비전을 켠 기록은 환경 한계로 세지 않는다."""
    assert sil._status_of(_row()) == "환경 한계"
    assert sil._status_of(_row(vision="gemini")) != "환경 한계"


# ---------- 비전 연결 (네트워크 없이) ----------

def test_find_key_env_then_registry_then_none(monkeypatch):
    class R:
        def __init__(self, out):
            self.stdout = out

    monkeypatch.setenv("GOOGLE_API_KEY", " k-env ")
    assert gemini_vision.find_key() == "k-env"
    monkeypatch.setenv("GOOGLE_API_KEY", "")  # 포크·로컬에서 시크릿이 비면 빈 문자열로 온다
    reg = "\r\nHKEY_CURRENT_USER\\Environment\r\n    GOOGLE_API_KEY    REG_SZ    k-reg\r\n"
    monkeypatch.setattr(gemini_vision.subprocess, "run", lambda *a, **k: R(reg))
    assert gemini_vision.find_key() == "k-reg"
    monkeypatch.setattr(gemini_vision.subprocess, "run", lambda *a, **k: R(""))  # 레지스트리에도 없음
    assert gemini_vision.find_key() is None

    def no_reg(*a, **k):  # 리눅스·맥: reg 명령이 없다
        raise FileNotFoundError("reg")

    monkeypatch.setattr(gemini_vision.subprocess, "run", no_reg)
    assert gemini_vision.find_key() is None


def test_auto_vision_needs_key(monkeypatch):
    monkeypatch.setattr(gemini_vision, "find_key", lambda: None)
    assert vision_env.auto_vision() is None
    monkeypatch.setattr(gemini_vision, "find_key", lambda: "k")
    fn = vision_env.auto_vision()
    assert callable(fn) and fn is gemini_vision.gemini_vision


def _fake_ingest(calls):
    from korag.schema import Block, Chunk, ParsedDoc, QualityReport

    def fake(path, **options):
        from korag.graph import IngestResult

        calls.append(options)
        doc = ParsedDoc(source=str(path), engine="pymupdf", blocks=[Block("text", "스캔 쪽을 비전이 읽은 한국어 본문입니다. " * 3, page=1)])
        return IngestResult(doc=doc, report=QualityReport(score=1.0), chunks=[Chunk(text="x", meta={})],
                            log=["vision: [1]쪽 다시 읽음 → [1]쪽 교체"])

    return fake


@pytest.mark.parametrize("key", [None, "k"])
def test_process_one_passes_vision_to_ingest(tmp_path, monkeypatch, key):
    import korag

    calls = []
    monkeypatch.setattr(korag, "ingest", _fake_ingest(calls))
    monkeypatch.setattr(gemini_vision, "find_key", lambda: key)
    monkeypatch.setattr(discover, "OUT", tmp_path)
    doc = tmp_path / "문서.pdf"
    doc.write_bytes(b"%PDF-1.4 x")
    row = discover.process_one(str(doc))
    assert calls[0]["vision"] is (gemini_vision.gemini_vision if key else None)
    assert row.get("vision") == ("gemini" if key else None)
    assert row["log"] == ["vision: [1]쪽 다시 읽음 → [1]쪽 교체"]  # 그래프 로그가 row에 그대로 실린다


@pytest.mark.parametrize("no_vision, key, want", [
    (False, "k", gemini_vision.gemini_vision),  # 기본: 키가 있으면 비전
    (False, None, None),                         # 키가 없으면 비전 없이 (깨지지 않음)
    (True, "k", None),                           # --no-vision: 키가 있어도 끔 (주간 로컬 기준선)
    (True, None, None),
])
def test_run_ingest_pick_vision(monkeypatch, no_vision, key, want):
    monkeypatch.setattr(gemini_vision, "find_key", lambda: key)
    assert run_ingest.pick_vision(no_vision) is want


def test_run_ingest_records_vision_in_summary(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(run_ingest, "ingest", _fake_ingest(calls))
    monkeypatch.setattr(gemini_vision, "find_key", lambda: "k")
    cache, out = tmp_path / "cache", tmp_path / "out"
    (cache / "d").mkdir(parents=True)
    (cache / "d" / "a.pdf").write_bytes(b"%PDF")
    here = tmp_path / "here"
    here.mkdir()
    (here / "manifest.json").write_text(json.dumps({"docs": [{"id": "a", "domain": "d", "file": "a.pdf", "pages": 1}]}),
                                        encoding="utf-8")
    monkeypatch.setattr(run_ingest, "HERE", here)
    monkeypatch.setattr(run_ingest, "CACHE", cache)
    monkeypatch.setattr(run_ingest, "OUT", out)
    for argv, want in (([], "gemini"), (["--no-vision"], None)):
        run_ingest.main(argv)
        row = json.loads((out / "summary.json").read_text(encoding="utf-8"))[0]
        assert row.get("vision") == want
        assert {"id", "pages", "engine", "score", "ok", "issues", "bad_pages", "blocks", "chunks", "tables", "sec", "log"} <= set(row)
    assert [c["vision"] for c in calls] == [gemini_vision.gemini_vision, None]
    # 비전이 있으면 차트·도표 설명(describe_images)까지 켜고, 비전이 없으면 끈다
    assert [c["describe_images"] for c in calls] == [True, False]
    assert json.loads((out / "summary.json").read_text(encoding="utf-8"))[0].get("describe_images") is None


def test_run_ingest_no_describe_images_flag(tmp_path, monkeypatch):
    """비전을 켜도 --no-describe-images면 그림 설명은 끈다 (비용 절약)."""
    calls = []
    monkeypatch.setattr(run_ingest, "ingest", _fake_ingest(calls))
    monkeypatch.setattr(gemini_vision, "find_key", lambda: "k")
    cache, out = tmp_path / "cache", tmp_path / "out"
    (cache / "d").mkdir(parents=True)
    (cache / "d" / "a.pdf").write_bytes(b"%PDF")
    here = tmp_path / "here"
    here.mkdir()
    (here / "manifest.json").write_text(json.dumps({"docs": [{"id": "a", "domain": "d", "file": "a.pdf", "pages": 1}]}),
                                        encoding="utf-8")
    monkeypatch.setattr(run_ingest, "HERE", here)
    monkeypatch.setattr(run_ingest, "CACHE", cache)
    monkeypatch.setattr(run_ingest, "OUT", out)
    run_ingest.main(["--no-describe-images"])
    assert calls[0]["vision"] is gemini_vision.gemini_vision
    assert calls[0]["describe_images"] is False
    row = json.loads((out / "summary.json").read_text(encoding="utf-8"))[0]
    assert row.get("vision") == "gemini" and "describe_images" not in row


def test_bench_qa_drops_docs_without_chunks(tmp_path, monkeypatch):
    """조각이 0개인 문서(OCR·비전 없이 못 읽은 스캔본)는 코퍼스와 질문에서 뺀다."""
    import bench_qa

    here, results = tmp_path / "here", tmp_path / "results"
    here.mkdir()
    results.mkdir()
    (here / "manifest.json").write_text(json.dumps({"docs": [
        {"id": "a", "domain": "d", "file": "가.pdf"},
        {"id": "b", "domain": "d", "file": "나.pdf"},
    ]}, ensure_ascii=False), encoding="utf-8")
    row = {"text": "본문", "meta": {"pages": [1], "kind": "text"}}
    (results / "a.chunks.jsonl").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    (results / "b.chunks.jsonl").write_text("", encoding="utf-8")  # 조각 0개 (못 읽은 문서)
    monkeypatch.setattr(bench_qa, "HERE", here)
    monkeypatch.setattr(bench_qa, "RESULTS", results)
    chunks, have, empty = bench_qa.load_chunks()
    assert [c.text for c in chunks] == ["본문"]
    assert list(have) == ["가.pdf"] and empty == ["나.pdf"]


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



def test_render_numbers_identical_runs_separately(tmp_path, monkeypatch):
    """하루에 내용이 똑같은 실행이 두 번 있어도 1, 2로 매긴다 (예전엔 둘 다 1)."""
    run = {"date": "2026-12-15", "outcome": "log", "verify": "v"}
    runs = tmp_path / "runs.jsonl"
    runs.write_text((json.dumps(run) + "\n") * 2, encoding="utf-8")
    monkeypatch.setattr(sil, "DISCOVERED", tmp_path / "none.jsonl")
    monkeypatch.setattr(sil, "RUNS", runs)
    page = sil.render()
    assert "루프 실행 1:" in page and "루프 실행 2:" in page


def _record(monkeypatch, runs, *extra):
    monkeypatch.setattr(sil, "RUNS", runs)
    monkeypatch.setattr(sil, "_git", lambda *a: "")
    monkeypatch.setattr(sys, "argv", ["x", "record", "--date", "2026-12-22", "--outcome", "log", *extra])
    assert sil.main() == 0
    return [json.loads(x) for x in runs.read_text(encoding="utf-8").splitlines()]


def test_record_is_idempotent_per_run(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    runs = tmp_path / "runs.jsonl"
    old = {"date": "2026-12-21", "outcome": "log"}
    runs.write_text(json.dumps(old) + "\n", encoding="utf-8")
    _record(monkeypatch, runs, "--run-id", "7")
    rows = _record(monkeypatch, runs, "--run-id", "7", "--verify", "다시")
    assert rows[0] == old and len(rows) == 2 and rows[1]["verify"] == "다시"  # 같은 실행은 바꿔 쓴다
    assert len(_record(monkeypatch, runs, "--run-id", "8")) == 3              # 다른 실행은 따로 남는다
    monkeypatch.setenv("GITHUB_RUN_ID", "8")
    assert len(_record(monkeypatch, runs)) == 3                               # Actions에서는 자동으로 잡힌다


def test_seed_refuses_to_overwrite(tmp_path, monkeypatch):
    runs = tmp_path / "runs.jsonl"
    runs.write_text('{"date": "2026-12-21"}\n', encoding="utf-8")
    monkeypatch.setattr(sil, "RUNS", runs)
    assert sil.seed(None) == 1
    assert runs.read_text(encoding="utf-8") == '{"date": "2026-12-21"}\n'


# ---------- 찾기: 실패·부분 성공을 삼키지 않는다 ----------

@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """네트워크 없는 discover 환경. 출처·받기·처리를 모두 가짜로 바꾼다."""
    out = tmp_path / "gh_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(discover, "CACHE", tmp_path)
    monkeypatch.setattr(discover, "OUT", tmp_path / "out")
    monkeypatch.setattr(discover, "LOG", tmp_path / "discovered.jsonl")
    monkeypatch.setattr(discover, "extra_sources", lambda: [])
    monkeypatch.setattr(discover, "kostat", lambda *a: [])
    monkeypatch.setattr(discover, "korea_kr", lambda *a: [
        {"source": "korea.kr", "post": str(i), "url": f"u{i}", "name": f"문서{i}.pdf"} for i in range(3)])
    monkeypatch.setattr(discover, "run_isolated", lambda p: {"status": "ok", "engine": "pymupdf"})

    def fetch(url, dest):
        if url in fetch.bad:
            raise TimeoutError("timed out")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"%PDF")
        return "OK 1KB"

    fetch.bad = set()
    monkeypatch.setattr(discover, "fetch", fetch)
    return fetch, tmp_path


def test_discover_reports_empty_source_and_failed_download(sandbox):
    fetch, tmp = sandbox
    fetch.bad = {"u1"}
    assert discover.discover(3, 1) == 0
    md = (tmp / "out" / "findings.md").read_text(encoding="utf-8")
    assert "하나도 못 찾음" in md and "download 문서1.pdf: 실패 (TimeoutError" in md
    assert "processed=2" in (tmp / "gh_output").read_text(encoding="utf-8")  # 못 받은 것은 '처리'로 세지 않는다
    assert len((tmp / "discovered.jsonl").read_text(encoding="utf-8").splitlines()) == 3


def test_discover_fails_when_nothing_was_processed(sandbox):
    fetch, tmp = sandbox
    fetch.bad = {"u0", "u1", "u2"}
    assert discover.discover(3, 1) == 1
    assert not (tmp / "discovered.jsonl").exists()


def test_failed_download_is_retried_then_given_up(sandbox):
    """한 번 못 받았다고 영영 빼지 않는다. 받아서 처리한 것은 다시 고르지 않는다."""
    fetch, tmp = sandbox
    fetch.bad = {"u1"}
    discover.discover(3, 1)
    assert discover.seen_urls() == {"u0", "u2"}
    row = {"url": "u1", "status": "download"}
    with (tmp / "discovered.jsonl").open("a", encoding="utf-8") as f:
        f.write((json.dumps(row) + "\n") * (discover.MAX_DOWNLOAD_TRIES - 1))
    assert discover.seen_urls() == {"u0", "u1", "u2"}


def test_env_limit_covers_fully_scanned_document():
    """모든 쪽이 스캔이면 상태가 warn이 아니라 empty다. OCR·비전이 없으면 이것도 환경 한계다."""
    assert discover.env_limit(_row(status="empty"))
    assert not discover.env_limit(_row(status="empty", ocr="rapidocr"))
    assert not discover.env_limit(_row(status="empty", issues=()))  # 이유 없이 비었으면 고칠 거리


@pytest.mark.parametrize("text, status", [
    ("Korea Forest Service completes wildfire management center in Indonesia", "ok"),  # 영문 보도자료 (12-21 오판)
    ("산림청은 인도네시아에 산불재난관리센터 구축을 완료했다고 밝혔다", "ok"),
    ("2010 2.1. 3.4 % -- 12", "empty"),
])
def test_process_one_empty_counts_letters_not_only_hangul(tmp_path, monkeypatch, text, status):
    import korag
    from korag.graph import IngestResult
    from korag.schema import Block, Chunk, ParsedDoc, QualityReport

    blocks = [Block("text", text), Block("image", "Picture name that is not body text")]
    monkeypatch.setattr(korag, "ingest", lambda p, **k: IngestResult(
        doc=ParsedDoc(str(p), "syhwp", blocks), report=QualityReport(1.0), chunks=[Chunk("x")]))
    monkeypatch.setattr(gemini_vision, "find_key", lambda: None)
    monkeypatch.setattr(discover, "OUT", tmp_path)
    doc = tmp_path / "문서.hwp"
    doc.write_bytes(b"x" * 30_000)
    assert discover.process_one(str(doc))["status"] == status


def test_cross_check_missing_files_is_not_success(tmp_path, monkeypatch, capsys):
    import cross_check

    monkeypatch.setattr(cross_check, "HWP", tmp_path)
    assert cross_check.main() == 1
    assert "5쌍은 파일이 없어" in capsys.readouterr().out


# ---------- Gemini 응답 (네트워크 없이) ----------

@pytest.fixture
def gemini(monkeypatch):
    """urlopen을 가짜로 바꾼다. 응답(dict·bytes)이나 예외를 차례로 내놓고, 기다린 시간을 센다."""
    import io

    def setup(*replies):
        queue, waits = list(replies), []

        def urlopen(req, timeout=None):
            assert timeout, "제한 시간 없는 요청"
            assert "k-secret" not in req.full_url  # 키는 헤더로만
            r = queue.pop(0)
            if isinstance(r, Exception):
                raise r
            return io.BytesIO(r if isinstance(r, bytes) else json.dumps(r).encode())

        monkeypatch.setattr(gemini_vision, "_model_cache", "m")
        monkeypatch.setattr(gemini_vision, "find_key", lambda: "k-secret")
        monkeypatch.setattr(gemini_vision.urllib.request, "urlopen", urlopen)
        monkeypatch.setattr(gemini_vision.time, "sleep", waits.append)
        return queue, waits

    return setup


def _answer(text=None, reason="STOP"):
    return {"candidates": [{"content": {"parts": [{"text": text}]} if text else {}, "finishReason": reason}]}


def _http(code):
    return gemini_vision.urllib.error.HTTPError("https://x", code, "x", {}, None)


def test_gemini_answers(gemini):
    gemini(_answer("글"), _answer())
    assert gemini_vision.gemini_vision(b"p", "q") == "글"
    assert gemini_vision.gemini_vision(b"p", "q") == ""  # 정상 종료인데 글이 없음 = 빈 쪽


@pytest.mark.parametrize("reply, match", [
    (_answer("잘린 글", "MAX_TOKENS"), "MAX_TOKENS"),
    (_answer(None, "RECITATION"), "RECITATION"),
    ({"promptFeedback": {"blockReason": "SAFETY"}}, "SAFETY"),
    (b"<html>", "Expecting value"),
])
def test_gemini_bad_answers_raise_with_reason(gemini, reply, match):
    gemini(reply)
    with pytest.raises((RuntimeError, ValueError), match=match) as e:
        gemini_vision.gemini_vision(b"p", "q")
    assert "k-secret" not in str(e.value)


def test_gemini_retry_is_bounded(gemini):
    _, waits = gemini(_http(429), _http(503), _answer("글"))
    assert gemini_vision.gemini_vision(b"p", "q") == "글" and waits == [10, 20]
    queue, waits = gemini(*[_http(429)] * 6)
    with pytest.raises(gemini_vision.urllib.error.HTTPError):
        gemini_vision.gemini_vision(b"p", "q")
    assert len(queue) == 2 and waits == [10, 20, 30]  # 4번에서 멈춘다
    queue, waits = gemini(_http(403), _answer("글"))
    with pytest.raises(gemini_vision.urllib.error.HTTPError):
        gemini_vision.gemini_vision(b"p", "q")
    assert len(queue) == 1 and not waits  # 권한 오류는 다시 하지 않는다


def test_large_pptx_size_limit():
    """30MB 상한 때 빠지던 40~49MB 파워포인트를 받는다 — 상한은 60MB로 두고 시간은 PER_DOC_TIMEOUT이 끊는다."""
    assert 50 * 2**20 <= discover.MAX_BYTES <= 100 * 2**20
    assert not discover.over_size_limit(49 * 2**20)
    assert discover.over_size_limit(discover.MAX_BYTES + 1)
