"""Tests for mapped tuner channel names and logo lookup."""

import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

# The repository test requirements do not install pysmartthings.
if "pysmartthings" not in sys.modules:
    pysmartthings = ModuleType("pysmartthings")
    pysmartthings.SmartThings = object
    sys.modules["pysmartthings"] = pysmartthings


from custom_components.samsungtv_smart.api.smartthings import STStatus  # noqa: E402
from custom_components.samsungtv_smart.config_flow import (  # noqa: E402
    OptionsFlowHandler,
)
from custom_components.samsungtv_smart.const import (  # noqa: E402
    CONF_CHANNEL_LOGO_MAP,
    DEFAULT_APP,
)
from custom_components.samsungtv_smart.logo import LOGO_OPTION_DEFAULT  # noqa: E402
from custom_components.samsungtv_smart.media_player import SamsungTVDevice  # noqa: E402
from homeassistant.components.media_player import MediaPlayerState  # noqa: E402


def _device(channel, logo_results, channel_map=None):
    """Create a media player with only the state used by its logo update."""
    device = object.__new__(SamsungTVDevice)
    device._get_option = lambda key, default=None: (
        channel_map if key == CONF_CHANNEL_LOGO_MAP else default
    )
    device._get_ip_control_channel = lambda: channel
    device._state = MediaPlayerState.ON
    device._st = None
    device._running_app = DEFAULT_APP
    device._rest_app_id = None
    device._source = "TV"
    device._source_list = {}
    device._app_list = {}
    device._app_list_st = {}
    device._show_channel_number = False
    device._art_mode_is_on = lambda: False
    device._get_source = lambda: "TV"
    device._logo_option = LOGO_OPTION_DEFAULT
    device._logo = SimpleNamespace(
        check_requested=lambda: False,
        set_logo_color=lambda _: None,
        async_find_match=AsyncMock(side_effect=logo_results),
    )
    device._attr_media_title = "TV"
    device._attr_media_image_url = None
    device._attr_media_image_remotely_accessible = False
    device._last_icon_app = None
    device._media_icon_app = lambda _: None
    device._local_media_image = AsyncMock(return_value=None)
    device._tv_app_icon_url = AsyncMock(return_value=None)
    device._log = MagicMock()
    return device


def test_channel_map_remains_separate_from_favourite_channels():
    """Keep the map independent of the selectable favourite channel list."""
    flow = OptionsFlowHandler(
        SimpleNamespace(
            entry_id="test",
            options={
                CONF_CHANNEL_LOGO_MAP: {"7": "La7", "2": "Existing Name"},
                "channel_list": {"Existing Name": "3@TV", "Rai 2": "2@TV"},
            },
            data={},
        )
    )

    assert flow._channel_list == {"Existing Name": "3@TV", "Rai 2": "2@TV"}
    assert flow._channel_logo_map == {"7": "La7", "2": "Existing Name"}


async def test_mapped_channel_name_uses_existing_logo_lookup():
    """Use a mapped tuner name for both media title and logo lookup."""
    device = _device("7", ["jaruba-la7.png"], {"7": "La7"})

    await device._update_media()

    device._logo.async_find_match.assert_awaited_once_with("La7")
    assert device._attr_media_image_url == "jaruba-la7.png"
    assert device._attr_media_title == "La7"


async def test_channel_change_updates_media_title_and_logo():
    """A channel change updates the map-derived title and logo."""
    device = _device(
        "7",
        ["jaruba-la7.png", "jaruba-rai2.png"],
        {"7": "La7", "2": "Rai 2"},
    )

    await device._update_media()
    device._get_ip_control_channel = lambda: "2"
    await device._update_media()

    assert device._logo.async_find_match.await_args_list[0].args == ("La7",)
    assert device._logo.async_find_match.await_args_list[1].args == ("Rai 2",)
    assert device._attr_media_title == "Rai 2"
    assert device._attr_media_image_url == "jaruba-rai2.png"


async def test_unmapped_channel_uses_media_title_lookup():
    """Keep the original local title when the channel has no map entry."""
    device = _device("7", ["title-logo.png"], {"8": "La8"})
    device._attr_media_title = None

    await device._update_media()

    device._logo.async_find_match.assert_awaited_once_with("TV")
    assert device._attr_media_title == "TV"
    assert device._attr_media_image_url == "title-logo.png"


async def test_running_app_logo_takes_precedence_over_stale_tuner_channel():
    """Do not show a mapped tuner logo while an app is running."""
    device = _device("7", ["prime-video-logo.png"], {"7": "La7"})
    device._running_app = "Prime Video"
    device._get_new_media_title = lambda: "Prime Video"

    await device._update_media()

    device._logo.async_find_match.assert_awaited_once_with("Prime Video")
    assert device._attr_media_image_url == "prime-video-logo.png"


def test_use_smartthings_channel_name_before_mapping():
    """Prefer a useful SmartThings channel name over the configured map."""
    device = _device("7", [], {"7": "La7"})
    device._st = SimpleNamespace(
        state=STStatus.STATE_ON,
        source="TV",
        channel="7",
        channel_name="Telequattro",
    )

    assert device._get_new_media_title() == "Telequattro"


def test_map_replaces_generic_smartthings_channel_name():
    """Use the map when SmartThings only reports the generic TV title."""
    device = _device("7", [], {"7": "La7"})
    device._st = SimpleNamespace(
        state=STStatus.STATE_ON,
        source="digitalTv",
        channel="7",
        channel_name="TV",
    )

    assert device._get_new_media_title() == "La7"


def test_show_channel_number_with_mapped_name_without_smartthings():
    """Keep the channel-number display option working for mapped titles."""
    device = _device("7", [], {"7": "La7"})
    device._show_channel_number = True

    assert device._get_new_media_title() == "La7 (7)"


def test_unmapped_generic_smartthings_channel_keeps_channel_number():
    """Retain the reported channel number when there is no mapping."""
    device = _device("7", [], {})
    device._st = SimpleNamespace(
        state=STStatus.STATE_ON,
        source="TV",
        channel="7",
        channel_name="TV",
    )

    assert device._get_new_media_title() == "7"


def test_local_tuner_without_mapping_keeps_source_title():
    """Do not change local-only media titles for unmapped tuner channels."""
    device = _device("7", [], {})

    assert device._get_new_media_title() == "TV"
