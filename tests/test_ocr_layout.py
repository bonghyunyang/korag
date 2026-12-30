"""OCR 읽는 순서(layout_lines) 회귀·속성 테스트.

실문서에서 잰 상자 좌표를 그대로 넣는다. 파서를 새로 만들지 않는 것처럼 시험도 문서 파일 없이 돈다.
- 1단 본문, 2단·3단 카드, 계단(티어) 표, 전체 너비 제목·각주, 가운데 짧은 상자, 가로 표, 빈 입력
- 상자 순서를 섞거나 좌표를 확대·축소해도 같은 줄이 나오고, 글자는 하나도 잃거나 겹치지 않는다
"""

import random

import pytest

from korag.parsers.ocr import layout_lines

# 행정안전부_2026년_적극행정_마일리지_제도_안내.pptx 2쪽 (RapidOCR 상자, 1376x717)
CARDS = [
    (43, 233, 1144, 67, "일상 속 작은 변화가 만드는 적극행정의 파도"),
    (493, 105, 391, 44, "Step 1 (소소한 노력)"),
    (495, 542, 832, 42, "Step2 (확실한 보상)"),
    (495, 981, 1269, 42, "Step 3 (문화 내재화)"),
    (551, 550, 823, 30, "마일리지 제도를 통해 그 작은"),
    (552, 97, 403, 30, "거창한 정책 개선만이 적극행정은"),
    (552, 959, 1292, 30, "소신껏 일하는 분위기가 조직 전체에"),
    (586, 88, 411, 30, "아닙니다.일상 업무 속 작은 실천과"),
    (586, 545, 831, 30, "성과들을 즉각적이고 의미 있는"),
    (586, 962, 1289, 30, "스며들어,적극행정이 행정안전부의"),
    (621, 146, 352, 29, "노력이 그 시작입니다."),
    (621, 586, 788, 29, "보상으로 연결합니다."),
    (621, 968, 1281, 29, "자연스러운 문화로 자리 잡습니다."),
]

# 같은 문서 10쪽 보상 티어 계단 배치 (1376x730)
LADDER = [
    (26, 158, 1213, 78, "마일리지 보상 티어 (The Reward Ladder)"),
    (254, 1194, 1271, 54, "5점"),
    (318, 952, 1031, 55, "4점"),
    (344, 1073, 1277, 40, "7만원 상당 보상품"),
    (379, 704, 787, 58, "3점"),
    (383, 1105, 1245, 37, "(3종중택1)"),
    (409, 829, 1033, 39, "5만원 상당 보상품"),
    (444, 466, 540, 52, "2점"),
    (447, 862, 1001, 37, "(2종중택1)"),
    (471, 585, 790, 40, "4만원 상당 보상품"),
    (503, 225, 298, 55, "1점"),
    (510, 618, 757, 37, "(2종중택1)"),
    (528, 343, 547, 39, "2만원 상당 보상품"),
    (542, 89, 216, 40, "1만원 상당"),
    (566, 376, 515, 37, "(2종중택1)"),
    (577, 91, 223, 37, "보상품(1종)"),
    (643, 249, 1180, 37, "보상은 구성원 의견 수렴 후 최종 확정되며, 수시(요구 시) 또는 연말에 지급됩니다."),
]

# 같은 문서 11쪽 5단 절차 (1376x727). 4·5단 사이 틈이 글자 높이의 0.6배로 좁다
STEPS = [
    (33, 223, 1154, 72, "부서신청(트랙 B)평가 및 승인 프로세스"),
    (458, 134, 240, 39, "Step 1:"),
    (494, 84, 290, 42, "부서 신청서 작성"),
    (543, 108, 268, 33, "가급적 1장 이내"),
    (571, 114, 259, 36, "메모보고작성"),
    (600, 104, 271, 39, "(증빙자료첨부)."),
    (456, 381, 495, 44, "Step 2:"),
    (495, 365, 512, 40, "부서장 검토"),
    (542, 364, 512, 34, "제출 전 부서장"),
    (572, 361, 514, 34, "자체 검토 진행."),
    (457, 631, 745, 42, "Step 3:"),
    (495, 601, 774, 40, "전담부서 제출"),
    (543, 588, 787, 33, "혁신행정담당관실로"),
    (571, 624, 752, 37, "신청서 접수."),
    (457, 882, 996, 42, "Step 4:"),
    (494, 863, 1014, 43, "평가단심사"),
    (543, 833, 1045, 33, "유관업무 담당 팀장급"),
    (572, 824, 1052, 35, "3명(제안, 지자체 평가,"),
    (601, 818, 1058, 36, "지자체 적극행정 담당)이"),
    (634, 830, 1047, 33, "적립기준 부합 여부 및"),
    (662, 864, 1012, 37, "증빙자료 확인."),
    (457, 1135, 1248, 42, "Step 5:"),
    (495, 1113, 1268, 40, "승인 및 관리"),
    (543, 1082, 1300, 33, "혁신행정담당관실에서"),
    (571, 1106, 1276, 36, "엑셀대장을 통해"),
    (604, 1104, 1278, 33, "승인 내역 누적 및"),
    (631, 1135, 1245, 38, "차감관리."),
]


def _texts(lines):
    return " ".join(lines).split()


def test_layout_lines_empty_and_single():
    assert layout_lines([], 400) == []
    assert layout_lines([(10, 20, 80, 12, "한 줄")], 400) == ["한 줄"]


def test_layout_lines_single_column_words_join():
    # 한 줄을 단어 상자로 나눠 읽은 보통 1단 본문
    items = [(10, 10, 50, 10, "가"), (12, 60, 100, 10, "나"), (12, 110, 150, 10, "다"),
             (40, 10, 90, 10, "라"), (40, 100, 160, 10, "마")]
    assert layout_lines(items, 200) == ["가 나 다", "라 마"]


def test_layout_lines_horizontal_table_rows():
    # 2행 3열 가로 표: 열마다 상자가 2개뿐이면 단으로 나누지 않고 행으로 읽는다
    items = [(10, 10, 70, 14, "구분"), (10, 120, 180, 14, "금액"), (10, 240, 300, 14, "비고"),
             (40, 10, 70, 14, "매출"), (40, 120, 180, 14, "1,200"), (40, 240, 300, 14, "10%")]
    assert layout_lines(items, 400) == ["구분 금액 비고", "매출 1,200 10%"]


def test_layout_lines_two_columns_with_full_width_title():
    items = [(10, 60, 340, 30, "전체 제목")]
    items += [(60 + i * 25, 20, 180, 18, f"왼{i}") for i in range(4)]
    items += [(60 + i * 25, 220, 380, 18, f"오{i}") for i in range(4)]
    assert layout_lines(items, 400) == ["전체 제목", "왼0", "왼1", "왼2", "왼3", "오0", "오1", "오2", "오3"]


def test_layout_lines_three_column_cards_real_slide():
    """실문서 2쪽: 카드 세 장이 줄마다 섞이던 회귀. 카드 하나를 통째로 읽고 다음 카드로 간다."""
    lines = layout_lines(CARDS, 1376)
    assert lines[0] == "일상 속 작은 변화가 만드는 적극행정의 파도"
    step1 = lines.index("Step 1 (소소한 노력)")
    step2 = lines.index("Step2 (확실한 보상)")
    step3 = lines.index("Step 3 (문화 내재화)")
    assert step1 < step2 < step3
    assert lines[step1 + 1:step2] == ["거창한 정책 개선만이 적극행정은", "아닙니다.일상 업무 속 작은 실천과", "노력이 그 시작입니다."]
    assert lines[step2 + 1:step3] == ["마일리지 제도를 통해 그 작은", "성과들을 즉각적이고 의미 있는", "보상으로 연결합니다."]
    assert lines[step3 + 1:] == ["소신껏 일하는 분위기가 조직 전체에", "스며들어,적극행정이 행정안전부의",
                                 "자연스러운 문화로 자리 잡습니다."]


def test_layout_lines_staircase_pairs_stay_together_real_slide():
    """실문서 10쪽: 계단 배치에서 '4점 7만원'처럼 점수와 금액이 어긋나던 회귀."""
    lines = layout_lines(LADDER, 1376)
    assert lines[0] == "마일리지 보상 티어 (The Reward Ladder)"
    assert lines[-1].startswith("보상은 구성원 의견 수렴 후")
    body = lines[1:-1]
    # 단마다 [점수, 보상, (선택)] 세 줄이 붙어 있어야 한다
    assert body == [
        "1점", "1만원 상당", "보상품(1종)",
        "2점", "2만원 상당 보상품", "(2종중택1)",
        "3점", "4만원 상당 보상품", "(2종중택1)",
        "4점", "5만원 상당 보상품", "(2종중택1)",
        "5점", "7만원 상당 보상품", "(3종중택1)",
    ]
    for score, amount in (("1점", "1만원"), ("2점", "2만원"), ("3점", "4만원"), ("4점", "5만원"), ("5점", "7만원")):
        i = body.index(score)
        assert score in body[i] and amount in body[i + 1], (score, body[i:i + 2])


def test_layout_lines_five_steps_narrow_gutter_real_slide():
    """실문서 11쪽: 5단 절차. 4·5단 사이 틈이 좁아도 단으로 나눠야 한다."""
    lines = layout_lines(STEPS, 1376)
    assert lines[0] == "부서신청(트랙 B)평가 및 승인 프로세스"
    starts = [lines.index(f"Step {i}:") for i in range(1, 6)]
    assert starts == sorted(starts)
    assert lines[starts[0] + 1:starts[1]] == ["부서 신청서 작성", "가급적 1장 이내", "메모보고작성", "(증빙자료첨부)."]
    assert lines[starts[4] + 1:] == ["승인 및 관리", "혁신행정담당관실에서", "엑셀대장을 통해", "승인 내역 누적 및", "차감관리."]


def test_layout_lines_centered_short_box_not_counted_twice():
    """가운데 짧은 상자가 좌우 단 양쪽에 걸쳐 세어지던 회귀 — 글자가 두 번 나오면 안 된다."""
    items = [(10 + i * 20, 10, 80, 10, f"왼{i}") for i in range(3)]
    items += [(10 + i * 20, 120, 190, 10, f"오{i}") for i in range(3)]
    items += [(10, 96, 104, 10, "가운데")]
    lines = layout_lines(items, 200)
    assert lines == ["왼0 가운데", "왼1", "왼2", "오0", "오1", "오2"]


def test_layout_lines_spanning_footnote_stays_at_bottom():
    items = [(10, 60, 340, 30, "전체 제목")]
    items += [(60 + i * 25, 20, 180, 18, f"왼{i}") for i in range(3)]
    items += [(60 + i * 25, 220, 380, 18, f"오{i}") for i in range(3)]
    items += [(160, 40, 360, 16, "각주: 전체 너비 안내문")]
    lines = layout_lines(items, 400)
    assert lines == ["전체 제목", "왼0", "왼1", "왼2", "오0", "오1", "오2", "각주: 전체 너비 안내문"]


@pytest.mark.parametrize("items,width", [(CARDS, 1376), (LADDER, 1376), (STEPS, 1376)])
def test_layout_lines_is_order_and_scale_invariant(items, width):
    """상자를 어떤 순서로 넣어도, 좌표를 같은 배율로 늘여도 결과가 같고 글자는 하나도 잃지 않는다."""
    base = layout_lines(items, width)
    assert sorted(_texts(base)) == sorted(_texts([t[4] for t in items]))
    rng = random.Random(20261230)
    for _ in range(5):
        shuffled = list(items)
        rng.shuffle(shuffled)
        assert layout_lines(shuffled, width) == base
    for scale in (0.5, 2.0):
        scaled = [(y * scale, x1 * scale, x2 * scale, h * scale, text) for y, x1, x2, h, text in items]
        assert layout_lines(scaled, width * scale) == base
