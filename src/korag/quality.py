"""읽어 낸 결과가 믿을 만한지 쪽 단위로 검수한다.

모델을 쓰지 않는 빠른 규칙 검사다. 여기서 걸린 쪽만 다음 엔진이 다시 읽는다.
"""

from __future__ import annotations

import re
from collections import Counter

from .markdown import table_rows
from .schema import Block, Issue, ParsedDoc, QualityReport

_CID = re.compile(r"\(cid:\d+\)")
_MARKUP = re.compile(r"[|#*\-_`>\[\]()!:]")


def _plain(text: str) -> str:
    """비교용: 마크다운 기호와 공백을 걷어 낸 글자만."""
    return re.sub(r"\s+", "", _MARKUP.sub("", text))


def _is_hangul(ch: str) -> bool:
    return "가" <= ch <= "힣"


def _is_jamo(ch: str) -> bool:
    return "ㄱ" <= ch <= "ㆎ" or "ᄀ" <= ch <= "ᇿ"


def _is_private(ch: str) -> bool:
    return "" <= ch <= ""


def coverage(extracted: str, reference: str) -> float:
    """기준 글자 중 몇 %가 결과에 들어 있는가 (순서 무시, 글자 개수 기준)."""
    ref = Counter(_plain(reference))
    total = sum(ref.values())
    if total == 0:
        return 1.0
    got = Counter(_plain(extracted))
    return sum(min(n, got[ch]) for ch, n in ref.items()) / total


def broken_ratio(text: str) -> float:
    """깨진 글자(�·사설 영역·(cid:12))가 전체의 몇 할인가."""
    chars = [c for c in text if not c.isspace()]
    broken = sum(1 for c in chars if c == "�" or _is_private(c)) + 6 * len(_CID.findall(text))
    return broken / len(chars) if chars else 0.0


def check_blocks(blocks: list[Block], page: int | None = None) -> list[Issue]:
    """글자 깨짐·자모 분리·표 어긋남을 본다."""
    issues: list[Issue] = []
    text = "\n".join(b.content for b in blocks)
    chars = [c for c in text if not c.isspace()]
    n = len(chars)
    if n == 0:
        return issues

    broken = broken_ratio(text)
    if broken > 0.02:
        issues.append(Issue("broken_chars", f"깨진 글자 {broken:.0%}", page))

    jamo = sum(1 for c in chars if _is_jamo(c))
    hangul = sum(1 for c in chars if _is_hangul(c))
    if jamo > 10 and jamo / (jamo + hangul) > 0.3:
        issues.append(Issue("jamo_split", "한글 자모가 풀려서 나옴(ㅎㅏㄴㄱㅡㄹ)", page))

    # 한국 문서인데 한글보다 한자가 많으면 잘못된 OCR(중국어 모델 등)·글꼴 깨짐을 의심한다.
    # 실제 사례: 한국어 스캔 PDF를 중국어 OCR이 읽으면 "豆量 召(Gram)望章礼" 같은 결과가 나온다.
    hanja = sum(1 for c in chars if "\u4e00" <= c <= "\u9fff")
    if hanja >= 5 and hanja > hangul:
        issues.append(Issue("wrong_script", f"한글 대신 한자 위주로 읽힘(한자 {hanja}자, 한글 {hangul}자)", page))

    latin1 = sum(1 for c in chars if "À" <= c <= "ÿ")
    if latin1 > 10 and latin1 / n > 0.15:
        issues.append(Issue("mojibake", "인코딩이 깨진 것으로 보임", page))

    for b in blocks:
        if b.kind != "table":
            continue
        rows = table_rows(b.text)
        if not rows:
            continue
        widths = {len(r) for r in rows}
        if len(widths) > 1:
            issues.append(Issue("table_ragged", f"표의 칸 수가 행마다 다름 {sorted(widths)}", page))
        cells = [c for r in rows for c in r]
        if len(rows) >= 2 and cells and sum(1 for c in cells if not c) / len(cells) > 0.6:
            issues.append(Issue("table_sparse", "표의 빈 칸이 60%를 넘음", page, severe=False))
    return issues


# 글자 층 자체가 깨진 PDF에서 못 믿을 글자들. (문제 코드, 못 믿을 글자, 그런 글자 몇 개가 원래 글자 하나인가)
# 자모는 한 글자가 최대 3개로, UTF-8이 latin-1로 풀리면 한글 한 글자가 3개로 나온다.
_UNTRUSTED = (
    ("broken_chars", re.compile("[\ue000-\uf8ff\ufffd]"), 1),
    ("jamo_split", re.compile("[\u1100-\u11ff\u3131-\u318e]"), 3),
    ("mojibake", re.compile("[\u0080-\u00ff]"), 3),
)


def _reference_coverage(extracted: str, ref: str) -> float:
    """텍스트 레이어(ref)에 견줘 얼마나 읽혔는가.

    글자 층이 깨진 쪽은 깨진 글자를 기준으로 삼으면 OCR이 제대로 읽을수록 "누락"이 된다. 그런 쪽은
    멀쩡한 글자만 맞춰 보고, 깨진 자리는 글자 수로만 본다(내용이 빠진 결과까지 통과시키지 않게).
    """
    codes = {i.code for i in check_blocks([Block("text", ref)])}
    healthy, lost = _CID.sub("\ufffd", ref), 0.0
    if not codes & {code for code, _, _ in _UNTRUSTED}:
        return coverage(extracted, ref)
    for code, chars, per_char in _UNTRUSTED:
        if code in codes:
            healthy, n = chars.subn("", healthy)
            lost += n / per_char
    healthy_n = len(_plain(healthy))
    amount = min(1.0, len(_plain(extracted)) / max(1.0, healthy_n + lost))
    return min(amount, coverage(extracted, healthy)) if healthy_n >= 30 else amount


def _wordless_reference(ref: str) -> bool:
    """글자 층에 글자다운 글자(한글·영숫자·한자)가 거의 없으면 기준으로 쓸 수 없다.

    글꼴이 깨진 PDF는 글자 층이 기호(예: '·')만으로 꺼내지는 경우가 있다. 그런 층을 기준으로
    삼으면 OCR이 한글을 제대로 읽어도 '누락'으로 걸려 영영 통과하지 못한다.
    깨진 글자 코드(broken_chars·jamo_split·mojibake)로 이미 잡히는 층은 기존 계산(_reference_coverage)에 맡긴다.
    """
    plain = _plain(ref)
    if not plain or {i.code for i in check_blocks([Block("text", ref)])} & {c for c, _, _ in _UNTRUSTED}:
        return False
    words = sum(1 for c in plain if _is_hangul(c) or (c.isascii() and c.isalnum()) or "\u4e00" <= c <= "\u9fff")
    return words < 0.25 * len(plain)


def inspect(
    doc: ParsedDoc,
    *,
    raw_text: dict[int, str] | None = None,
    image_pages: set[int] | None = None,
    blank_pages: set[int] | None = None,
    pages: set[int] | None = None,
    min_coverage: float = 0.7,
) -> QualityReport:
    """문서 전체(또는 `pages`만) 검수.

    raw_text: PDF 텍스트 레이어처럼 "원래 들어 있어야 할 글자". 있으면 누락을 잡아낸다.
    image_pages: 그림이 있는 쪽. 글자는 없고 그림만 있으면 스캔본으로 본다.
    blank_pages: 원본에 아무것도 그려져 있지 않은 쪽. 읽을 것이 없으니 비어 있어도 문제로 세지 않는다.
        문서 전체가 빈 쪽이면 결과가 통째로 비므로 그대로 경고한다.
    """
    issues: list[Issue] = []
    if raw_text is not None:
        targets: list[int | None] = sorted(set(raw_text) | set(doc.pages))
    else:
        targets = list(doc.pages) or [None]
        if doc.page_blocks(None) and None not in targets:
            targets.append(None)
    blank = blank_pages or set()
    if blank.issuperset(targets):  # 고른 쪽(pages)이 아니라 문서 전체를 보고 정한다
        blank = set()
    if pages is not None:
        targets = [p for p in targets if p in pages]

    for page in targets:
        blocks = doc.page_blocks(page)
        extracted = "\n".join(b.content for b in blocks)
        got = len(_plain(extracted))
        # 발표자 노트는 화면에 없는 글이라, 노트가 길어도 화면의 그림을 읽은 것은 아니다
        shown = len(_plain("\n".join(b.content for b in blocks if not b.meta.get("note"))))
        ref = raw_text.get(page, "") if (raw_text and page is not None) else ""
        ref_n = len(_plain(ref))
        if ref_n >= 30 and _wordless_reference(ref):
            ref, ref_n = "", 0  # 기준으로 못 쓰는 글자 층은 없는 것처럼 본다

        if ref_n >= 30:
            cov = _reference_coverage(extracted, ref)
            if cov < min_coverage:
                issues.append(Issue("low_coverage", f"원문 글자의 {cov:.0%}만 읽힘", page))
        elif shown < 20 and page is not None and image_pages and page in image_pages:
            issues.append(Issue("scan_page", "글자 없이 그림만 있는 쪽(스캔본 추정)", page))
        elif got == 0 and page not in blank and (raw_text is None or not ref):
            issues.append(Issue("empty", "읽힌 내용이 없음", page))
        issues.extend(check_blocks(blocks, page))

    total = max(1, len(targets))
    bad = len({i.page for i in issues if i.severe})
    warn = sum(1 for i in issues if not i.severe)
    score = max(0.0, 1.0 - bad / total - 0.05 * warn)
    return QualityReport(score=round(score, 3), issues=issues)
