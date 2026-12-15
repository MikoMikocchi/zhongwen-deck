"""Validation of the authored deck against the official list and the N+1 rule."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from .core import (
    CARDS_TSV,
    OFFICIAL_TSV,
    analyze_sentence,
    highlight_sentence,
    load_cards,
    load_official,
    strip_non_hanzi,
)

EXPECTED_COUNT = 300
PUNCT_ENDINGS = ("。", "？", "！", "…")


def validate(
    cards_path: Path = CARDS_TSV,
    official_path: Path = OFFICIAL_TSV,
    draft: bool = False,
) -> dict:
    """Check completeness, official pinyin, strict N+1 closure and highlighting.

    With ``draft=True`` fewer than 300 cards are tolerated, which is handy while
    authoring.  Every other rule is always enforced.
    """
    official = load_official(official_path)
    cards = load_cards(cards_path)
    official_by_word = {w.word: w for w in official}
    vocabulary = set(official_by_word)
    errors: list[str] = []
    warnings: list[str] = []

    if len(official) != EXPECTED_COUNT:
        errors.append(f"Official list has {len(official)} words, expected {EXPECTED_COUNT}")
    if len(official_by_word) != len(official):
        errors.append("Official list contains duplicate words")

    # --- Structure / completeness -----------------------------------------
    ranks = [c.rank for c in cards]
    if ranks != list(range(1, len(cards) + 1)):
        errors.append("Ranks must be contiguous starting at 1 and in ascending order")

    word_counts = Counter(c.word for c in cards)
    dupes = sorted(w for w, n in word_counts.items() if n > 1)
    if dupes:
        errors.append(f"Duplicate words in cards: {dupes}")

    extra = sorted(set(word_counts) - set(official_by_word))
    if extra:
        errors.append(f"Words not in the official HSK 1 list: {extra}")

    missing = sorted(set(official_by_word) - set(word_counts))
    if missing and not draft:
        errors.append(f"Official HSK 1 words missing from deck ({len(missing)}): {missing}")
    elif missing:
        warnings.append(f"[draft] {len(missing)} official words not placed yet")
    if len(cards) != EXPECTED_COUNT and not draft:
        errors.append(f"Deck has {len(cards)} cards, expected {EXPECTED_COUNT}")

    # --- Per-card checks ---------------------------------------------------
    rank_of = {c.word: c.rank for c in cards}
    sentence_counts: Counter[str] = Counter()
    starts: Counter[str] = Counter()
    lengths: list[int] = []

    for idx, card in enumerate(cards):
        label = f"rank {card.rank:03d} {card.word}"
        off = official_by_word.get(card.word)
        if off is None:
            continue
        if card.pinyin != off.pinyin:
            errors.append(f"{label}: pinyin {card.pinyin!r} != official {off.pinyin!r}")
        for field_name, value in (
            ("translation_ru", card.translation_ru),
            ("sentence", card.sentence),
            ("sentence_pinyin", card.sentence_pinyin),
            ("sentence_ru", card.sentence_ru),
        ):
            if not value:
                errors.append(f"{label}: empty {field_name}")
        if not card.sentence.endswith(PUNCT_ENDINGS):
            errors.append(f"{label}: sentence has no final punctuation: {card.sentence!r}")
        if not card.sentence_ru.endswith((".", "!", "?", "…")):
            warnings.append(f"{label}: Russian sentence translation has no final punctuation")

        # Allowed words are those already placed before or at this card.
        allowed = {c.word for c in cards[: idx + 1]}
        info = analyze_sentence(card.sentence, card.word, allowed, vocabulary)
        if info["unknown"]:
            detail = []
            for tok in info["unknown"]:
                r = rank_of.get(tok)
                detail.append(f"{tok} (rank {r})" if r else f"{tok} (not in HSK 1)")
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
