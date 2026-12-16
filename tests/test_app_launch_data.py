"""Launch an app with deep-link data (#518).

``ms.application.start`` takes optional launch data, but the integration only
sent the app id, so an app that opens straight into some content (a TV channel
in Orange TV, for example) needed a fork. ``media_player.play_media`` with
``media_content_type: app`` now passes ``extra.launch_data`` through as
``params.data``. The integration knows no app's keys: it forwards the mapping
as is, and launches without data are unchanged.
"""

import asyncio
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import PropertyMock, patch

import pytest

if "pysmartthings" not in sys.modules:
    pysmartthings = ModuleType("pysmartthings")

    class _Names:
        def __getattr__(self, name):
            return name

    pysmartthings.Attribute = _Names()
    pysmartthings.Capability = _Names()
    pysmartthings.Command = _Names()
    pysmartthings.SmartThings = object
    sys.modules["pysmartthings"] = pysmartthings

from custom_components.samsungtv_smart import media_player as mp  # noqa: E402
from custom_components.samsungtv_smart.api.samsungws import SamsungTVWS  # noqa: E402
from homeassistant.components.media_player import (  # noqa: E402
    MediaPlayerState,
    MediaType,
)
from homeassistant.exceptions import (  # noqa: E402
    HomeAssistantError,
    ServiceValidationError,
)

ORANGE = "JiVjiXaGco.OrangeTV"


class _Log:
    def debug(self, *args):
        pass

    info = warning = error = debug


# --- the WebSocket message ------------------------------------------------


def _ws(control=True):
    ws = object.__new__(SamsungTVWS)
    ws._log = _Log()
    ws._ws_control = object() if control else None
    ws._installed_app = {}
    ws._app_type = {}
    ws.sent = []

    def fake_send(command, key_press_delay=None, **kwargs):
        ws.sent.append((command, kwargs))
        return True

    ws._ws_send = fake_send
    return ws


def test_launch_data_go_in_params_data_on_the_control_channel():
    ws = _ws()
    assert ws.run_app(ORANGE, launch_data={"id": "11077"}) is True
    command, kwargs = ws.sent[0]
    assert command == {
        "id": ORANGE,
        "method": "ms.application.start",
        "params": {"id": ORANGE, "data": {"id": "11077"}},
    }
    assert kwargs["use_control"] is True


def test_launch_data_never_fall_back_to_a_channel_that_drops_them():
    ws = _ws(control=False)
    assert ws.run_app(ORANGE, launch_data={"id": "11077"}) is False
    assert ws.sent == []


def test_a_launch_without_data_is_unchanged():
    ws = _ws()
    ws.run_app(ORANGE)
    command, _ = ws.sent[0]
    assert command["params"] == {"id": ORANGE}


# --- the service -----------------------------------------------------------


def _device(*, state=MediaPlayerState.ON, app_list=None, ok=True):
    device = object.__new__(mp.SamsungTVDevice)
    device._log = _Log()
    device._app_list = app_list or {}
    calls = []

    def run_app(app_id, *args, **kwargs):
        calls.append((app_id, kwargs))
        return ok

    device._ws = SimpleNamespace(run_app=run_app)

    async def executor(fn, *args):
        return fn(*args)

    device.hass = SimpleNamespace(async_add_executor_job=executor)
    device.calls = calls
    device._state_value = state
    return device


def _play(device, media_id, extra):
    with patch.object(
        mp.SamsungTVDevice,
        "state",
        new_callable=PropertyMock,
        return_value=device._state_value,
    ):
        asyncio.run(device.async_play_media(MediaType.APP, media_id, extra=extra))


def test_play_media_forwards_launch_data():
    device = _device()
    _play(device, ORANGE, {"launch_data": {"id": "11077"}})
    assert device.calls == [(ORANGE, {"launch_data": {"id": "11077"}})]


def test_an_app_list_name_is_resolved_first():
    device = _device(app_list={"Orange TV": ORANGE})
    _play(device, "Orange TV@run_app", {"launch_data": {"id": "1010"}})
    assert device.calls == [(ORANGE, {"launch_data": {"id": "1010"}})]


@pytest.mark.parametrize("method", ["run_app_rest", "run_app_remote"])
def test_a_launch_method_that_cannot_carry_data_is_refused(method):
    device = _device()
    with pytest.raises(ServiceValidationError):
        _play(device, f"{ORANGE}@{method}", {"launch_data": {"id": "1010"}})
    assert device.calls == []


def test_launch_data_must_be_a_mapping():
    device = _device()
    with pytest.raises(ServiceValidationError):
        _play(device, ORANGE, {"launch_data": "11077"})


def test_the_tv_must_be_on():
    device = _device(state=MediaPlayerState.OFF)
    with pytest.raises(HomeAssistantError):
        _play(device, ORANGE, {"launch_data": {"id": "1010"}})
    assert device.calls == []


def test_a_launch_that_could_not_be_sent_fails_the_action():
    device = _device(ok=False)
    with pytest.raises(HomeAssistantError):
        _play(device, ORANGE, {"launch_data": {"id": "1010"}})


def test_without_launch_data_the_usual_launch_runs():
    device = _device()
    launched = []

    async def usual(app_data, meta_data=None):
        launched.append(app_data)

    device._async_launch_app = usual
    _play(device, ORANGE, {})
    assert launched == [ORANGE]
    assert device.calls == []
