"""Tests for parse_matte_options handling modern and legacy Frame matte lists."""

import importlib.util
from pathlib import Path
import sys
import types
import unittest

_ART_PATH = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "samsungtv_smart"
    / "api"
    / "art.py"
)


def _load_parse_matte_options():
    """Load parse_matte_options from api/art.py without requiring HA runtime."""
    # Stub minimal package hierarchy so relative imports inside api/art.py resolve.
    pkg = types.ModuleType("custom_components.samsungtv_smart")
    pkg.__path__ = [str(_ART_PATH.parents[1])]
    api_pkg = types.ModuleType("custom_components.samsungtv_smart.api")
    api_pkg.__path__ = [str(_ART_PATH.parent)]
    sys.modules.setdefault("custom_components", types.ModuleType("custom_components"))
    sys.modules["custom_components.samsungtv_smart"] = pkg
    sys.modules["custom_components.samsungtv_smart.api"] = api_pkg

    spec = importlib.util.spec_from_file_location(
        "custom_components.samsungtv_smart.api.art", _ART_PATH
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.parse_matte_options


parse_matte_options = _load_parse_matte_options()


class TestParseMatteOptions(unittest.TestCase):
    """Verify matte list parsing for both 2018 LS03N and 2020+ Frame formats."""

    def test_legacy_combined_matte_id_format(self):
        matte_types = [
            {"matte_id": "none"},
            {"matte_id": "modern_black"},
            {"matte_id": "modern_polar"},
            {"matte_id": "shadowbox_antique"},
            {"matte_id": "shadowbox_polar"},
        ]
        types_out, colors_out = parse_matte_options(matte_types, [])
        self.assertEqual(types_out, ["none", "modern", "shadowbox"])
        self.assertEqual(colors_out, ["black", "polar", "antique"])

    def test_modern_separate_type_and_color_dicts(self):
        matte_types = [{"matte_type": "none"}, {"matte_type": "modern"}, {"matte_type": "triptych"}]
        matte_colors = [{"color": "black"}, {"color": "polar"}, {"color": "apricot"}]
        types_out, colors_out = parse_matte_options(matte_types, matte_colors)
        self.assertEqual(types_out, ["none", "modern", "triptych"])
        self.assertEqual(colors_out, ["black", "polar", "apricot"])

    def test_plain_string_entries_and_case_normalization(self):
        types_out, colors_out = parse_matte_options(
            ["NONE", "MODERN"], ["POLAR", "WARM"]
        )
        self.assertEqual(types_out, ["none", "modern"])
        self.assertEqual(colors_out, ["polar", "warm"])


if __name__ == "__main__":
    unittest.main()
