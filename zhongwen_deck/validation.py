"""Validation of the authored deck against the official list and the N+1 rule."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from .core import (
    CARDS_TSV,
    HSK2_CARDS_TSV,
    HSK2_OFFICIAL_TSV,
    HSK3_CARDS_TSV,
    HSK3_OFFICIAL_TSV,
    OFFICIAL_TSV,
    analyze_sentence,
    highlight_sentence,
    load_cards,
    load_official,
    strip_non_hanzi,
)

EXPECTED_COUNT = 300
HSK2_EXPECTED_COUNT = 200
HSK3_EXPECTED_COUNT = 500
PUNCT_ENDINGS = ("。", "？", "！", "…")


def validate(
    cards_path: Path = CARDS_TSV,
    official_path: Path = OFFICIAL_TSV,
    draft: bool = False,
    *,
    expected_count: int = EXPECTED_COUNT,
    level_label: str = "HSK 1",
    base_official_path: Path | None = None,
    allow_official_duplicates: bool = False,
    base_official_paths: tuple[Path, ...] | None = None,
) -> dict:
    """Check completeness, official pinyin, strict N+1 closure and highlighting.

    With ``draft=True`` fewer cards are tolerated, which is handy while
    authoring.  Every other rule is always enforced.

    HSK 2 passes ``base_official_path`` (the HSK 1 list) so all HSK 1 words are
    available for N+1 sentences, and ``allow_official_duplicates=True`` because
    the official HSK 2 table introduces 花 and 过 as separate senses.
    """
    official = load_official(official_path)
    cards = load_cards(cards_path)
    official_by_word: dict[str, list] = {}
    for word in official:
        official_by_word.setdefault(word.word, []).append(word)

    base_words: set[str] = set()
    bases: list[Path] = []
    if base_official_path is not None:
        bases.append(base_official_path)
    if base_official_paths:
        bases.extend(base_official_paths)
    for base_path in bases:
        base_words |= {w.word for w in load_official(base_path)}
    vocabulary = base_words | set(official_by_word)

    errors: list[str] = []
    warnings: list[str] = []

    if len(official) != expected_count:
        errors.append(
            f"Official list has {len(official)} words, expected {expected_count}"
        )
    if not allow_official_duplicates and len(official_by_word) != len(official):
        errors.append("Official list contains duplicate words")

    # --- Structure / completeness -----------------------------------------
    ranks = [c.rank for c in cards]
    if ranks != list(range(1, len(cards) + 1)):
        errors.append("Ranks must be contiguous starting at 1 and in ascending order")

    word_counts = Counter(c.word for c in cards)
    extra = sorted(set(word_counts) - set(official_by_word))
    if extra:
        errors.append(f"Words not in the official {level_label} list: {extra}")

    if allow_official_duplicates:
        for word, count in sorted(word_counts.items()):
            available = len(official_by_word.get(word, []))
            if count > available:
                errors.append(
                    f"Word {word!r} appears in {count} cards, "
                    f"but only {available} official entries exist"
                )
    else:
        dupes = sorted(w for w, n in word_counts.items() if n > 1)
        if dupes:
            errors.append(f"Duplicate words in cards: {dupes}")

    missing_counter = Counter(w.word for w in official) - word_counts
    missing = sorted(missing_counter.elements())
    if missing and not draft:
        errors.append(
            f"Official {level_label} words missing from deck ({len(missing)}): {missing}"
        )
    elif missing:
        warnings.append(f"[draft] {len(missing)} official words not placed yet")
    if len(cards) != expected_count and not draft:
        errors.append(f"Deck has {len(cards)} cards, expected {expected_count}")

    # --- Per-card checks ---------------------------------------------------
    rank_of = {c.word: c.rank for c in cards}
    sentence_counts: Counter[str] = Counter()
    starts: Counter[str] = Counter()
    lengths: list[int] = []

    for idx, card in enumerate(cards):
        label = f"rank {card.rank:03d} {card.word}"
        entries = official_by_word.get(card.word)
        if not entries:
            continue
        official_pinyins = [off.pinyin for off in entries]
        if card.pinyin not in official_pinyins:
            errors.append(
                f"{label}: pinyin {card.pinyin!r} != official {official_pinyins!r}"
            )
        for field_name, value in (
            ("translation_ru", card.translation_ru),
            ("sentence", card.sentence),
            ("sentence_pinyin", card.sentence_pinyin),
            ("sentence_ru", card.sentence_ru),
        ):
            if not value:
                errors.append(f"{label}: empty {field_name}")
        grammar_parts = (
            card.grammar_note_ru,
            card.grammar_example,
            card.grammar_example_pinyin,
            card.grammar_example_ru,
        )
        if any(grammar_parts) and not all(grammar_parts):
            errors.append(
                f"{label}: grammar note and its example/pinyin/translation "
                "must be filled together"
            )
        elif all(grammar_parts):
            for field_name, value in (
                ("grammar_example", card.grammar_example),
                ("grammar_example_pinyin", card.grammar_example_pinyin),
            ):
                if value.count("[[") != value.count("]]"):
                    errors.append(f"{label}: unbalanced highlights in {field_name}")
                if "[[" not in value or "]]" not in value:
                    errors.append(f"{label}: {field_name} has no highlighted span")
                if re.search(r"\[\[\s*\]\]", value):
                    errors.append(f"{label}: empty highlight in {field_name}")
            if card.grammar_example.count("[[") != card.grammar_example_pinyin.count("[["):
                errors.append(
                    f"{label}: highlight count differs between example and pinyin"
                )
            plain_grammar_example = card.grammar_example.replace("[[", "").replace("]]", "")
            if plain_grammar_example.strip() == card.sentence.strip():
                errors.append(
                    f"{label}: grammar example repeats the card sentence"
                )
        if not card.sentence.endswith(PUNCT_ENDINGS):
            errors.append(f"{label}: sentence has no final punctuation: {card.sentence!r}")
        if not card.sentence_ru.endswith((".", "!", "?", "…")):
            warnings.append(f"{label}: Russian sentence translation has no final punctuation")

        # Allowed words are the previous levels plus everything placed up to
        # and including this card.
        allowed = base_words | {c.word for c in cards[: idx + 1]}
        info = analyze_sentence(card.sentence, card.word, allowed, vocabulary)
        if info["unknown"]:
            detail = []
            for tok in info["unknown"]:
                r = rank_of.get(tok)
                detail.append(
                    f"{tok} (rank {r})"
                    if r
                    else f"{tok} (not in {level_label})"
                )
            errors.append(
                f"{label}: sentence uses not-yet-learned tokens: {', '.join(detail)} | {card.sentence}"
            )
        if not info["target_spans"]:
            errors.append(f"{label}: target word is not used as a token in sentence: {card.sentence}")
        html = highlight_sentence(card.sentence, info["target_spans"])
        if 'class="hl"' not in html:
            errors.append(f"{label}: highlighting failed")

        normalized = strip_non_hanzi(card.sentence)
        sentence_counts[normalized] += 1
        starts[card.sentence[:1]] += 1
        lengths.append(len(normalized))
    for sent, n in sentence_counts.items():
        if n > 1:
            errors.append(f"Sentence reused {n} times: {sent}")

    # --- Diagnostics -------------------------------------------------------
    if cards:
        avg_len = sum(lengths) / len(lengths)
        short = sum(1 for n in lengths if n <= 5)
        long = sum(1 for n in lengths if n >= 12)
    else:
        avg_len = short = long = 0

    return {
        "official_count": len(official),
        "card_count": len(cards),
        "missing": missing,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "avg_sentence_hanzi": round(avg_len, 1),
            "sentences_le_5_hanzi": short,
            "sentences_ge_12_hanzi": long,
            "top_first_chars": starts.most_common(8),
            "sentence_lengths": lengths,
        },
        "cards": cards,
        "official": official,
    }


def validate_hsk2(
    cards_path: Path = HSK2_CARDS_TSV,
    official_path: Path = HSK2_OFFICIAL_TSV,
    draft: bool = False,
) -> dict:
    """Validate the HSK 2 subdeck against HSK 1 + HSK 2 vocabulary."""
    return validate(
        cards_path,
        official_path,
        draft,
        expected_count=HSK2_EXPECTED_COUNT,
        level_label="HSK 2",
        base_official_path=OFFICIAL_TSV,
        allow_official_duplicates=True,
    )


def validate_hsk3(
    cards_path: Path = HSK3_CARDS_TSV,
    official_path: Path = HSK3_OFFICIAL_TSV,
    draft: bool = False,
) -> dict:
    """Validate the HSK 3 subdeck against HSK 1 + HSK 2 + HSK 3 vocabulary."""
    return validate(
        cards_path,
        official_path,
        draft,
        expected_count=HSK3_EXPECTED_COUNT,
        level_label="HSK 3",
        base_official_paths=(OFFICIAL_TSV, HSK2_OFFICIAL_TSV),
        allow_official_duplicates=True,
    )
