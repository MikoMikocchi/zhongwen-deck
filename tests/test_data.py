from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path

from scripts.extract_official import source_rows_match
from zhongwen_deck.core import (
    DATA_DIR,
    HSK2_CARDS_TSV,
    HSK2_OFFICIAL_TSV,
    HSK3_CARDS_TSV,
    HSK3_OFFICIAL_TSV,
    load_cards,
    load_official,
)
from zhongwen_deck.validation import (
    EXPECTED_COUNT,
    HSK2_EXPECTED_COUNT,
    HSK3_EXPECTED_COUNT,
    validate,
    validate_hsk2,
    validate_hsk3,
)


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


def test_grammar_notes_are_optional_but_nonempty_when_present(cards):
    cyrillic = re.compile(r"[А-Яа-яЁё]")
    with_notes = [c for c in cards if c.grammar_note_ru]
    assert 0 < len(with_notes) < len(cards)
    assert any(not c.grammar_note_ru for c in cards)
    for c in with_notes:
        assert cyrillic.search(c.grammar_note_ru), (c.rank, c.word)
        assert c.grammar_example and c.grammar_example_pinyin and c.grammar_example_ru
        assert cyrillic.search(c.grammar_example_ru), (c.rank, c.word)
        assert c.grammar_example.replace("[[", "").replace("]]", "") != c.sentence
        assert c.grammar_example.count("[[") == c.grammar_example.count("]]") >= 1
        assert (
            c.grammar_example_pinyin.count("[[")
            == c.grammar_example_pinyin.count("]]")
            == c.grammar_example.count("[[")
        )
        for value in (
            c.grammar_note_ru,
            c.grammar_example,
            c.grammar_example_pinyin,
            c.grammar_example_ru,
        ):
            assert "\ufffd" not in value
            assert "\t" not in value and "\n" not in value
    for c in cards:
        if not c.grammar_note_ru:
            assert not (c.grammar_example or c.grammar_example_pinyin or c.grammar_example_ru)


def test_grammar_notes_cover_key_grammar_cards(cards):
    by_word = {c.word: c for c in cards}
    assert by_word["吗"].grammar_note_ru and by_word["的"].grammar_note_ru
    assert by_word["了"].grammar_note_ru and by_word["不"].grammar_note_ru
    assert by_word["你好"].grammar_note_ru == ""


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


# --- HSK 2 ------------------------------------------------------------------


def test_hsk2_validation_passes_without_errors_or_warnings(hsk2_validation_result):
    assert hsk2_validation_result["errors"] == []
    assert hsk2_validation_result["warnings"] == []
    assert hsk2_validation_result["official_count"] == HSK2_EXPECTED_COUNT
    assert hsk2_validation_result["card_count"] == HSK2_EXPECTED_COUNT
    assert hsk2_validation_result["missing"] == []


def test_hsk2_official_list_covers_rows_301_to_500(hsk2_official):
    assert len(hsk2_official) == HSK2_EXPECTED_COUNT
    assert [w.number for w in hsk2_official] == list(range(301, 501))
    counts = Counter(w.word for w in hsk2_official)
    assert set(w for w, n in counts.items() if n > 1) == {"花", "过"}
    assert counts["花"] == 2 and counts["过"] == 2
    pinyins = {}
    for w in hsk2_official:
        pinyins.setdefault(w.word, []).append(w.pinyin)
    assert set(pinyins["过"]) == {"guò", "guo"}
    assert pinyins["花"] == ["huā", "huā"]


def test_hsk2_deck_words_match_official_multiset(hsk2_cards, hsk2_official):
    assert len(hsk2_cards) == HSK2_EXPECTED_COUNT
    assert [c.rank for c in hsk2_cards] == list(range(1, HSK2_EXPECTED_COUNT + 1))
    assert Counter(c.word for c in hsk2_cards) == Counter(w.word for w in hsk2_official)
    assert len({c.sentence for c in hsk2_cards}) == HSK2_EXPECTED_COUNT


def test_hsk2_cards_contain_russian_and_target(hsk2_cards):
    cyrillic = re.compile(r"[А-Яа-яЁё]")
    for c in hsk2_cards:
        assert cyrillic.search(c.translation_ru), (c.rank, c.word)
        assert cyrillic.search(c.sentence_ru), (c.rank, c.word)
        assert "\ufffd" not in c.translation_ru
        assert c.word in c.sentence, (c.rank, c.word, c.sentence)


def test_hsk2_grammar_notes_are_optional_but_nonempty_when_present(hsk2_cards):
    cyrillic = re.compile(r"[А-Яа-яЁё]")
    with_notes = [c for c in hsk2_cards if c.grammar_note_ru]
    assert 0 < len(with_notes) < len(hsk2_cards)
    assert any(not c.grammar_note_ru for c in hsk2_cards)
    for c in with_notes:
        assert cyrillic.search(c.grammar_note_ru), (c.rank, c.word)
        assert c.grammar_example and c.grammar_example_pinyin and c.grammar_example_ru
        assert cyrillic.search(c.grammar_example_ru), (c.rank, c.word)
        assert c.grammar_example.replace("[[", "").replace("]]", "") != c.sentence
        assert c.grammar_example.count("[[") == c.grammar_example.count("]]") >= 1
        assert (
            c.grammar_example_pinyin.count("[[")
            == c.grammar_example_pinyin.count("]]")
            == c.grammar_example.count("[[")
        )
        for value in (
            c.grammar_note_ru,
            c.grammar_example,
            c.grammar_example_pinyin,
            c.grammar_example_ru,
        ):
            assert "\ufffd" not in value
            assert "\t" not in value and "\n" not in value
    for c in hsk2_cards:
        if not c.grammar_note_ru:
            assert not (c.grammar_example or c.grammar_example_pinyin or c.grammar_example_ru)


def test_grammar_examples_are_new_and_unique(cards, hsk2_cards, hsk3_cards):
    all_cards = [*cards, *hsk2_cards, *hsk3_cards]
    card_sentences = {c.sentence for c in all_cards}
    examples = [
        c.grammar_example.replace("[[", "").replace("]]", "")
        for c in all_cards
        if c.grammar_note_ru
    ]
    assert len(examples) == 406
    assert len(set(examples)) == len(examples)
    assert not (set(examples) & card_sentences)


def test_hsk2_grammar_notes_cover_key_grammar_cards(hsk2_cards):
    by_rank = {c.rank: c for c in hsk2_cards}
    assert by_rank[159].word == "得" and by_rank[159].grammar_note_ru
    assert by_rank[160].word == "地" and by_rank[160].grammar_note_ru
    assert by_rank[161].word == "着" and by_rank[161].grammar_note_ru
    assert by_rank[163].word == "比" and by_rank[163].grammar_note_ru
    assert by_rank[68].word == "过" and by_rank[68].grammar_note_ru
    assert by_rank[1].word == "啊" and by_rank[1].grammar_note_ru == ""


def test_hsk2_source_metadata_matches_official_table():
    meta = json.loads((DATA_DIR / "hsk2_source_metadata.json").read_text(encoding="utf-8"))
    assert meta["count"] == 200
    assert meta["first_number"] == 301
    assert meta["last_number"] == 500
    assert meta["edition"] == "2025-11"
    assert meta["implementation_date"] == "2026-07-01"
    assert meta["source_pages"] == "87-92"
    assert len(meta["source_sha256"]) == 64
    assert "chinesetest.cn" in meta["syllabus_page"]


def test_hsk2_image_queries_cover_all_cards(hsk2_cards):
    path = DATA_DIR / "hsk2_image_queries.tsv"
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    assert len(rows) == HSK2_EXPECTED_COUNT
    assert [(int(r["rank"]), r["word"]) for r in rows] == [
        (c.rank, c.word) for c in hsk2_cards
    ]
    assert all(r["query"].strip() for r in rows)


def test_hsk2_image_manifest_covers_all_cards(hsk2_cards):
    manifest = json.loads((DATA_DIR / "hsk2_images.json").read_text(encoding="utf-8"))
    assert len(manifest) == HSK2_EXPECTED_COUNT
    assert sorted(int(k) for k in manifest) == list(range(1, 201))
    for card in hsk2_cards:
        entry = manifest[str(card.rank)]
        expected_name = f"zhongwen_hsk2_{card.rank:04d}.png"
        assert entry["word"] == card.word
        assert entry["file"] == expected_name
        assert entry["query"]
        assert entry["title"]
        image_path = DATA_DIR / "images" / expected_name
        assert image_path.exists() and image_path.stat().st_size > 500


def test_validation_catches_incomplete_grammar_example(tmp_path):
    source = DATA_DIR / "cards.tsv"
    lines = source.read_text(encoding="utf-8").splitlines()
    header, rows = lines[0], lines[1:]
    cols = rows[1].split("\t")  # rank 2 吗 has a grammar note
    cols[-1] = ""
    rows[1] = "\t".join(cols)
    bad = tmp_path / "bad_grammar.tsv"
    bad.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    result = validate(cards_path=bad)
    assert any("rank 002" in e and "grammar note" in e for e in result["errors"])


def test_validation_catches_grammar_example_that_repeats_sentence(tmp_path):
    source = DATA_DIR / "cards.tsv"
    lines = source.read_text(encoding="utf-8").splitlines()
    header, rows = lines[0], lines[1:]
    cols = rows[1].split("\t")  # rank 2 吗 has a grammar note
    cols[-3] = "你好吗？"
    rows[1] = "\t".join(cols)
    bad = tmp_path / "repeated_grammar.tsv"
    bad.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    result = validate(cards_path=bad)
    assert any("rank 002" in e and "repeats the card sentence" in e for e in result["errors"])


def test_validation_catches_unbalanced_grammar_highlights(tmp_path):
    source = DATA_DIR / "cards.tsv"
    lines = source.read_text(encoding="utf-8").splitlines()
    header, rows = lines[0], lines[1:]
    cols = rows[1].split("\t")
    cols[-3] = cols[-3].replace("]]", "")
    rows[1] = "\t".join(cols)
    bad = tmp_path / "unbalanced_grammar.tsv"
    bad.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    result = validate(cards_path=bad)
    assert any("rank 002" in e and "unbalanced highlights" in e for e in result["errors"])


def test_hsk2_validation_allows_hsk1_words_and_catches_future_hsk2_word(tmp_path):
    source = HSK2_CARDS_TSV
    lines = source.read_text(encoding="utf-8").splitlines()
    header, rows = lines[0], lines[1:]
    # Rank 1 (啊) already uses HSK 1 words. Replacing the sentence with a
    # future HSK 2 word (篮球, rank 103) must be rejected.
    assert "今天天气真好" in rows[0]
    rows[0] = rows[0].replace("今天天气真好", "篮球真好").replace(
        "Jīntiān tiānqì zhēn hǎo", "Lánqiú zhēn hǎo"
    )
    bad = tmp_path / "bad_hsk2.tsv"
    bad.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    result = validate_hsk2(cards_path=bad)
    assert any("not-yet-learned tokens" in e and "rank 001" in e and "篮球" in e for e in result["errors"])


def test_hsk2_validation_handles_duplicate_senses(tmp_path):
    source = HSK2_CARDS_TSV
    lines = source.read_text(encoding="utf-8").splitlines()
    header, rows = lines[0], lines[1:]
    # Dropping one of the two 花 cards leaves an official sense unplaced.
    out = []
    dropped = False
    for row in rows:
        if not dropped and "\t花\t" in row:
            dropped = True
            continue
        out.append(row)
    bad = tmp_path / "short_hsk2.tsv"
    bad.write_text("\n".join([header, *out]) + "\n", encoding="utf-8")
    result = validate_hsk2(cards_path=bad)
    assert result["missing"] == ["花"]
    assert any("expected 200" in e for e in result["errors"])
    assert load_cards(HSK2_CARDS_TSV)
    assert HSK2_OFFICIAL_TSV.exists()


# --- HSK 3 ------------------------------------------------------------------


def test_hsk3_validation_passes_without_errors_or_warnings(hsk3_validation_result):
    assert hsk3_validation_result["errors"] == []
    assert hsk3_validation_result["warnings"] == []
    assert hsk3_validation_result["official_count"] == HSK3_EXPECTED_COUNT
    assert hsk3_validation_result["card_count"] == HSK3_EXPECTED_COUNT
    assert hsk3_validation_result["missing"] == []


def test_hsk3_official_list_covers_rows_501_to_1000(hsk3_official):
    assert len(hsk3_official) == HSK3_EXPECTED_COUNT
    assert [w.number for w in hsk3_official] == list(range(501, 1001))
    counts = Counter(w.word for w in hsk3_official)
    assert set(w for w, n in counts.items() if n > 1) == {"得"}
    assert counts["得"] == 2
    pinyins = {}
    for w in hsk3_official:
        pinyins.setdefault(w.word, []).append(w.pinyin)
    assert pinyins["得"] == ["dé", "děi"]
    words = set(counts)
    hsk1 = {w.word for w in load_official()}
    hsk2 = {w.word for w in load_official(HSK2_OFFICIAL_TSV)}
    assert words & hsk1 == {"会", "只", "还"}
    assert words & hsk2 == {"地", "得", "站", "过去", "长"}


def test_hsk3_deck_words_match_official_multiset(hsk3_cards, hsk3_official):
    assert len(hsk3_cards) == HSK3_EXPECTED_COUNT
    assert [c.rank for c in hsk3_cards] == list(range(1, HSK3_EXPECTED_COUNT + 1))
    assert Counter(c.word for c in hsk3_cards) == Counter(w.word for w in hsk3_official)
    assert len({c.sentence for c in hsk3_cards}) == HSK3_EXPECTED_COUNT


def test_hsk3_cards_contain_russian_and_target(hsk3_cards):
    cyrillic = re.compile(r"[А-Яа-яЁё]")
    for c in hsk3_cards:
        assert cyrillic.search(c.translation_ru), (c.rank, c.word)
        assert cyrillic.search(c.sentence_ru), (c.rank, c.word)
        assert "\ufffd" not in c.translation_ru
        assert c.word in c.sentence, (c.rank, c.word, c.sentence)


def test_hsk3_grammar_notes_are_optional_but_nonempty_when_present(hsk3_cards):
    cyrillic = re.compile(r"[А-Яа-яЁё]")
    with_notes = [c for c in hsk3_cards if c.grammar_note_ru]
    assert 0 < len(with_notes) < len(hsk3_cards)
    assert any(not c.grammar_note_ru for c in hsk3_cards)
    for c in with_notes:
        assert cyrillic.search(c.grammar_note_ru), (c.rank, c.word)
        assert c.grammar_example and c.grammar_example_pinyin and c.grammar_example_ru
        assert cyrillic.search(c.grammar_example_ru), (c.rank, c.word)
        assert c.grammar_example.replace("[[", "").replace("]]", "") != c.sentence
        assert c.grammar_example.count("[[") == c.grammar_example.count("]]") >= 1
        assert (
            c.grammar_example_pinyin.count("[[")
            == c.grammar_example_pinyin.count("]]")
            == c.grammar_example.count("[[")
        )
        for value in (
            c.grammar_note_ru,
            c.grammar_example,
            c.grammar_example_pinyin,
            c.grammar_example_ru,
        ):
            assert "\ufffd" not in value
            assert "\t" not in value and "\n" not in value
    for c in hsk3_cards:
        if not c.grammar_note_ru:
            assert not (c.grammar_example or c.grammar_example_pinyin or c.grammar_example_ru)


def test_hsk3_grammar_notes_cover_key_grammar_cards(hsk3_cards):
    by_word = {c.word: c for c in hsk3_cards}
    for word in ("把", "被", "比较", "如果", "除了", "一边", "不但", "刚才", "刚"):
        assert by_word[word].grammar_note_ru, word
    assert by_word["阿姨"].grammar_note_ru == ""
    de_cards = [c for c in hsk3_cards if c.word == "得"]
    assert [c.rank for c in de_cards] == [395, 398]
    assert all(c.grammar_note_ru for c in de_cards)


def test_hsk3_source_metadata_matches_official_table():
    meta = json.loads((DATA_DIR / "hsk3_source_metadata.json").read_text(encoding="utf-8"))
    assert meta["count"] == 500
    assert meta["first_number"] == 501
    assert meta["last_number"] == 1000
    assert meta["edition"] == "2025-11"
    assert meta["implementation_date"] == "2026-07-01"
    assert meta["source_pages"] == "92-104"
    assert len(meta["source_sha256"]) == 64
    assert "chinesetest.cn" in meta["syllabus_page"]


def test_hsk3_image_queries_cover_all_cards(hsk3_cards):
    path = DATA_DIR / "hsk3_image_queries.tsv"
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    assert len(rows) == HSK3_EXPECTED_COUNT
    assert [(int(r["rank"]), r["word"]) for r in rows] == [
        (c.rank, c.word) for c in hsk3_cards
    ]
    assert all(r["query"].strip() for r in rows)


def test_hsk3_image_manifest_covers_all_cards(hsk3_cards):
    manifest = json.loads((DATA_DIR / "hsk3_images.json").read_text(encoding="utf-8"))
    assert len(manifest) == HSK3_EXPECTED_COUNT
    assert sorted(int(k) for k in manifest) == list(range(1, 501))
    for card in hsk3_cards:
        entry = manifest[str(card.rank)]
        expected_name = f"zhongwen_hsk3_{card.rank:04d}.png"
        assert entry["word"] == card.word
        assert entry["file"] == expected_name
        assert entry["query"]
        assert entry["title"]
        image_path = DATA_DIR / "images" / expected_name
        assert image_path.exists() and image_path.stat().st_size > 500


def test_hsk3_validation_allows_earlier_words_and_catches_future_hsk3_word(tmp_path):
    source = HSK3_CARDS_TSV
    lines = source.read_text(encoding="utf-8").splitlines()
    header, rows = lines[0], lines[1:]
    cols = rows[0].split("\t")
    assert cols[1] == "阿姨"
    cols[4] = "冰箱，你好！"
    cols[5] = "Bīngxiāng, nǐ hǎo!"
    rows[0] = "\t".join(cols)
    bad = tmp_path / "bad_hsk3.tsv"
    bad.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    result = validate_hsk3(cards_path=bad)
    assert any(
        "not-yet-learned tokens" in e and "rank 001" in e and "冰箱" in e
        for e in result["errors"]
    )


def test_hsk3_validation_handles_duplicate_senses(tmp_path):
    source = HSK3_CARDS_TSV
    lines = source.read_text(encoding="utf-8").splitlines()
    header, rows = lines[0], lines[1:]
    out = []
    dropped = False
    for row in rows:
        if not dropped and "\t得\t" in row:
            dropped = True
            continue
        out.append(row)
    bad = tmp_path / "short_hsk3.tsv"
    bad.write_text("\n".join([header, *out]) + "\n", encoding="utf-8")
    result = validate_hsk3(cards_path=bad)
    assert result["missing"] == ["得"]
    assert any("expected 500" in e for e in result["errors"])
    assert load_cards(HSK3_CARDS_TSV)
    assert HSK3_OFFICIAL_TSV.exists()
