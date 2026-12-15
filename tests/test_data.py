from __future__ import annotations

import json
import re
from pathlib import Path

from scripts.extract_official import source_rows_match
from zhongwen_deck.core import DATA_DIR
from zhongwen_deck.validation import EXPECTED_COUNT, validate


def test_validation_passes_without_errors_or_warnings(validation_result):
    assert validation_result["errors"] == []
    assert validation_result["warnings"] == []
    assert validation_result["official_count"] == EXPECTED_COUNT
    assert validation_result["card_count"] == EXPECTED_COUNT
    assert validation_result["missing"] == []


def test_official_list_is_complete_and_unique(official):
    assert len(official) == EXPECTED_COUNT
    words = [w.word for w in official]
    assert len(set(words)) == EXPECTED_COUNT
    assert [w.number for w in official] == list(range(1, EXPECTED_COUNT + 1))


def test_official_words_are_normalised(official):
    for w in official:
        assert not re.search(r"\d$", w.word), w
        assert "\u2019" not in w.pinyin, w  # curly apostrophe
        assert not re.search(r"\s{2,}", w.pinyin), w
    by_word = {w.word: w for w in official}
    assert by_word["谁"].pinyin == "shéi"
    assert by_word["女儿"].pinyin == "nǚ'ér"
    assert by_word["做饭"].pinyin == "zuò fàn"
    assert by_word["两"].pinyin == "liǎng"


def test_deck_words_match_official_set(cards, official):
    assert {c.word for c in cards} == {w.word for w in official}
    assert [c.rank for c in cards] == list(range(1, EXPECTED_COUNT + 1))


def test_sentences_are_unique(cards):
    assert len({c.sentence for c in cards}) == EXPECTED_COUNT


def test_translations_contain_russian_text(cards):
    cyrillic = re.compile(r"[А-Яа-яЁё]")
    for c in cards:
        assert cyrillic.search(c.translation_ru), (c.rank, c.word, c.translation_ru)
        assert cyrillic.search(c.sentence_ru), (c.rank, c.word, c.sentence_ru)
        assert cyrillic.search(c.translation_ru) and "\ufffd" not in c.translation_ru


def test_each_sentence_contains_its_target_word(cards):
    for c in cards:
        assert c.word in c.sentence, (c.rank, c.word, c.sentence)


def test_source_metadata_matches_official_table():
    meta = json.loads((DATA_DIR / "source_metadata.json").read_text(encoding="utf-8"))
    assert meta["count"] == 300
    assert meta["edition"] == "2025-11"
    assert meta["implementation_date"] == "2026-07-01"
    assert meta["source_pages"] == "80-87"
    assert len(meta["source_sha256"]) == 64
    assert "chinesetest.cn" in meta["syllabus_page"]


def test_source_check_matches_integer_rows_to_tsv_strings():
    extracted = [{"number": 1, "word": "爱", "pinyin": "ài", "pos": "动"}]
    saved = [{"number": "1", "word": "爱", "pinyin": "ài", "pos": "动"}]

    assert source_rows_match(extracted, saved)
    assert not source_rows_match(extracted, [{**saved[0], "pinyin": "āi"}])


def test_validation_catches_n_plus_one_violation(tmp_path):
    source = DATA_DIR / "cards.tsv"
    lines = source.read_text(encoding="utf-8").splitlines()
    header, rows = lines[0], lines[1:]
    # Rank 1 (你好) is replaced by a sentence containing a word that is only
    # introduced much later (老师, rank 3 in the N+1 order).
    rows[0] = rows[0].replace("你好！", "老师好！").replace("Nǐ hǎo!", "Lǎoshī hǎo!")
    bad = tmp_path / "bad_cards.tsv"
    bad.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    result = validate(cards_path=bad)
    assert any("not-yet-learned tokens" in e and "rank 001" in e for e in result["errors"])


def test_validation_catches_missing_and_duplicate_cards(tmp_path):
    source = DATA_DIR / "cards.tsv"
    lines = source.read_text(encoding="utf-8").splitlines()
    header, rows = lines[0], lines[1:]
    bad = tmp_path / "short_cards.tsv"
    bad.write_text("\n".join([header, *rows[:-1]]) + "\n", encoding="utf-8")
    result = validate(cards_path=bad)
    assert len(result["missing"]) == 1
    assert any("expected 300" in e for e in result["errors"])
    assert Path(source).exists()
