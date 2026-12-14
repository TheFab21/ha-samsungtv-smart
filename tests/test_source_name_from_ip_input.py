"""The IP Control input maps back to its source-list name, KEY_ sources included.

A source list built for cloud-free switching uses remote keys, e.g.
{"CINEMA 60": "KEY_HDMI3"}. IP Control reports the input as "HDMI3"; without a
KEY_ match media_player.source fell back to the quick-settings reading, which
only refreshes at the IP Control interval, and showed the previous source for
2 to 3 s after the input had changed (Frame 2024, 9.11.0).
"""

import pytest

from custom_components.samsungtv_smart.media_player import SamsungTVDevice


def _device(source_list):
    entity = object.__new__(SamsungTVDevice)
    entity._source_list = source_list
    return entity


@pytest.mark.parametrize(
    ("source_list", "source_id", "expected"),
    [
        ({"CINEMA 60": "KEY_HDMI3"}, "HDMI3", ("CINEMA 60", "KEY_HDMI3")),
        ({"Box": "ST_HDMI1"}, "HDMI1", ("Box", "ST_HDMI1")),
        ({"PlayStation": "IP_HDMI2"}, "HDMI2", ("PlayStation", "IP_HDMI2")),
        ({"Antenne": "KEY_TV"}, "TV", ("Antenne", "KEY_TV")),
        ({"Antenne": "KEY_TV"}, "dtv", ("Antenne", "KEY_TV")),
        ({"Antenne": "ST_TV"}, "digitalTv", ("Antenne", "ST_TV")),
    ],
)
def test_input_id_resolves_to_its_name(source_list, source_id, expected):
    assert _device(source_list)._resolve_source_by_id(source_id) == expected


@pytest.mark.parametrize(
    ("source_list", "source_id"),
    [
        ({"CINEMA 60": "KEY_HDMI3"}, "HDMI1"),
        ({"Chained": "KEY_HDMI3+KEY_ENTER"}, "HDMI3"),
        ({}, "HDMI3"),
    ],
)
def test_no_match_stays_unresolved(source_list, source_id):
    assert _device(source_list)._resolve_source_by_id(source_id) is None
