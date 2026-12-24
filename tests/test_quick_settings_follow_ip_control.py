"""Quick settings after an IP Control write, and the picture size tile.

Seen on a QE55LS03DAUXXN: Auto Motion Plus and Color space changed over IP
Control, and the quick-settings channel announced nothing, so its selects kept
the old value. The list is read again after such a write.
"""

import asyncio
import json
from types import SimpleNamespace

from custom_components.samsungtv_smart import ip_settings as ips
from custom_components.samsungtv_smart import select as sel
from custom_components.samsungtv_smart.api import mobilebff as bff
from custom_components.samsungtv_smart.const import DATA_MOBILEBFF, DOMAIN

SIZE = "s/setting.layer.picturesize"
CLARITY = "s/setting.layer.automotion"


def _layer(layer_id, labels, current=0, dim="false"):
    return {
        "id": layer_id,
        "current_element_index": str(current),
        "elements": [
            {"id": f"{layer_id}@{i}", "title": "T", "subTitle": label, "dim": dim}
            for i, label in enumerate(labels)
        ],
    }


class _WS:
    closed = False

    def __init__(self):
        self.sent = []

    async def send_str(self, text):
        self.sent.append(json.loads(json.loads(text)["params"]["data"]))

    async def close(self):
        self.closed = True


def _client(*layers):
    client = bff.SamsungMobileBFF(None, "192.0.2.1", "t", lambda: True)
    client._ws = _WS()
    _answer(client, list(layers))
    return client


def _answer(client, layers, seq=None):
    data = {"id": "get.settings.data", "seqId": seq, "response": layers}
    client._handle({"event": bff.EVENT, "data": json.dumps(data)})


def _quick(client, layer_id):
    return sel.SamsungTVQuickSettingSelect(client, layer_id, "key", "TV", "uid")


def test_a_burst_of_changes_reads_the_list_once_and_updates_the_select():
    client = _client(_layer(CLARITY, ["Off", "Auto", "Custom"], 1))
    select = _quick(client, CLARITY)

    async def run():
        for _ in range(3):
            client.schedule_settings_refresh(delay=0.01)
        await asyncio.sleep(0.05)
        assert [r["id"] for r in client._ws.sent] == ["get.settings.data"]
        fresh = [_layer(CLARITY, ["Off", "Auto", "Custom"], 2)]
        _answer(client, fresh, client._ws.sent[0]["seqId"])
        await asyncio.sleep(0)

    asyncio.run(run())
    select._refresh()
    assert select.current_option == "Custom"


def test_no_read_once_the_channel_is_closed_or_stopped():
    async def run():
        client = _client()
        client.schedule_settings_refresh(delay=0.01)
        client._ws.closed = True
        await asyncio.sleep(0.03)
        assert client._ws.sent == []

        client = _client()
        ws = client._ws
        client.schedule_settings_refresh(delay=0.01)
        await client.stop()
        await asyncio.sleep(0.03)
        assert ws.sent == [] and client._settings_refresh is None

    asyncio.run(run())


def _push(client, *layers):
    data = {"id": "event.setting.update", "response": {"updateElement": list(layers)}}
    client._handle({"event": bff.EVENT, "data": json.dumps(data)})


def test_a_setting_that_turns_grey_is_read_again_until_it_is_back(monkeypatch):
    monkeypatch.setattr(bff, "SETTINGS_RECHECK_DELAYS", (0.01, 0.03))
    sizes = ["16:9 standard", "Custom"]

    async def run():
        client = _client(_layer(SIZE, sizes))
        select = _quick(client, SIZE)
        _push(client, _layer(SIZE, sizes, dim="true"))
        assert not select.available
        await asyncio.sleep(0.02)
        assert len(client._ws.sent) == 1
        # Still grey: answered, and no further read beyond the planned one.
        _answer(client, [_layer(SIZE, sizes, dim="true")], client._ws.sent[0]["seqId"])
        await asyncio.sleep(0.03)
        assert len(client._ws.sent) == 2
        _answer(client, [_layer(SIZE, sizes)], client._ws.sent[1]["seqId"])
        assert select.available
        await asyncio.sleep(0.05)
        assert len(client._ws.sent) == 2

    asyncio.run(run())


def test_only_a_setting_that_just_turned_grey_triggers_the_reads(monkeypatch):
    monkeypatch.setattr(bff, "SETTINGS_RECHECK_DELAYS", (0.01,))

    async def run():
        client = _client(
            _layer(SIZE, ["a", "b"], dim="true"), _layer(CLARITY, ["Off", "Auto"])
        )
        _push(client, _layer(SIZE, ["a", "b"], 1, dim="true"))  # was grey already
        _push(client, _layer(CLARITY, ["Off", "Auto"], 1))  # an ordinary change
        await asyncio.sleep(0.03)
        assert client._ws.sent == []

        _push(client, _layer(CLARITY, ["Off", "Auto"], 1, dim="true"))
        ws = client._ws
        await client.stop()
        await asyncio.sleep(0.03)
        assert ws.sent == [] and client._settings_rechecks == []

    asyncio.run(run())


def _write(key, value, monkeypatch, entry_data):
    setting = next(s for s in (*ips.IP_SELECTS, *ips.IP_SWITCHES) if s.key == key)
    hass = SimpleNamespace(data={DOMAIN: {"tv": entry_data}})
    entity = sel.SamsungTVIPSettingSelect(
        hass, SimpleNamespace(entry_id="tv"), "192.0.2.1", "TV", "uid", setting
    )

    class _Ip:
        async def async_set_setting(self, method, param, sent):
            return sent

    entity._client = lambda: _Ip()
    entity.async_write_ha_state = lambda: None
    monkeypatch.setattr(ips, "clear_token_problem", lambda *a: None)
    asyncio.run(entity._async_write(value))


def test_a_write_asks_for_a_read_only_when_the_setting_is_a_quick_one(monkeypatch):
    asked = []
    shared = SimpleNamespace(schedule_settings_refresh=lambda: asked.append(1))
    _write("ip_color_space", "Auto", monkeypatch, {DATA_MOBILEBFF: shared})
    assert asked == [1]
    _write("ip_digital_clean_view", "Off", monkeypatch, {DATA_MOBILEBFF: shared})
    assert asked == [1]
    _write("ip_color_space", "Auto", monkeypatch, {})  # no channel: nothing to do


def test_settings_marked_quick_have_a_quick_settings_select():
    quick = {s.key for s in (*ips.IP_SELECTS, *ips.IP_SWITCHES) if s.in_quick_settings}
    assert quick == {
        "ip_auto_motion_plus",
        "ip_color_space",
        "ip_contrast_enhancer",
        "ip_energy_saving_solution",
        "ip_sound_mode",
    }


def test_picture_size_is_a_select_only_while_there_is_a_choice():
    assert sel.QUICK_SETTING_LAYERS[SIZE] == "qs_picture_size"
    client = _client(_layer(SIZE, ["16:9 standard", "Custom", "4:3"], 0))
    select = _quick(client, SIZE)
    assert select.available and select.options == ["16:9 standard", "Custom", "4:3"]
    _answer(client, [_layer(SIZE, ["Picture size"])])
    assert not select.available
    assert not sel.quick_setting_is_choice(client.layers[SIZE])


def test_other_layers_with_one_option_are_still_offered():
    # With a receiver on, sound mode lists Standard alone: a real value.
    client = _client(_layer("s/setting.layer.soundmode", ["Standard"]))
    assert _quick(client, "s/setting.layer.soundmode").available
