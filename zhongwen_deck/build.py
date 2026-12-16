"""Build the Anki package (``.apkg``) from the validated TSV sources.

The layout is deliberately minimal:

* front template: ``{{Hanzi}}`` only;
* back template: word, pinyin, Russian translation, a thin divider, then the
  example sentence with the target highlighted, its pinyin and its Russian
  translation;
* plain white (or plain dark) background, no images or decoration;
* free speech on the back only: the word, then the sentence, generated with
  the Microsoft Edge voices via ``edge-tts``.  Anki plays the ``[sound:]`` tags
  of one card side in order, so two sound tags are enough for the pause;
* an irasutoya illustration on the back only (see ``zhongwen_deck.images``).
"""

from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass
from pathlib import Path

import genanki

from . import images, tts
from .core import (
    CARDS_TSV,
    HSK2_CARDS_TSV,
    HSK2_OFFICIAL_TSV,
    HSK3_CARDS_TSV,
    HSK3_OFFICIAL_TSV,
    OFFICIAL_TSV,
    ROOT,
    analyze_sentence,
    highlight_sentence,
    load_cards,
    load_official,
)
from .validation import EXPECTED_COUNT, HSK2_EXPECTED_COUNT, HSK3_EXPECTED_COUNT, validate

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

# HSK 2 is a separate subdeck with its own model/IDs, but shares the parent 中文.
HSK2_SUBDECK_NAME = "中文::HSK2 词汇"
HSK2_SUBDECK_ID = 2026070100311
HSK2_MODEL_ID = 2026070100312
HSK2_MODEL_NAME = "中文 HSK2 (HSK 3.0, 200 слов)"
HSK2_DEFAULT_OUTPUT = ROOT / "dist" / "中文-HSK2词汇.apkg"
HSK2_GUID_SEED = "zhongwen-hsk2-2025"
HSK2_TAGS = ("HSK2", "HSK3.0")
# HSK 3 follows the same pattern: its own subdeck, model and IDs under 中文.
HSK3_SUBDECK_NAME = "中文::HSK3 词汇"
HSK3_SUBDECK_ID = 2026070100321
HSK3_MODEL_ID = 2026070100322
HSK3_MODEL_NAME = "中文 HSK3 (HSK 3.0, 500 слов)"
HSK3_DEFAULT_OUTPUT = ROOT / "dist" / "中文-HSK3词汇.apkg"
HSK3_GUID_SEED = "zhongwen-hsk3-2025"
HSK3_TAGS = ("HSK3", "HSK3.0")
COMBINED_OUTPUT = ROOT / "dist" / "中文.apkg"
HSK2_DECK_DESCRIPTION = (
    "Официальный список HSK 2 (издание 2025-11, вступило в силу 2026-07-01): "
    "200 новых слов (строки 301–500 официального списка). Порядок карточек — "
    "N+1: в предложении встречаются только целевое слово и слова с меньшим "
    "рангом, включая лексику HSK 1."
)

HSK3_DECK_DESCRIPTION = (
    "Официальный список HSK 3 (издание 2025-11, вступило в силу 2026-07-01): "
    "500 новых слов (строки 501–1000 официального списка). Порядок карточек — "
    "N+1: в предложении встречаются только целевое слово и слова с меньшим "
    "рангом, включая лексику HSK 1 и HSK 2."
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
    "GrammarNote",
)

# --- Templates -------------------------------------------------------------
FRONT_TEMPLATE = "{{Hanzi}}"

BACK_TEMPLATE = """<div class="word">{{Hanzi}}</div>
<div class="pinyin">{{Pinyin}}</div>
<div class="translation">{{Translation}}</div>
<div class="image">{{Image}}</div>
<hr class="divider">
<div class="sentence">{{SentenceHTML}}</div>
<div class="sentence-pinyin">{{SentencePinyin}}</div>
<div class="sentence-translation">{{SentenceTranslation}}</div>
{{#GrammarNote}}<div class="grammar-note"><div class="grammar-label">Грамматика</div><div class="grammar-text">{{GrammarNote}}</div></div>{{/GrammarNote}}
<div class="audio">{{AudioWord}} {{AudioSentence}}</div>"""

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
  color: #6d4fc4;
  border-bottom: 2px solid #6d4fc4;
  padding-bottom: 1px;
}
.grammar-note {
  margin: 22px auto 0;
  max-width: 560px;
  padding: 14px 18px 16px;
  border: 1px solid #e3dbf5;
  border-left: 4px solid #6d4fc4;
  border-radius: 12px;
  background-color: #f7f4fd;
  text-align: left;
  font-size: 15px;
  font-weight: 400;
  line-height: 1.65;
  color: #35313f;
}
.grammar-label {
  display: inline-block;
  margin-bottom: 8px;
  padding: 2px 8px;
  border-radius: 999px;
  background-color: #ebe3fb;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: #6143b5;
}
.grammar-explanation {
  margin: 0;
}
.grammar-example {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 9px;
  background-color: #ffffff;
  border: 1px solid #e7e0f6;
}
.grammar-example-zh {
  font-size: 19px;
  font-weight: 500;
  line-height: 1.5;
  color: #2f2a3a;
}
.grammar-example-pinyin {
  margin-top: 2px;
  font-size: 13px;
  line-height: 1.45;
  color: #7b738c;
}
.grammar-example-ru {
  margin-top: 5px;
  font-size: 14px;
  line-height: 1.5;
  color: #4b4558;
}
.grammar-hl {
  padding: 0 3px;
  border-radius: 4px;
  background-color: #ece4fc;
  color: #5c3da8;
  font-weight: 600;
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
  color: #cba6f7;
  border-bottom-color: #cba6f7;
}
.card.nightMode .grammar-note,
.card.night_mode .grammar-note {
  background-color: #292534;
  border-color: #3d3550;
  border-left-color: #cba6f7;
  color: #e8e4f0;
}
.card.nightMode .grammar-label,
.card.night_mode .grammar-label {
  background-color: #3a3150;
  color: #d7c3fa;
}
.card.nightMode .grammar-example,
.card.night_mode .grammar-example {
  background-color: #211e2a;
  border-color: #3d3550;
}
.card.nightMode .grammar-example-zh,
.card.night_mode .grammar-example-zh {
  color: #f1ecfa;
}
.card.nightMode .grammar-example-pinyin,
.card.night_mode .grammar-example-pinyin {
  color: #a59bb7;
}
.card.nightMode .grammar-example-ru,
.card.night_mode .grammar-example-ru {
  color: #d0c8de;
}
.card.nightMode .grammar-hl,
.card.night_mode .grammar-hl {
  background-color: #3a3150;
  color: #d7c3fa;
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


def _create_model(model_id: int, model_name: str) -> genanki.Model:
    # Anki plays the [sound:] tags of one card side in order, so the word
    # sound followed by the sentence sound needs no silence file.
    return genanki.Model(
        model_id,
        model_name,
        fields=[{"name": name} for name in FIELD_NAMES],
        templates=[{"name": TEMPLATE_NAME, "qfmt": FRONT_TEMPLATE, "afmt": BACK_TEMPLATE}],
        css=CSS,
        sort_field_index=FIELD_NAMES.index("Rank"),
    )


def create_model() -> genanki.Model:
    return _create_model(MODEL_ID, MODEL_NAME)


def _create_decks(
    parent_deck_id: int,
    deck_name: str,
    subdeck_id: int,
    subdeck_name: str,
    description: str,
) -> tuple[genanki.Deck, genanki.Deck]:
    parent = genanki.Deck(parent_deck_id, deck_name)
    subdeck = genanki.Deck(subdeck_id, subdeck_name, description=description)
    return parent, subdeck


def create_decks() -> tuple[genanki.Deck, genanki.Deck]:
    """Return the empty parent deck 中文 and the card-holding subdeck."""
    return _create_decks(PARENT_DECK_ID, DECK_NAME, SUBDECK_ID, SUBDECK_NAME, DECK_DESCRIPTION)


def image_tag(image_name: str | None) -> str:
    if not image_name:
        return ""
    return f'<img class="card-image" src="{image_name}">'


GRAMMAR_HIGHLIGHT_RE = re.compile(r"\[\[(.+?)\]\]")


def _render_grammar_marked(text: str) -> str:
    """Escape text and turn ``[[...]]`` spans into highlight markup."""
    parts: list[str] = []
    pos = 0
    for match in GRAMMAR_HIGHLIGHT_RE.finditer(text):
        parts.append(html.escape(text[pos : match.start()]))
        parts.append(
            f'<span class="grammar-hl">{html.escape(match.group(1))}</span>'
        )
        pos = match.end()
    parts.append(html.escape(text[pos:]))
    return "".join(parts)


def grammar_note_html(card) -> str:
    """Render the optional grammar explanation with a formatted example."""
    if not card.grammar_note_ru:
        return ""
    parts = [
        f'<div class="grammar-explanation">{html.escape(card.grammar_note_ru)}</div>'
    ]
    if card.grammar_example:
        parts.append(
            '<div class="grammar-example">'
            f'<div class="grammar-example-zh">{_render_grammar_marked(card.grammar_example)}</div>'
            f'<div class="grammar-example-pinyin">{_render_grammar_marked(card.grammar_example_pinyin)}</div>'
            f'<div class="grammar-example-ru">{html.escape(card.grammar_example_ru)}</div>'
            "</div>"
        )
    return "".join(parts)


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
        grammar_note_html(card),  # GrammarNote (hidden when empty via conditional)
    ]


def sound_tag(audio_names: dict[tuple[str, str], str] | None, text: str, rate: str) -> str:
    if not audio_names or not audio_names.get((text, rate)):
        return ""
    return f"[sound:{audio_names[(text, rate)]}]"


@dataclass(frozen=True)
class CombinedBuildResult:
    output_path: Path
    deck_name: str
    subdeck_names: tuple[str, ...]
    note_count: int
    card_count: int
    model_ids: tuple[int, ...]
    parent_deck_id: int
    subdeck_ids: tuple[int, ...]
    audio_file_count: int
    image_file_count: int


@dataclass(frozen=True)
class _DeckConfig:
    cards_path: Path
    official_path: Path
    output_path: Path
    deck_name: str
    subdeck_name: str
    parent_deck_id: int
    subdeck_id: int
    model_id: int
    model_name: str
    deck_description: str
    guid_seed: str
    tags: tuple[str, ...]
    images_manifest: Path
    expected_count: int
    level_label: str
    base_official_paths: tuple[Path, ...] = ()
    allow_official_duplicates: bool = False


def _collect_image_paths(manifests: tuple[Path, ...], images_dir: Path) -> set[Path]:
    """Return the existing image files referenced by the given manifests."""
    images_dir = Path(images_dir)
    paths: set[Path] = set()
    for manifest in manifests:
        for entry in images.load_manifest(manifest).values():
            if entry.get("file"):
                path = images_dir / entry["file"]
                if path.exists():
                    paths.add(path)
    return paths


def _dedupe_images(paths: set[Path]) -> dict[Path, Path]:
    """Map each image file to the first same-content file by filename.

    Identical illustrations are stored once in the package under one media
    name, so duplicate bytes are not shipped several times.
    """
    canonical_by_hash: dict[str, Path] = {}
    mapping: dict[Path, Path] = {}
    for path in sorted(paths, key=lambda p: p.name):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        canonical = canonical_by_hash.setdefault(digest, path)
        mapping[path] = canonical
    return mapping


def _prepare_level(
    config: _DeckConfig,
    run_validation: bool,
    audio: bool,
    audio_dir: Path,
    images_enabled: bool,
    images_dir: Path,
    image_map: dict[Path, Path] | None = None,
) -> tuple[genanki.Model, genanki.Deck, int, set[Path], set[Path]]:
    """Validate one level and return its model, subdeck, card count and media."""
    cards_path = Path(config.cards_path)
    official_path = Path(config.official_path)

    if run_validation:
        result = validate(
            cards_path,
            official_path,
            expected_count=config.expected_count,
            level_label=config.level_label,
            base_official_paths=config.base_official_paths,
            allow_official_duplicates=config.allow_official_duplicates,
        )
        if result["errors"]:
            first = "\n".join(f"  - {e}" for e in result["errors"][:20])
            raise ValueError(f"Deck validation failed with {len(result['errors'])} error(s):\n{first}")
        cards = result["cards"]
        official = result["official"]
    else:
        cards = load_cards(cards_path)
        official = load_official(official_path)

    base_words: set[str] = set()
    for base_path in config.base_official_paths:
        base_words |= {w.word for w in load_official(base_path)}
    vocabulary = base_words | {w.word for w in official}
    audio_names: dict[tuple[str, str], str] = {}
    audio_files: set[Path] = set()
    if audio:
        jobs = [(card.word, tts.WORD_RATE) for card in cards] + [
            (card.sentence, tts.SENTENCE_RATE) for card in cards
        ]
        paths = tts.generate_audio(jobs, audio_dir=audio_dir)
        audio_names = {key: path.name for key, path in paths.items()}
        audio_files = set(paths.values())

    image_names: dict[int, str] = {}
    image_files: set[Path] = set()
    if images_enabled:
        images_dir = Path(images_dir)
        for rank, entry in images.load_manifest(config.images_manifest).items():
            path = images_dir / entry.get("file", "")
            if entry.get("file") and path.exists():
                canonical = image_map.get(path, path) if image_map is not None else path
                image_names[rank] = canonical.name
                image_files.add(canonical)

    model = _create_model(config.model_id, config.model_name)
    subdeck = genanki.Deck(
        config.subdeck_id, config.subdeck_name, description=config.deck_description
    )

    allowed: set[str] = set(base_words)
    for card in cards:
        allowed.add(card.word)
        fields = make_note_fields(
            card, allowed, vocabulary, audio_names, image_names.get(card.rank)
        )
        guid = genanki.guid_for(config.guid_seed, f"{card.rank:03d}", card.word)
        note = genanki.Note(
            model=model,
            fields=fields,
            tags=list(config.tags),
            guid=guid,
            due=card.rank,
        )
        subdeck.add_note(note)

    return model, subdeck, len(cards), audio_files, image_files


def _build(config: _DeckConfig, run_validation: bool, audio: bool, audio_dir: Path,
           images_enabled: bool, images_dir: Path) -> BuildResult:
    output_path = Path(config.output_path)
    image_map = None
    if images_enabled:
        image_map = _dedupe_images(
            _collect_image_paths((config.images_manifest,), images_dir)
        )
    _model, subdeck, card_count, audio_files, image_files = _prepare_level(
        config,
        run_validation=run_validation,
        audio=audio,
        audio_dir=audio_dir,
        images_enabled=images_enabled,
        images_dir=images_dir,
        image_map=image_map,
    )
    parent = genanki.Deck(config.parent_deck_id, config.deck_name)

    package = genanki.Package([parent, subdeck])
    package.media_files = [str(p) for p in sorted(audio_files | image_files)]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    package.write_to_file(str(output_path))

    return BuildResult(
        output_path=output_path,
        deck_name=config.deck_name,
        subdeck_name=config.subdeck_name,
        note_count=card_count,
        card_count=card_count,
        model_id=config.model_id,
        parent_deck_id=config.parent_deck_id,
        subdeck_id=config.subdeck_id,
        audio_file_count=len(audio_files),
        image_file_count=len(image_files),
    )


def _hsk1_config(
    cards_path: Path = CARDS_TSV,
    official_path: Path = OFFICIAL_TSV,
    output_path: Path = DEFAULT_OUTPUT,
    images_manifest: Path = images.IMAGES_JSON,
) -> _DeckConfig:
    return _DeckConfig(
        cards_path=cards_path,
        official_path=official_path,
        output_path=output_path,
        deck_name=DECK_NAME,
        subdeck_name=SUBDECK_NAME,
        parent_deck_id=PARENT_DECK_ID,
        subdeck_id=SUBDECK_ID,
        model_id=MODEL_ID,
        model_name=MODEL_NAME,
        deck_description=DECK_DESCRIPTION,
        guid_seed="zhongwen-hsk1-2025",
        tags=("HSK1", "HSK3.0"),
        images_manifest=images_manifest,
        expected_count=EXPECTED_COUNT,
        level_label="HSK 1",
    )


def _hsk2_config(
    cards_path: Path = HSK2_CARDS_TSV,
    official_path: Path = HSK2_OFFICIAL_TSV,
    output_path: Path = HSK2_DEFAULT_OUTPUT,
    images_manifest: Path = images.HSK2_IMAGES_JSON,
) -> _DeckConfig:
    return _DeckConfig(
        cards_path=cards_path,
        official_path=official_path,
        output_path=output_path,
        deck_name=DECK_NAME,
        subdeck_name=HSK2_SUBDECK_NAME,
        parent_deck_id=PARENT_DECK_ID,
        subdeck_id=HSK2_SUBDECK_ID,
        model_id=HSK2_MODEL_ID,
        model_name=HSK2_MODEL_NAME,
        deck_description=HSK2_DECK_DESCRIPTION,
        guid_seed=HSK2_GUID_SEED,
        tags=HSK2_TAGS,
        images_manifest=images_manifest,
        expected_count=HSK2_EXPECTED_COUNT,
        level_label="HSK 2",
        base_official_paths=(OFFICIAL_TSV,),
        allow_official_duplicates=True,
    )


def _hsk3_config(
    cards_path: Path = HSK3_CARDS_TSV,
    official_path: Path = HSK3_OFFICIAL_TSV,
    output_path: Path = HSK3_DEFAULT_OUTPUT,
    images_manifest: Path = images.HSK3_IMAGES_JSON,
) -> _DeckConfig:
    return _DeckConfig(
        cards_path=cards_path,
        official_path=official_path,
        output_path=output_path,
        deck_name=DECK_NAME,
        subdeck_name=HSK3_SUBDECK_NAME,
        parent_deck_id=PARENT_DECK_ID,
        subdeck_id=HSK3_SUBDECK_ID,
        model_id=HSK3_MODEL_ID,
        model_name=HSK3_MODEL_NAME,
        deck_description=HSK3_DECK_DESCRIPTION,
        guid_seed=HSK3_GUID_SEED,
        tags=HSK3_TAGS,
        images_manifest=images_manifest,
        expected_count=HSK3_EXPECTED_COUNT,
        level_label="HSK 3",
        base_official_paths=(OFFICIAL_TSV, HSK2_OFFICIAL_TSV),
        allow_official_duplicates=True,
    )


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
    """Validate the sources and write the HSK 1 ``.apkg`` package.

    Raises ValueError if validation fails, so a broken deck is never written.
    """
    return _build(
        _hsk1_config(cards_path, official_path, output_path, images_manifest),
        run_validation=run_validation,
        audio=audio,
        audio_dir=audio_dir,
        images_enabled=images_enabled,
        images_dir=images_dir,
    )


def build_hsk2_deck(
    cards_path: Path = HSK2_CARDS_TSV,
    official_path: Path = HSK2_OFFICIAL_TSV,
    output_path: Path = HSK2_DEFAULT_OUTPUT,
    run_validation: bool = True,
    audio: bool = True,
    audio_dir: Path = tts.AUDIO_DIR,
    images_enabled: bool = True,
    images_dir: Path = images.IMAGES_DIR,
    images_manifest: Path = images.HSK2_IMAGES_JSON,
) -> BuildResult:
    """Validate the sources and write the HSK 2 ``.apkg`` package."""
    return _build(
        _hsk2_config(cards_path, official_path, output_path, images_manifest),
        run_validation=run_validation,
        audio=audio,
        audio_dir=audio_dir,
        images_enabled=images_enabled,
        images_dir=images_dir,
    )


def build_hsk3_deck(
    cards_path: Path = HSK3_CARDS_TSV,
    official_path: Path = HSK3_OFFICIAL_TSV,
    output_path: Path = HSK3_DEFAULT_OUTPUT,
    run_validation: bool = True,
    audio: bool = True,
    audio_dir: Path = tts.AUDIO_DIR,
    images_enabled: bool = True,
    images_dir: Path = images.IMAGES_DIR,
    images_manifest: Path = images.HSK3_IMAGES_JSON,
) -> BuildResult:
    """Validate the sources and write the HSK 3 ``.apkg`` package."""
    return _build(
        _hsk3_config(cards_path, official_path, output_path, images_manifest),
        run_validation=run_validation,
        audio=audio,
        audio_dir=audio_dir,
        images_enabled=images_enabled,
        images_dir=images_dir,
    )


def build_combined_deck(
    output_path: Path = COMBINED_OUTPUT,
    run_validation: bool = True,
    audio: bool = True,
    audio_dir: Path = tts.AUDIO_DIR,
    images_enabled: bool = True,
    images_dir: Path = images.IMAGES_DIR,
    hsk1_cards_path: Path = CARDS_TSV,
    hsk1_official_path: Path = OFFICIAL_TSV,
    hsk1_images_manifest: Path = images.IMAGES_JSON,
    hsk2_cards_path: Path = HSK2_CARDS_TSV,
    hsk2_official_path: Path = HSK2_OFFICIAL_TSV,
    hsk2_images_manifest: Path = images.HSK2_IMAGES_JSON,
    hsk3_cards_path: Path = HSK3_CARDS_TSV,
    hsk3_official_path: Path = HSK3_OFFICIAL_TSV,
    hsk3_images_manifest: Path = images.HSK3_IMAGES_JSON,
) -> CombinedBuildResult:
    """Build one ``.apkg`` with parent 中文 and all HSK subdecks.

    Raises ValueError if validation fails, so a broken deck is never written.
    """
    output_path = Path(output_path)
    configs = (
        _hsk1_config(
            hsk1_cards_path, hsk1_official_path, output_path, hsk1_images_manifest
        ),
        _hsk2_config(
            hsk2_cards_path, hsk2_official_path, output_path, hsk2_images_manifest
        ),
        _hsk3_config(
            hsk3_cards_path, hsk3_official_path, output_path, hsk3_images_manifest
        ),
    )

    parent = genanki.Deck(PARENT_DECK_ID, DECK_NAME)
    subdecks: list[genanki.Deck] = []
    model_ids: list[int] = []
    subdeck_ids: list[int] = []
    subdeck_names: list[str] = []
    audio_files: set[Path] = set()
    image_files: set[Path] = set()
    total_notes = 0
    image_map = None
    if images_enabled:
        image_map = _dedupe_images(
            _collect_image_paths(
                tuple(config.images_manifest for config in configs), images_dir
            )
        )

    for config in configs:
        model, subdeck, card_count, level_audio, level_images = _prepare_level(
            config,
            run_validation=run_validation,
            audio=audio,
            audio_dir=audio_dir,
            images_enabled=images_enabled,
            images_dir=images_dir,
            image_map=image_map,
        )
        model_ids.append(config.model_id)
        subdeck_ids.append(config.subdeck_id)
        subdeck_names.append(config.subdeck_name)
        audio_files |= level_audio
        image_files |= level_images
        total_notes += card_count
        subdecks.append(subdeck)

    package = genanki.Package([parent, *subdecks])
    package.media_files = [str(p) for p in sorted(audio_files | image_files)]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    package.write_to_file(str(output_path))

    return CombinedBuildResult(
        output_path=output_path,
        deck_name=DECK_NAME,
        subdeck_names=tuple(subdeck_names),
        note_count=total_notes,
        card_count=total_notes,
        model_ids=tuple(model_ids),
        parent_deck_id=PARENT_DECK_ID,
        subdeck_ids=tuple(subdeck_ids),
        audio_file_count=len(audio_files),
        image_file_count=len(image_files),
    )
