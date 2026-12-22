# -*- coding: utf-8 -*-
"""같은 문서의 두 형식을 서로 검증한다.

- HWPX ↔ PDF (korea.kr 보도자료 3쌍): PDF 텍스트 레이어(엔진 무관)를 기준으로 HWPX 파싱 커버리지,
  반대로 HWPX 결과를 기준으로 PDF 파싱 커버리지.
- HWPML ↔ HWPX (법령 2쌍): 두 엔진이 같은 내용을 내는지.

실행: python tests/realdocs/cross_check.py
"""
import sys
from pathlib import Path

from korag import ingest, pdfutil
from korag.quality import coverage

HWP = Path("realdocs_cache/hwp")

PAIRS_PDF = [
    ("koreakr_통계청_장래인구추계2025-2075", "표126·병합셀1343"),
    ("koreakr_재검토기한규제정비결과", "표34"),
    ("koreakr_식약처_비무알코올점검결과", "표14"),
]
PAIRS_HML = [
    "law_개인정보보호법시행령_본문",
    "law_도로교통법시행규칙_본문",
]


def main() -> int:
    missing = 0
    print("== HWPX ↔ PDF (korea.kr 보도자료) ==")
    print(f"{'문서':34} {'HWPX가 PDF글자 커버':>18} {'PDF파싱이 HWPX 커버':>18}")
    for stem, note in PAIRS_PDF:
        hwpx, pdf = HWP / f"{stem}.hwpx", HWP / f"{stem}.pdf"
        if not (hwpx.exists() and pdf.exists()):
            print(f"{stem:34} 파일 없음")
            missing += 1
            continue
        hw_md = ingest(hwpx).doc.markdown()
        pdf_layer = "\n".join(pdfutil.text_layer(str(pdf)).values())
        pdf_md = ingest(pdf).doc.markdown()
        c1 = coverage(hw_md, pdf_layer)   # PDF에 있는 글자가 HWPX 결과에 있는가
        c2 = coverage(pdf_md, hw_md)      # HWPX 결과가 PDF 파싱에 있는가
        print(f"{stem[:32]:34} {c1:>17.1%} {c2:>17.1%}  ({note})")

    print("\n== HWPML ↔ HWPX (법령 본문, 두 엔진 비교) ==")
    for stem in PAIRS_HML:
        hml, hwpx = HWP / f"{stem}_HWPML.hwp", HWP / f"{stem}.hwpx"
        if not (hml.exists() and hwpx.exists()):
            print(f"{stem[:40]:42} 파일 없음")
            missing += 1
            continue
        a = ingest(hml).doc.markdown()
        b = ingest(hwpx).doc.markdown()
        print(f"{stem[:40]:42} hwpml→hwpx {coverage(a, b):.1%} / hwpx→hwpml {coverage(b, a):.1%}")
    if missing:
        print(f"\n{missing}쌍은 파일이 없어 견주지 못했다")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
