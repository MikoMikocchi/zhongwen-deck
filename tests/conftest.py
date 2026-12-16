from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zhongwen_deck.core import (  # noqa: E402
    HSK2_CARDS_TSV,
    HSK2_OFFICIAL_TSV,
    HSK3_CARDS_TSV,
    HSK3_OFFICIAL_TSV,
    load_cards,
    load_official,
)
from zhongwen_deck.validation import validate, validate_hsk2, validate_hsk3  # noqa: E402


@pytest.fixture(scope="session")
def official():
    return load_official()


@pytest.fixture(scope="session")
def cards():
    return load_cards()


@pytest.fixture(scope="session")
def validation_result():
    return validate()


@pytest.fixture(scope="session")
def hsk2_official():
    return load_official(HSK2_OFFICIAL_TSV)


@pytest.fixture(scope="session")
def hsk2_cards():
    return load_cards(HSK2_CARDS_TSV)


@pytest.fixture(scope="session")
def hsk2_validation_result():
    return validate_hsk2()


@pytest.fixture(scope="session")
def hsk3_official():
    return load_official(HSK3_OFFICIAL_TSV)


@pytest.fixture(scope="session")
def hsk3_cards():
    return load_cards(HSK3_CARDS_TSV)


@pytest.fixture(scope="session")
def hsk3_validation_result():
    return validate_hsk3()
