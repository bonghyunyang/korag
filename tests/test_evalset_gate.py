"""0단계 판정 도구 테스트. 합성 마크다운만 쓰고 모델·실문서 없이 돈다."""

import importlib.util
import json
from pathlib import Path

import pytest

from korag import evalset
from korag.cli import main
from korag.evalset import CaseResult, EvalReport, Gate, GateInputError, load_gate_cases, normalize_text

TABLE = "| 항목 | 값 |\n|---|---|\n| 매출 | 1,200 |\n| 영업이익 | 210 |\n| 인원 | 35 |"
PHRASES = [f"점검 항목 {i}번 내용" for i in range(1, 7)]
ROWS = [["매출", "1,200"], ["영업이익", "210"]]


def body(phrases=PHRASES, table=True):
    parts = ["# 보고서"] + list(phrases) + ([TABLE] if table else [])
    return "\n\n".join(parts) + "\n"


def doc(name, files, *, expect=PHRASES, same_row=ROWS, has_table=True):
    """files: [(파일 이름, 내용)]"""
    return {"doc": name, "files": files, "expect": expect, "same_row": same_row if has_table else [], "has_table": has_table}


def full_set(n_docs=10, n_pairs=3):
    """문서 10개, 그중 3개는 파일 두 개짜리 쌍 → 파일 13개."""
    docs = []
    for i in range(n_docs):
        name = f"d{i:02d}"
        files = [(f"{name}.md", body())]
        if i < n_pairs:
            files.append((f"{name}-b.md", body()))
        docs.append(doc(name, files))
    return docs


def write_cases(tmp_path, docs, *, name="cases.json", header=None):
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir(exist_ok=True)
    eval_dir = tmp_path / "eval"
    eval_dir.mkdir(exist_ok=True)
    out = []
    for d in docs:
        rels = []
        for fname, content in d["files"]:
            (docs_dir / fname).write_text(content, encoding="utf-8")
            rels.append(f"../docs/{fname}")
        out.append({**d, "files": rels})
    data = {"reviewed_by": "tester", "reviewed_at": "2026-12-05", "normalization": "nfkc-dot-ws-v1"}
    data.update(header or {})
    data["documents"] = out
    path = eval_dir / name
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


# ---------------------------------------------------------------- 판정


def test_all_pass_is_go_and_paths_are_relative(tmp_path):
    cases = write_cases(tmp_path, full_set())
    out = tmp_path / "results.json"
    assert main(["eval", str(cases), "--gate", "--json", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["verdict"] == "go" and data["passed_docs"] == 10 and data["total_files"] == 13
    assert data["gate"]["min_recall"] == 0.9 and data["normalization"] == "nfkc-dot-ws-v1"
    files = [f["file"] for d in data["documents"] for f in d["files"]]
    assert files and not any(f.startswith("/") for f in files)
    assert "python" in data["env"]
    assert data["gate_is_default"] is True


def test_engine_error_is_one_line_without_absolute_path(tmp_path, monkeypatch):
    cases = write_cases(tmp_path, full_set())

    def boom(path, **_):
        raise RuntimeError(f"모든 엔진이 실패했습니다.\nsyhwp: 실패 ('{path}')")

    monkeypatch.setattr(evalset, "ingest", boom)
    report = evalset.run(cases, gate=Gate())
    err = report.cases[0].error
    assert err == "RuntimeError: 모든 엔진이 실패했습니다. / syhwp: 실패 ('../docs/d00.md')"
    assert str(tmp_path) not in report.table(Gate())


def test_gate_defaults_are_the_agreed_criteria():
    # K2: 합의된 0단계 기준. 바꾸려면 이 테스트와 계획을 함께 고쳐야 한다
    g = Gate()
    assert (g.min_recall, g.min_row, g.min_pass_docs, g.max_missed_failures) == (0.9, 0.8, 7, 0)
    assert (g.expected_docs, g.expected_files) == (10, 13)


def test_overridden_gate_is_marked_not_default(tmp_path, capsys):
    cases = write_cases(tmp_path, full_set())
    out = tmp_path / "results.json"
    assert main(["eval", str(cases), "--gate", "--min-recall", "0.5", "--json", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["gate_is_default"] is False
    assert "기본 기준이 아닌 값" in capsys.readouterr().err


def test_missed_failure_forces_no_go(tmp_path):
    docs = full_set()
    # 문구 절반이 빠졌지만 검수는 통과(ok=True)하는 문서 → 놓친 실패
    docs[5]["files"] = [("d05.md", body(PHRASES[:3]))]
    cases = write_cases(tmp_path, docs)
    report = evalset.run(cases, gate=Gate())
    missed = report.missed_failures(Gate())
    assert [c.doc for c in missed] == ["d05"] and missed[0].ok
    # 통과 문서는 9/10이어도 놓친 실패가 있으면 멈춤
    assert sum(d.passed for d in report.doc_results(Gate())) == 9
    assert report.verdict(Gate()) == "no-go"
    assert main(["eval", str(cases), "--gate"]) == 1
    text = report.failure_report(Gate(), {"python": "3.12"})
    assert "멈춤 (no-go)" in text and "놓친 실패" in text and PHRASES[5] in text


def test_pair_needs_both_files(tmp_path):
    docs = full_set()
    docs[0]["files"] = [("d00.md", body()), ("d00-b.md", body(PHRASES[:2]))]
    report = evalset.run(write_cases(tmp_path, docs), gate=Gate())
    d0 = report.doc_results(Gate())[0]
    assert [c.passed(Gate()) for c in d0.files] == [True, False]
    assert d0.passed is False


def test_no_table_row_is_na(tmp_path):
    docs = full_set()
    docs[9] = doc("d09", [("d09.md", body(table=False))], has_table=False)
    report = evalset.run(write_cases(tmp_path, docs), gate=Gate())
    c = report.doc_results(Gate())[9].files[0]
    assert c.row_rate is None and c.passed(Gate())
    assert "n/a" in report.table(Gate())


def test_engine_error_is_failure_not_missed(tmp_path):
    docs = full_set()
    docs[9] = doc("d09", [("d09.xyz", "읽을 엔진 없음")])
    report = evalset.run(write_cases(tmp_path, docs), gate=Gate())
    c = report.doc_results(Gate())[9].files[0]
    assert c.error and not c.passed(Gate()) and not c.missed_failure(Gate())
    # 나머지는 계속 채점됨
    assert sum(d.passed for d in report.doc_results(Gate())) == 9


# ---------------------------------------------------------------- 경계값


def _case(doc="d", text=(9, 10), row=(0, 0), ok=True, error=None):
    return CaseResult(file=f"{doc}.md", engine="text", quality=1.0, text_hit=text[0], text_total=text[1],
                      row_hit=row[0], row_total=row[1], doc=doc, ok=ok, error=error)


def test_threshold_boundaries():
    g = Gate()
    assert _case(text=(9, 10), row=(4, 5)).passed(g)
    assert not _case(text=(89, 100)).passed(g)
    assert not _case(text=(10, 10), row=(79, 100)).passed(g)


def test_doc_count_boundary():
    g = Gate()
    seven = EvalReport([_case(f"d{i}", text=(10, 10) if i < 7 else (0, 10), ok=False) for i in range(10)])
    six = EvalReport([_case(f"d{i}", text=(10, 10) if i < 6 else (0, 10), ok=False) for i in range(10)])
    assert seven.verdict(g) == "go" and six.verdict(g) == "no-go"


# ---------------------------------------------------------------- 입력 검사 (종료 2)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda docs: docs.pop(),  # 문서 9개(파일 12개)
        lambda docs: docs[0]["files"].pop(),  # 파일 12개
        lambda docs: docs[1].update(expect=PHRASES[:4]),  # expect 4개
        lambda docs: docs[1].update(expect=PHRASES + [f"추가 {i}" for i in range(5)]),  # expect 11개
        lambda docs: docs[1].update(same_row=[]),  # 표가 있는데 same_row 0개
        lambda docs: docs[1].pop("has_table"),
    ],
)
def test_bad_gate_input_exits_2(tmp_path, mutate):
    docs = full_set()
    mutate(docs)
    cases = write_cases(tmp_path, docs)
    with pytest.raises(GateInputError):
        load_gate_cases(cases)
    assert main(["eval", str(cases), "--gate"]) == 2


def test_draft_and_unreviewed_are_refused(tmp_path):
    draft = write_cases(tmp_path, full_set(), name="cases.draft.json")
    with pytest.raises(GateInputError, match="draft"):
        load_gate_cases(draft)
    assert main(["eval", str(draft), "--gate"]) == 2
    unreviewed = write_cases(tmp_path, full_set(), header={"reviewed_by": None})
    assert main(["eval", str(unreviewed), "--gate"]) == 2


def test_missing_file_exits_2(tmp_path):
    cases = write_cases(tmp_path, full_set())
    (tmp_path / "docs" / "d04.md").unlink()
    with pytest.raises(GateInputError, match="파일이 없습니다"):
        load_gate_cases(cases)
    assert main(["eval", str(cases), "--gate"]) == 2


# ---------------------------------------------------------------- 정규화


@pytest.mark.parametrize(
    "a, b",
    [("서울·부산", "서울ㆍ부산"), ("서울·부산", "서울・부산"), ("１２３", "123"), ("㈜한국", "(주)한국"), ("총 사업비", "총사업비")],
)
def test_normalize_text(a, b):
    assert normalize_text(a) == normalize_text(b)


def test_middle_dot_variants_fold_to_one():
    assert normalize_text("\u318d") == normalize_text("\u119e") == "\u00b7"


def test_jamo_output_is_flagged(tmp_path):
    docs = full_set()
    docs[9] = doc("d09", [("d09.md", body() + "\n\u1112\u1161\u11ab\n")])
    report = evalset.run(write_cases(tmp_path, docs), gate=Gate())
    flags = [c.jamo_in_output for c in report.cases]
    assert flags.count(True) == 1 and flags[-1]
    assert "자모" in report.table(Gate())


def test_legacy_list_format_still_works(tmp_path):
    (tmp_path / "a.md").write_text(body(), encoding="utf-8")
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps([{"file": "a.md", "expect": ["점검 항목 1번 내용", "없는 문구"]}], ensure_ascii=False))
    report = evalset.run(cases)
    assert report.text_recall == 0.5 and "없는 문구" in report.table()
    assert main(["eval", str(cases)]) == 0


# ---------------------------------------------------------------- fetch_realdocs


def _fetch_module():
    path = Path(__file__).resolve().parents[1] / "scripts" / "fetch_realdocs.py"
    spec = importlib.util.spec_from_file_location("fetch_realdocs", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_fetch_realdocs_sha(tmp_path):
    fetch = _fetch_module()
    src = tmp_path / "원본.pdf"
    src.write_bytes(b"%PDF-1.4 sample")
    good = fetch.sha256(src)

    def sources(sha, name="press-01.pdf"):
        p = tmp_path / f"sources-{name}.json"
        p.write_text(json.dumps({"version": 1, "documents": [{"id": "press-01", "page_url": "https://example.invalid",
            "files": [{"format": "pdf", "url": src.as_uri(), "filename": name, "sha256": sha}]}]}), encoding="utf-8")
        return p

    dest = tmp_path / "realdocs"
    assert fetch.main([str(sources(good)), "--dest", str(dest)]) == 0
    assert (dest / "press-01.pdf").read_bytes() == src.read_bytes()
    assert fetch.main([str(sources("0" * 64, "other.pdf")), "--dest", str(dest)]) == 1

    s = sources(None, "third.pdf")
    assert fetch.main([str(s), "--dest", str(dest), "--write-sha"]) == 0
    assert json.loads(s.read_text())["documents"][0]["files"][0]["sha256"] == good

    missing = tmp_path / "없음.json"
    missing.write_text(json.dumps({"documents": [{"page_url": "https://example.invalid", "files": [
        {"url": (tmp_path / "nope.pdf").as_uri(), "filename": "nope.pdf", "sha256": None}]}]}), encoding="utf-8")
    assert fetch.main([str(missing), "--dest", str(dest)]) == 1


def test_fetch_realdocs_manual_never_downloads(tmp_path, capsys):
    fetch = _fetch_module()
    src = tmp_path / "law.hwpx"
    src.write_bytes(b"law body")
    good = fetch.sha256(src)

    def sources(sha):
        p = tmp_path / "sources.json"
        p.write_text(json.dumps({"documents": [{"id": "law-02", "page_url": "https://law.example/page",
            "manual_steps": ["본문 저장 버튼으로 HWPX를 받는다"],
            "files": [{"format": "hwpx", "url": src.as_uri(), "filename": "law-02.hwpx", "sha256": sha,
                       "manual": True}]}]}), encoding="utf-8")
        return p

    dest = tmp_path / "realdocs"
    # 주소가 있어도 manual이면 내려받지 않고 안내만 한다
    assert fetch.main([str(sources(good)), "--dest", str(dest)]) == 1
    assert not (dest / "law-02.hwpx").exists()
    err = capsys.readouterr().err
    assert "직접 받기: law-02.hwpx" in err and "https://law.example/page" in err and "본문 저장 버튼" in err

    # 직접 넣어 두면 sha만 확인한다
    (dest / "law-02.hwpx").write_bytes(src.read_bytes())
    assert fetch.main([str(sources(good)), "--dest", str(dest)]) == 0
    assert fetch.main([str(sources("0" * 64)), "--dest", str(dest)]) == 1
    assert "판(시행일)이 바뀌었을 수" in capsys.readouterr().err
