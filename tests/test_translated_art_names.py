"""Names of the Art Mode entities in every language."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1] / "custom_components" / "samsungtv_smart"
ART = {
    "sensor": {
        "ambient_light",
        "art_orientation",
        "art_metadata",
        "art_folder_personal",
        "art_folder_other",
    },
    "select": {
        "matte_type",
        "matte_color",
        "art_motion_sensitivity",
        "art_brightness_sensor",
    },
    "number": {"art_brightness", "art_color_temperature"},
    "switch": {"art_mode"},
    "button": {"art_brightness_reset"},
    "camera": {"art_current"},
}


def _entity(path):
    return json.loads(path.read_text(encoding="utf-8"))["entity"]


STRINGS = _entity(ROOT / "strings.json")
LANGUAGES = [
    path for path in sorted((ROOT / "translations").glob("*.json")) if path.stem != "en"
]


@pytest.mark.parametrize("path", LANGUAGES, ids=lambda path: path.stem)
def test_art_mode_entities_are_named_in_the_language(path):
    entity = _entity(path)
    for domain, keys in ART.items():
        names = [entity[domain][key]["name"] for key in sorted(keys)]
        assert len(names) == len(set(names)), domain
        # "Art Mode" itself is kept in English in some languages.
        for key in keys - {"art_mode"}:
            assert entity[domain][key]["name"] != STRINGS[domain][key]["name"], key
    orientation = entity["sensor"]["art_orientation"]["state"]
    assert set(orientation) == {"landscape", "portrait"}
    assert orientation["landscape"] != orientation["portrait"]
