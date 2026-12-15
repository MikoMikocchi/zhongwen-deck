from __future__ import annotations

import json
import re
import sqlite3
import zipfile
from pathlib import Path
from unittest import mock

import pytest

from zhongwen_deck import build as build_mod
from zhongwen_deck import tts as tts_mod
from zhongwen_deck.core import analyze_sentence, load_cards, load_official, strip_non_hanzi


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


def test_build_result_and_zip_entries(built_package):
    result, out = built_package
    assert out.exists() and out.stat().st_size > 0
    assert result.note_count == 300 and result.card_count == 300
    assert result.deck_name == "中文"
    assert result.subdeck_name == "中文::HSK1 词汇"
    pkg = read_apkg(out)
    assert {"collection.anki2", "media"} <= set(pkg["entries"])
    assert result.audio_file_count == 601
    # 300 words + 300 sentences + one silent pause file, plus 300 pictures.
    assert result.image_file_count == 300
    assert len(pkg["media"]) == 601 + 300
    assert len(pkg["entries"]) == 2 + 601 + 300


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
    # On the back: word sound, silent pause, then sentence sound.
    assert "[sound:tts_silence.mp3]" in afmt
    assert afmt.index("{{AudioWord}}[sound:tts_silence.mp3]{{AudioSentence}}") > afmt.index(
        "{{SentenceTranslation}}"
    )
    assert afmt.count("[sound:") == 1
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
        assert len(fields) == len(build_mod.FIELD_NAMES) == 11
        hanzi, pinyin, translation, sentence_html, sentence_pinyin, sentence_ru, sentence_plain, rank, audio_word, audio_sentence, image = fields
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
        assert image == f'<img class="card-image" src="zhongwen_{card.rank:04d}.png">'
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
    _, out = built_package
    with zipfile.ZipFile(out) as zf:
        pkg_media = json.loads(zf.read("media").decode("utf-8"))
        names = set(pkg_media.values())
        assert len(names) == 601 + 300
        assert "tts_silence.mp3" in names
        for zip_name in pkg_media:
            assert len(zf.read(zip_name)) > 0
    pkg = read_apkg(out)
    referenced = set()
    for note in pkg["notes"]:
        for field in note["flds"].split("\x1f"):
            referenced.update(re.findall(r"\[sound:([^\]]+)\]", field))
    images = {n for n in names if n.endswith(".png")}
    audio = names - images
    assert images == {f"zhongwen_{i:04d}.png" for i in range(1, 301)}
    # Every picture is referenced by exactly the card with the same rank.
    for note in pkg["notes"]:
        fields = note["flds"].split("\x1f")
        srcs = re.findall(r'src="([^"]+)"', fields[10])
        assert len(srcs) == 1 and srcs[0] in images
        referenced.update(srcs)
    assert referenced | {"tts_silence.mp3"} == names
    assert all(re.fullmatch(r"tts_[0-9a-f]{16}\.mp3", n) for n in audio - {"tts_silence.mp3"})
    assert "[sound:tts_silence.mp3]" in next(iter(pkg["models"].values()))["tmpls"][0]["afmt"]


def test_audio_can_be_disabled(tmp_path):
    out = tmp_path / "no_audio.apkg"
    result = build_mod.build_deck(output_path=out, audio=False)
    assert result.audio_file_count == 0
    assert result.image_file_count == 300
    pkg = read_apkg(out)
    assert len(pkg["media"]) == 300
    assert all(name.endswith(".png") for name in pkg["media"].values())
    assert len(pkg["entries"]) == 2 + 300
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
