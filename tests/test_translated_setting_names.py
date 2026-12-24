"""Every language names every entity and every option."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1] / "custom_components" / "samsungtv_smart"
SUFFIX = " (IP Control)"
LANGUAGES = sorted((ROOT / "translations").glob("*.json"))


def _entity(path):
    return json.loads(path.read_text(encoding="utf-8"))["entity"]


STRINGS = _entity(ROOT / "strings.json")


def _shape(entity):
    """Return the entities, each with whether it is named and its options."""
    return {
        (domain, key): ("name" in entry, frozenset(entry.get("state", {})))
        for domain, entries in entity.items()
        for key, entry in entries.items()
    }


@pytest.mark.parametrize("path", LANGUAGES, ids=lambda path: path.stem)
def test_every_entity_and_option_is_translated(path):
    assert _shape(_entity(path)) == _shape(STRINGS)


@pytest.mark.parametrize("path", LANGUAGES, ids=lambda path: path.stem)
def test_entities_and_options_are_told_apart(path):
    for domain, entries in _entity(path).items():
        # The two picture modes are never offered together.
        names = [v["name"] for k, v in entries.items() if k != "st_picture_mode"]
        assert len(names) == len(set(names)), domain
        for key, entry in entries.items():
            name = entry["name"]
            assert name and name.strip() == name, key
            assert name.endswith(SUFFIX) == STRINGS[domain][key]["name"].endswith(
                SUFFIX
            ), name
            options = list(entry.get("state", {}).values())
            assert all(options) and len(options) == len(set(options)), key
