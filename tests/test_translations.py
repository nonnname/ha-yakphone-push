"""Verify that every supported interface language ships a complete translation."""

import json
import re
from pathlib import Path

import pytest

TRANSLATIONS = Path(__file__).resolve().parents[1] / "custom_components/yakphone_push/translations"
LOCALES = """
af ar bg bn bs ca cs cy da de el en en-GB eo es es-419 et eu fa fi fy fr ga gl gsw
he hi hr hu hy id is it ja ka ko lb lt lv mk ml ms nb nl nn pl pt pt-BR ro ru sk sl
sq sr sr-Latn sv ta te th tr uk ur vi zh-Hans zh-Hant
""".split()


def flatten(data, path=()):
    """Map leaf paths to interface strings."""
    for key, value in data.items():
        if isinstance(value, dict):
            yield from flatten(value, (*path, key))
        else:
            yield (*path, key), value


ENGLISH = dict(flatten(json.loads((TRANSLATIONS / "en.json").read_text(encoding="utf-8"))))


@pytest.mark.parametrize("locale", LOCALES)
def test_translation(locale):
    """Check that translated strings keep all keys and interpolation placeholders."""
    localized = dict(
        flatten(json.loads((TRANSLATIONS / f"{locale}.json").read_text(encoding="utf-8")))
    )
    assert localized.keys() == ENGLISH.keys()
    for key, value in localized.items():
        assert isinstance(value, str) and value.strip(), key
        assert sorted(re.findall(r"\{[^{}]+\}", value)) == sorted(
            re.findall(r"\{[^{}]+\}", ENGLISH[key])
        ), key
