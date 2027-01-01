"""검색어 정규화(query_terms)와 BM25 검색 회귀 테스트.

- 기능어·의문 표현은 빼고, 일반 동의어는 원래 낱말과 같은 무게로 더한다
- 질문이 '인터넷'이라 써도 문서의 '온라인'이 검색된다 (어휘 간극 완화)
- 문서 쪽에는 동의어를 더하지 않는다 (문서 낱말이 부풀지 않는다)
- 사용자 tokenizer를 주어도 같은 규칙이 적용된다
"""

from collections import Counter

from korag.retrieval import HybridIndex, query_terms
from korag.schema import Chunk


def test_query_terms_drops_function_words_and_question_words():
    terms = query_terms("이것은 어떻게 되나요?")
    assert terms == Counter()


def test_query_terms_adds_general_synonyms_with_same_weight():
    terms = query_terms("인터넷 이용 방법")
    assert terms["인터넷"] == 1.0 and terms["온라인"] == 1.0 and terms["웹"] == 1.0
    assert terms["이용"] == 1.0 and terms["사용"] == 1.0 and terms["활용"] == 1.0
    assert terms["방법"] == 1.0 and terms["방식"] == 1.0


def test_query_terms_repeated_word_accumulates_weight():
    terms = query_terms("이용 방법 이용")
    assert terms["이용"] == 2.0
    assert terms["사용"] == 2.0  # 동의어도 낱말이 나온 만큼 더해진다


def test_online_document_found_by_internet_query():
    chunks = [
        Chunk("온라인 쇼핑몰 순위: 1위 온라인 쇼핑몰", {"file_name": "a", "pages": [1]}),
        Chunk("오프라인 매장 순위 안내", {"file_name": "b", "pages": [1]}),
    ]
    top, _ = HybridIndex(chunks).search("인터넷 서비스 순위", k=1)[0]
    assert "온라인" in top.text


def test_stopwords_do_not_make_noise_chunks_match():
    chunks = [
        Chunk("이것은 어떻게 되는가에 대한 안내", {"pages": [1]}),
        Chunk("연차 휴가는 15일", {"pages": [2]}),
    ]
    index = HybridIndex(chunks)
    assert index.search("이것은 어떻게 되나요?", k=5) == []
    top, _ = index.search("연차 휴가는 며칠?", k=1)[0]
    assert "연차" in top.text


def test_document_side_is_not_expanded():
    # 질문 낱말만 동의어로 넓힌다. 문서 쪽 형태소에는 동의어를 더하지 않는다
    index = HybridIndex([Chunk("인터넷 보안 점검 안내", {"pages": [1]})])
    assert index._tf[0]["인터넷"] == 1
    assert index._tf[0]["온라인"] == 0 and index._tf[0]["웹"] == 0


def test_custom_tokenizer_is_used_for_query_terms():
    def splitter(text: str) -> list[str]:
        return text.split()

    terms = query_terms("인터넷 쇼핑몰", tokenizer=splitter)
    assert terms == Counter({"인터넷": 1.0, "온라인": 1.0, "웹": 1.0, "쇼핑몰": 1.0})
    chunks = [Chunk("온라인 쇼핑몰", {"pages": [1]}), Chunk("오프라인 시장", {"pages": [2]})]
    top, _ = HybridIndex(chunks, tokenizer=splitter).search("인터넷 쇼핑몰", k=1)[0]
    assert "온라인" in top.text


def test_compound_noun_split_differently_by_context_is_still_found():
    # Kiwi는 '점심시간'은 한 낱말, '점심시간은'은 '점심'+'시간'으로 나뉜다.
    # 질문이 색인에 없는 합성명사로 남아도 2음절 조각으로 다시 찾아야 한다.
    chunks = [Chunk("점심시간은 12시부터 1시간이다.", {"pages": [1]}), Chunk("주차장은 이번 주 폐쇄된다.", {"pages": [2]})]
    top, _ = HybridIndex(chunks).search("점심시간", k=1)[0]
    assert "12시" in top.text
    # 색인에 있는 낱말까지 함부로 조각내지는 않는다
    index = HybridIndex([Chunk("연차 휴가는 15일이다.", {"pages": [1]})])
    assert index._expand_oov(Counter({"연차": 1.0})) == Counter({"연차": 1.0})
