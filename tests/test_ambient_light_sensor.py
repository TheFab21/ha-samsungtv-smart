"""Local ambient-light level (LUXL) over the mobilebff channel.

Measured on a Frame 2024 (QE55LS03D, Tizen 9), Dec 2026: a read of
``request.vconf.info.string`` on ``memory/ave/powerconsumption`` returns a JSON
string of display registers whose ``LUXL`` field tracks the room — 9 in a lit
room, 0 in the dark — and the TV then pushes updates on its own with
``seqId`` "0". LUXL is a device-specific index, not lux.
"""

import json
from types import SimpleNamespace

from custom_components.samsungtv_smart.api import mobilebff as bff
from custom_components.samsungtv_smart.const import DATA_MOBILEBFF, DOMAIN
from homeassistant.helpers.entity import EntityCategory

# A trimmed copy of a real register struct; only LUXL matters here.
REGISTERS = {
    "ANA": "1",
    "DutySum": "324",
    "APL": "434",
    "BLOSD": "50",
    "RESOLUTION": "2160",
    "TEMP": "59",
    "PMODE": "3",
    "LUXL": "9",
    "Lamp": "0",
}


def _value(**over):
    return json.dumps({**REGISTERS, **over})


def _msg(kind, response, seq=None):
    data = {"version": "0.1", "id": kind, "seqId": seq, "response": response}
    return {"event": bff.EVENT, "data": json.dumps(data)}


def _vconf_msg(value, seq="7"):
    inner = {"response": {"key": bff.POWER_VCONF_KEY, "value": value}}
    return _msg(bff.VCONF_READ_STRING, inner, seq)


def _client():
    client = bff.SamsungMobileBFF(None, "192.0.2.1", "t", lambda: True)
    return client


# -- parse_ambient_light -------------------------------------------------


def test_parses_luxl_from_a_real_register_string():
    inner = {"response": {"key": bff.POWER_VCONF_KEY, "value": _value()}}
    assert bff.parse_ambient_light(inner) == 9


def test_zero_in_the_dark_is_a_valid_level_not_missing():
    inner = {"response": {"key": bff.POWER_VCONF_KEY, "value": _value(LUXL="0")}}
    assert bff.parse_ambient_light(inner) == 0


def test_missing_field_or_bad_payload_gives_none():
    no_field = json.dumps({k: v for k, v in REGISTERS.items() if k != "LUXL"})
    assert bff.parse_ambient_light({"response": {"value": no_field}}) is None
    assert bff.parse_ambient_light({"response": {"value": "not json"}}) is None
    assert bff.parse_ambient_light({"response": {"value": ""}}) is None
    assert bff.parse_ambient_light({"response": {}}) is None
    assert bff.parse_ambient_light(None) is None
    # a JSON array, not an object
    assert bff.parse_ambient_light({"response": {"value": "[1,2]"}}) is None


# -- _handle wiring ------------------------------------------------------


def test_the_initial_read_sets_the_level_and_notifies():
    client = _client()
    seen = []
    client.add_listener(lambda: seen.append(client.ambient_light))
    client._handle(_vconf_msg(_value(LUXL="9")))
    assert client.ambient_light == 9
    assert seen == [9]


def test_a_pushed_update_follows_the_room():
    client = _client()
    client._handle(_vconf_msg(_value(LUXL="9")))
    seen = []
    client.add_listener(lambda: seen.append(client.ambient_light))
    # the TV pushes an update on its own, seqId "0"
    client._handle(_vconf_msg(_value(LUXL="0"), seq="0"))
    assert client.ambient_light == 0
    assert seen == [0]


def test_an_unchanged_level_does_not_notify():
    client = _client()
    client._handle(_vconf_msg(_value(LUXL="9")))
    seen = []
    client.add_listener(lambda: seen.append(1))
    # same LUXL, other registers moved (DutySum/Lamp change constantly)
    client._handle(_vconf_msg(_value(LUXL="9", DutySum="20", Lamp="1"), seq="0"))
    assert client.ambient_light == 9
    assert seen == []


def test_clear_resets_the_level():
    client = _client()
    client._handle(_vconf_msg(_value(LUXL="9")))
    client._clear()
    assert client.ambient_light is None


# -- sensor entity -------------------------------------------------------


def _sensor_with(client):
    from custom_components.samsungtv_smart import sensor as sensor_mod

    entry = SimpleNamespace(entry_id="e1", title="TV", data={})
    hass = SimpleNamespace(data={DOMAIN: {"e1": {DATA_MOBILEBFF: client}}})
    return sensor_mod.SamsungTVAmbientLightSensor(hass, entry, "TV", "uid")


def test_sensor_reads_the_level_and_has_no_lux_semantics():
    s = _sensor_with(SimpleNamespace(connected=True, ambient_light=9))
    assert s.native_value == 9
    assert s.available is True
    # enabled by default, diagnostic, and no unit/device class (it is not lux)
    assert s.entity_registry_enabled_default is True
    assert s.entity_category == EntityCategory.DIAGNOSTIC
    assert s.native_unit_of_measurement is None
    assert s.device_class is None


def test_sensor_unavailable_without_a_level_or_client():
    s = _sensor_with(SimpleNamespace(connected=True, ambient_light=None))
    assert s.available is False
    assert s.native_value is None
    # no client at all (channel not created yet / unsupported)
    s2 = _sensor_with(None)
    assert s2.available is False
    assert s2.native_value is None


def _listening_client():
    """A client whose add_listener records the callback and returns an unsub."""
    state = {"cb": None, "unsubbed": False}

    def add_listener(cb):
        state["cb"] = cb

        def unsub():
            state["unsubbed"] = True
            state["cb"] = None

        return unsub

    client = SimpleNamespace(connected=True, ambient_light=9, add_listener=add_listener)
    return client, state


def test_sensor_attaches_to_pushes_and_writes_on_change():
    client, state = _listening_client()
    s = _sensor_with(client)
    writes = []
    s.async_write_ha_state = lambda: writes.append(1)
    # attach as async_added_to_hass would
    s._ensure_listener()
    assert state["cb"] is not None  # subscribed to the push listener
    # a push from the TV writes the entity state at once (no poll wait)
    state["cb"]()
    assert writes == [1]
    # idempotent: re-attaching to the same client does not re-subscribe
    first_cb = state["cb"]
    s._ensure_listener()
    assert state["cb"] is first_cb


def test_sensor_attaches_only_once_the_client_exists():
    # Client not created yet at add time (select platform sets it up later).
    hass = SimpleNamespace(data={DOMAIN: {"e1": {}}})
    entry = SimpleNamespace(entry_id="e1", title="TV", data={})
    from custom_components.samsungtv_smart import sensor as sensor_mod

    s = sensor_mod.SamsungTVAmbientLightSensor(hass, entry, "TV", "uid")
    s._ensure_listener()  # no client yet: nothing attached, no error
    assert s._unsub is None
    client, state = _listening_client()
    hass.data[DOMAIN]["e1"][DATA_MOBILEBFF] = client
    s._ensure_listener()  # now it appears → attach (as the backstop poll does)
    assert state["cb"] is not None
