# korag

> 한국어 요약: [README.ko.md](https://github.com/bonghyunyang/korag/blob/main/README.ko.md)

[![tests](https://github.com/bonghyunyang/korag/actions/workflows/ci.yml/badge.svg)](https://github.com/bonghyunyang/korag/actions/workflows/ci.yml)
[![real documents weekly](https://github.com/bonghyunyang/korag/actions/workflows/realdocs.yml/badge.svg)](https://github.com/bonghyunyang/korag/actions/workflows/realdocs.yml)

**When your RAG gives wrong answers, the real cause is usually the input.** korag is a
**parsing & inspection layer** for Korean documents: it checks page by page whether a
document was actually read correctly before it enters your AI, re-reads broken pages
with a different engine, and honestly flags what it could not fix.

It handles HWP, HWPX, PDF, PPTX, DOCX, XLSX/XLS and Markdown the same way, and sits in front of
whatever embeddings, vector store and chains you already use (built on LangGraph).

```python
from korag import ingest

result = ingest("사업계획서.hwpx")
for chunk in result.chunks:      # pieces ready for RAG
    print(chunk.text, chunk.meta)
```

> Status: v0.1. Validated against 21 real public/corporate documents (8 PDF + 13 HWP-family)
> and real questions from allganize's public Korean RAG evaluation set (latest CI numbers below).

## The accident this tool prevents

This actually happened during validation. A parser read a scanned Korean medical document
and produced Chinese-character garbage like `豆量 召望章礼`. The scary part: without
inspection, that garbage **passes as "no issues" and goes straight into your vector DB**.
A user asks a question, the AI answers from garbage, and nobody ever learns why it's wrong.

korag's inspection caught it ("this should be Hangul, why is it mostly Hanja?"), re-read
the pages with another engine, and replaced them with a clean result. This kind of
**silent failure** is happening inside countless document chatbots right now, and there
was no tool that catches it.

If the AI chatbot is the chef, documents are the ingredients. korag is the inspector who
checks the ingredients before they enter the kitchen. However good the chef (GPT, Claude),
without inspection you occasionally serve a bad dish — and the customer blames the chef.

## Who this is for

If **"Korean documents + RAG + repeated operation"** all apply to you, this is your tool.

| Who | Pain | What korag gives you |
|---|---|---|
| In-house document chatbot developers | Broken parses silently enter the vector DB; only the answers get weird | Per-page inspection score + automatic retry — feeding garbage unknowingly becomes structurally impossible |
| Public-sector / government SI developers | Foreign tools choke on HWP/HWPX; air-gapped networks rule out APIs | HWP5, HWPX and HWPML support + everything runs without any model (vision is optional) |
| Legal tech / regulation Q&A | Splitting mid-article kills source attribution | Article-aware chunking (recognizes 제N조의M) + `[document > chapter > article]` path metadata |
| Scanned IR / contract analysis | Feeding whole documents to a vision model is a cost bomb | Detects scanned pages and re-reads only those — free local OCR first, a vision model only for what is left (a vision run on a 92-page document sent 1 page) |
| RAG instructors & students | Classes use .md files; the real world uses PDF/HWP | `korag eval` turns per-engine accuracy into numbers you can show |

### When you should NOT use it

- **You only handle English PDFs** → docling / LlamaParse ecosystems are bigger and better proven. korag's edge is Korean documents + the inspection loop.
- **A one-off job with a dozen documents** → just paste them into ChatGPT. No reason to stand up a pipeline.
- **Using the built-in retriever (`HybridIndex`) in production** → it's for tests and demos. Keep your production retriever.

## Install

```bash
pip install "korag[all]"        # PDF (OpenDataLoader + pypdfium2), HWP, Office, Korean morphology — no AGPL
pip install "korag[hwp]"        # or pick what you need: pdf, hwp, office, ko
pip install "korag[ocr]"        # optional: free local Korean OCR for scanned PDF pages (no torch)
pip install "korag[pymupdf]"    # optional: PyMuPDF4LLM, the only AGPL-3.0 engine
korag doctor                    # see which engines (and OCR engines) are ready
```

The default PDF engine (OpenDataLoader PDF) requires Java 11+. `korag[all]` dependencies are mostly
Apache-2.0 / MIT / BSD, with some MPL-2.0 (`certifi`, `meteorjson`); the AGPL-3.0 PyMuPDF4LLM is not part
of `all` and is installed only with `korag[pymupdf]`. `korag[ocr]` additionally pulls in
`opencv-python-headless` (bundles FFmpeg with LGPL notices), `shapely` (bundles GEOS, LGPL-2.1) and
`tqdm` (MPL-2.0 AND MIT). The package-by-package table read from an actual install is in
[`docs/ocr-licenses.md`](docs/ocr-licenses.md). The core depends only on langgraph and
langchain-core, so it is easy to carry into air-gapped networks. Without Java (and without
PyMuPDF4LLM), korag falls back to pypdfium2 from `korag[pdf]`, which reads digital text pages as
plain text.

## Usage

```python
from korag import ingest

result = ingest("사업계획서.pdf")

print("\n".join(result.log))     # what happened
print(result.report.summary())   # inspection result
```

Actual output for a 2-page PDF whose default engine missed most of the body
(log messages are in Korean):

```
엔진 순서: opendataloader → pymupdf
opendataloader: 읽기 완료 (블록 2개)
검수: 점수 0.00 · p.1 원문 글자의 57%만 읽힘 / p.2 원문 글자의 57%만 읽힘
pymupdf: [1, 2]쪽 다시 읽음 → [1, 2]쪽 교체
검수: 점수 1.00 · 문제 없음
청킹: 조각 4개
```

Reading: engine order was opendataloader → pymupdf; inspection scored 0.00 because only
57% of the embedded text was recovered; the failed pages were re-read and replaced;
final score 1.00, 4 chunks.

Each chunk is prefixed with where it came from, and tables stay intact:

```
[사업계획서 > 제1장 사업 개요]
|구분|2025년|2026년|
|---|---|---|
|매출|1,200|1,560|
|영업이익|130|210|
```

### With LangChain

```python
from korag.integrations import KoragLoader

docs = KoragLoader("공고문.hwpx").load()   # drop into the vector store you already use
```

### Bulk: whole folders

```python
from korag import ingest_many

batch = ingest_many("규정폴더/")        # subfolders included; the graph is built once and reused
print(batch.summary())
# 문서 120개: 통과 112 · 경고 6 · 실패 2 · 건너뜀 3(지원 외 형식)
#   실패 계약서.pdf: NoEngineError: ...
vector_store.add(batch.chunks)            # all chunks, ready to index
```

One file's failure never stops the batch, and every failure, warning and skipped file
lands in `summary()` — the no-silent-failure rule, applied at scale. Hand-rolled loops
tend to end up as `except: continue`, which silently drops documents; this is the
alternative that doesn't.

### Scanned pages without any model: local OCR (`korag[ocr]`)

```bash
pip install "korag[ocr]"   # RapidOCR + onnxruntime (Apache-2.0 / MIT), Korean PP-OCRv5 model, no torch
```

```python
result = ingest("보도자료.pdf")                 # ocr="auto" is the default: uses an installed OCR engine
result = ingest("보도자료.pdf", ocr="rapidocr")  # pick by name (raises if it is not installed)
result = ingest("보도자료.pdf", ocr=False)       # turn it off
```

- Only pages that **failed inspection** (scan-only page, broken glyphs, missing text …) are rendered
  and read by OCR. Pages that passed are never touched. Pages whose only problem is a misaligned
  table, or a few broken glyphs on a page that has a table, are not given to OCR (it would flatten
  the table into plain text); the warning stays and `vision=` takes them if given.
- Measured on real documents only for **scan-only pages** (table below). Recovery of broken-glyph pages
  was checked with a made PDF (text layer resolving to private-use glyphs, Korean scan as the page
  image) and the real RapidOCR engine (`tests/test_broken_chars_ocr.py`); a real scanned document
  with a broken font encoding is still unmeasured.
- The log says which OCR engine fixed how many pages: `OCR(rapidocr): 1쪽 읽어 1쪽 고침`.
- With no OCR package installed, behaviour is exactly as before: the scan page is flagged (`scan_page`).
- The Korean recognition model (~13 MB) is downloaded by rapidocr the first time it reads a page,
  so run it once where the network is available before moving to an air-gapped machine.
- PyMuPDF4LLM's own built-in OCR (English/Chinese) is switched off inside korag: it was turning
  Korean scans into garbage like `2010 2.1.` that passed inspection and blocked the Korean OCR.

Measured on two real government press releases (one image-only page each; Java + opendataloader;
the pages are an infographic and a chart summary):

| Document | OCR off | `ocr="auto"` (rapidocr) |
|---|---|---|
| Statistics Korea, Oct 2026 industrial activity (press release, PDF) | score 0.989 · `scan_page` p.5 · 15,872 Hangul chars | score **1.00** · no issues · 15,973 chars |
| Statistics Korea, 2021 wage-worker debt (PDF) | score 0.983 · `scan_page` p.3 · 14,646 chars | score **1.00** · no issues · 14,844 chars |

The numbers inside the infographic (e.g. `3.6%감소`, `6.5%`, `0.4p 하락`) are read. OCR boxes are
ordered by splitting the page at the gaps between boxes (2–3 column cards and stepped layouts,
with full-width titles and footnotes kept in place); regression tests use the RapidOCR box
coordinates from a real Korean government PPTX (`tests/test_ocr_layout.py`, 12 tests). Complex
infographic pages can still come out in rough reading order, and white-on-color titles can be missed.

**Plug in any OCR engine.** Anything with `name`, `available()` and `read(png) -> str` works,
and so does a plain function:

```python
from korag import ingest, register_ocr

def my_ocr(png: bytes) -> str:          # e.g. call your in-house OCR server
    return requests.post(OCR_URL, data=png).text

result = ingest("스캔.pdf", ocr=my_ocr)  # one-off
register_ocr(my_ocr, name="inhouse")     # or register it: ocr="inhouse", and ocr="auto" can pick it
```

**Order of engines for PDF pages that fail inspection:**

```
opendataloader → pymupdf → pypdfium2 → ocr (free, local) → vision (paid model, last resort)
```

- `pypdfium2` (Apache-2.0 / BSD-3-Clause, already part of `korag[pdf]`) reads digital-text pages
  with no Java and no AGPL. Tables come out as plain text; use `opendataloader` for table structure.
  Scanned pages read nothing there and still fall through to `ocr` → `vision`.

- OCR fixes what it can first; only the pages still failing go to `vision=` (saves cost).
  If no OCR engine is installed, passing `vision=` works exactly as before. If OCR is installed and
  you want the vision model to read the scanned pages instead (better on charts and layouts),
  turn OCR off: `ingest(path, vision=model, ocr=False)`.
- `engines=[...]` is used verbatim: `ocr` and `vision` are **not** appended. To include OCR in a
  custom list, add `OcrParser(engine)` from `korag.parsers`.
- CLI: `korag parse 문서.pdf --ocr none` (default `auto`).

### Scans & charts: attach a vision model

```python
result = ingest("스캔된_공문.pdf", vision=chat_model, llm=chat_model)
result = ingest("보고서.pdf", vision=chat_model, describe_images=True)   # numbers inside charts too
```

- `vision`: **only** pages that failed inspection are rendered as images and re-read by
  the model. The whole document is never sent, so cost stays low.
- `describe_images`: for pages where text parsed fine but charts/infographics exist,
  attaches an image description (one vision call per image page = extra cost). A page that
  vision already re-read during repair is not sent to vision a second time, and the realdocs
  OCR + vision benchmark turns `describe_images` on by default.
- `llm`: attaches a retrieval summary to each table. The original table is kept as-is.

Any LangChain chat model works. Without any model (air-gapped), everything else still runs.

### Command line

```bash
korag parse 문서.hwpx -o 문서.md        # to Markdown
korag ingest 문서.pdf -o 조각.jsonl     # to chunks
korag eval 평가.json                    # measure parsing accuracy
```

## How it works

korag does not write new parsers. It **picks good existing parsers, inspects their
output, and re-reads only the broken pages with the next engine.**

```
route → parse → inspect ─┬─ pass ──────────→ chunk → (table summary) → done
              ▲          └─ broken pages ─→ repair ─┐
              └─────────────────────────────────────┘
```

### Inspection rules (fast, no model required)

| Rule | What it catches |
|---|---|
| Missing text | Pages where <70% of the PDF's embedded text was recovered |
| Scanned page | Pages with images only, no text |
| Broken glyphs | `�`, `(cid:12)`, private-use-area characters |
| Decomposed Hangul | Jamo split apart like `ㅎㅏㄴㄱㅡㄹ` |
| Encoding damage | Mojibake like `¹®¼­` |
| Wrong script | Korean scans read by a Chinese OCR etc., coming out mostly Hanja (found in a real document) |
| Table misalignment | Tables whose rows have different cell counts |
| Sparse table | Tables whose cells are >60% empty (warning only). HWP and PPTX merged cells are filled first, so merged-heavy tables are not flagged by mistake |

### Chunking rules

- Recognizes `제N편/장/절/조` (part/chapter/section/article) as headings and cuts at
  article boundaries. In-text citations like 「제1조에 따른」 are not mistaken for headings.
- Breaks at Korean outline markers (`□ ■ ○ - ※ 1. 가. ①`), never mid-sentence.
- Tables stay as one chunk; overly long ones are split by rows with the header repeated.
  Captions like 「<표 1> …」 are attached to their table.
- Every chunk carries a `[document > chapter > article]` path.

## Engines

| Format | Engine | License | Notes |
|---|---|---|---|
| PDF | OpenDataLoader PDF | Apache-2.0 | Default. Requires Java |
| PDF | PyMuPDF4LLM | **AGPL-3.0** | Optional: `pip install "korag[pymupdf]"` |
| PDF (digital text, no Java / no AGPL) | pypdfium2 (PDFium) | Apache-2.0 / BSD-3-Clause | Part of `korag[pdf]`. Plain text only (no table structure) |
| PDF (scanned pages) | RapidOCR + onnxruntime | Apache-2.0, MIT | Optional: `pip install "korag[ocr]"`. Korean PP-OCRv5 model, only for pages that failed inspection |
| PDF | vision model | - | Only when you pass `vision=` |
| HWP, HWPX | syhwp | MIT | Reads the original directly, no PDF conversion. Merged cells filled across their span (like XLSX) |
| HWPML (.hwp/.hml) | built-in adapter | - | XML files produced by law.go.kr "Save as HWP"; automatic fallback when syhwp rejects |
| DOCX, PPTX | python-docx, python-pptx | MIT | PPTX: slide = page, speaker notes included; PPTX tables fill merged cells (like XLSX) |
| XLSX, XLS | openpyxl, xlrd | MIT, BSD | Sheet = page. Merged cells filled, title/unit/note rows kept as text, row labels carried down in statistics tables |

Adding an engine means implementing a single `parse(path, pages)`:

```python
from korag.parsers import register
register(MyParser(), order={".pdf": 0})   # try first for PDFs
```

OCR engines have their own, smaller interface (`read(png) -> str`) and registry: `register_ocr` (see above).

## Numbers, not vibes

"Did it parse well?" becomes a number instead of eyeballing.

```json
[{ "file": "사업계획서.pdf",
   "expect": ["추진 배경", "총사업비"],
   "same_row": [["영업이익", "210"]] }]
```

- `expect`: phrases that must appear in the output
- `same_row`: values that must share the **same table row** (verifies table structure survived)

### Real-document validation (2026-12-11: 8 PDFs + 13 HWP-family + 26 real questions from allganize)

| Metric | Result | Notes |
|---|---|---|
| Phrase recall (16 independently extracted answer phrases) | 100% | Tax guidebook, research reports, medical journal |
| Table same-row accuracy | 100% | Including complex survey statistics tables |
| Retrieval recall@5 (gold page in top 5) | **100%** (vision + image description + embedding hybrid) / 96.2% (vision) / 92.3% (local only) | 8 documents merged, 26 questions |
| HWP5 / HWPX / HWPML parse success | 13/13 | Law body & appendices, 2 RFPs, 3 press releases, disclosure tables |
| Same-document HWPX↔PDF cross-coverage (3 pairs) | 95.3–99.4% | Includes a document with 1,343 merged cells |
| Inspection detections | **0 false positives** | Every flagged scan/breakage/wrong-script was a real problem |

### Latest CI benchmark (2026-12-31)

CI re-downloads the public documents and re-runs the harness in `tests/realdocs/`. Latest results:

| Run (2026-12-31) | Corpus | Parse exceptions | recall@1 | recall@3 | recall@5 |
|---|---|---|---|---|---|
| Weekly baseline, local only (run [52891818250](https://github.com/bonghyunyang/korag/actions/runs/52891818250)) | 6 documents / 168 chunks, 25 questions | 0 | 22/25 (88.0%) | 24/25 (96.0%) | 24/25 (96.0%) |
| Manual `with_ocr_vision`, OCR + Gemini vision + image description (run [52784403707](https://github.com/bonghyunyang/korag/actions/runs/52784403707)) | 8 documents / 250 chunks, 32 questions | 0 | 27/32 (84.4%) | 30/32 (93.8%) | 31/32 (96.9%) |
| Manual run on PR #7 branch, local only (run [52794361291](https://github.com/bonghyunyang/korag/actions/runs/52794361291)) | 8 documents / 266 chunks, 36 questions | 0 | 30/36 (83.3%) | 35/36 (97.2%) | 35/36 (97.2%) |

- OCR + vision run: all 8 documents passed inspection at score 1.00; the one recall@5 miss is the
  MezzoMedia p.11 chart question (image evidence 6/7).
- Without OCR or vision, two scan-only PDFs (`Kafm015-11-15.pdf`,
  `kr-im-new-luxury-business-trends-20220520.pdf`) produce 0 chunks and are dropped from the
  question set instead of being counted as retrieval misses. That baseline downloaded 8 of 11
  manifest URLs: two sites returned a 143-byte block page to GitHub runners and one report is
  discontinued (notes in `tests/realdocs/manifest.json`), which is why the question count moves
  between runs (the PR #7 run downloaded 10 of 11).
- The optional Gemini-embedding hybrid step is `continue-on-error`; in run 52891818250 it stopped
  with HTTP 429, so these numbers are BM25 only.

The question set is small (25–36 questions across the latest runs) — it is the intersection of
the public allganize RAG-Evaluation-Dataset-KO with the documents that download here. The
harness and the document URL manifest live in `tests/realdocs/`, so every number above is
reproducible by anyone. Expanding the evaluation set is roadmap #1.

These numbers are not a one-off: **CI re-downloads the documents and re-measures weekly**
(`.github/workflows/realdocs.yml`). The badge at the top goes red if parsing throws,
fewer than 20 questions remain, or local-only recall@5 drops below 90%. The scheduled run is
the local-only baseline; a manual `workflow_dispatch` run can tick `with_ocr_vision` to run
the same corpus and gates with Java 21 + OpenDataLoader + `korag[ocr]` + Gemini vision
(`vision=`, `describe_images=True`, or OCR only when `GOOGLE_API_KEY` is not set).

On top of that, a **daily self-improvement loop** (`.github/workflows/self-improve.yml`)
processes documents it has never seen before — sampled from government press releases
(korea.kr, Statistics Korea: PDF, HWP, HWPX, XLSX, XLS) plus `tests/realdocs/sources.json`.
When something breaks, Claude fixes the code and adds a regression test; the change lands on
`main` only if the full test suite, a re-run of that day's problem documents, and the fixed-corpus
gates above all pass. Otherwise it is left as a pull request for review. Every processed
document is logged in `tests/realdocs/discovered.jsonl`.

The loop's runner processes and verifies with the local Korean OCR (`korag[ocr]`, `ocr="auto"`) and
Gemini vision (`vision=`, when the `GOOGLE_API_KEY` secret is set) switched on: OCR reads failing pages
first, vision only what is still left, and the fixed-corpus gate in the loop runs the same way. Each
finding records `ocr`, `vision` and the graph `log`, so a `scan_page` that remains even with OCR and
vision on is treated as something to fix (or, if the log shows a vision API error, reported as a
transient failure). The weekly fixed-corpus run above stays local-only (`--no-vision`) as the
baseline; the manual `with_ocr_vision` job measures the OCR + vision path.

**Daily run history** (documents processed per day, status, issues, what was fixed, new sources,
test counts) is generated automatically and kept on one page instead of in this README:
**[docs/self-improve-log.md](https://github.com/bonghyunyang/korag/blob/main/docs/self-improve-log.md)**.

Fixed by the loop so far (from its reports in the git history): PPTX tables breaking on in-cell
line breaks (`\v`), an HWP crash on UTF-16 surrogate pairs emitted for Hancom-only symbols,
Hancom equation-font (`HyhwpEQ`) glyphs in PDFs coming out as broken characters, and (by a
human, from a loop report) retrying downloads when a certificate error arrives wrapped in `URLError`.
The loop also widens its own sources every day (DOCX, PPTX and XLSX links from public institutions
and academic societies, added to `tests/realdocs/sources.json`). Scan-only pages are reported as an
*environment limit* (not something to fix) only in an environment with neither OCR nor vision.

## Honest limitations

Things you should know before you use it.

- **Inspection is rule-based.** It catches the failure classes it knows. The "wrong script"
  rule above exists because a real document taught us. A long tail of failure modes remains;
  the rule set grows as it gets used.
- **Merged cells in HWP and PPTX tables** are repeated across the cells they cover, as in XLSX,
  because Markdown tables have no column spans. Covered cells are filled first, so merged-heavy
  tables no longer trigger false `table_sparse` warnings; the output is still a filled grid
  rather than a true merged table. Cross-coverage on a document with 1,343 merged cells: 95.3%.
- Numbers inside **chart images on text-bearing pages** are not read by default. Turn on
  `describe_images=True` (extra cost).
- **Scanned PDF pages** are recovered by the optional local OCR (`korag[ocr]`), but a small mobile
  OCR model has limits: earlier measurements on low-resolution two-column scans were not good
  enough for retrieval, and complex infographic pages can come out in rough reading order.
  Multi-column, card and stepped layouts are split by box gaps and read column by column (tested
  on real PPTX OCR boxes), but white-on-color titles can still be missed. OCR text that passes
  inspection is kept and is not sent on to vision, so for such documents use `vision=model, ocr=False`.
- **Images inside HWP/DOCX/XLSX** are not read (placeholder only). OCR and vision cover PDF pages and
  picture-only PPTX slides; a picture on a slide that already has text is not read.
- HWP and DOCX have no page numbers.
- The built-in retriever (`HybridIndex`) is for tests and demos.
- On law.go.kr, **"Save as HWPX" exports less content than "Save as HWP"** (supplementary
  provisions and appendix lists missing — a source difference, not a parser bug). For laws, prefer .hwp.
- v0.1, one maintainer. The entire source is ~50KB though — readable in a day, Apache-2.0, fork-friendly.

## Roadmap

1. Expand real-document evaluation and per-engine scoreboards
2. Add Upstage Document Parse and Docling engines
3. Extract images from HWP/Office documents and describe them with vision
4. HWPX merged-cell handling
5. A question-answering graph example (retrieve → answer → cite sources)

## Development

```bash
pip install -e ".[dev]" pymupdf4llm
pytest
```

## License

Apache-2.0

Dependency license audit: [`docs/ocr-licenses.md`](docs/ocr-licenses.md)
