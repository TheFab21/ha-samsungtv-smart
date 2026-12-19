"""Persistent notification when a URL could not be passed to the TV browser.

Only IP Control (``directAccessControl`` / ``webBrowser``) hands a URL to the
browser on current sets. The remote's ``ed.apps.launch`` with the URL as
``metaTag`` opens nothing on 2023-2025 Frames (measured, #525), and the REST
launch opens the browser on its home page without the URL. When the URL could
not be passed, the integration opens the browser on its home page and says
why here, once per TV (a stable notification id, replaced, never stacked).

persistent_notification does not support translation keys, so the text is
localized from ``hass.config.language`` (French when it starts with "fr",
English otherwise), as in token_notify.
"""

from __future__ import annotations

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN

# Why the URL could not be passed.
REASON_NOT_PAIRED = "not_paired"  # IP Control not paired or disabled
REASON_REFUSED = "refused"  # IP Control refused the browser launch

ISSUE_URL = "https://github.com/TheFab21/ha-samsungtv-smart/issues/525"

_TITLE = {
    "en": "Samsung TV — web page not opened",
    "fr": "Téléviseur Samsung — page web non ouverte",
}

_BODY = {
    "en": {
        REASON_NOT_PAIRED: (
            "**{device_name}** could not open {url}: on current TVs only IP "
            "Control passes a URL to the browser, and IP Control is not paired "
            "for this TV.\n\n"
            "Pair it under **Settings → Devices & services → SamsungTV Smart → "
            "Reconfigure → IP Control**, then open web pages with "
            "`media_player.play_media` and `media_content_type: browser`."
        ),
        REASON_REFUSED: (
            "**{device_name}** refused to open {url} over IP Control "
            "({detail}). The remote's launch does not pass a URL on current "
            "TVs, so there is no other local way to open it.\n\n"
            "Some 2025 Tizen 10 sets refuse it this way ([#525]({issue_url})). "
            "A workaround: set your page as the browser's home page."
        ),
    },
    "fr": {
        REASON_NOT_PAIRED: (
            "**{device_name}** n'a pas pu ouvrir {url} : sur les TV récentes, "
            "seul IP Control transmet une URL au navigateur, et IP Control "
            "n'est pas appairé pour cette TV.\n\n"
            "Appairez-le dans **Paramètres → Appareils et services → "
            "SamsungTV Smart → Reconfigurer → IP Control**, puis ouvrez les "
            "pages web avec `media_player.play_media` et "
            "`media_content_type: browser`."
        ),
        REASON_REFUSED: (
            "**{device_name}** a refusé d'ouvrir {url} via IP Control "
            "({detail}). Le lancement par la télécommande ne transmet pas "
            "l'URL sur les TV récentes : il n'existe pas d'autre moyen local "
            "de l'ouvrir.\n\n"
            "Certaines TV Tizen 10 de 2025 refusent ainsi "
            "([#525]({issue_url})). Contournement : mettre votre page en page "
            "d'accueil du navigateur."
        ),
    },
}

_OPENED = {
    "en": "\n\nThe browser was opened on its home page instead.",
    "fr": "\n\nLe navigateur a été ouvert sur sa page d'accueil à la place.",
}
_NOT_OPENED = {
    "en": "\n\nThe browser could not be opened either.",
    "fr": "\n\nLe navigateur n'a pas pu être ouvert non plus.",
}


def _lang(hass: HomeAssistant) -> str:
    language = (getattr(hass.config, "language", None) or "en").lower()
    return "fr" if language.startswith("fr") else "en"


def _notification_id(entry_id: str) -> str:
    return f"{DOMAIN}_browser_url_{entry_id}"


@callback
def notify_browser_url_not_passed(
    hass: HomeAssistant,
    entry_id: str,
    device_name: str,
    url: str,
    reason: str,
    detail: str | None,
    opened: bool,
) -> None:
    """Raise (or replace) the notice for this TV."""
    lang = _lang(hass)
    body = (
        _BODY[lang]
        .get(reason, _BODY[lang][REASON_NOT_PAIRED])
        .format(
            device_name=device_name,
            url=url,
            detail=detail or "?",
            issue_url=ISSUE_URL,
        )
    )
    body += (_OPENED if opened else _NOT_OPENED)[lang]
    persistent_notification.async_create(
        hass,
        body,
        title=_TITLE[lang],
        notification_id=_notification_id(entry_id),
    )


@callback
def clear_browser_url_notice(hass: HomeAssistant, entry_id: str) -> None:
    """Dismiss the notice once a URL was opened over IP Control."""
    persistent_notification.async_dismiss(hass, _notification_id(entry_id))
