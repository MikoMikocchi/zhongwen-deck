from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import zipfile
from pathlib import Path
from unittest import mock

import pytest

from zhongwen_deck import build as build_mod
from zhongwen_deck import tts as tts_mod
from zhongwen_deck.core import (
    HSK2_CARDS_TSV,
    HSK2_OFFICIAL_TSV,
    HSK3_CARDS_TSV,
    HSK3_OFFICIAL_TSV,
    analyze_sentence,
    load_cards,
    load_official,
    strip_non_hanzi,
)


@pytest.fixture(scope="module")
def built_package(tmp_path_factory):
    out = tmp_path_factory.mktemp("dist") / "deck.apkg"
    audio_dir = tmp_path_factory.mktemp("audio")

    # No network in tests: write a small dummy mp3 for every requested text.
    def fake_generate_audio(jobs, audio_dir=audio_dir, voice=tts_mod.VOICE):
        audio_dir = Path(audio_dir)
        audio_dir.mkdir(parents=True, exist_ok=True)
        result = {}
        for text, rate in dict.fromkeys(jobs):
            path = audio_dir / tts_mod.audio_filename(text, voice, rate)
            path.write_bytes(b"MP3" + text.encode("utf-8"))
            result[(text, rate)] = path
        return result

    with mock.patch.object(tts_mod, "generate_audio", side_effect=fake_generate_audio):
        result = build_mod.build_deck(output_path=out, audio_dir=audio_dir)
    return result, out


def read_apkg(path):
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        media = json.loads(zf.read("media").decode("utf-8"))
        db_name = "collection.anki21" if "collection.anki21" in names else "collection.anki2"
        db_bytes = zf.read(db_name)
    db_path = path.with_suffix(".sqlite")
    db_path.write_bytes(db_bytes)
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        col = con.execute("select models, decks from col").fetchone()
        models = json.loads(col["models"])
        decks = json.loads(col["decks"])
        notes = [dict(r) for r in con.execute("select * from notes order by id")]
        cards = [dict(r) for r in con.execute("select * from cards order by due")]
    finally:
        con.close()
    return {"entries": names, "media": media, "models": models, "decks": decks, "notes": notes, "cards": cards}


def file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def unique_image_count(manifest_paths):
    digests = set()
    for manifest_path in manifest_paths:
        manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
        for entry in manifest.values():
            digests.add(file_sha256(build_mod.images.IMAGES_DIR / entry["file"]))
    return len(digests)


def hsk1_unique_images():
    return unique_image_count((build_mod.images.IMAGES_JSON,))


def hsk2_unique_images():
    return unique_image_count((build_mod.images.HSK2_IMAGES_JSON,))


def hsk3_unique_images():
    return unique_image_count((build_mod.images.HSK3_IMAGES_JSON,))


def image_src(image_html):
    match = re.fullmatch(r'<img class="card-image" src="([^"]+)">', image_html)
    assert match, image_html
    return match.group(1)


def assert_image_matches_source(image_html, source_name):
    src = image_src(image_html)
    images_dir = build_mod.images.IMAGES_DIR
    assert (images_dir / src).exists()
    assert file_sha256(images_dir / src) == file_sha256(images_dir / source_name)


def test_build_result_and_zip_entries(built_package):
    result, out = built_package
    assert out.exists() and out.stat().st_size > 0
    assert result.note_count == 300 and result.card_count == 300
    assert result.deck_name == "中文"
    assert result.subdeck_name == "中文::HSK1 词汇"
    pkg = read_apkg(out)
    assert {"collection.anki2", "media"} <= set(pkg["entries"])
    assert result.audio_file_count == 600
    # 300 words + 300 sentences, plus unique pictures (duplicate bytes shared).
    expected_images = hsk1_unique_images()
    assert result.image_file_count == expected_images
    assert len(pkg["media"]) == 600 + expected_images
    assert len(pkg["entries"]) == 2 + 600 + expected_images


def test_deck_hierarchy(built_package):
    _, out = built_package
    pkg = read_apkg(out)
    names = {d["name"] for d in pkg["decks"].values()}
    assert "中文" in names
    assert "中文::HSK1 词汇" in names
    subdeck = next(d for d in pkg["decks"].values() if d["name"] == "中文::HSK1 词汇")
    parent = next(d for d in pkg["decks"].values() if d["name"] == "中文")
    assert subdeck["name"].split("::")[0] == parent["name"]
    subdeck_id = str(build_mod.SUBDECK_ID)
    assert str(pkg["decks"][subdeck_id]["name"]) == "中文::HSK1 词汇"
    assert all(str(c["did"]) == subdeck_id for c in pkg["cards"])


def test_300_notes_and_300_cards_in_n_plus_1_order(built_package):
    _, out = built_package
    pkg = read_apkg(out)
    assert len(pkg["notes"]) == 300
    assert len(pkg["cards"]) == 300
    assert [c["due"] for c in pkg["cards"]] == list(range(1, 301))
    assert {c["ord"] for c in pkg["cards"]} == {0}
    assert all(c["type"] == 0 and c["queue"] == 0 for c in pkg["cards"])
    assert len({n["guid"] for n in pkg["notes"]}) == 300
    # Cards are written in rank order, so the new-card queue starts at rank 1.
    cards = load_cards()
    first_fields = pkg["notes"][0]["flds"].split("\x1f")
    last_fields = pkg["notes"][-1]["flds"].split("\x1f")
    assert first_fields[0] == cards[0].word == "你好"
    assert last_fields[0] == cards[-1].word == "第"
    assert first_fields[7] == "001"
    assert last_fields[7] == "300"


def test_model_fields_and_front_template_are_minimal(built_package):
    _, out = built_package
    pkg = read_apkg(out)
    assert len(pkg["models"]) == 1
    model = next(iter(pkg["models"].values()))
    assert [f["name"] for f in model["flds"]] == list(build_mod.FIELD_NAMES)
    assert model["sortf"] == build_mod.FIELD_NAMES.index("Rank")
    assert len(model["tmpls"]) == 1
    template = model["tmpls"][0]
    assert template["qfmt"] == "{{Hanzi}}"
    assert strip_non_hanzi(template["qfmt"]) == ""  # template contains no literal hanzi
    assert template["qfmt"].strip() == "{{Hanzi}}"
    # Only the hanzi appears on the front; no audio and no extra text.
    assert re.sub(r"\{\{[^}]+\}\}", "", template["qfmt"]) == ""


def test_back_template_has_all_required_elements_and_hides_helpers(built_package):
    _, out = built_package
    pkg = read_apkg(out)
    model = next(iter(pkg["models"].values()))
    afmt = model["tmpls"][0]["afmt"]
    for field in (
        "Hanzi",
        "Pinyin",
        "Translation",
        "SentenceHTML",
        "SentencePinyin",
        "SentenceTranslation",
        "AudioSentence",
        "Image",
    ):
        assert "{{" + field + "}}" in afmt
    for hidden in ("SentencePlain", "Rank"):
        assert "{{" + hidden + "}}" not in afmt
    assert afmt.index("{{Pinyin}}") < afmt.index("{{Translation}}") < afmt.index("{{SentenceHTML}}")
    assert afmt.index("{{SentenceHTML}}") < afmt.index("{{SentencePinyin}}") < afmt.index("{{SentenceTranslation}}")
    # Grammar notes are an optional block between the sentence and audio.
    grammar_block = "{{#GrammarNote}}<div class=\"grammar-note\">"
    assert grammar_block in afmt
    assert "{{GrammarNote}}" in afmt and "{{/GrammarNote}}" in afmt
    assert afmt.index("{{SentenceTranslation}}") < afmt.index("{{#GrammarNote}}")
    assert afmt.index("{{/GrammarNote}}") < afmt.index("{{AudioWord}} {{AudioSentence}}")
    # On the back: word sound, then sentence sound (Anki plays them in order).
    assert "tts_silence" not in afmt
    assert afmt.index("{{AudioWord}} {{AudioSentence}}") > afmt.index(
        "{{SentenceTranslation}}"
    )
    assert afmt.count("[sound:") == 0
    # The picture sits after the translation and before the divider.
    assert afmt.index("{{Translation}}") < afmt.index("{{Image}}") < afmt.index("<hr")
    # No literal images, audio, video or scripts in either template.
    for html in (model["tmpls"][0]["qfmt"], afmt):
        for forbidden in ("<img", "<audio", "<video", "<script", "<iframe", "url("):
            assert forbidden not in html.lower()


def test_css_is_minimal_and_has_highlight(built_package):
    _, out = built_package
    pkg = read_apkg(out)
    model = next(iter(pkg["models"].values()))
    css = model["css"]
    assert ".hl" in css
    for selector in (
        ".grammar-note",
        ".grammar-label",
        ".grammar-example",
        ".grammar-example-zh",
        ".grammar-example-pinyin",
        ".grammar-example-ru",
        ".grammar-hl",
    ):
        assert selector in css
    for forbidden in ("url(", "@import", "background-image", "linear-gradient", "radial-gradient", "box-shadow", "animation"):
        assert forbidden not in css.lower()
    # No extra fonts/assets are fetched.
    assert "@font-face" not in css.lower()


def test_every_note_contains_highlighted_sentence_and_translations(built_package):
    _, out = built_package
    pkg = read_apkg(out)
    cards = load_cards()
    official = load_official()
    vocab = {w.word for w in official}
    allowed = set()
    for idx, (card, note) in enumerate(zip(cards, pkg["notes"])):
        allowed.add(card.word)
        fields = note["flds"].split("\x1f")
        assert len(fields) == len(build_mod.FIELD_NAMES) == 12
        hanzi, pinyin, translation, sentence_html, sentence_pinyin, sentence_ru, sentence_plain, rank, audio_word, audio_sentence, image, grammar_note = fields
        assert hanzi == card.word
        assert pinyin == card.pinyin
        assert translation == card.translation_ru
        assert sentence_pinyin == card.sentence_pinyin
        assert sentence_ru == card.sentence_ru
        assert sentence_plain == card.sentence
        assert rank == f"{card.rank:03d}"
        assert audio_word == f"[sound:{tts_mod.audio_filename(card.word, tts_mod.VOICE, tts_mod.WORD_RATE)}]"
        assert audio_sentence == (
            f"[sound:{tts_mod.audio_filename(card.sentence, tts_mod.VOICE, tts_mod.SENTENCE_RATE)}]"
        )
        assert_image_matches_source(image, f"zhongwen_{card.rank:04d}.png")
        assert grammar_note == build_mod.grammar_note_html(card)
        info = analyze_sentence(card.sentence, card.word, allowed, vocab)
        assert info["unknown"] == []
        hl_texts = re.findall(r'<span class="hl">(.*?)</span>', sentence_html)
        assert hl_texts, (card.rank, sentence_html)
        expected_hl = "们" if card.word == "们" else card.word
        assert set(hl_texts) == {expected_hl}, (card.rank, hl_texts)
        # Stripping tags gives back the plain sentence.
        assert re.sub(r"<[^>]+>", "", sentence_html) == card.sentence
        assert "<" not in re.sub(r'<span class="hl">|</span>', "", sentence_html)


def test_plural_men_highlights_only_suffix(built_package):
    _, out = built_package
    pkg = read_apkg(out)
    men_note = next(n for n in pkg["notes"] if n["flds"].split("\x1f")[0] == "们")
    sentence_html = men_note["flds"].split("\x1f")[3]
    assert sentence_html == '我<span class="hl">们</span>是朋友。'


def test_build_is_reproducible(tmp_path):
    a = build_mod.build_deck(output_path=tmp_path / "a.apkg")
    b = build_mod.build_deck(output_path=tmp_path / "b.apkg")
    assert (a.model_id, a.parent_deck_id, a.subdeck_id) == (b.model_id, b.parent_deck_id, b.subdeck_id)
    pa, pb = read_apkg(a.output_path), read_apkg(b.output_path)
    # Same GUIDs, fields, deck/model definitions and card positions.
    assert [(n["guid"], n["flds"], n["sfld"], n["tags"]) for n in pa["notes"]] == [
        (n["guid"], n["flds"], n["sfld"], n["tags"]) for n in pb["notes"]
    ]
    assert [(c["due"], c["ord"], c["did"]) for c in pa["cards"]] == [
        (c["due"], c["ord"], c["did"]) for c in pb["cards"]
    ]

    def stable_model(pkg):
        model = next(iter(pkg["models"].values()))
        return (
            model["id"],
            model["name"],
            [f["name"] for f in model["flds"]],
            [(t["name"], t["qfmt"], t["afmt"]) for t in model["tmpls"]],
            model["css"],
            model["sortf"],
        )

    def stable_decks(pkg):
        return sorted((d["id"], d["name"], d.get("desc", "")) for d in pkg["decks"].values())

    assert stable_model(pa) == stable_model(pb)
    assert stable_decks(pa) == stable_decks(pb)


def test_audio_media_files_are_in_package_and_non_empty(built_package):
    result, out = built_package
    with zipfile.ZipFile(out) as zf:
        pkg_media = json.loads(zf.read("media").decode("utf-8"))
        names = set(pkg_media.values())
        assert len(names) == 600 + hsk1_unique_images()
        assert "tts_silence.mp3" not in names
        for zip_name in pkg_media:
            assert len(zf.read(zip_name)) > 0
    pkg = read_apkg(out)
    referenced = set()
    for note in pkg["notes"]:
        for field in note["flds"].split("\x1f"):
            referenced.update(re.findall(r"\[sound:([^\]]+)\]", field))
    images = {n for n in names if n.endswith(".png")}
    audio = names - images
    assert len(images) == result.image_file_count == hsk1_unique_images()
    assert images <= {f"zhongwen_{i:04d}.png" for i in range(1, 301)}
    # Every picture is referenced by exactly the card with the same rank.
    for note in pkg["notes"]:
        fields = note["flds"].split("\x1f")
        srcs = re.findall(r'src="([^"]+)"', fields[10])
        assert len(srcs) == 1 and srcs[0] in images
        referenced.update(srcs)
    assert referenced == names
    assert all(re.fullmatch(r"tts_[0-9a-f]{16}\.mp3", n) for n in audio)


def test_audio_can_be_disabled(tmp_path):
    out = tmp_path / "no_audio.apkg"
    result = build_mod.build_deck(output_path=out, audio=False)
    assert result.audio_file_count == 0
    expected_images = hsk1_unique_images()
    assert result.image_file_count == expected_images
    pkg = read_apkg(out)
    assert len(pkg["media"]) == expected_images
    assert all(name.endswith(".png") for name in pkg["media"].values())
    assert len(pkg["entries"]) == 2 + expected_images
    assert all("[sound:" not in n["flds"] for n in pkg["notes"])
    assert "[sound:" not in next(iter(pkg["models"].values()))["tmpls"][0]["afmt"]


def test_tts_cache_reuses_existing_files(tmp_path):
    name = tts_mod.audio_filename("你好", tts_mod.VOICE, tts_mod.WORD_RATE)
    (tmp_path / name).write_bytes(b"cached")
    # A cached file must be returned without calling the network.
    with mock.patch.object(tts_mod, "_synthesize", side_effect=AssertionError("network called")):
        paths = tts_mod.generate_audio([("你好", tts_mod.WORD_RATE)], audio_dir=tmp_path)
    assert paths[("你好", tts_mod.WORD_RATE)] == tmp_path / name


def test_build_refuses_invalid_cards(tmp_path):
    source = build_mod.CARDS_TSV
    lines = source.read_text(encoding="utf-8").splitlines()
    header, rows = lines[0], lines[1:]
    rows[0] = rows[0].replace("你好！", "老师好！").replace("Nǐ hǎo!", "Lǎoshī hǎo!")
    bad_cards = tmp_path / "bad.tsv"
    bad_cards.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    out = tmp_path / "should_not_exist.apkg"
    with pytest.raises(ValueError, match="validation failed"):
        build_mod.build_deck(cards_path=bad_cards, output_path=out)
    assert not out.exists()


# --- HSK 2 ------------------------------------------------------------------


@pytest.fixture(scope="module")
def built_hsk2_package(tmp_path_factory):
    out = tmp_path_factory.mktemp("dist_hsk2") / "deck.apkg"
    audio_dir = tmp_path_factory.mktemp("audio_hsk2")

    def fake_generate_audio(jobs, audio_dir=audio_dir, voice=tts_mod.VOICE):
        audio_dir = Path(audio_dir)
        audio_dir.mkdir(parents=True, exist_ok=True)
        result = {}
        for text, rate in dict.fromkeys(jobs):
            path = audio_dir / tts_mod.audio_filename(text, voice, rate)
            path.write_bytes(b"MP3" + text.encode("utf-8"))
            result[(text, rate)] = path
        return result

    with mock.patch.object(tts_mod, "generate_audio", side_effect=fake_generate_audio):
        result = build_mod.build_hsk2_deck(output_path=out, audio_dir=audio_dir)
    return result, out


def expected_hsk2_audio_count():
    cards = load_cards(HSK2_CARDS_TSV)
    keys = {(c.word, tts_mod.WORD_RATE) for c in cards} | {
        (c.sentence, tts_mod.SENTENCE_RATE) for c in cards
    }
    return len(keys)


def test_hsk2_build_result_and_ids(built_hsk2_package):
    result, out = built_hsk2_package
    assert out.exists() and out.stat().st_size > 0
    assert result.note_count == 200 and result.card_count == 200
    assert result.deck_name == "中文"
    assert result.subdeck_name == "中文::HSK2 词汇"
    assert result.parent_deck_id == build_mod.PARENT_DECK_ID
    assert result.subdeck_id == build_mod.HSK2_SUBDECK_ID
    assert result.model_id == build_mod.HSK2_MODEL_ID
    assert result.subdeck_id not in (build_mod.SUBDECK_ID, build_mod.MODEL_ID)
    assert result.model_id not in (build_mod.SUBDECK_ID, build_mod.MODEL_ID)
    audio_count = expected_hsk2_audio_count()
    assert result.audio_file_count == audio_count
    expected_images = hsk2_unique_images()
    assert result.image_file_count == expected_images
    pkg = read_apkg(out)
    assert {"collection.anki2", "media"} <= set(pkg["entries"])
    assert len(pkg["media"]) == audio_count + expected_images
    assert len(pkg["entries"]) == 2 + audio_count + expected_images


def test_hsk2_deck_hierarchy_and_tags(built_hsk2_package):
    _, out = built_hsk2_package
    pkg = read_apkg(out)
    names = {d["name"] for d in pkg["decks"].values()}
    assert {"中文", "中文::HSK2 词汇"} <= names
    subdeck_id = str(build_mod.HSK2_SUBDECK_ID)
    assert str(pkg["decks"][subdeck_id]["name"]) == "中文::HSK2 词汇"
    assert all(str(c["did"]) == subdeck_id for c in pkg["cards"])
    assert len(pkg["notes"]) == 200 and len(pkg["cards"]) == 200
    assert [c["due"] for c in pkg["cards"]] == list(range(1, 201))
    assert len({n["guid"] for n in pkg["notes"]}) == 200
    assert all(n["tags"].split() == ["HSK2", "HSK3.0"] for n in pkg["notes"])


def test_hsk2_model_matches_hsk1_layout_but_has_own_identity(built_hsk2_package):
    _, out = built_hsk2_package
    pkg = read_apkg(out)
    assert len(pkg["models"]) == 1
    model = next(iter(pkg["models"].values()))
    assert str(model["id"]) == str(build_mod.HSK2_MODEL_ID)
    assert model["name"] == build_mod.HSK2_MODEL_NAME
    assert [f["name"] for f in model["flds"]] == list(build_mod.FIELD_NAMES)
    assert model["sortf"] == build_mod.FIELD_NAMES.index("Rank")
    template = model["tmpls"][0]
    assert template["qfmt"] == "{{Hanzi}}"
    assert "{{Image}}" in template["afmt"]
    assert model["css"] == build_mod.CSS


def test_hsk2_notes_fields_highlights_and_duplicate_senses(built_hsk2_package):
    _, out = built_hsk2_package
    pkg = read_apkg(out)
    cards = load_cards(HSK2_CARDS_TSV)
    vocab = {w.word for w in load_official()} | {
        w.word for w in load_official(HSK2_OFFICIAL_TSV)
    }
    allowed = {w.word for w in load_official()}
    assert len(pkg["notes"]) == len(cards) == 200
    for card, note in zip(cards, pkg["notes"]):
        allowed.add(card.word)
        fields = note["flds"].split("\x1f")
        assert len(fields) == 12
        hanzi, pinyin, translation, sentence_html, sentence_pinyin, sentence_ru, sentence_plain, rank, audio_word, audio_sentence, image, grammar_note = fields
        assert hanzi == card.word
        assert pinyin == card.pinyin
        assert translation == card.translation_ru
        assert sentence_pinyin == card.sentence_pinyin
        assert sentence_ru == card.sentence_ru
        assert sentence_plain == card.sentence
        assert rank == f"{card.rank:03d}"
        assert audio_word == f"[sound:{tts_mod.audio_filename(card.word, tts_mod.VOICE, tts_mod.WORD_RATE)}]"
        assert audio_sentence == (
            f"[sound:{tts_mod.audio_filename(card.sentence, tts_mod.VOICE, tts_mod.SENTENCE_RATE)}]"
        )
        assert_image_matches_source(image, f"zhongwen_hsk2_{card.rank:04d}.png")
        assert grammar_note == build_mod.grammar_note_html(card)
        info = analyze_sentence(card.sentence, card.word, allowed, vocab)
        assert info["unknown"] == []
        hl_texts = re.findall(r'<span class="hl">(.*?)</span>', sentence_html)
        expected_hl = "面" if card.word == "面" else card.word
        assert set(hl_texts) == {expected_hl}, (card.rank, sentence_html)
        assert re.sub(r"<[^>]+>", "", sentence_html) == card.sentence

    # Both senses of the official homographs are present as separate cards.
    by_word = {}
    for card in cards:
        by_word.setdefault(card.word, []).append(card)
    assert [c.rank for c in by_word["花"]] == [187, 188]
    assert [c.rank for c in by_word["过"]] == [68, 141]
    mian = next(n for n in pkg["notes"] if n["flds"].split("\x1f")[0] == "面")
    assert mian["flds"].split("\x1f")[3] == '杯子在桌子上<span class="hl">面</span>。'


def test_grammar_note_html_has_explanation_and_formatted_example(built_hsk2_package):
    _, out = built_hsk2_package
    pkg = read_apkg(out)
    note = next(n for n in pkg["notes"] if n["flds"].split("\x1f")[0] == "告诉")
    grammar = note["flds"].split("\x1f")[11]
    assert grammar.startswith('<div class="grammar-explanation">')
    assert '告诉 + кому + что' in grammar
    assert '<div class="grammar-example">' in grammar
    assert (
        '<div class="grammar-example-zh">'
        '妈妈<span class="grammar-hl">告诉</span>我今天要下雨。</div>'
    ) in grammar
    assert (
        '<div class="grammar-example-pinyin">'
        'Māma <span class="grammar-hl">gàosu</span> wǒ jīntiān yào xià yǔ.</div>'
    ) in grammar
    assert '<div class="grammar-example-ru">Мама сказала мне, что сегодня будет дождь.</div>' in grammar
    assert "请告诉我你的名字" not in grammar
    assert grammar.index("grammar-explanation") < grammar.index("grammar-example-zh")
    assert grammar.index("grammar-example-zh") < grammar.index("grammar-example-pinyin")
    assert grammar.index("grammar-example-pinyin") < grammar.index("grammar-example-ru")

    da = next(n for n in pkg["notes"] if n["flds"].split("\x1f")[0] == "打")
    da_grammar = da["flds"].split("\x1f")[11]
    assert (
        '<div class="grammar-example-zh">'
        '周末我们一起去<span class="grammar-hl">打</span>篮球。</div>'
    ) in da_grammar

    bang = next(n for n in pkg["notes"] if n["flds"].split("\x1f")[0] == "帮忙")
    bang_grammar = bang["flds"].split("\x1f")[11]
    assert bang_grammar.count('<span class="grammar-hl">') == 4
    assert '<span class="grammar-hl">帮</span>' in bang_grammar
    assert '<span class="grammar-hl">忙</span>' in bang_grammar
    assert '<span class="grammar-hl">bāng</span>' in bang_grammar
    assert '<span class="grammar-hl">máng</span>' in bang_grammar

    simple = next(n for n in pkg["notes"] if n["flds"].split("\x1f")[0] == "啊")
    assert simple["flds"].split("\x1f")[11] == ""


def test_hsk2_image_and_audio_media(built_hsk2_package):
    result, out = built_hsk2_package
    with zipfile.ZipFile(out) as zf:
        pkg_media = json.loads(zf.read("media").decode("utf-8"))
        names = set(pkg_media.values())
        expected_images = hsk2_unique_images()
        assert len(names) == result.audio_file_count + expected_images
        for zip_name in pkg_media:
            assert len(zf.read(zip_name)) > 0
    images = {n for n in names if n.endswith(".png")}
    audio = names - images
    assert len(images) == expected_images
    assert images <= {f"zhongwen_hsk2_{i:04d}.png" for i in range(1, 201)}
    assert all(re.fullmatch(r"tts_[0-9a-f]{16}\.mp3", n) for n in audio)


@pytest.fixture(scope="module")
def built_combined_package(tmp_path_factory):
    out = tmp_path_factory.mktemp("dist_combined") / "zhongwen.apkg"
    audio_dir = tmp_path_factory.mktemp("audio_combined")

    def fake_generate_audio(jobs, audio_dir=audio_dir, voice=tts_mod.VOICE):
        audio_dir = Path(audio_dir)
        audio_dir.mkdir(parents=True, exist_ok=True)
        result = {}
        for text, rate in dict.fromkeys(jobs):
            path = audio_dir / tts_mod.audio_filename(text, voice, rate)
            path.write_bytes(b"MP3" + text.encode("utf-8"))
            result[(text, rate)] = path
        return result

    with mock.patch.object(tts_mod, "generate_audio", side_effect=fake_generate_audio):
        result = build_mod.build_combined_deck(output_path=out, audio_dir=audio_dir)
    return result, out


def test_combined_package_contains_parent_and_both_subdecks(built_combined_package):
    result, out = built_combined_package
    assert out.exists() and out.stat().st_size > 0
    assert result.deck_name == "中文"
    assert result.subdeck_names == ("中文::HSK1 词汇", "中文::HSK2 词汇", "中文::HSK3 词汇")
    assert result.subdeck_ids == (
        build_mod.SUBDECK_ID,
        build_mod.HSK2_SUBDECK_ID,
        build_mod.HSK3_SUBDECK_ID,
    )
    assert result.model_ids == (build_mod.MODEL_ID, build_mod.HSK2_MODEL_ID, build_mod.HSK3_MODEL_ID)
    assert result.parent_deck_id == build_mod.PARENT_DECK_ID
    assert result.note_count == 1000 and result.card_count == 1000
    expected_images = unique_image_count(
        (
            build_mod.images.IMAGES_JSON,
            build_mod.images.HSK2_IMAGES_JSON,
            build_mod.images.HSK3_IMAGES_JSON,
        )
    )
    assert result.image_file_count == expected_images

    pkg = read_apkg(out)
    decks = pkg["decks"]
    names = {d["name"] for d in decks.values()}
    assert {"中文", "中文::HSK1 词汇", "中文::HSK2 词汇", "中文::HSK3 词汇"} <= names
    # The parent exists once and both subdecks are nested under it by name.
    parent_ids = [d["id"] for d in decks.values() if d["name"] == "中文"]
    assert len(parent_ids) == 1
    assert parent_ids[0] == build_mod.PARENT_DECK_ID
    assert decks[str(build_mod.SUBDECK_ID)]["name"] == "中文::HSK1 词汇"
    assert decks[str(build_mod.HSK2_SUBDECK_ID)]["name"] == "中文::HSK2 词汇"
    assert decks[str(build_mod.HSK3_SUBDECK_ID)]["name"] == "中文::HSK3 词汇"

    assert len(pkg["notes"]) == 1000 and len(pkg["cards"]) == 1000
    assert len({n["guid"] for n in pkg["notes"]}) == 1000
    assert len(pkg["models"]) == 3
    assert set(pkg["models"]) == {
        str(build_mod.MODEL_ID),
        str(build_mod.HSK2_MODEL_ID),
        str(build_mod.HSK3_MODEL_ID),
    }

    did_counts = {}
    for card in pkg["cards"]:
        did_counts[str(card["did"])] = did_counts.get(str(card["did"]), 0) + 1
    assert did_counts == {
        str(build_mod.SUBDECK_ID): 300,
        str(build_mod.HSK2_SUBDECK_ID): 200,
        str(build_mod.HSK3_SUBDECK_ID): 500,
    }

    mid_counts = {}
    for note in pkg["notes"]:
        mid_counts[str(note["mid"])] = mid_counts.get(str(note["mid"]), 0) + 1
    assert mid_counts == {
        str(build_mod.MODEL_ID): 300,
        str(build_mod.HSK2_MODEL_ID): 200,
        str(build_mod.HSK3_MODEL_ID): 500,
    }


def test_combined_package_media_is_shared_and_deduplicated(built_combined_package):
    result, out = built_combined_package
    cards1 = load_cards()
    cards2 = load_cards(HSK2_CARDS_TSV)
    cards3 = load_cards(HSK3_CARDS_TSV)
    audio_names = {
        tts_mod.audio_filename(text, tts_mod.VOICE, rate)
        for cards in (cards1, cards2, cards3)
        for text, rate in (
            [(c.word, tts_mod.WORD_RATE) for c in cards]
            + [(c.sentence, tts_mod.SENTENCE_RATE) for c in cards]
        )
    }
    assert result.audio_file_count == len(audio_names)
    expected_images = unique_image_count(
        (
            build_mod.images.IMAGES_JSON,
            build_mod.images.HSK2_IMAGES_JSON,
            build_mod.images.HSK3_IMAGES_JSON,
        )
    )
    with zipfile.ZipFile(out) as zf:
        pkg_media = json.loads(zf.read("media").decode("utf-8"))
        names = set(pkg_media.values())
        assert len(names) == len(audio_names) + expected_images
        for zip_name in pkg_media:
            assert len(zf.read(zip_name)) > 0
    images = {n for n in names if n.endswith(".png")}
    assert len(images) == expected_images
    assert images <= (
        {f"zhongwen_{i:04d}.png" for i in range(1, 301)}
        | {f"zhongwen_hsk2_{i:04d}.png" for i in range(1, 201)}
        | {f"zhongwen_hsk3_{i:04d}.png" for i in range(1, 501)}
    )
    assert {n for n in names if n.endswith(".mp3")} == audio_names
    # Every card still shows the same illustration bytes as its own source.
    pkg = read_apkg(out)
    prefix_by_mid = {
        str(build_mod.MODEL_ID): "zhongwen_",
        str(build_mod.HSK2_MODEL_ID): "zhongwen_hsk2_",
        str(build_mod.HSK3_MODEL_ID): "zhongwen_hsk3_",
    }
    for note in pkg["notes"]:
        fields = note["flds"].split("\x1f")
        assert_image_matches_source(
            fields[10], f"{prefix_by_mid[str(note['mid'])]}{int(fields[7]):04d}.png"
        )


def test_hsk2_build_refuses_invalid_cards(tmp_path):
    lines = HSK2_CARDS_TSV.read_text(encoding="utf-8").splitlines()
    header, rows = lines[0], lines[1:]
    rows[0] = rows[0].replace("今天天气真好", "篮球真好").replace(
        "Jīntiān tiānqì zhēn hǎo", "Lánqiú zhēn hǎo"
    )
    bad = tmp_path / "bad_hsk2.tsv"
    bad.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    out = tmp_path / "should_not_exist_hsk2.apkg"
    with pytest.raises(ValueError, match="validation failed"):
        build_mod.build_hsk2_deck(cards_path=bad, output_path=out, audio=False)
    assert not out.exists()


# --- HSK 3 ------------------------------------------------------------------


@pytest.fixture(scope="module")
def built_hsk3_package(tmp_path_factory):
    out = tmp_path_factory.mktemp("dist_hsk3") / "deck.apkg"
    audio_dir = tmp_path_factory.mktemp("audio_hsk3")

    def fake_generate_audio(jobs, audio_dir=audio_dir, voice=tts_mod.VOICE):
        audio_dir = Path(audio_dir)
        audio_dir.mkdir(parents=True, exist_ok=True)
        result = {}
        for text, rate in dict.fromkeys(jobs):
            path = audio_dir / tts_mod.audio_filename(text, voice, rate)
            path.write_bytes(b"MP3" + text.encode("utf-8"))
            result[(text, rate)] = path
        return result

    with mock.patch.object(tts_mod, "generate_audio", side_effect=fake_generate_audio):
        result = build_mod.build_hsk3_deck(output_path=out, audio_dir=audio_dir)
    return result, out


def expected_hsk3_audio_count():
    cards = load_cards(HSK3_CARDS_TSV)
    keys = {(c.word, tts_mod.WORD_RATE) for c in cards} | {
        (c.sentence, tts_mod.SENTENCE_RATE) for c in cards
    }
    return len(keys)


def test_hsk3_build_result_and_ids(built_hsk3_package):
    result, out = built_hsk3_package
    assert out.exists() and out.stat().st_size > 0
    assert result.note_count == 500 and result.card_count == 500
    assert result.deck_name == "中文"
    assert result.subdeck_name == "中文::HSK3 词汇"
    assert result.parent_deck_id == build_mod.PARENT_DECK_ID
    assert result.subdeck_id == build_mod.HSK3_SUBDECK_ID
    assert result.model_id == build_mod.HSK3_MODEL_ID
    assert result.subdeck_id not in (
        build_mod.SUBDECK_ID,
        build_mod.MODEL_ID,
        build_mod.HSK2_SUBDECK_ID,
        build_mod.HSK2_MODEL_ID,
    )
    audio_count = expected_hsk3_audio_count()
    assert result.audio_file_count == audio_count
    expected_images = hsk3_unique_images()
    assert result.image_file_count == expected_images
    pkg = read_apkg(out)
    assert {"collection.anki2", "media"} <= set(pkg["entries"])
    assert len(pkg["media"]) == audio_count + expected_images
    assert len(pkg["entries"]) == 2 + audio_count + expected_images


def test_hsk3_deck_hierarchy_and_tags(built_hsk3_package):
    _, out = built_hsk3_package
    pkg = read_apkg(out)
    names = {d["name"] for d in pkg["decks"].values()}
    assert {"中文", "中文::HSK3 词汇"} <= names
    subdeck_id = str(build_mod.HSK3_SUBDECK_ID)
    assert str(pkg["decks"][subdeck_id]["name"]) == "中文::HSK3 词汇"
    assert all(str(c["did"]) == subdeck_id for c in pkg["cards"])
    assert len(pkg["notes"]) == 500 and len(pkg["cards"]) == 500
    assert [c["due"] for c in pkg["cards"]] == list(range(1, 501))
    assert len({n["guid"] for n in pkg["notes"]}) == 500
    assert all(n["tags"].split() == ["HSK3", "HSK3.0"] for n in pkg["notes"])


def test_hsk3_model_matches_hsk1_layout_but_has_own_identity(built_hsk3_package):
    _, out = built_hsk3_package
    pkg = read_apkg(out)
    assert len(pkg["models"]) == 1
    model = next(iter(pkg["models"].values()))
    assert str(model["id"]) == str(build_mod.HSK3_MODEL_ID)
    assert model["name"] == build_mod.HSK3_MODEL_NAME
    assert [f["name"] for f in model["flds"]] == list(build_mod.FIELD_NAMES)
    assert model["sortf"] == build_mod.FIELD_NAMES.index("Rank")
    template = model["tmpls"][0]
    assert template["qfmt"] == "{{Hanzi}}"
    assert "{{Image}}" in template["afmt"]
    assert model["css"] == build_mod.CSS


def test_hsk3_notes_fields_highlights_and_bound_morphemes(built_hsk3_package):
    _, out = built_hsk3_package
    pkg = read_apkg(out)
    cards = load_cards(HSK3_CARDS_TSV)
    vocab = (
        {w.word for w in load_official()}
        | {w.word for w in load_official(HSK2_OFFICIAL_TSV)}
        | {w.word for w in load_official(HSK3_OFFICIAL_TSV)}
    )
    allowed = {w.word for w in load_official()} | {
        w.word for w in load_official(HSK2_OFFICIAL_TSV)
    }
    bound = {"子", "员", "室", "园", "老"}
    assert len(pkg["notes"]) == len(cards) == 500
    for card, note in zip(cards, pkg["notes"]):
        allowed.add(card.word)
        fields = note["flds"].split("\x1f")
        assert len(fields) == 12
        hanzi, pinyin, translation, sentence_html, sentence_pinyin, sentence_ru, sentence_plain, rank, audio_word, audio_sentence, image, grammar_note = fields
        assert hanzi == card.word
        assert pinyin == card.pinyin
        assert translation == card.translation_ru
        assert sentence_pinyin == card.sentence_pinyin
        assert sentence_ru == card.sentence_ru
        assert sentence_plain == card.sentence
        assert rank == f"{card.rank:03d}"
        assert audio_word == f"[sound:{tts_mod.audio_filename(card.word, tts_mod.VOICE, tts_mod.WORD_RATE)}]"
        assert audio_sentence == (
            f"[sound:{tts_mod.audio_filename(card.sentence, tts_mod.VOICE, tts_mod.SENTENCE_RATE)}]"
        )
        assert_image_matches_source(image, f"zhongwen_hsk3_{card.rank:04d}.png")
        assert grammar_note == build_mod.grammar_note_html(card)
        info = analyze_sentence(card.sentence, card.word, allowed, vocab)
        assert info["unknown"] == []
        hl_texts = re.findall(r'<span class="hl">(.*?)</span>', sentence_html)
        expected_hl = card.word if card.word not in bound else card.word
        assert set(hl_texts) == {expected_hl}, (card.rank, sentence_html)
        assert re.sub(r"<[^>]+>", "", sentence_html) == card.sentence

    by_word = {}
    for card in cards:
        by_word.setdefault(card.word, []).append(card)
    assert [c.rank for c in by_word["得"]] == [395, 398]
    by_rank = {c.rank: c for c in cards}
    assert {r: by_rank[r].word for r in (57, 63, 244, 242, 243, 401, 402, 466, 489, 490, 496)} == {
        57: "地",
        63: "还",
        244: "子",
        242: "室",
        243: "园",
        401: "把",
        402: "被",
        466: "员",
        489: "站",
        490: "长",
        496: "老",
    }
    men = next(n for n in pkg["notes"] if n["flds"].split("\x1f")[0] == "子")
    assert men["flds"].split("\x1f")[3] == '这个孩<span class="hl">子</span>是我邻居。'
    lao = next(n for n in pkg["notes"] if n["flds"].split("\x1f")[0] == "老")
    assert lao["flds"].split("\x1f")[3] == '我爷爷已经<span class="hl">老</span>了。'
    yuan = next(n for n in pkg["notes"] if n["flds"].split("\x1f")[0] == "员")
    assert yuan["flds"].split("\x1f")[3] == '我们班有三名运动<span class="hl">员</span>。'


def test_hsk3_grammar_note_html(built_hsk3_package):
    _, out = built_hsk3_package
    pkg = read_apkg(out)
    ba = next(n for n in pkg["notes"] if n["flds"].split("\x1f")[0] == "把")
    grammar = ba["flds"].split("\x1f")[11]
    assert grammar.startswith('<div class="grammar-explanation">')
    assert "把 + предмет + глагол" in grammar
    assert '<div class="grammar-example-zh">请<span class="grammar-hl">把</span>窗户打开。</div>' in grammar
    assert '<div class="grammar-example-pinyin">Qǐng <span class="grammar-hl">bǎ</span> chuānghu dǎkāi.</div>' in grammar
    assert "Открой, пожалуйста, окно." in grammar
    bei = next(n for n in pkg["notes"] if n["flds"].split("\x1f")[0] == "被")
    assert "被 + исполнитель + глагол" in bei["flds"].split("\x1f")[11]

    simple = next(n for n in pkg["notes"] if n["flds"].split("\x1f")[0] == "阿姨")
    assert simple["flds"].split("\x1f")[11] == ""


def test_hsk3_image_and_audio_media(built_hsk3_package):
    result, out = built_hsk3_package
    expected_images = hsk3_unique_images()
    with zipfile.ZipFile(out) as zf:
        pkg_media = json.loads(zf.read("media").decode("utf-8"))
        names = set(pkg_media.values())
        assert len(names) == result.audio_file_count + expected_images
        for zip_name in pkg_media:
            assert len(zf.read(zip_name)) > 0
    images = {n for n in names if n.endswith(".png")}
    audio = names - images
    assert len(images) == expected_images
    assert images <= {f"zhongwen_hsk3_{i:04d}.png" for i in range(1, 501)}
    assert all(re.fullmatch(r"tts_[0-9a-f]{16}\.mp3", n) for n in audio)


def test_hsk3_build_refuses_invalid_cards(tmp_path):
    lines = HSK3_CARDS_TSV.read_text(encoding="utf-8").splitlines()
    header, rows = lines[0], lines[1:]
    cols = rows[0].split("\t")
    cols[4] = "冰箱，你好！"
    cols[5] = "Bīngxiāng, nǐ hǎo!"
    rows[0] = "\t".join(cols)
    bad = tmp_path / "bad_hsk3.tsv"
    bad.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    out = tmp_path / "should_not_exist_hsk3.apkg"
    with pytest.raises(ValueError, match="validation failed"):
        build_mod.build_hsk3_deck(cards_path=bad, output_path=out, audio=False)
    assert not out.exists()
