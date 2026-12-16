from __future__ import annotations

from zhongwen_deck.core import (
    HSK2_OFFICIAL_TSV,
    analyze_sentence,
    highlight_sentence,
    load_official,
    strip_non_hanzi,
    tokenize_fmm,
)


def test_fmm_prefers_longest_word():
    vocab = {"我", "去", "书", "店", "书店", "买"}
    assert tokenize_fmm("我去书店买书。", vocab) == ["我", "去", "书店", "买", "书"]


def test_fmm_unknown_characters_are_reported_individually():
    vocab = {"我", "是"}
    tokens = tokenize_fmm("我是龙。", vocab)
    assert tokens == ["我", "是", "龙"]


def test_strip_non_hanzi_keeps_only_chinese_characters():
    assert strip_non_hanzi("你好，Nǐ hǎo！") == "你好"


def test_analyze_sentence_accepts_only_learned_words_and_target():
    official = load_official()
    vocab = {w.word for w in official}
    allowed = {"我们", "是", "朋友", "好", "的", "我", "你", "们"}
    info = analyze_sentence("我们是好朋友。", "朋友", allowed, vocab)
    assert info["unknown"] == []
    assert info["tokens"] == ["我们", "是", "好", "朋友"]
    assert info["target_spans"] == [(4, 6)]


def test_analyze_sentence_reports_unlearned_longer_word_instead_of_characters():
    official = load_official()
    vocab = {w.word for w in official}
    # 书 and 店 are learned, but 书店 is a single official word and is not.
    allowed = {"我", "去", "书", "店", "买"}
    info = analyze_sentence("我去书店买书。", "买", allowed, vocab)
    assert info["tokens"] == ["我", "去", "书店", "买", "书"]
    assert info["unknown"] == ["书店"]
    assert info["target_spans"] == [(4, 5)]


def test_analyze_sentence_reports_unknown_non_hsk1_word():
    official = load_official()
    vocab = {w.word for w in official}
    allowed = set(vocab)
    info = analyze_sentence("这是苹果吗？", "苹果", allowed, vocab)
    assert info["unknown"] == []
    info = analyze_sentence("这是香蕉吗？", "苹果", allowed, vocab)
    assert "香" in info["unknown"] and "蕉" in info["unknown"]


def test_plural_men_card_highlights_only_suffix():
    official = load_official()
    vocab = {w.word for w in official}
    allowed = {"我", "是", "朋友", "们"}
    info = analyze_sentence("我们是朋友。", "们", allowed, vocab)
    assert info["unknown"] == []
    assert info["tokens"] == ["我们", "是", "朋友"]
    assert info["target_spans"] == [(1, 2)]
    html = highlight_sentence("我们是朋友。", info["target_spans"])
    assert html == '我<span class="hl">们</span>是朋友。'


def test_later_pronoun_card_highlights_whole_word():
    official = load_official()
    vocab = {w.word for w in official}
    allowed = {"我们", "是", "好朋友", "好", "朋友"}
    info = analyze_sentence("我们是好朋友。", "我们", allowed, vocab)
    assert info["unknown"] == []
    assert info["target_spans"] == [(0, 2)]
    html = highlight_sentence("我们是好朋友。", info["target_spans"])
    assert html == '<span class="hl">我们</span>是好朋友。'


def test_highlight_escapes_html_and_keeps_punctuation():
    html = highlight_sentence("A<B & 书。", [(6, 7)])
    assert html == "A&lt;B &amp; <span class=\"hl\">书</span>。"


def test_suffix_mian_card_highlights_only_suffix():
    vocab = {w.word for w in load_official()} | {w.word for w in load_official(HSK2_OFFICIAL_TSV)}
    allowed = set(vocab) - {"上面", "下面", "前面", "后面", "里面", "外面"}
    info = analyze_sentence("杯子在桌子上面。", "面", allowed, vocab)
    assert info["unknown"] == []
    assert info["tokens"] == ["杯子", "在", "桌子", "上面"]
    assert info["target_spans"] == [(6, 7)]
    html = highlight_sentence("杯子在桌子上面。", info["target_spans"])
    assert html == '杯子在桌子上<span class="hl">面</span>。'

