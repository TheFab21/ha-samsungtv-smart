"""Tests for tuner-channel logo lookup through the channel list."""

import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

# The repository test requirements do not install pysmartthings.
if "pysmartthings" not in sys.modules:
    pysmartthings = ModuleType("pysmartthings")
    pysmartthings.SmartThings = object
    sys.modules["pysmartthings"] = pysmartthings


from homeassistant.components.media_player import MediaPlayerState  # noqa: E402

from custom_components.samsungtv_smart.config_flow import OptionsFlowHandler  # noqa: E402
from custom_components.samsungtv_smart.const import (  # noqa: E402
    CONF_CHANNEL_LOGO_MAP,
    DEFAULT_APP,
)
from custom_components.samsungtv_smart.logo import LOGO_OPTION_DEFAULT  # noqa: E402
from custom_components.samsungtv_smart.media_player import (  # noqa: E402
    SamsungTVDevice,
)


def _device(channel, logo_results, channel_list=None):
    """Create a media player with only the state used by its logo update."""
    device = object.__new__(SamsungTVDevice)
    device._get_option = lambda key, default=None: default
    device._get_new_media_title = lambda: "TV"
    device._get_ip_control_channel = lambda: channel
    device._state = MediaPlayerState.ON
    device._st = None
    device._running_app = DEFAULT_APP
    device._rest_app_id = None
    device._app_list = {}
    device._channel_list = channel_list or {}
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
    device._last_logo_lookup_title = None
    device._media_icon_app = lambda _: None
    device._local_media_image = AsyncMock(return_value=None)
    device._tv_app_icon_url = AsyncMock(return_value=None)
    device._log = MagicMock()
    return device


def test_legacy_logo_map_is_migrated_to_the_channel_list():
    """Convert mappings from the preview feature into standard channel entries."""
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

    assert flow._channel_list == {
        "Existing Name": "3@TV",
        "Rai 2": "2@TV",
        "La7": "7@TV",
    }
    assert CONF_CHANNEL_LOGO_MAP not in flow._std_options


async def test_mapped_channel_name_uses_existing_logo_lookup():
    """Reverse the existing number@source channel-list values for lookup."""
    device = _device("7", ["jaruba-la7.png"], {"La7": "7@TV"})

    await device._update_media()

    device._logo.async_find_match.assert_awaited_once_with("La7")
    assert device._attr_media_image_url == "jaruba-la7.png"
    assert device._attr_media_title == "TV"


async def test_channel_change_refreshes_logo_while_title_stays_the_same():
    """Refresh the image when the channel changes but the title remains TV."""
    device = _device(
        "7",
        ["jaruba-la7.png", "jaruba-rai2.png"],
        {"La7": "7@TV", "Rai 2": "2@TV"},
    )

    await device._update_media()
    device._get_ip_control_channel = lambda: "2"
    await device._update_media()

    assert device._logo.async_find_match.await_args_list[0].args == ("La7",)
    assert device._logo.async_find_match.await_args_list[1].args == ("Rai 2",)
    assert device._attr_media_image_url == "jaruba-rai2.png"


async def test_unmapped_channel_uses_media_title_lookup():
    """Use the normal title lookup if the channel is not in the channel list."""
    device = _device("7", ["title-logo.png"], {"La7": "8@TV"})

    await device._update_media()

    device._logo.async_find_match.assert_awaited_once_with("TV")
    assert device._attr_media_image_url == "title-logo.png"


async def test_running_app_logo_takes_precedence_over_stale_tuner_channel():
    """Do not show a mapped tuner logo while an app is running."""
    device = _device("7", ["prime-video-logo.png"], {"La7": "7@TV"})
    device._running_app = "Prime Video"
    device._get_new_media_title = lambda: "Prime Video"

    await device._update_media()

    device._logo.async_find_match.assert_awaited_once_with("Prime Video")
    assert device._attr_media_image_url == "prime-video-logo.png"
