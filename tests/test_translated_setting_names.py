"""Names of the picture settings in the languages that only have names."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1] / "custom_components" / "samsungtv_smart"
SUFFIX = " (IP Control)"


def _entity(path):
    return json.loads(path.read_text(encoding="utf-8"))["entity"]


STRINGS = _entity(ROOT / "strings.json")
PARTIAL = [
    path
    for path in sorted((ROOT / "translations").glob("*.json"))
    if "ip_auto_motion_plus" not in _entity(path).get("select", {})
]


@pytest.mark.parametrize("path", PARTIAL, ids=lambda path: path.stem)
def test_names_belong_to_an_entity_and_are_told_apart(path):
    names = []
    for domain, entries in _entity(path).items():
        for key, entry in entries.items():
            assert key in STRINGS[domain], key
            if not key.startswith(("ip_", "qs_")):
                continue
            name = entry["name"]
            assert name.strip() == name and "." not in name, name
            assert name.endswith(SUFFIX) == STRINGS[domain][key]["name"].endswith(
                SUFFIX
            ), name
            names.append(name)
    assert len(names) == len(set(names))
    # Six languages are not in the TV's menu we compared with.
    if path.stem not in {"id", "ja", "th", "vi", "zh-Hans", "zh-Hant"}:
        assert names
