"""Vocabulary loading, longest-match tokenisation, highlighting and N+1 checks."""

from __future__ import annotations

import csv
import html
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
OFFICIAL_TSV = DATA_DIR / "hsk1_official.tsv"
CARDS_TSV = DATA_DIR / "cards.tsv"
HSK2_OFFICIAL_TSV = DATA_DIR / "hsk2_official.tsv"
HSK2_CARDS_TSV = DATA_DIR / "hsk2_cards.tsv"
HSK3_OFFICIAL_TSV = DATA_DIR / "hsk3_official.tsv"
HSK3_CARDS_TSV = DATA_DIR / "hsk3_cards.tsv"

WORD_RE = re.compile(r"[\u3400-\u9fff]")
CJK_PUNCT = "，。！？、；：“”‘’（）《》…—·"

# Bound morphemes that have their own card inside a longer word (e.g. 我 + 们
# -> 我们, 上 + 面 -> 上面, 桌 + 子 -> 桌子, 运动 + 员 -> 运动员).  When such
# a suffix or prefix is the target, only the bound part is highlighted.
BOUND_SUFFIXES = {"们", "面", "子", "员", "室", "园"}
BOUND_PREFIXES = {"老"}


@dataclass(frozen=True)
class OfficialWord:
    number: int
    word: str
    pinyin: str
    pos: str
    level_raw: str
    word_raw: str
    pdf_page: int


@dataclass(frozen=True)
class Card:
    rank: int
    word: str
    pinyin: str
    translation_ru: str
    sentence: str
    sentence_pinyin: str
    sentence_ru: str
    grammar_note_ru: str = ""
    grammar_example: str = ""
    grammar_example_pinyin: str = ""
    grammar_example_ru: str = ""


def load_official(path: Path = OFFICIAL_TSV) -> list[OfficialWord]:
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    return [
        OfficialWord(
            number=int(r["number"]),
            word=r["word"],
            pinyin=r["pinyin"],
            pos=r["pos"],
            level_raw=r["level_raw"],
            word_raw=r["word_raw"],
            pdf_page=int(r["pdf_page"]),
        )
        for r in rows
    ]


def load_cards(path: Path = CARDS_TSV) -> list[Card]:
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    return [
        Card(
            rank=int(r["rank"]),
            word=r["word"].strip(),
            pinyin=r["pinyin"].strip(),
            translation_ru=r["translation_ru"].strip(),
            sentence=r["sentence"].strip(),
            sentence_pinyin=r["sentence_pinyin"].strip(),
            sentence_ru=r["sentence_ru"].strip(),
            grammar_note_ru=r.get("grammar_note_ru", "").strip(),
            grammar_example=r.get("grammar_example", "").strip(),
            grammar_example_pinyin=r.get("grammar_example_pinyin", "").strip(),
            grammar_example_ru=r.get("grammar_example_ru", "").strip(),
        )
        for r in rows
    ]


def is_hanzi(ch: str) -> bool:
    return bool(WORD_RE.fullmatch(ch))


def strip_non_hanzi(text: str) -> str:
    return "".join(ch for ch in text if is_hanzi(ch))


def tokenize_fmm(text: str, vocabulary: set[str] | list[str]) -> list[str]:
    """Forward maximum matching against the full vocabulary.

    Longest-match (rather than character-level DP) is intentional: it stops
    a learned 书 + 店 from disguising the not-yet-learned word 书店, and it
    makes tokenisation deterministic and easy to audit.
    """
    vocab = set(vocabulary)
    max_len = max(len(w) for w in vocab)
    chars = strip_non_hanzi(text)
    tokens: list[str] = []
    i = 0
    while i < len(chars):
        for length in range(min(max_len, len(chars) - i), 0, -1):
            candidate = chars[i : i + length]
            if candidate in vocab:
                tokens.append(candidate)
                i += length
                break
        else:
            # Unknown character(s): emit as a single-character token so the
            # validator can report it precisely.
            tokens.append(chars[i])
            i += 1
    return tokens


def analyze_sentence(
    sentence: str,
    target: str,
    allowed: set[str],
    vocabulary: set[str],
) -> dict:
    """Tokenise a sentence and check that only the target word is new.

    Returns a dict with tokens, unknown tokens, highlight spans and the
    special handling for bound suffixes (们, 面).
    """
    tokens = tokenize_fmm(sentence, vocabulary)
    unknown: list[str] = []

    # Locate tokens (with character offsets in the raw sentence).
    spans: list[tuple[int, int]] = []
    target_spans: list[tuple[int, int]] = []
    cursor = 0
    hanzi_positions: list[int] = [idx for idx, ch in enumerate(sentence) if is_hanzi(ch)]
    token_idx = 0
    for token in tokens:
        start = hanzi_positions[token_idx]
        token_idx += len(token)
        end = hanzi_positions[token_idx - 1] + 1
        spans.append((start, end))

        is_allowed = token in allowed
        # Bound suffixes (们, 面) have cards before the words built from them,
        # so a longer word made of an already learned base + the new suffix
        # counts as "base + the new suffix".
        special_suffix = (
            target in BOUND_SUFFIXES
            and len(token) > len(target)
            and token.endswith(target)
            and (token[: -len(target)] in allowed or token in vocabulary)
        )
        special_prefix = (
            target in BOUND_PREFIXES
            and len(token) > len(target)
            and token.startswith(target)
            and token in vocabulary
        )
        if not is_allowed and not special_suffix and not special_prefix:
            unknown.append(token)
        if token == target:
            target_spans.append((start, end))
        elif special_suffix:
            # Highlight only the suffix character(s), e.g. 们 in 我们.
            target_spans.append((end - len(target), end))
        elif special_prefix:
            target_spans.append((start, start + len(target)))

    return {
        "tokens": tokens,
        "unknown": unknown,
        "token_spans": spans,
        "target_spans": target_spans,
    }


def highlight_sentence(sentence: str, spans: list[tuple[int, int]], css_class: str = "hl") -> str:
    """Wrap the given character spans in <span class=...>; input is plain text.

    Text is HTML-escaped so the result is safe to put into an Anki HTML field.
    """
    out: list[str] = []
    last = 0
    for start, end in sorted(spans):
        out.append(html.escape(sentence[last:start], quote=False))
        out.append(f'<span class="{css_class}">{html.escape(sentence[start:end], quote=False)}</span>')
        last = end
    out.append(html.escape(sentence[last:], quote=False))
    return "".join(out)
