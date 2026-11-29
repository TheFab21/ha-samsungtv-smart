"""Tests for parse_matte_options handling modern and legacy Frame matte lists."""

import unittest

from custom_components.samsungtv_smart.api.art import parse_matte_options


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
        matte_types = [
            {"matte_type": "none"},
            {"matte_type": "modern"},
            {"matte_type": "triptych"},
        ]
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
