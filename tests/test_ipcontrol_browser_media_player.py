"""Opening a web page: IP Control first, then the remote, then the browser home.

Measured (#525): only IP Control ``directAccessControl`` hands the URL to the
browser on 2023-2025 Frames. The remote's ``ed.apps.launch`` with the URL
opens nothing there (independent test, 2023 Frame QE32LS03C, Tizen 9), and the
REST launch opens the browser on its home page. Older sets still load the URL
through the remote's launch, so it is kept; when it does not bring the browser
up, the browser is opened on its home page and a notification says why.
"""

import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

# The repository test requirements do not install pysmartthings.
# Provide the symbols needed while importing media_player.py.
if "pysmartthings" not in sys.modules:
    pysmartthings = ModuleType("pysmartthings")

    class _Names:
        """Return arbitrary SmartThings enum-like attributes."""

        def __getattr__(self, name):
            return name

    pysmartthings.Attribute = _Names()
    pysmartthings.Capability = _Names()
    pysmartthings.SmartThings = object
    sys.modules["pysmartthings"] = pysmartthings


from custom_components.samsungtv_smart import browser_notify  # noqa: E402
from custom_components.samsungtv_smart import media_player as mp  # noqa: E402
from custom_components.samsungtv_smart.api.ipcontrol import (  # noqa: E402
    SamsungIPControlError,
)

URL = "https://example.com/"
NOT_FOUND = {"code": 404, "message": "Not found error.", "status": 404}


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(mp.asyncio, "sleep", AsyncMock())


@pytest.fixture
def notices(monkeypatch):
    raised, cleared = [], []
    monkeypatch.setattr(
        mp,
        "notify_browser_url_not_passed",
        lambda hass, entry_id, name, url, reason, detail, opened: raised.append(
            (url, reason, detail, opened)
        ),
    )
    monkeypatch.setattr(
        mp, "clear_browser_url_notice", lambda hass, entry_id: cleared.append(1)
    )
    return SimpleNamespace(raised=raised, cleared=cleared)


def _device(*, ip_client=None, statuses=(), run_result=True):
    """A device whose REST status reads return ``statuses`` in turn.

    Each item of ``statuses`` maps app id -> reply for one full status pass.
    """
    device = object.__new__(mp.SamsungTVDevice)
    device._log = MagicMock()
    device.hass = SimpleNamespace()
    device._entry_id = "entry"
    device._device_title = lambda: "Frame"
    device._get_ip_control_client = MagicMock(return_value=ip_client)
    device.async_send_command = AsyncMock(return_value=True)
    passes = list(statuses)
    state = {"pass": {}}

    async def status(app_id):
        # A pass starts with the first id the code asks for: the cached
        # browser id once one was found, else the first known id.
        first = getattr(device, "_browser_app_id", None) or mp.BROWSER_APP_IDS[0]
        if app_id == first:
            state["pass"] = passes.pop(0) if passes else {}
        return state["pass"].get(app_id, NOT_FOUND)

    device._rest_api = SimpleNamespace(
        async_rest_app_status=AsyncMock(side_effect=status),
        async_rest_app_run=AsyncMock(return_value=run_result),
    )
    return device


def _browser(visible):
    return {
        "3202010022079": {
            "id": "3202010022079",
            "name": "Browser",
            "running": visible,
            "visible": visible,
        }
    }


def _refusing_client():
    client = AsyncMock()
    client.async_open_browser.side_effect = SamsungIPControlError(
        "directAccessControl returned error -32002"
    )
    return client


async def test_ip_control_opens_the_url_and_nothing_else(notices):
    client = AsyncMock()
    device = _device(ip_client=client)
    assert await device._async_open_browser(URL) is True
    client.async_open_browser.assert_awaited_once_with(URL)
    device.async_send_command.assert_not_awaited()
    device._rest_api.async_rest_app_run.assert_not_awaited()
    assert notices.raised == [] and notices.cleared == [1]


async def test_an_older_set_still_takes_the_url_through_the_remote(notices):
    # Not shown before, shown after the remote's launch: the URL went through.
    device = _device(
        ip_client=_refusing_client(), statuses=(_browser(False), _browser(True))
    )
    assert await device._async_open_browser(URL) is True
    device.async_send_command.assert_awaited_once_with(URL, mp.CMD_OPEN_BROWSER)
    device._rest_api.async_rest_app_run.assert_not_awaited()
    assert notices.raised == []


async def test_a_refused_url_opens_the_browser_home_and_says_why(notices):
    # 2025 Tizen 10 (#525): IP Control refuses, the remote's launch opens
    # nothing. The browser is opened on its home page by its own id.
    device = _device(
        ip_client=_refusing_client(), statuses=(_browser(False), _browser(False))
    )
    assert await device._async_open_browser(URL) is True
    device._rest_api.async_rest_app_run.assert_awaited_once_with("3202010022079")
    [(url, reason, detail, opened)] = notices.raised
    assert url == URL and reason == browser_notify.REASON_REFUSED and opened
    assert "-32002" in detail


async def test_without_ip_control_the_notice_says_to_pair_it(notices):
    # No browser id answers the status read: the REST alias still opens it.
    device = _device(ip_client=None, statuses=({}, {}))
    assert await device._async_open_browser(URL) is True
    device._rest_api.async_rest_app_run.assert_awaited_once_with(mp.BROWSER_APP_ALIAS)
    [(_, reason, detail, opened)] = notices.raised
    assert reason == browser_notify.REASON_NOT_PAIRED and detail is None and opened


async def test_a_browser_already_on_screen_is_not_relaunched(notices):
    # Shown before and after: the remote's launch proved nothing, and
    # launching it again would only reload its home page.
    device = _device(
        ip_client=_refusing_client(), statuses=(_browser(True), _browser(True))
    )
    assert await device._async_open_browser(URL) is True
    device._rest_api.async_rest_app_run.assert_not_awaited()
    [(_, _, _, opened)] = notices.raised
    assert opened is True


async def test_when_nothing_opens_the_notice_says_so(notices):
    device = _device(ip_client=None, statuses=({}, {}), run_result=NOT_FOUND)
    assert await device._async_open_browser(URL) is False
    [(_, _, _, opened)] = notices.raised
    assert opened is False


def test_the_notice_is_localized_and_names_the_url(monkeypatch):
    created = []
    monkeypatch.setattr(
        browser_notify.persistent_notification,
        "async_create",
        lambda hass, body, title, notification_id: created.append(
            (body, title, notification_id)
        ),
    )
    for lang, needle in (("fr", "Appairez-le"), ("en", "Pair it")):
        hass = SimpleNamespace(config=SimpleNamespace(language=lang))
        browser_notify.notify_browser_url_not_passed(
            hass, "e1", "Frame", URL, browser_notify.REASON_NOT_PAIRED, None, True
        )
        body, _title, notification_id = created[-1]
        assert needle in body and URL in body and "browser" in body
        assert notification_id == "samsungtv_smart_browser_url_e1"
    hass = SimpleNamespace(config=SimpleNamespace(language="en"))
    browser_notify.notify_browser_url_not_passed(
        hass, "e1", "Frame", URL, browser_notify.REASON_REFUSED, "-32002", False
    )
    body = created[-1][0]
    assert "-32002" in body and "#525" in body and "could not be opened" in body
