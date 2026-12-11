"""테스트용 샘플 문서를 그 자리에서 만든다 (저장소에 바이너리를 넣지 않기 위해)."""

import zipfile

import pytest

ROWS = [["구분", "2025년", "2026년"], ["매출", "1,200", "1,560"], ["영업이익", "130", "210"]]


@pytest.fixture
def sample_pdf(tmp_path):
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open()
    for p in range(2):
        page = doc.new_page()
        page.insert_text((72, 80), f"제{p + 1}장 사업 개요", fontname="korea", fontsize=16)
        page.insert_text((72, 110), "□ 추진 배경: 한국 문서는 표와 이미지가 많다.", fontname="korea", fontsize=11)
        x0, y0, w, h = 72, 150, 150, 24
        for r, row in enumerate(ROWS):
            for c, cell in enumerate(row):
                rect = pymupdf.Rect(x0 + c * w, y0 + r * h, x0 + (c + 1) * w, y0 + (r + 1) * h)
                page.draw_rect(rect)
                page.insert_text((rect.x0 + 5, rect.y0 + 16), cell, fontname="korea", fontsize=10)
    path = tmp_path / "사업계획서.pdf"
    doc.save(path)
    return path


@pytest.fixture
def scan_pdf(tmp_path):
    """글자 없이 그림만 있는 PDF (스캔본 흉내)."""
    pymupdf = pytest.importorskip("pymupdf")
    src = pymupdf.open()
    page = src.new_page()
    page.insert_text((72, 100), "스캔된 공문서 본문", fontname="korea", fontsize=20)
    pix = page.get_pixmap(dpi=100)
    doc = pymupdf.open()
    out = doc.new_page()
    out.insert_image(out.rect, pixmap=pix)
    path = tmp_path / "스캔본.pdf"
    doc.save(path)
    return path


def _p(text):
    return f"<hp:p><hp:run><hp:t>{text}</hp:t></hp:run></hp:p>"


@pytest.fixture
def sample_hwpml(tmp_path):
    """국가법령정보센터 "HWP 저장" 결과물 형식(XML인데 확장자는 .hwp)."""
    def para(text):
        return f'<P><TEXT CharShape="1"><CHAR>{text}</CHAR></TEXT></P>'

    def cell(r, c, text, colspan=1):
        return (f'<CELL RowAddr="{r}" ColAddr="{c}" RowSpan="1" ColSpan="{colspan}">'
                f'<PARALIST>{para(text)}</PARALIST></CELL>')

    table = ('<TABLE RowCount="2" ColCount="3">'
             '<ROW>' + cell(0, 0, "구분", 2) + cell(0, 2, "금액") + '</ROW>'
             '<ROW>' + cell(1, 0, "과태료") + cell(1, 1, "1차") + cell(1, 2, "300만원") + '</ROW>'
             '</TABLE>')
    xml = ('<?xml version="1.0" encoding="utf-8"?><HWPML Version="2.1"><HEAD SecCnt="1"/>'
           '<BODY><SECTION Id="0">'
           + para("제1조(목적) 이 영은 과태료 부과에 필요한 사항을 정한다.")
           + f'<P><TEXT CharShape="1"><CHAR>별표: </CHAR>{table}<CHAR> 끝.</CHAR></TEXT></P>'
           + '</SECTION></BODY></HWPML>')
    path = tmp_path / "별표.hwp"
    path.write_text(xml, encoding="utf-8")
    return path


@pytest.fixture
def sample_hwpx(tmp_path):
    rows = "".join(
        "<hp:tr>" + "".join(f"<hp:tc><hp:subList>{_p(c)}</hp:subList></hp:tc>" for c in row) + "</hp:tr>" for row in ROWS
    )
    section = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
        'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">'
        + _p("제1조(목적) 이 규정은 문서 처리에 필요한 사항을 정한다.")
        + _p("제2조(정의) 이 규정에서 쓰는 말의 뜻은 다음과 같다.")
        + _p("1. 문서란 업무에 쓰는 모든 기록을 말한다.")
        + f"<hp:p><hp:run><hp:tbl>{rows}</hp:tbl></hp:run></hp:p>"
        + "</hs:sec>"
    )
    path = tmp_path / "문서규정.hwpx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/hwp+zip")
        z.writestr("version.xml", '<hv:HCFVersion xmlns:hv="x" major="5" minor="1" micro="0" buildNumber="1"/>')
        z.writestr("Contents/section0.xml", section)
    return path
