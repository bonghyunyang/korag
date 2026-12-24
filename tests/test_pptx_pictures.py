"""그림으로 된 파워포인트: 검수가 잡아내고, OCR·비전이 그림을 읽고, 장에 있던 글은 하나도 잃지 않는다."""

import io
import random

import pytest

from korag import ingest
from korag.parsers import OcrParser, VisionParser, get, office
from korag.quality import inspect
from korag.schema import Block, ParsedDoc

pptx = pytest.importorskip("pptx")
Image = pytest.importorskip("PIL.Image")

READ = "적극행정 마일리지는 공무원의 적극적인 업무 태도를 북돋우려고 만든 제도이다."


def _img(color=(200, 200, 200), size=(80, 60), fmt="PNG", mode="RGB"):
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, format=fmt)
    buf.seek(0)
    return buf


def _deck():
    prs = pptx.Presentation()
    return prs, prs.slide_width, prs.slide_height


def _slide(prs, *, title=None, note=None, text=None, table=None):
    slide = prs.slides.add_slide(prs.slide_layouts[5 if title is not None else 6])
    if title is not None:
        slide.shapes.title.text = title
    if text:
        slide.shapes.add_textbox(0, 0, 100, 100).text_frame.text = text
    if table:
        t = slide.shapes.add_table(len(table), len(table[0]), 0, 0, 1000, 1000).table
        for r, row in enumerate(table):
            for c, v in enumerate(row):
                t.cell(r, c).text = v
    if note:
        slide.notes_slide.notes_text_frame.text = note
    return slide


def _save(prs, tmp_path, name="안내.pptx"):
    path = tmp_path / name
    prs.save(path)
    return path


def _reader(text=READ, bad=()):
    def fn(png, prompt=None):
        assert png.startswith(b"\x89PNG")
        fn.calls.append(png)
        if len(fn.calls) in bad:
            raise RuntimeError(f"HTTP 429 #{len(fn.calls)}")
        return text

    fn.calls = []
    return fn


def _picture_deck(tmp_path, n=3):
    prs, w, h = _deck()
    for i in range(n):
        _slide(prs).shapes.add_picture(_img((i, 0, 0)), 0, 0, w, h)
    return _save(prs, tmp_path)


# ---------- 가짜 통과를 잡는다 ----------

def test_picture_only_deck_is_not_a_pass(tmp_path):
    """그림 이름("Picture 1")을 읽은 글로 세어 점수 1.00으로 통과하던 문서."""
    res = ingest(_picture_deck(tmp_path), ocr=False)
    assert not res.report.ok and res.report.score == 0
    assert {(i.page, i.code) for i in res.report.issues} == {(1, "scan_page"), (2, "scan_page"), (3, "scan_page")}
    assert not res.chunks


@pytest.mark.parametrize("name", ["Picture 1", "화면 캡처 2026-12-25 오전 부서별 실적 보고서 최종본 수정.png", "豆量召望章礼豆量召望章礼", ""])
def test_placeholder_name_is_never_counted_as_text(name):
    doc = ParsedDoc("x.pptx", "pptx", [Block("image", name, page=1, meta={"placeholder": True})])
    assert [i.code for i in inspect(doc, image_pages={1}).issues] == ["scan_page"]
    assert [i.code for i in inspect(doc).issues] == ["empty"]


# ---------- OCR·비전이 읽는다 ----------

@pytest.mark.parametrize("kind", ["ocr", "vision"])
def test_picture_deck_is_read(tmp_path, kind):
    fn = _reader()
    res = ingest(_picture_deck(tmp_path), **({"ocr": fn} if kind == "ocr" else {"ocr": False, "vision": fn}))
    assert len(fn.calls) == 3
    assert res.report.ok, res.log
    assert {p for c in res.chunks for p in c.meta["pages"]} == {1, 2, 3}
    assert res.doc.markdown().count(READ) == 3


def test_ocr_first_then_vision_only_for_the_rest(tmp_path):
    ocr, vision = _reader(bad=(2,)), _reader()
    res = ingest(_picture_deck(tmp_path), ocr=ocr, vision=vision)
    assert len(ocr.calls) == 3 and len(vision.calls) == 1 and res.report.ok
    assert any("실패 (RuntimeError: HTTP 429 #2) — 2쪽" in line for line in res.log), res.log


def _add(slide, how, w, h):
    if how == "group":  # 묶음 안의 크기는 묶음만의 눈금으로 적힌다
        group = slide.shapes.add_group_shape()
        group.shapes.add_picture(_img(), 0, 0, 1000, 1000)
        group.left, group.top, group.width, group.height = 0, 0, w, h
    elif how == "tiles":  # 한 화면을 여러 조각으로 잘라 붙인 장
        for i in range(4):
            slide.shapes.add_picture(_img((i, 9, 9)), 0, h // 4 * i, w, h // 4)
    else:
        slide.shapes.add_picture(_img(fmt=how), 0, 0, w, h)


@pytest.mark.parametrize("how", ["PNG", "JPEG", "BMP", "GIF", "group", "tiles"])
def test_other_shapes_of_picture_slide(tmp_path, how):
    prs, w, h = _deck()
    _add(_slide(prs, title="요약", note="짧은 노트"), how, w, h)
    path = _save(prs, tmp_path)
    assert office.picture_slides(str(path)) == {1}
    assert not ingest(path, ocr=False).report.ok
    res = ingest(path, ocr=_reader())
    assert res.report.ok, res.log
    md = res.doc.markdown()
    assert "## 요약" in md and "(발표자 노트) 짧은 노트" in md and READ in md


@pytest.mark.parametrize("size", [1, 10])  # 화면 가득한 그림, 작은 그림
def test_long_speaker_note_does_not_hide_unread_picture(tmp_path, size):
    """노트는 화면에 없는 글이다. 노트가 길다고 그림뿐인 장이 통과하면 안 된다."""
    note = "이 장에서는 제도의 배경과 추진 경과를 차례로 설명하고 질문을 받습니다."
    prs, w, h = _deck()
    _slide(prs, note=note).shapes.add_picture(_img(), 0, 0, w // size, h // size)
    path = _save(prs, tmp_path)
    assert [i.code for i in ingest(path, ocr=False).report.issues] == ["scan_page"]
    res = ingest(path, ocr=_reader())
    assert res.report.ok and [b.text for b in res.doc.blocks] == [READ, f"(발표자 노트) {note}"]


def test_picture_in_placeholder_is_seen(tmp_path):
    """개체 틀에 넣은 그림은 shape_type이 PICTURE가 아니라서 통째로 사라졌다."""
    prs, _, _ = _deck()
    slide = prs.slides.add_slide(prs.slide_layouts[8])  # 그림과 설명
    next(p for p in slide.placeholders if p.placeholder_format.type == 18).insert_picture(_img())
    path = _save(prs, tmp_path)
    assert [b.kind for b in get("pptx").parse(str(path)).blocks] == ["image"]
    assert ingest(path, ocr=_reader()).report.ok


# ---------- 괜히 읽지 않는다 ----------

def test_slides_with_enough_text_or_small_logo_are_left_alone(tmp_path):
    prs, w, h = _deck()
    _slide(prs, title="제1장 개요").shapes.add_picture(_img(), 0, 0, w // 10, h // 10)  # 로고 붙은 간지
    _slide(prs, text="본문 글이 충분히 들어 있어서 배경 그림을 다시 읽을 까닭이 없는 장입니다.").shapes.add_picture(_img(), 0, 0, w, h)
    fn = _reader()
    res = ingest(_save(prs, tmp_path), ocr=fn, vision=fn, describe_images=True)
    assert res.report.ok and not fn.calls, res.log


def test_table_problem_is_not_sent_to_picture_reader(tmp_path):
    prs, w, h = _deck()
    _slide(prs, text=READ).shapes.add_picture(_img(), 0, 0, w, h)
    path = _save(prs, tmp_path)

    class Ragged:
        name, suffixes = "ragged", (".pptx",)

        def available(self):
            return True

        def parse(self, path, pages=None):
            table = f"| 구분 | 내용 |\n|---|---|\n| 목적 | {READ} | 남은칸 |"
            return ParsedDoc(str(path), self.name, [Block("table", table, page=1)])

    fn = _reader()
    res = ingest(path, engines=[Ragged(), OcrParser(fn), VisionParser(fn)])
    assert not fn.calls and sum("맡을 쪽 없음" in line for line in res.log) == 2
    assert {i.code for i in res.report.issues} == {"table_ragged"}


def test_repeated_picture_is_read_once(tmp_path):
    prs, w, h = _deck()
    for _ in range(5):
        _slide(prs).shapes.add_picture(_img(), 0, 0, w, h)
    fn = _reader()
    assert ingest(_save(prs, tmp_path), ocr=fn).report.ok and len(fn.calls) == 1


# ---------- 화면에 보이는 대로 넘긴다 ----------

def test_picture_png_crops_rotates_and_flattens(tmp_path):
    src = Image.new("RGBA", (100, 50), (0, 0, 0, 0))  # 투명 바탕
    src.paste((255, 0, 0, 255), (0, 0, 50, 50))       # 왼쪽 절반은 빨강
    buf = io.BytesIO()
    src.save(buf, format="PNG")
    prs, w, h = _deck()
    slide = _slide(prs)

    def png(**kw):
        buf.seek(0)
        pic = slide.shapes.add_picture(buf, 0, 0, w, h)
        for k, v in kw.items():
            setattr(pic, k, v)
        return Image.open(io.BytesIO(office.picture_png(pic)))

    plain = png()
    assert plain.size == (100, 50) and plain.getpixel((75, 25)) == (255, 255, 255)  # 검정이 아니라 흰색
    cropped = png(crop_left=0.5)
    assert cropped.size == (50, 50) and cropped.getpixel((10, 10)) == (255, 255, 255)
    assert png(crop_left=-0.2, crop_top=-0.1).size == (100, 50)  # 음수 자르기 = 여백
    turned = png(rotation=90)
    assert turned.size == (50, 100) and turned.getpixel((25, 10)) == (255, 0, 0)  # 시계 방향


def test_unreadable_picture_is_logged_and_others_survive(tmp_path):
    prs, w, h = _deck()
    slide = _slide(prs)
    bad = slide.shapes.add_picture(_img((1, 1, 1)), 0, 0, w, h // 2)
    slide.shapes.add_picture(_img((2, 2, 2)), 0, h // 2, w, h // 2)
    slide.part.related_part(bad._element.blip_rId)._blob = b"not an image"
    res = ingest(_save(prs, tmp_path), ocr=_reader())
    assert READ in res.doc.markdown()
    assert any("그림을 열 수 없음" in line and "1쪽 Picture 1" in line for line in res.log), res.log


# ---------- 속성: 무엇을 해도 있던 글은 남는다 ----------

@pytest.mark.parametrize("seed", range(12))
def test_reading_pictures_never_loses_slide_text(tmp_path, seed):
    rng = random.Random(20261225 + seed)
    prs, w, h = _deck()
    n = rng.randint(1, 5)
    for i in range(n):
        slide = _slide(prs, title=rng.choice([None, "", f"제목{i}"]), note=rng.choice([None, f"노트{i}"]),
                       text=rng.choice([None, f"글{i}"]), table=rng.choice([None, [["가", f"표{i}"], ["1", "2"]]]))
        for _ in range(rng.randint(0, 3)):
            _add(slide, rng.choice(["PNG", "group", "tiles"]), w // rng.choice([1, 8]), h // rng.choice([1, 8]))
    path = _save(prs, tmp_path)
    before = get("pptx").parse(str(path))
    kept = [(b.page, b.kind, b.text) for b in before.blocks if b.content]
    make = lambda: _reader(rng.choice([READ, "", "짧음"]), bad=rng.sample(range(1, 8), rng.randint(0, 3)))  # noqa: E731
    after = ingest(path, ocr=make(), vision=make()).doc
    left = [(b.page, b.kind, b.text) for b in after.blocks]
    assert [x for x in left if x in kept] == kept  # 하나도 안 사라지고 순서도 그대로
    assert all(b.page and 1 <= b.page <= n for b in after.blocks)
