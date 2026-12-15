"""Build the Anki package (``.apkg``) from the validated TSV sources.

The layout is deliberately minimal:

* front template: ``{{Hanzi}}`` only;
* back template: word, pinyin, Russian translation, a thin divider, then the
  example sentence with the target highlighted, its pinyin and its Russian
  translation;
* plain white (or plain dark) background, no images, audio or decoration.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import genanki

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
)

# --- Templates -------------------------------------------------------------
FRONT_TEMPLATE = "{{Hanzi}}"

BACK_TEMPLATE = """<div class="word">{{Hanzi}}</div>
<div class="pinyin">{{Pinyin}}</div>
<div class="translation">{{Translation}}</div>
<hr class="divider">
<div class="sentence">{{SentenceHTML}}</div>
<div class="sentence-pinyin">{{SentencePinyin}}</div>
<div class="sentence-translation">{{SentenceTranslation}}</div>"""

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


def create_model() -> genanki.Model:
    return genanki.Model(
        MODEL_ID,
        MODEL_NAME,
        fields=[{"name": name} for name in FIELD_NAMES],
        templates=[{"name": TEMPLATE_NAME, "qfmt": FRONT_TEMPLATE, "afmt": BACK_TEMPLATE}],
        css=CSS,
        sort_field_index=FIELD_NAMES.index("Rank"),
    )


def create_decks() -> tuple[genanki.Deck, genanki.Deck]:
    """Return the empty parent deck 中文 and the card-holding subdeck."""
    parent = genanki.Deck(PARENT_DECK_ID, DECK_NAME)
    subdeck = genanki.Deck(SUBDECK_ID, SUBDECK_NAME, description=DECK_DESCRIPTION)
    return parent, subdeck


def make_note_fields(card, allowed: set[str], vocabulary: set[str]) -> list[str]:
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
    ]


def build_deck(
    cards_path: Path = CARDS_TSV,
    official_path: Path = OFFICIAL_TSV,
    output_path: Path = DEFAULT_OUTPUT,
    run_validation: bool = True,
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
    model = create_model()
    parent, subdeck = create_decks()

    allowed: set[str] = set()
    for card in cards:
        allowed.add(card.word)
        fields = make_note_fields(card, allowed, vocabulary)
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
    package.media_files = []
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
    )
