"""Build the Anki package (``.apkg``) from the validated TSV sources.

The layout is deliberately minimal:

* front template: ``{{Hanzi}}`` only;
* back template: word, pinyin, Russian translation, a thin divider, then the
  example sentence with the target highlighted, its pinyin and its Russian
  translation;
* plain white (or plain dark) background, no images or decoration;
* free speech on the back only: the word, a short pause, then the sentence,
  generated with the Microsoft Edge voices via ``edge-tts``.  Anki plays the
  ``[sound:]`` tags of one card side in order, so the pause is a silent mp3;
* an irasutoya illustration on the back only (see ``zhongwen_deck.images``).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import genanki

from . import images, tts
from .core import CARDS_TSV, OFFICIAL_TSV, ROOT, analyze_sentence, highlight_sentence, load_cards, load_official
from .validation import validate

# --- Stable identifiers ----------------------------------------------------
# Never reuse these IDs for a different note type / deck, otherwise Anki would
# treat the package as an update of an unrelated deck.
DECK_NAME = "中文"
SUBDECK_NAME = "中文::HSK1 词汇"
PARENT_DECK_ID = 2026070100300
SUBDECK_ID = 2026070100301
MODEL_ID = 2026070100302

MODEL_NAME = "中文 HSK1 (HSK 3.0, 300 слов)"
TEMPLATE_NAME = "Карточка"
DEFAULT_OUTPUT = ROOT / "dist" / "中文-HSK1词汇.apkg"

DECK_DESCRIPTION = (
    "Официальный список HSK 1 (издание 2025-11, вступило в силу 2026-07-01): "
    "300 слов. Порядок карточек — N+1: в предложении встречаются только целевое "
    "слово и слова с меньшим рангом."
)

# --- Note fields -----------------------------------------------------------
# The order is part of the note type definition: do not reorder existing fields.
FIELD_NAMES = (
    "Hanzi",
    "Pinyin",
    "Translation",
    "SentenceHTML",
    "SentencePinyin",
    "SentenceTranslation",
    "SentencePlain",
    "Rank",
    "AudioWord",
    "AudioSentence",
    "Image",
)

# --- Templates -------------------------------------------------------------
FRONT_TEMPLATE = "{{Hanzi}}"

SILENCE_PLACEHOLDER = "{{SilenceTag}}"

BACK_TEMPLATE = """<div class="word">{{Hanzi}}</div>
<div class="pinyin">{{Pinyin}}</div>
<div class="translation">{{Translation}}</div>
<div class="image">{{Image}}</div>
<hr class="divider">
<div class="sentence">{{SentenceHTML}}</div>
<div class="sentence-pinyin">{{SentencePinyin}}</div>
<div class="sentence-translation">{{SentenceTranslation}}</div>
<div class="audio">{{AudioWord}}{{SilenceTag}}{{AudioSentence}}</div>"""

# --- Styling ---------------------------------------------------------------
# The front has no wrapper element, so .card itself carries the large hanzi
# typography; every back element resets the size/weight it needs.
CSS = """.card {
  font-family: "Noto Sans SC", "PingFang SC", "Microsoft YaHei", "Segoe UI", sans-serif;
  font-size: 42px;
  font-weight: 500;
  line-height: 1.35;
  text-align: center;
  color: #222222;
  background-color: #ffffff;
  padding: 24px 16px;
}
.word {
  font-size: 42px;
  letter-spacing: 0.04em;
}
.pinyin {
  margin-top: 6px;
  font-size: 18px;
  font-weight: 400;
  color: #666666;
}
.translation {
  margin-top: 8px;
  font-size: 18px;
  font-weight: 400;
  line-height: 1.45;
}
.card-image {
  display: block;
  max-width: 180px;
  max-height: 180px;
  margin: 14px auto 0;
  border-radius: 10px;
}
.divider {
  width: 96px;
  margin: 22px auto;
  border: 0;
  border-top: 1px solid #dddddd;
}
.sentence {
  font-size: 24px;
  font-weight: 400;
  line-height: 1.9;
}
.sentence-pinyin {
  margin-top: 6px;
  font-size: 16px;
  font-weight: 400;
  color: #666666;
}
.sentence-translation {
  margin-top: 4px;
  font-size: 17px;
  font-weight: 400;
  line-height: 1.45;
}
.hl {
  background-color: #fff1a8;
  border-radius: 3px;
  padding: 0 2px;
}
.audio {
  margin-top: 10px;
  font-size: 16px;
  font-weight: 400;
}
.card.nightMode,
.card.night_mode {
  background-color: #1f1f1f;
  color: #e8e8e8;
}
.card.nightMode .pinyin,
.card.night_mode .pinyin,
.card.nightMode .sentence-pinyin,
.card.night_mode .sentence-pinyin {
  color: #a8a8a8;
}
.card.nightMode .divider,
.card.night_mode .divider {
  border-top-color: #444444;
}
.card.nightMode .hl,
.card.night_mode .hl {
  background-color: #5c4a00;
  color: #ffffff;
}
"""


@dataclass(frozen=True)
class BuildResult:
    output_path: Path
    deck_name: str
    subdeck_name: str
    note_count: int
    card_count: int
    model_id: int
    parent_deck_id: int
    subdeck_id: int
    audio_file_count: int
    image_file_count: int = 0


def create_model(silence_name: str | None = None) -> genanki.Model:
    # The silent tag sits between the word and sentence sounds, so Anki plays
    # them in order with a short pause.
    silence_tag = f"[sound:{silence_name}]" if silence_name else ""
    afmt = BACK_TEMPLATE.replace(SILENCE_PLACEHOLDER, silence_tag)
    return genanki.Model(
        MODEL_ID,
        MODEL_NAME,
        fields=[{"name": name} for name in FIELD_NAMES],
        templates=[{"name": TEMPLATE_NAME, "qfmt": FRONT_TEMPLATE, "afmt": afmt}],
        css=CSS,
        sort_field_index=FIELD_NAMES.index("Rank"),
    )


def create_decks() -> tuple[genanki.Deck, genanki.Deck]:
    """Return the empty parent deck 中文 and the card-holding subdeck."""
    parent = genanki.Deck(PARENT_DECK_ID, DECK_NAME)
    subdeck = genanki.Deck(SUBDECK_ID, SUBDECK_NAME, description=DECK_DESCRIPTION)
    return parent, subdeck


def image_tag(image_name: str | None) -> str:
    if not image_name:
        return ""
    return f'<img class="card-image" src="{image_name}">'


def make_note_fields(
    card,
    allowed: set[str],
    vocabulary: set[str],
    audio_names: dict[tuple[str, str], str] | None = None,
    image_name: str | None = None,
) -> list[str]:
    """Build the note fields for one card, including the highlighted sentence."""
    info = analyze_sentence(card.sentence, card.word, allowed, vocabulary)
    if info["unknown"] or not info["target_spans"]:
        raise ValueError(
            f"rank {card.rank:03d} {card.word}: sentence is not N+1-compliant "
            f"(unknown={info['unknown']}, target_spans={info['target_spans']})"
        )
    sentence_html = highlight_sentence(card.sentence, info["target_spans"])
    return [
        card.word,  # Hanzi
        card.pinyin,  # Pinyin
        card.translation_ru,  # Translation
        sentence_html,  # SentenceHTML
        card.sentence_pinyin,  # SentencePinyin
        card.sentence_ru,  # SentenceTranslation
        card.sentence,  # SentencePlain (hidden helper field)
        f"{card.rank:03d}",  # Rank (hidden, also the sort field)
        sound_tag(audio_names, card.word, tts.WORD_RATE),  # AudioWord
        sound_tag(audio_names, card.sentence, tts.SENTENCE_RATE),  # AudioSentence
        image_tag(image_name),  # Image (back side only)
    ]


def sound_tag(audio_names: dict[tuple[str, str], str] | None, text: str, rate: str) -> str:
    if not audio_names or not audio_names.get((text, rate)):
        return ""
    return f"[sound:{audio_names[(text, rate)]}]"


def build_deck(
    cards_path: Path = CARDS_TSV,
    official_path: Path = OFFICIAL_TSV,
    output_path: Path = DEFAULT_OUTPUT,
    run_validation: bool = True,
    audio: bool = True,
    audio_dir: Path = tts.AUDIO_DIR,
    images_enabled: bool = True,
    images_dir: Path = images.IMAGES_DIR,
    images_manifest: Path = images.IMAGES_JSON,
) -> BuildResult:
    """Validate the sources and write the ``.apkg`` package.

    Raises ValueError if validation fails, so a broken deck is never written.
    """
    cards_path = Path(cards_path)
    official_path = Path(official_path)
    output_path = Path(output_path)

    if run_validation:
        result = validate(cards_path, official_path)
        if result["errors"]:
            first = "\n".join(f"  - {e}" for e in result["errors"][:20])
            raise ValueError(f"Deck validation failed with {len(result['errors'])} error(s):\n{first}")
        cards = result["cards"]
        official = result["official"]
    else:
        cards = load_cards(cards_path)
        official = load_official(official_path)

    official_words = {w.word for w in official}
    vocabulary = set(official_words)
    audio_names: dict[tuple[str, str], str] = {}
    media_files: list[Path] = []
    silence_name: str | None = None
    if audio:
        jobs = [(card.word, tts.WORD_RATE) for card in cards] + [
            (card.sentence, tts.SENTENCE_RATE) for card in cards
        ]
        paths = tts.generate_audio(jobs, audio_dir=audio_dir)
        audio_names = {key: path.name for key, path in paths.items()}
        silence = tts.ensure_silence(audio_dir)
        silence_name = silence.name
        media_files = sorted(set(paths.values()) | {silence})

    image_names: dict[int, str] = {}
    if images_enabled:
        images_dir = Path(images_dir)
        for rank, entry in images.load_manifest(images_manifest).items():
            path = images_dir / entry.get("file", "")
            if entry.get("file") and path.exists():
                image_names[rank] = path.name
                media_files.append(path)

    model = create_model(silence_name)
    parent, subdeck = create_decks()

    allowed: set[str] = set()
    for card in cards:
        allowed.add(card.word)
        fields = make_note_fields(
            card, allowed, vocabulary, audio_names, image_names.get(card.rank)
        )
        guid = genanki.guid_for("zhongwen-hsk1-2025", f"{card.rank:03d}", card.word)
        note = genanki.Note(
            model=model,
            fields=fields,
            tags=["HSK1", "HSK3.0"],
            guid=guid,
            due=card.rank,
        )
        subdeck.add_note(note)

    package = genanki.Package([parent, subdeck])
    package.media_files = [str(p) for p in media_files]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    package.write_to_file(str(output_path))

    return BuildResult(
        output_path=output_path,
        deck_name=DECK_NAME,
        subdeck_name=SUBDECK_NAME,
        note_count=len(cards),
        card_count=len(cards),
        model_id=MODEL_ID,
        parent_deck_id=PARENT_DECK_ID,
        subdeck_id=SUBDECK_ID,
        audio_file_count=len(media_files) - len(image_names),
        image_file_count=len(image_names),
    )
