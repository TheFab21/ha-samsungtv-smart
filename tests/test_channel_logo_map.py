"""Tests for tuner-channel logo lookup by configured channel name."""

import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

# The repository test requirements do not install pysmartthings.
if "pysmartthings" not in sys.modules:
    pysmartthings = ModuleType("pysmartthings")
    pysmartthings.SmartThings = object
    sys.modules["pysmartthings"] = pysmartthings


from homeassistant.components.media_player import MediaPlayerState  # noqa: E402

from custom_components.samsungtv_smart.config_flow import (  # noqa: E402
    OptionsFlowHandler,
    _validate_channel_logo_map,
)
from custom_components.samsungtv_smart.const import (  # noqa: E402
    CONF_CHANNEL_LOGO_MAP,
    CONF_USE_CHANNEL_LOGOS,
    DEFAULT_APP,
)
from custom_components.samsungtv_smart.logo import LOGO_OPTION_DEFAULT  # noqa: E402
from custom_components.samsungtv_smart.media_player import (  # noqa: E402
    SamsungTVDevice,
)


def _device(channel, logo_results, use_channel_logos=True):
    """Create a media player with only the state used by its logo update."""
    device = object.__new__(SamsungTVDevice)
    options = {
        CONF_USE_CHANNEL_LOGOS: use_channel_logos,
        CONF_CHANNEL_LOGO_MAP: {"7": "La7", "2": "Rai 2"},
    }
    device._get_option = lambda key, default=None: options.get(key, default)
    device._get_new_media_title = lambda: "TV"
    device._get_ip_control_channel = lambda: channel
    device._state = MediaPlayerState.ON
    device._st = None
    device._running_app = DEFAULT_APP
    device._rest_app_id = None
    device._app_list = {}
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
    device._last_channel_logo_name = None
    device._media_icon_app = lambda _: None
    device._local_media_image = AsyncMock(return_value=None)
    device._tv_app_icon_url = AsyncMock(return_value=None)
    device._log = MagicMock()
    return device


def test_channel_logo_map_trims_names_and_rejects_empty_entries():
    """Trim valid values and reject empty map entries."""
    assert _validate_channel_logo_map({" 7 ": " La7 "}) == {"7": "La7"}
    assert _validate_channel_logo_map({"7": " "}) is None
    assert _validate_channel_logo_map({" ": "La7"}) is None
    assert _validate_channel_logo_map(["7", "La7"]) is None


async def test_channel_logo_map_options_page_saves_to_advanced_options():
    """Keep edits from the map page when the options flow saves."""
    flow = OptionsFlowHandler(
        SimpleNamespace(entry_id="test", options={}, data={})
    )
    flow.async_step_menu = AsyncMock(return_value="menu")

    result = await flow.async_step_channel_logo_map(
        {CONF_CHANNEL_LOGO_MAP: {"7": " La7 "}}
    )

    assert result == "menu"
    assert flow._adv_options[CONF_CHANNEL_LOGO_MAP] == {"7": "La7"}


def test_channel_logo_name_is_opt_in():
    """Leave standard title matching in place unless channel logos are enabled."""
    device = _device("7", [], use_channel_logos=False)

    assert device._channel_logo_name() is None


async def test_mapped_channel_name_uses_existing_logo_lookup():
    """Pass the mapped channel name to the existing logo matcher."""
    device = _device("7", ["jaruba-la7.png"])

    await device._update_media()

    device._logo.async_find_match.assert_awaited_once_with("La7")
    assert device._attr_media_image_url == "jaruba-la7.png"
    assert device._attr_media_title == "TV"


async def test_channel_change_refreshes_logo_while_title_stays_the_same():
    """Refresh the image when the channel changes but the title remains TV."""
    device = _device("7", ["jaruba-la7.png", "jaruba-rai2.png"])

    await device._update_media()
    device._get_ip_control_channel = lambda: "2"
    await device._update_media()

    assert device._logo.async_find_match.await_args_list[0].args == ("La7",)
    assert device._logo.async_find_match.await_args_list[1].args == ("Rai 2",)
    assert device._attr_media_image_url == "jaruba-rai2.png"


async def test_missing_channel_logo_falls_back_to_media_title_lookup():
    """Use the normal media title when the mapped channel has no logo."""
    device = _device("7", [None, "title-logo.png"])

    await device._update_media()

    assert [call.args for call in device._logo.async_find_match.await_args_list] == [
        ("La7",),
        ("TV",),
    ]
    assert device._attr_media_image_url == "title-logo.png"


async def test_running_app_logo_takes_precedence_over_stale_tuner_channel():
    """Do not show a mapped tuner logo while an app is running."""
    device = _device("7", ["prime-video-logo.png"])
    device._running_app = "Prime Video"
    device._get_new_media_title = lambda: "Prime Video"

    await device._update_media()

    device._logo.async_find_match.assert_awaited_once_with("Prime Video")
    assert device._attr_media_image_url == "prime-video-logo.png"
