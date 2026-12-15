from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zhongwen_deck.core import load_cards, load_official  # noqa: E402
from zhongwen_deck.validation import validate  # noqa: E402


@pytest.fixture(scope="session")
def official():
    return load_official()


@pytest.fixture(scope="session")
def cards():
    return load_cards()


@pytest.fixture(scope="session")
def validation_result():
    return validate()
