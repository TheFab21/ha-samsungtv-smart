"""The per-mode picture numbers follow the TV's picture mode.

A TV keeps its backlight per picture mode, and separately for SDR and HDR.
Measured on a 2023 S90C (QE65S90C, 23_PTM_QD_T09, firmware 0090-2220.4) with
an HDR source on screen: Eco 28, Movie 36, Filmmaker 50, Standard 6, Dynamic
50. After a switch from Filmmaker to Standard through the picture mode select,
the backlight number went on showing 50 while the TV was at 6, until the number
platform's next 30 s poll. The picture mode itself is known within the shared
state poll (10 s by default), HDR suffix included.

A read too soon is no better: right after a write, and during the 2 to 3 s
HDMI re-sync that follows a switch, backlightControl can answer with the other
variant's value. The answers settled within about 5 s.

So a change of the reported picture mode makes the numbers read again once the
TV has settled, through the same one-call-at-a-time path as every other read,
and a read that lands inside the settle time is not used.
"""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockEntityPlatform,
    async_fire_time_changed,
)

from custom_components.samsungtv_smart import number as number_module
from custom_components.samsungtv_smart.const import (
    CONF_IP_CONTROL_TOKEN,
    DATA_CFG,
    DATA_IP_CONTROL_STATE_COORDINATOR,
    DATA_PICTURE_MODE_SETTLE,
    DOMAIN,
)
from homeassistant.components.number import SCAN_INTERVAL
from homeassistant.const import CONF_HOST, CONF_ID, CONF_NAME
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

HOST = "192.0.2.10"
DEVICE_ID = "example-tv"

# Longer than the settle time, shorter than either 30 s poll.
SETTLED = 8
# As SETTLED, and past the 10 s in which the getVideoStates poll will not be
# asked twice (it was asked once when the platform was set up).
VIDEO_SETTLED = 20
# The number platform's own poll, and the getVideoStates poll.
POLL = 31


class FakeTV:
    """What the TV answers over IP Control, and every call it was sent."""

    def __init__(self):
        self.backlight = 50
        self.video = {
            "contrast": 45,
            "brightness": 0,
            "sharpness": 10,
            "color": 25,
            "tint": 0,
        }
        self.calls = []

    def client(self, *_args, **_kwargs):
        return self

    async def async_get_backlight(self):
        self.calls.append("get backlight")
        return self.backlight

    async def async_set_backlight(self, value):
        self.calls.append(f"set backlight {value}")
        return value

    async def async_get_video_states(self):
        self.calls.append("get video")
        return dict(self.video)

    async def async_get_setting(self, *_args):
        raise AssertionError("the expert numbers are disabled by default")


class StateCoordinator:
    """The shared getTVStates poll, as the sensor platform publishes it."""

    def __init__(self, picture_mode):
        self.listeners = []
        self.last_update_success = True
        self._polls = 0
        self.data = {}
        self._publish({"pictureMode": picture_mode}, powered_off=False)

    def _publish(self, tv, powered_off):
        self._polls += 1
        self.data = {
            "tv": tv,
            "powered_off": powered_off,
            "polled_at": float(self._polls),
        }

    def async_add_listener(self, callback):
        self.listeners.append(callback)
        return lambda: self.listeners.remove(callback)

    def report(self, picture_mode):
        self._publish({"pictureMode": picture_mode}, powered_off=False)
        for callback in tuple(self.listeners):
            callback()

    def report_off(self):
        self._publish({}, powered_off=True)
        for callback in tuple(self.listeners):
            callback()


@pytest.fixture
async def tv_numbers(hass, monkeypatch):
    """The number platform set up for a paired, non-Frame TV in Filmmaker HDR."""
    tv = FakeTV()
    viewing = [True]
    coordinator = StateCoordinator("FilmmakerModeHDR")
    monkeypatch.setattr(number_module, "SamsungIPControl", tv.client)
    monkeypatch.setattr(number_module, "_tv_normal_viewing", lambda *_: viewing[0])
    monkeypatch.setattr(number_module, "clear_token_problem", Mock())
    monkeypatch.setattr(number_module, "notify_token_problem", Mock())

    class NotAFrame:
        def __init__(self, **_kwargs):
            pass

        async def supported(self):
            return False

    monkeypatch.setattr(number_module, "SamsungTVAsyncArt", NotAFrame)

    entry = MockConfigEntry(
        domain=DOMAIN, title="Example TV", data={CONF_IP_CONTROL_TOKEN: "synthetic"}
    )
    entry.add_to_hass(hass)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        DATA_CFG: {CONF_HOST: HOST, CONF_ID: DEVICE_ID, CONF_NAME: "Example TV"},
        DATA_IP_CONTROL_STATE_COORDINATOR: coordinator,
    }
    platform = MockEntityPlatform(
        hass, domain="number", platform_name=DOMAIN, scan_interval=SCAN_INTERVAL
    )
    platform.config_entry = entry
    await number_module.async_setup_entry(
        hass, entry, platform._async_schedule_add_entities_for_entry
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    registry = er.async_get(hass)
    started = dt_util.utcnow()

    def state(key):
        entity_id = registry.async_get_entity_id(
            "number", DOMAIN, f"{DEVICE_ID}_ip_control_{key}"
        )
        return hass.states.get(entity_id).state

    def entity(key):
        entity_id = registry.async_get_entity_id(
            "number", DOMAIN, f"{DEVICE_ID}_ip_control_{key}"
        )
        return platform.entities[entity_id]

    async def after(seconds):
        """Run everything due within ``seconds`` of the platform's setup."""
        async_fire_time_changed(hass, started + timedelta(seconds=seconds))
        await hass.async_block_till_done(wait_background_tasks=True)

    yield SimpleNamespace(
        tv=tv,
        viewing=viewing,
        coordinator=coordinator,
        state=state,
        entity=entity,
        after=after,
        platform=platform,
        settle=lambda: hass.data[DOMAIN][entry.entry_id][DATA_PICTURE_MODE_SETTLE],
    )
    await platform.async_reset()
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_a_backlight_change_made_on_the_tv_reaches_the_number_on_its_poll(
    tv_numbers,
):
    """The number platform's 30 s poll runs for this entity, unforced."""
    env = tv_numbers
    assert env.state("backlight") == "50"

    env.tv.backlight = 27  # changed with the remote
    await env.after(POLL)

    assert env.state("backlight") == "27"


async def test_a_picture_mode_switch_is_followed_once_the_tv_has_settled(tv_numbers):
    env = tv_numbers
    assert env.state("backlight") == "50"

    env.tv.backlight = 6  # Standard's backlight under HDR
    env.coordinator.report("StandardHDR")
    await env.after(SETTLED)

    assert env.state("backlight") == "6"


async def test_sdr_to_hdr_of_the_same_mode_is_a_switch_too(tv_numbers):
    env = tv_numbers
    env.coordinator.report("Movie")
    await env.after(SETTLED)

    env.tv.backlight = 36  # Movie's backlight under HDR
    env.coordinator.report("MovieHDR")
    await env.after(2 * SETTLED)

    assert env.state("backlight") == "36"


async def test_an_unchanged_picture_mode_adds_no_reads(tv_numbers):
    env = tv_numbers
    before = list(env.tv.calls)

    env.coordinator.report("FilmmakerModeHDR")
    env.coordinator.report("FilmmakerModeHDR")
    await env.after(SETTLED)

    assert env.tv.calls == before


async def test_a_value_read_during_the_settle_time_is_not_used(tv_numbers):
    env = tv_numbers
    env.coordinator.report("StandardHDR")
    # During the re-sync the TV still answers with another variant's value.
    env.tv.backlight = 45
    before = list(env.tv.calls)

    # What the platform's poll does when it lands inside the settle time.
    await env.entity("backlight").async_update_ha_state(True)

    assert env.state("backlight") == "50"
    assert env.tv.calls == before

    env.tv.backlight = 6
    await env.after(SETTLED)

    assert env.state("backlight") == "6"


async def test_the_reread_is_one_backlight_read_and_one_video_read(tv_numbers):
    env = tv_numbers
    before = len(env.tv.calls)

    env.coordinator.report("StandardHDR")
    await env.after(VIDEO_SETTLED)

    assert sorted(env.tv.calls[before:]) == ["get backlight", "get video"]


async def test_nothing_is_read_after_a_switch_while_the_tv_shows_art(tv_numbers):
    env = tv_numbers
    env.viewing[0] = False
    before = list(env.tv.calls)

    env.coordinator.report("Ambient")
    await env.after(SETTLED)

    assert env.tv.calls == before


async def test_a_tv_that_went_off_is_not_a_picture_mode_switch(tv_numbers):
    env = tv_numbers
    env.coordinator.report_off()
    env.viewing[0] = False
    await env.after(SETTLED)
    before = list(env.tv.calls)

    env.viewing[0] = True
    env.coordinator.report("FilmmakerModeHDR")
    await env.after(2 * SETTLED)

    assert env.tv.calls == before


async def test_a_value_set_from_home_assistant_shows_at_once_and_stays(tv_numbers):
    env = tv_numbers

    await env.entity("backlight").async_set_native_value(20)

    assert float(env.state("backlight")) == 20
    # Right after the write the TV can answer with the SDR variant's value.
    env.tv.backlight = 45
    await env.entity("backlight").async_update_ha_state(True)

    assert float(env.state("backlight")) == 20

    env.tv.backlight = 20
    await env.after(POLL)

    assert float(env.state("backlight")) == 20
    assert env.tv.calls.count("set backlight 20") == 1


async def test_the_other_picture_numbers_follow_the_switch_as_well(tv_numbers):
    env = tv_numbers
    assert env.state("contrast") == "45"

    env.tv.video = {**env.tv.video, "contrast": 50, "sharpness": 0}
    env.coordinator.report("StandardHDR")
    await env.after(VIDEO_SETTLED)

    assert env.state("contrast") == "50"
    assert env.state("sharpness") == "0"


async def test_unloading_the_platform_stops_following_the_shared_poll(tv_numbers):
    env = tv_numbers
    assert env.coordinator.listeners

    await env.platform.async_reset()
    for unload in env.platform.config_entry._on_unload or []:
        unload()
    env.platform.config_entry._on_unload = []

    assert env.coordinator.listeners == []


async def test_a_switch_made_from_home_assistant_starts_the_settle_time_at_once(
    tv_numbers,
):
    """The picture mode select knows the moment; it need not wait for the poll."""
    env = tv_numbers
    env.tv.backlight = 6  # Standard's backlight under HDR
    env.settle().switched("StandardHDR")

    # A poll landing before the shared state poll has noticed anything.
    env.tv.backlight = 45  # the other variant's, mid re-sync
    before = list(env.tv.calls)
    await env.entity("backlight").async_update_ha_state(True)
    assert env.state("backlight") == "50"
    assert env.tv.calls == before

    env.tv.backlight = 6
    await env.after(SETTLED)
    assert env.state("backlight") == "6"


async def test_the_shared_poll_noticing_a_switch_made_here_adds_no_second_read(
    tv_numbers,
):
    env = tv_numbers
    env.settle().switched("StandardHDR")
    await env.after(VIDEO_SETTLED)
    before = list(env.tv.calls)

    env.coordinator.report("StandardHDR")
    await env.after(VIDEO_SETTLED + SETTLED)

    assert env.tv.calls == before


async def test_unloading_the_platform_withdraws_the_settle_object(tv_numbers, hass):
    env = tv_numbers
    entry = env.platform.config_entry
    assert DATA_PICTURE_MODE_SETTLE in hass.data[DOMAIN][entry.entry_id]

    for unload in entry._on_unload or []:
        unload()
    entry._on_unload = []

    assert DATA_PICTURE_MODE_SETTLE not in hass.data[DOMAIN][entry.entry_id]
