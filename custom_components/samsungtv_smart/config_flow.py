"""Config flow for Samsung TV Smart with OAuth2 support."""

from __future__ import annotations

import logging
from numbers import Number
import os
import re
import socket
from typing import Any, Dict
import uuid

import voluptuous as vol

from homeassistant.components.binary_sensor import DOMAIN as BS_DOMAIN
from homeassistant.components.media_player import DOMAIN as MP_DOMAIN
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import (
    ATTR_DEVICE_ID,
    CONF_API_KEY,
    CONF_BASE,
    CONF_DEVICE_ID,
    CONF_HOST,
    CONF_ID,
    CONF_MAC,
    CONF_NAME,
    CONF_PORT,
    CONF_TOKEN,
    SERVICE_TURN_ON,
    __version__,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    ObjectSelector,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from . import (
    SamsungTVInfo,
    get_device_info,
    get_smartthings_api_key,
    get_smartthings_entries,
    is_valid_ha_version,
    update_shared_oauth_token,
)
from .const import (
    ART_FOLDER_DELETE_MODES,
    ART_FOLDER_OPTIONS,
    ART_FOLDER_PORTRAIT_FILL_MODES,
    ART_FOLDER_SLIDESHOW_OPTIONS,
    ART_LLM_PROVIDERS,
    ATTR_DEVICE_MAC,
    ATTR_DEVICE_MODEL,
    ATTR_DEVICE_NAME,
    ATTR_DEVICE_OS,
    AUTH_METHOD_NONE,
    AUTH_METHOD_OAUTH,
    AUTH_METHOD_PAT,
    AUTH_METHOD_ST_ENTRY,
    CONF_APP_LAUNCH_METHOD,
    CONF_APP_LIST,
    CONF_APP_LOAD_METHOD,
    CONF_ART_EXIT_SOURCE,
    CONF_ART_FOLDER_DELETE,
    CONF_ART_FOLDER_INTERVAL,
    CONF_ART_FOLDER_MATTE,
    CONF_ART_FOLDER_PATH,
    CONF_ART_FOLDER_PORTRAIT_FILL,
    CONF_ART_FOLDER_SHUFFLE,
    CONF_ART_FOLDER_SLIDESHOW,
    CONF_ART_FOLDER_SYNC,
    CONF_ART_IDENTIFY_ENABLE,
    CONF_ART_IDENTIFY_PERSONAL,
    CONF_ART_LLM_API_KEY,
    CONF_ART_LLM_MODEL,
    CONF_ART_LLM_PROVIDER,
    CONF_ART_ON_NON_FRAME,
    CONF_ART_PORT,
    CONF_ART_VISION_API_KEY,
    CONF_AUTH_METHOD,
    CONF_CHANNEL_LOGO_MAP,
    CONF_CHANNEL_LIST,
    CONF_CONTENT_LIST_INTERVAL,
    CONF_DEVICE_MODEL,
    CONF_DEVICE_NAME,
    CONF_DEVICE_OS,
    CONF_DUMP_APPS,
    CONF_ENABLE_IP_CONTROL,
    CONF_EXT_POWER_ENTITY,
    CONF_EXTERNAL_AUDIO_ENTITY,
    CONF_IP_CONTROL_ART_MODE,
    CONF_IP_CONTROL_FW_VERSION,
    CONF_IP_CONTROL_MODEL_ID,
    CONF_IP_CONTROL_POLL_INTERVAL,
    CONF_IP_CONTROL_PORT,
    CONF_IP_CONTROL_TOKEN,
    CONF_LOGO_OPTION,
    CONF_OAUTH_TOKEN,
    CONF_PING_PORT,
    CONF_POWER_ON_METHOD,
    CONF_RECONFIGURE_GENERATION,
    CONF_REPORT_ART_MODE_AS_OFF,
    CONF_REST_APP_LIST,
    CONF_REST_APP_POLL_INTERVAL,
    CONF_REST_PORT,
    CONF_SHOW_CHANNEL_NR,
    CONF_SOURCE_LIST,
    CONF_ST_ENTRY_UNIQUE_ID,
    CONF_ST_PICTURE_MODE_CAPABILITY,
    CONF_ST_POLL_OFF_INTERVAL,
    CONF_ST_POLL_ON_INTERVAL,
    CONF_SUPPORTS_GET_BRIGHTNESS,
    CONF_SUPPORTS_GET_COLOR_TEMPERATURE,
    CONF_SYNC_TURN_OFF,
    CONF_SYNC_TURN_ON,
    CONF_TOGGLE_ART_MODE,
    CONF_USE_CHANNEL_LOGOS,
    CONF_USE_LOCAL_LOGO,
    CONF_USE_MUTE_CHECK,
    CONF_USE_ST_CHANNEL_INFO,
    CONF_USE_ST_STATUS_INFO,
    CONF_WOL_REPEAT,
    CONF_WS_NAME,
    DEFAULT_ART_FOLDER_DELETE,
    DEFAULT_ART_FOLDER_INTERVAL,
    DEFAULT_ART_FOLDER_MATTE,
    DEFAULT_ART_FOLDER_PORTRAIT_FILL,
    DEFAULT_ART_FOLDER_SLIDESHOW,
    DEFAULT_CONTENT_LIST_INTERVAL,
    DEFAULT_IP_CONTROL_POLL_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_REPORT_ART_MODE_AS_OFF,
    DEFAULT_REST_APP_LIST,
    DEFAULT_REST_APP_POLL_INTERVAL,
    DEFAULT_ST_POLL_OFF_INTERVAL,
    DEFAULT_ST_POLL_ON_INTERVAL,
    DOMAIN,
    IP_CONTROL_PORTS,
    MAX_CONTENT_LIST_INTERVAL,
    MAX_IP_CONTROL_POLL_INTERVAL,
    MAX_ST_POLL_OFF_INTERVAL,
    MAX_ST_POLL_ON_INTERVAL,
    MAX_WOL_REPEAT,
    MIN_CONTENT_LIST_INTERVAL,
    MIN_IP_CONTROL_POLL_INTERVAL,
    RESULT_ST_DEVICE_NOT_FOUND,
    RESULT_ST_DEVICE_USED,
    RESULT_SUCCESS,
    RESULT_WRONG_APIKEY,
    ST_POLL_OFF_DISABLED,
    ST_POLL_ON_DISABLED,
    AppLaunchMethod,
    AppLoadMethod,
    PowerOnMethod,
    __min_ha_version__,
    retitled_entry,
)
from .logo import LOGO_OPTION_DEFAULT, LogoOption

APP_LAUNCH_METHODS = {
    AppLaunchMethod.Standard.value: "Control Web Socket Channel",
    AppLaunchMethod.Remote.value: "Remote Web Socket Channel",
    AppLaunchMethod.Rest.value: "Rest API Call",
}

APP_LOAD_METHODS = {
    AppLoadMethod.All.value: "All Apps",
    AppLoadMethod.Default.value: "Default Apps",
    AppLoadMethod.NotLoad.value: "Not Load",
}

LOGO_OPTIONS = {
    LogoOption.Disabled.value: "Disabled",
    LogoOption.WhiteColor.value: "White background, Color logo",
    LogoOption.BlueColor.value: "Blue background, Color logo",
    LogoOption.BlueWhite.value: "Blue background, White logo",
    LogoOption.DarkWhite.value: "Dark background, White logo",
    LogoOption.TransparentColor.value: "Transparent background, Color logo",
    LogoOption.TransparentWhite.value: "Transparent background, White logo",
}

POWER_ON_METHODS = {
    PowerOnMethod.WOL.value: "WOL Packet (better for wired connection)",
    PowerOnMethod.SmartThings.value: "SmartThings (better for wireless connection)",
}

CONF_SHOW_ADV_OPT = "show_adv_opt"
CONF_ST_DEVICE = "st_devices"
CONF_USE_HA_NAME = "use_ha_name_for_ws"
CONF_AUTH_METHOD_SELECT = "auth_method"

ADVANCED_OPTIONS = [
    CONF_APP_LAUNCH_METHOD,
    CONF_REST_APP_LIST,
    CONF_REST_APP_POLL_INTERVAL,
    CONF_ART_EXIT_SOURCE,
    CONF_CONTENT_LIST_INTERVAL,
    CONF_DUMP_APPS,
    CONF_EXT_POWER_ENTITY,
    CONF_EXTERNAL_AUDIO_ENTITY,
    CONF_PING_PORT,
    CONF_IP_CONTROL_POLL_INTERVAL,
    CONF_ST_POLL_OFF_INTERVAL,
    CONF_ST_POLL_ON_INTERVAL,
    CONF_WOL_REPEAT,
    CONF_TOGGLE_ART_MODE,
    CONF_USE_MUTE_CHECK,
    CONF_REPORT_ART_MODE_AS_OFF,
    CONF_ART_ON_NON_FRAME,
    CONF_CHANNEL_LOGO_MAP,
]

ENUM_OPTIONS = [
    CONF_APP_LOAD_METHOD,
    CONF_APP_LAUNCH_METHOD,
    CONF_LOGO_OPTION,
    CONF_POWER_ON_METHOD,
]

_LOGGER = logging.getLogger(__name__)


def _get_ip(host):
    if host is None:
        return None
    try:
        return socket.gethostbyname(host)
    except socket.gaierror:
        return None


class SamsungTVSmartOAuth2FlowHandler(
    config_entry_oauth2_flow.AbstractOAuth2FlowHandler,
    domain=DOMAIN,
):
    """Handle Samsung TV Smart config flow with OAuth2 support."""

    DOMAIN = DOMAIN
    VERSION = 1

    def __init__(self) -> None:
        """Initialize flow."""
        super().__init__()
        self._user_data = None
        self._st_devices_schema = None
        self._tv_info: SamsungTVInfo | None = None
        self._host = None
        self._api_key = None
        self._st_entry_unique_id = None
        self._device_id = None
        self._name = None
        self._ws_name = None
        self._logo_option = None
        self._device_info = {}
        self._token = None
        self._ping_port = None
        self._error: str | None = None
        self._auth_method = AUTH_METHOD_PAT
        # True while on the local-only form, so an error shows it again.
        self._local_form = False
        self._oauth_data: dict | None = None
        self._reauth_entry: ConfigEntry | None = None

    @property
    def logger(self) -> logging.Logger:
        """Return logger."""
        return _LOGGER

    @property
    def extra_authorize_data(self) -> dict[str, Any]:
        """Extra data to include in the authorize URL."""
        # SmartThings requires these scopes
        return {"scope": "r:devices:* x:devices:*"}

    def _stdev_already_used(self, devices_id) -> bool:
        """Check if a device_id is used by ANOTHER config entry.

        The entry being reconfigured is skipped: when re-picking its own
        SmartThings device, the candidate list must not exclude the device it
        already points at, and a user re-selecting the same TV must not be told
        it is "already used" by itself.
        """
        # NB: computed inline rather than via a helper. Home Assistant's
        # ConfigFlow base class already owns the name `_reconfigure_entry_id`
        # (a property that _get_reconfigure_entry reads), so defining a method
        # of that name shadowed it and broke every reconfigure step with
        # UnknownEntry, not just this one.
        current = (
            self.context.get("entry_id") if self.source == SOURCE_RECONFIGURE else None
        )
        for entry in self._async_current_entries():
            if entry.entry_id == current:
                continue
            if entry.data.get(CONF_DEVICE_ID, "") == devices_id:
                return True
        return False

    def _remove_stdev_used(self, devices_list: Dict[str, Any]) -> Dict[str, Any]:
        """Remove entry already used."""
        res_dev_list = devices_list.copy()
        for dev_id in devices_list.keys():
            if self._stdev_already_used(dev_id):
                res_dev_list.pop(dev_id)
        return res_dev_list

    @staticmethod
    def _extract_dev_name(device) -> str:
        """Extract device name from SmartThings Info."""
        name = device["name"]
        label = device.get("label", "")
        if label:
            name += f" ({label})"
        return name

    def _prepare_dev_schema(self, devices_list) -> vol.Schema:
        """Prepare the schema for select correct ST device."""
        validate = {}
        for dev_id, infos in devices_list.items():
            device_name = self._extract_dev_name(infos)
            validate[dev_id] = device_name
        return vol.Schema({vol.Required(CONF_ST_DEVICE): vol.In(validate)})

    async def _get_st_deviceid(self, st_device_label="") -> str:
        """Try to detect SmartThings device id."""
        session = async_get_clientsession(self.hass)
        devices_list = await SamsungTVInfo.get_st_devices(
            self._api_key, session, st_device_label
        )
        if devices_list is None:
            return RESULT_WRONG_APIKEY

        devices_list = self._remove_stdev_used(devices_list)
        if devices_list:
            if len(devices_list) > 1:
                self._st_devices_schema = self._prepare_dev_schema(devices_list)
            else:
                self._device_id = list(devices_list.keys())[0]

        return RESULT_SUCCESS

    async def _try_connect(self, *, port=None, token=None, skip_info=False) -> str:
        """Try to connect and check auth."""
        self._tv_info = SamsungTVInfo(self.hass, self._host, self._ws_name)
        session = async_get_clientsession(self.hass)
        result = await self._tv_info.try_connect(
            session, self._api_key, self._device_id, ws_port=port, ws_token=token
        )
        if result == RESULT_SUCCESS:
            self._token = self._tv_info.ws_token
            self._ping_port = self._tv_info.ping_port
            if not skip_info:
                self._device_info = await get_device_info(self._host, session)
        return result

    async def _validate_smartthings_token(self, api_key: str) -> bool:
        """Validate SmartThings PAT token by making a test API call."""
        if not api_key:
            return True
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                "https://api.smartthings.com/v1/devices",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=10,
            ) as resp:
                if resp.status == 200:
                    return True
                _LOGGER.warning(
                    "SmartThings token validation failed with status %s", resp.status
                )
                return False
        except Exception as ex:
            _LOGGER.warning("SmartThings token validation error: %s", ex)
            return False

    @callback
    def _get_api_key(self) -> str | None:
        """Get api key in configured entries if available."""
        for entry in self._async_current_entries():
            if CONF_API_KEY in entry.data:
                if not entry.data.get(CONF_ST_ENTRY_UNIQUE_ID):
                    return entry.data[CONF_API_KEY]
        return None

    async def _async_oauth_available(self) -> bool:
        """Check if OAuth credentials are configured."""
        try:
            implementations = await config_entry_oauth2_flow.async_get_implementations(
                self.hass, DOMAIN
            )
            return bool(implementations)
        except Exception:
            return False

    # =========================================================================
    # Main flow steps
    # =========================================================================

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle a flow initialized by the user."""
        if not is_valid_ha_version():
            return self.async_abort(
                reason="unsupported_version",
                description_placeholders={
                    "req_ver": __min_ha_version__,
                    "run_ver": __version__,
                },
            )

        oauth_available = await self._async_oauth_available()
        st_entries = get_smartthings_entries(self.hass)

        if user_input is not None:
            self._auth_method = user_input.get(CONF_AUTH_METHOD_SELECT, AUTH_METHOD_PAT)

            if self._auth_method == AUTH_METHOD_OAUTH:
                if not oauth_available:
                    return self.async_abort(reason="oauth_not_configured")
                # Start OAuth flow
                return await self.async_step_pick_implementation()

            elif self._auth_method == AUTH_METHOD_ST_ENTRY:
                if not st_entries:
                    return self.async_abort(reason="no_smartthings_integration")
                return await self.async_step_st_integration()

            elif self._auth_method == AUTH_METHOD_NONE:
                return await self.async_step_local()

            else:  # PAT
                return await self.async_step_manual()

        # Build auth method options. Local only comes first: SmartThings is
        # optional (WebSocket, IP Control and the quick-settings channel work
        # without it) and its API now needs a paid plan, yet the first screen
        # only offered SmartThings methods, so a new user believed a PAT was
        # required. Local only was offered on reconfigure alone (#258).
        auth_options = {AUTH_METHOD_NONE: "🏠 Local only (no SmartThings)"}
        if oauth_available:
            auth_options[AUTH_METHOD_OAUTH] = "🔐 SmartThings OAuth2"
        auth_options[AUTH_METHOD_PAT] = "🔑 SmartThings Personal Access Token (PAT)"
        if st_entries:
            auth_options[AUTH_METHOD_ST_ENTRY] = "🔗 Use SmartThings Integration"

        # Default to OAuth when the user set it up, otherwise local only.
        default_method = AUTH_METHOD_OAUTH if oauth_available else AUTH_METHOD_NONE

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_AUTH_METHOD_SELECT, default=default_method
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=k, label=v)
                                for k, v in auth_options.items()
                            ],
                            mode=SelectSelectorMode.LIST,
                        )
                    ),
                }
            ),
            description_placeholders={
                "oauth_status": (
                    "✓ Configured"
                    if oauth_available
                    else "✗ Not configured - Add credentials in Settings → Application Credentials"
                ),
            },
        )

    async def async_oauth_create_entry(self, data: dict[str, Any]) -> ConfigFlowResult:
        """Create entry from OAuth2 flow completion."""
        # OAuth completed successfully, store token and proceed to host config
        self._oauth_data = data
        self._api_key = data["token"]["access_token"]
        self._auth_method = AUTH_METHOD_OAUTH
        _LOGGER.info("OAuth authentication successful")

        # If this is a reauth, update the entry
        if self._reauth_entry:
            return await self._async_finish_reauth()

        # Otherwise, proceed to host configuration
        return await self.async_step_host()

    async def async_step_host(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure TV host after OAuth."""
        errors = {}

        if user_input is not None:
            ip_address = await self.hass.async_add_executor_job(
                _get_ip, user_input[CONF_HOST]
            )
            if not ip_address:
                errors["base"] = "invalid_host"
            else:
                self._async_abort_entries_match({CONF_HOST: ip_address})
                self._host = ip_address
                self._name = user_input[CONF_NAME]

                use_ha_name = user_input.get(CONF_USE_HA_NAME, False)
                if use_ha_name:
                    ha_conf = self.hass.config
                    if hasattr(ha_conf, "location_name"):
                        self._ws_name = ha_conf.location_name
                if not self._ws_name:
                    self._ws_name = self._name

                # Try to find SmartThings device
                result = await self._get_st_deviceid()
                if result == RESULT_SUCCESS:
                    if not self._device_id:
                        if self._st_devices_schema:
                            return await self.async_step_stdevice()
                        return await self.async_step_stdeviceid()

                    # Connect to TV
                    result = await self._try_connect()
                    return await self._manage_result(result, True)
                else:
                    errors["base"] = result

        return self.async_show_form(
            step_id="host",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST): str,
                    vol.Required(CONF_NAME): str,
                    vol.Optional(CONF_USE_HA_NAME, default=False): bool,
                }
            ),
            errors=errors if errors else None,
        )

    async def async_step_local(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set up a TV without SmartThings: local channels only."""
        self._auth_method = AUTH_METHOD_NONE
        self._local_form = True
        if user_input is None:
            return self._show_local_form()

        self._user_data = user_input
        ip_address = await self.hass.async_add_executor_job(
            _get_ip, user_input[CONF_HOST]
        )
        if not ip_address:
            return self._show_local_form(errors="invalid_host")

        self._async_abort_entries_match({CONF_HOST: ip_address})

        self._host = ip_address
        self._name = user_input[CONF_NAME]
        self._api_key = None
        self._st_entry_unique_id = None

        if user_input.get(CONF_USE_HA_NAME, False):
            ha_conf = self.hass.config
            if hasattr(ha_conf, "location_name"):
                self._ws_name = ha_conf.location_name
        if not self._ws_name:
            self._ws_name = self._name

        result = await self._try_connect()
        return await self._manage_result(result, True)

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle manual configuration with PAT."""
        if not self._user_data:
            if api_key := self._get_api_key():
                self._user_data = {CONF_API_KEY: api_key}

        if user_input is None:
            return self._show_manual_form()

        self._user_data = user_input
        ip_address = await self.hass.async_add_executor_job(
            _get_ip, user_input[CONF_HOST]
        )
        if not ip_address:
            return self._show_manual_form(errors="invalid_host")

        self._async_abort_entries_match({CONF_HOST: ip_address})

        self._host = ip_address
        self._name = user_input[CONF_NAME]
        api_key = user_input.get(CONF_API_KEY)
        st_entry_unique_id = user_input.get(CONF_ST_ENTRY_UNIQUE_ID)

        if api_key and st_entry_unique_id:
            return self._show_manual_form(errors="only_key_or_st")

        self._st_entry_unique_id = None
        if st_entry_unique_id:
            if not (api_key := get_smartthings_api_key(self.hass, st_entry_unique_id)):
                return self._show_manual_form(errors="st_api_key_fail")
            self._st_entry_unique_id = st_entry_unique_id

        self._api_key = api_key
        if st_entry_unique_id:
            self._auth_method = AUTH_METHOD_ST_ENTRY
        else:
            # A PAT form left blank is a local-only entry, and is stored as one.
            self._auth_method = AUTH_METHOD_PAT if api_key else AUTH_METHOD_NONE

        use_ha_name = user_input.get(CONF_USE_HA_NAME, False)
        if use_ha_name:
            ha_conf = self.hass.config
            if hasattr(ha_conf, "location_name"):
                self._ws_name = ha_conf.location_name
        if not self._ws_name:
            self._ws_name = self._name

        result = RESULT_SUCCESS
        if self._api_key:
            result = await self._get_st_deviceid()
            if result == RESULT_SUCCESS and not self._device_id:
                if self._st_devices_schema:
                    return await self.async_step_stdevice()
                return await self.async_step_stdeviceid()

        if result == RESULT_SUCCESS:
            result = await self._try_connect()

        return await self._manage_result(result, True)

    async def async_step_st_integration(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle configuration using SmartThings integration token."""
        st_entries = get_smartthings_entries(self.hass)

        if not st_entries:
            return self.async_abort(reason="no_smartthings_integration")

        if user_input is not None:
            st_entry_unique_id = user_input.get("st_entry")
            ip_address = await self.hass.async_add_executor_job(
                _get_ip, user_input[CONF_HOST]
            )

            if not ip_address:
                return self.async_show_form(
                    step_id="st_integration",
                    data_schema=self._get_st_integration_schema(st_entries),
                    errors={"base": "invalid_host"},
                )

            self._async_abort_entries_match({CONF_HOST: ip_address})

            api_key = get_smartthings_api_key(self.hass, st_entry_unique_id)
            if not api_key:
                return self.async_show_form(
                    step_id="st_integration",
                    data_schema=self._get_st_integration_schema(st_entries),
                    errors={"base": "st_api_key_fail"},
                )

            self._host = ip_address
            self._name = user_input[CONF_NAME]
            self._api_key = api_key
            self._st_entry_unique_id = st_entry_unique_id
            self._auth_method = AUTH_METHOD_ST_ENTRY
            self._ws_name = self._name

            result = await self._get_st_deviceid()
            if result == RESULT_SUCCESS:
                if not self._device_id:
                    if self._st_devices_schema:
                        return await self.async_step_stdevice()
                    return await self.async_step_stdeviceid()
                result = await self._try_connect()
                return await self._manage_result(result, True)
            else:
                return self.async_show_form(
                    step_id="st_integration",
                    data_schema=self._get_st_integration_schema(st_entries),
                    errors={"base": result},
                )

        return self.async_show_form(
            step_id="st_integration",
            data_schema=self._get_st_integration_schema(st_entries),
        )

    def _get_st_integration_schema(self, st_entries: dict) -> vol.Schema:
        """Return schema for ST integration selection."""
        return vol.Schema(
            {
                vol.Required("st_entry"): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(value=k, label=v)
                            for k, v in st_entries.items()
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(CONF_HOST): str,
                vol.Required(CONF_NAME): str,
            }
        )

    async def async_step_stdevice(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle a flow to select ST device."""
        if user_input is None:
            return self.async_show_form(
                step_id="stdevice",
                data_schema=self._st_devices_schema,
            )

        self._device_id = user_input.get(CONF_ST_DEVICE)
        result = await self._try_connect()
        return await self._manage_result(result)

    async def async_step_stdeviceid(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle a flow to manual input a ST device."""
        if user_input is None:
            return self.async_show_form(
                step_id="stdeviceid",
                data_schema=vol.Schema({vol.Required(CONF_DEVICE_ID): str}),
            )

        device_id = user_input.get(CONF_DEVICE_ID)
        if self._stdev_already_used(device_id):
            return self.async_show_form(
                step_id="stdeviceid",
                data_schema=vol.Schema({vol.Required(CONF_DEVICE_ID): str}),
                errors={"base": RESULT_ST_DEVICE_USED},
            )

        self._device_id = device_id
        result = await self._try_connect()
        if result == RESULT_ST_DEVICE_NOT_FOUND:
            return self.async_show_form(
                step_id="stdeviceid",
                data_schema=vol.Schema({vol.Required(CONF_DEVICE_ID): str}),
                errors={"base": result},
            )
        return await self._manage_result(result)

    # =========================================================================
    # Reconfigure and Reauth
    # =========================================================================

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfiguration entry point: show a clear sectioned menu.

        Splits what used to be one cramped form into focused sections so the
        user picks exactly what they want to change (connection, auth, or IP
        Control) instead of guessing which mix of fields applies.
        """
        entry = self._get_reconfigure_entry()
        if entry.unique_id == entry.data[CONF_HOST]:
            return self.async_abort(reason="host_unique_id")

        if not self._ws_name:
            self._ws_name = entry.data[CONF_WS_NAME]
            if CONF_API_KEY in entry.data:
                self._device_id = entry.data.get(CONF_DEVICE_ID)

        return self.async_show_menu(
            step_id="reconfigure",
            menu_options=[
                "reconfigure_connection",
                "reconfigure_auth",
                "reconfigure_st_device",
                "reconfigure_ip_control",
            ],
        )

    async def async_step_reconfigure_connection(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure the TV connection (IP address and WebSocket port)."""
        entry = self._get_reconfigure_entry()
        if user_input is None:
            return self._show_connection_form()

        ip_address = await self.hass.async_add_executor_job(
            _get_ip, user_input[CONF_HOST]
        )
        if not ip_address:
            return self._show_connection_form(errors="invalid_host")

        self._async_abort_entries_match({CONF_HOST: ip_address})

        # Preserve the existing authentication unchanged -- this section only
        # touches the connection, so _apply_reconfigure_and_reload must not
        # wipe the stored credentials.
        self._host = ip_address
        self._api_key = entry.data.get(CONF_API_KEY)
        self._auth_method = entry.data.get(CONF_AUTH_METHOD, AUTH_METHOD_PAT)
        self._st_entry_unique_id = entry.data.get(CONF_ST_ENTRY_UNIQUE_ID)

        result = await self._try_connect(
            port=user_input.get(CONF_PORT) or entry.data.get(CONF_PORT),
            # Present the stored token: _try_connect_ws then takes its
            # "preferred port + existing token" path, which needs no on-screen
            # prompt. Without it the test always paired from scratch, which a
            # Frame in Art Mode cannot answer — it has no screen to show the
            # prompt on — so this step failed in ~30 s on a TV that was working
            # (#273). A rejected token still falls back to the untokened
            # attempt, so nothing is lost. Re-pairing is what the Authentication
            # step is for.
            token=entry.data.get(CONF_TOKEN),
            skip_info=True,
        )
        if result != RESULT_SUCCESS:
            return self._show_connection_form(errors=result)
        return self._apply_reconfigure_and_reload()

    async def async_step_reconfigure_auth(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure authentication (OAuth2, PAT, or SmartThings)."""
        entry = self._get_reconfigure_entry()

        if user_input is None:
            return await self._async_show_auth_form()

        method = user_input.get(CONF_AUTH_METHOD_SELECT, AUTH_METHOD_PAT)

        if method == AUTH_METHOD_NONE:
            return self._apply_local_only_and_reload()

        if method == AUTH_METHOD_OAUTH:
            if not await self._async_oauth_available():
                return self.async_abort(reason="oauth_not_configured")
            # Reuse the reauth machinery: async_oauth_create_entry will see
            # _reauth_entry set and finish by updating + reloading this entry.
            self._reauth_entry = entry
            return await self.async_step_pick_implementation()

        api_key = user_input.get(CONF_API_KEY)
        st_entry_unique_id = user_input.get(CONF_ST_ENTRY_UNIQUE_ID)
        if api_key and st_entry_unique_id:
            return await self._async_show_auth_form(errors="only_key_or_st")

        self._st_entry_unique_id = None
        if method == AUTH_METHOD_ST_ENTRY and st_entry_unique_id:
            if not (api_key := get_smartthings_api_key(self.hass, st_entry_unique_id)):
                return await self._async_show_auth_form(errors="st_api_key_fail")
            self._st_entry_unique_id = st_entry_unique_id
        else:
            api_key = api_key or entry.data.get(CONF_API_KEY)

        self._host = entry.data[CONF_HOST]
        self._api_key = api_key
        self._auth_method = (
            AUTH_METHOD_ST_ENTRY if self._st_entry_unique_id else AUTH_METHOD_PAT
        )

        if self._api_key and not await self._validate_smartthings_token(self._api_key):
            return await self._async_show_auth_form(errors=RESULT_WRONG_APIKEY)

        result = await self._try_connect(port=entry.data.get(CONF_PORT), skip_info=True)
        if result != RESULT_SUCCESS:
            return await self._async_show_auth_form(errors=result)
        return self._apply_reconfigure_and_reload()

    async def async_step_reconfigure_st_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Re-select which SmartThings device this entry points at.

        The device id was previously written once, when the entry was created,
        and never revisited. A TV that re-registers in SmartThings — after a
        mainboard repair, or after being removed and re-added in the app — gets
        a NEW id, so the stored one is refused with "Forbidden" forever and the
        only way out was deleting and recreating the entry, losing entity ids
        and history with it.
        """
        entry = self._get_reconfigure_entry()
        self._api_key = entry.data.get(CONF_API_KEY)
        if not self._api_key and entry.data.get(CONF_AUTH_METHOD) == AUTH_METHOD_OAUTH:
            oauth_token = entry.data.get(CONF_OAUTH_TOKEN)
            if isinstance(oauth_token, dict):
                self._api_key = oauth_token.get("access_token")
        if not self._api_key:
            return self.async_abort(reason="st_not_configured")

        if user_input is None:
            # Ask the account what it has now. The current entry is excluded
            # from the "already used" filter, so its own device stays listed.
            result = await self._get_st_deviceid()
            if result != RESULT_SUCCESS:
                return self.async_show_form(
                    step_id="reconfigure_st_device",
                    data_schema=vol.Schema({vol.Required(CONF_DEVICE_ID): str}),
                    errors={CONF_BASE: result},
                    description_placeholders={
                        "current": self._current_st_device(entry)
                    },
                )
            if self._st_devices_schema:
                return self.async_show_form(
                    step_id="reconfigure_st_device",
                    data_schema=self._st_devices_schema,
                    description_placeholders={
                        "current": self._current_st_device(entry)
                    },
                )
            # Exactly one candidate: _get_st_deviceid already picked it, but
            # confirm rather than rewrite the entry behind the user's back.
            return self.async_show_form(
                step_id="reconfigure_st_device",
                data_schema=vol.Schema(
                    {vol.Required(CONF_DEVICE_ID, default=self._device_id): str}
                ),
                description_placeholders={"current": self._current_st_device(entry)},
            )

        device_id = user_input.get(CONF_ST_DEVICE) or user_input.get(CONF_DEVICE_ID)
        if not device_id:
            return self.async_abort(reason="st_device_missing")
        if self._stdev_already_used(device_id):
            return self.async_show_form(
                step_id="reconfigure_st_device",
                data_schema=vol.Schema({vol.Required(CONF_DEVICE_ID): str}),
                errors={CONF_BASE: RESULT_ST_DEVICE_USED},
                description_placeholders={"current": self._current_st_device(entry)},
            )

        _LOGGER.info(
            "SmartThings device for %s changed from %s to %s",
            entry.title,
            entry.data.get(CONF_DEVICE_ID) or "(none)",
            device_id,
        )
        # Data-only update; the update listener schedules the reload, and
        # CONF_DEVICE_ID is not in _NO_RELOAD_DATA_KEYS so the SmartThings
        # client is rebuilt with the new id.
        return self.async_update_and_abort(
            entry,
            data_updates={
                CONF_DEVICE_ID: device_id,
                CONF_RECONFIGURE_GENERATION: uuid.uuid4().hex,
            },
            reason="st_device_updated",
        )

    @staticmethod
    def _current_st_device(entry: ConfigEntry) -> str:
        """Human-readable current device id, for the form description."""
        return entry.data.get(CONF_DEVICE_ID) or "(none)"

    async def async_step_reconfigure_ip_control(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure IP Control: pairing and behaviour toggles.

        Moved here from the options flow so all connection-related setup lives
        in one place. The enable/art-mode toggles are still persisted to
        entry.options, since the rest of the integration reads them from there.
        """
        entry = self._get_reconfigure_entry()
        paired = bool(entry.data.get(CONF_IP_CONTROL_TOKEN))

        if user_input is not None:
            if paired:
                new_options = dict(entry.options)
                new_options[CONF_ENABLE_IP_CONTROL] = user_input.get(
                    CONF_ENABLE_IP_CONTROL, True
                )
                new_options[CONF_IP_CONTROL_ART_MODE] = user_input.get(
                    CONF_IP_CONTROL_ART_MODE, False
                )
                self.hass.config_entries.async_update_entry(entry, options=new_options)

            if user_input.get("pair_now"):
                return await self.async_step_reconfigure_ip_pair()

            # The options update above triggers the entry's update listener,
            # which schedules a reload when a structural option changed — so we
            # must not also reload here (combining the two is deprecated in HA).
            return self.async_abort(reason="reconfigure_successful")

        schema: dict = {vol.Optional("pair_now", default=False): bool}
        if paired:
            schema[
                vol.Required(
                    CONF_ENABLE_IP_CONTROL,
                    default=entry.options.get(CONF_ENABLE_IP_CONTROL, True),
                )
            ] = bool
            schema[
                vol.Required(
                    CONF_IP_CONTROL_ART_MODE,
                    default=entry.options.get(CONF_IP_CONTROL_ART_MODE, False),
                )
            ] = bool

        return self.async_show_form(
            step_id="reconfigure_ip_control",
            data_schema=vol.Schema(schema),
            description_placeholders={
                "status": "paired" if paired else "not paired",
            },
        )

    async def async_step_reconfigure_ip_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pair the TV's IP Control (JSON-RPC) interface.

        Requires the TV ON in NORMAL viewing (not Art Mode) with "IP Remote"
        enabled (Settings -> Connections -> Network -> Expert Settings).
        """
        from .api.ipcontrol import (
            SamsungIPControl,
            SamsungIPControlError,
            SamsungIPControlTransportError,
        )

        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        paired = bool(entry.data.get(CONF_IP_CONTROL_TOKEN))

        if user_input is not None:
            host = entry.data.get(CONF_HOST)
            if not host:
                errors[CONF_BASE] = "ip_control_no_host"
            else:
                # Samsung moved the IP Control port once -- 1515 up to the
                # 2019 models, 1516 from 2020 -- and we only ever knocked on
                # 1516, so pre-2020 sets looked unsupported when they were
                # merely listening elsewhere (#206). Only a transport failure
                # moves on to the next port: any answer at all means the server
                # is there and the failure lies elsewhere, so we must not retry
                # and make the user accept two on-screen prompts.
                client: SamsungIPControl | None = None
                token = None
                port = IP_CONTROL_PORTS[0]
                transport_error: Exception | None = None
                try:
                    for candidate_port in IP_CONTROL_PORTS:
                        client = SamsungIPControl(self.hass, host, port=candidate_port)
                        try:
                            token = await client.async_pair()
                        except SamsungIPControlTransportError as ex:
                            transport_error = ex
                            _LOGGER.debug(
                                "IP Control: nothing answered on %s:%s (%s)",
                                host,
                                candidate_port,
                                ex,
                            )
                            continue
                        port = candidate_port
                        break
                    if token is None:
                        # No port answered. Pairing waits 30s for the on-screen
                        # prompt, so an instant failure never reached it: no
                        # server is listening. The TV state is irrelevant, but
                        # IP Remote is not on every model: a 2026 Frame
                        # (GQ55LS03HAUXZG, T-PTMHDEUC-0100-1245.5) refused 1516
                        # until IP Remote was on, and that option is only
                        # available once Power On with Mobile is on. With it on and the
                        # port still closed, the model has no IP Control server.
                        _LOGGER.warning(
                            "IP Control pairing could not reach %s on any known "
                            "port (%s): %s (check that IP Remote is on; "
                            "otherwise the TV may not support IP Control)",
                            host,
                            ", ".join(str(p) for p in IP_CONTROL_PORTS),
                            transport_error,
                        )
                        errors[CONF_BASE] = "ip_control_unreachable"
                except SamsungIPControlError as ex:
                    _LOGGER.warning(
                        "IP Control pairing failed for %s: %s (TV must be ON in "
                        "normal viewing -- not Art Mode, not standby -- and IP "
                        "Remote enabled in Settings)",
                        host,
                        ex,
                    )
                    errors[CONF_BASE] = "ip_control_pair_failed"
                else:
                    data_updates: dict[str, Any] = {
                        CONF_IP_CONTROL_TOKEN: token,
                        CONF_IP_CONTROL_PORT: port,
                        # Force the reload even though the token is excluded from
                        # the fingerprint (#12).
                        CONF_RECONFIGURE_GENERATION: uuid.uuid4().hex,
                    }
                    try:
                        device_info = await client.async_get_device_information()
                    except SamsungIPControlError as ex:
                        _LOGGER.debug(
                            "IP Control getDeviceInformation failed for %s: %s",
                            host,
                            ex,
                        )
                    else:
                        data_updates[CONF_IP_CONTROL_MODEL_ID] = device_info["modelID"]
                        data_updates[CONF_IP_CONTROL_FW_VERSION] = device_info[
                            "FWVersion"
                        ]
                    # Update the entry data only; the update listener schedules
                    # the reload (combining in-flow reload with an update
                    # listener is deprecated in HA).
                    return self.async_update_and_abort(
                        entry,
                        data_updates=data_updates,
                        reason="ip_control_pair_successful",
                    )

        return self.async_show_form(
            step_id="reconfigure_ip_pair",
            data_schema=vol.Schema({}),
            errors=errors,
            description_placeholders={
                "status": "already paired" if paired else "not paired",
            },
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """Handle re-authentication."""
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm re-authentication."""
        if user_input is not None:
            auth_method = self._reauth_entry.data.get(CONF_AUTH_METHOD, AUTH_METHOD_PAT)
            if auth_method == AUTH_METHOD_OAUTH:
                return await self.async_step_pick_implementation()
            else:
                return await self.async_step_manual()

        return self.async_show_form(step_id="reauth_confirm")

    async def _async_finish_reauth(self) -> ConfigFlowResult:
        """Finish reauth flow."""
        if not self._reauth_entry:
            return self.async_abort(reason="reauth_failed")

        # A reconfigure from PAT / local only to OAuth also ends here; a plain
        # token reauth of an OAuth entry finds its title already right.
        if retitle := self._retitle(self._reauth_entry, AUTH_METHOD_OAUTH):
            self.hass.config_entries.async_update_entry(self._reauth_entry, **retitle)
        update_shared_oauth_token(
            self.hass,
            self._reauth_entry,
            self._reauth_entry.data.get(CONF_OAUTH_TOKEN, {}),
            self._oauth_data["token"],
            {CONF_AUTH_METHOD: AUTH_METHOD_OAUTH},
        )
        # The data update above triggers the update listener, which schedules
        # the reload — reloading here too is deprecated in HA.
        return self.async_abort(reason="reauth_successful")

    # =========================================================================
    # Result management
    # =========================================================================

    async def _manage_result(self, result: str, is_user_step=False) -> ConfigFlowResult:
        """Manage the previous result."""
        if result != RESULT_SUCCESS:
            self._error = result
            if result == RESULT_ST_DEVICE_NOT_FOUND:
                return await self.async_step_stdeviceid()
            if is_user_step:
                if self._auth_method == AUTH_METHOD_OAUTH:
                    return await self.async_step_host()
                if self._local_form:
                    return self._show_local_form()
                return self._show_manual_form()
            return await self.async_step_user()

        if ATTR_DEVICE_ID in self._device_info:
            unique_id = self._device_info[ATTR_DEVICE_ID]
        else:
            mac = self._device_info.get(ATTR_DEVICE_MAC)
            unique_id = mac or self._host

        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured(reload_on_update=False)

        return self._save_entry()

    @callback
    def _apply_reconfigure_and_reload(self) -> ConfigFlowResult:
        """Persist the reconfigured connection/auth data and reload the entry."""
        entry = self._get_reconfigure_entry()
        updates = {
            CONF_HOST: self._host,
            CONF_PORT: self._tv_info.ws_port,
            # Drop any REST/Art ports learned for the previous connection so they
            # re-learn from the freshly chosen port instead of keeping a stale
            # value (the TV behind this entry may have changed).
            CONF_REST_PORT: None,
            CONF_ART_PORT: None,
            # Re-detect Art API get-capabilities after a reconfigure (the TV
            # behind this entry may have changed); None forces a fresh probe.
            CONF_SUPPORTS_GET_BRIGHTNESS: None,
            CONF_SUPPORTS_GET_COLOR_TEMPERATURE: None,
        }
        if self._token:
            updates[CONF_TOKEN] = self._token

        if self._api_key:
            updates[CONF_API_KEY] = self._api_key
            updates[CONF_AUTH_METHOD] = self._auth_method
            if CONF_ST_ENTRY_UNIQUE_ID in entry.data or self._st_entry_unique_id:
                updates[CONF_ST_ENTRY_UNIQUE_ID] = self._st_entry_unique_id

        # Guarantee the reload even if every other changed key is excluded from
        # the fingerprint (same-host re-pair, port re-detect): see #12.
        updates[CONF_RECONFIGURE_GENERATION] = uuid.uuid4().hex

        # Update the entry data only; the update listener schedules the reload
        # (combining an in-flow reload with an update listener is deprecated).
        retitle = (
            self._retitle(entry, updates[CONF_AUTH_METHOD])
            if CONF_AUTH_METHOD in updates
            else {}
        )
        return self.async_update_and_abort(entry, data_updates=updates, **retitle)

    @staticmethod
    def _retitle(entry: ConfigEntry, auth_method: str) -> dict[str, str]:
        """``title=`` for an auth change, when the title is still the generated one.

        The title only feeds the integrations page: entity ids come from the
        device name, and the reload fingerprint ignores the title, so a new
        title neither renames an entity nor costs a reload (#409).
        """
        title = retitled_entry(entry.title, entry.data.get(CONF_NAME), auth_method)
        return {"title": title} if title else {}

    def _apply_local_only_and_reload(self) -> ConfigFlowResult:
        """Strip every SmartThings/OAuth credential and reload local-only (#258).

        A user who set the integration up with SmartThings can decide they only
        want local WebSocket / IP Control. async_update_and_abort with
        data_updates MERGES, so it cannot remove keys — build the full
        replacement data without the auth keys instead. Clearing
        CONF_OAUTH_TOKEN is the important part: has_refreshable_oauth_token()
        keys off it, so leaving it behind makes the entry keep trying to refresh
        a token against credentials the user has since deleted, which is exactly
        the "expired credentials" spam #258 reports. media_player only builds a
        SmartThings client when both the key and device id are present, so once
        these are gone the entry runs purely locally.
        """
        entry = self._get_reconfigure_entry()
        stripped = {
            CONF_API_KEY,
            CONF_OAUTH_TOKEN,
            CONF_DEVICE_ID,
            CONF_ST_ENTRY_UNIQUE_ID,
            CONF_ST_PICTURE_MODE_CAPABILITY,
            "auth_implementation",
        }
        data = {k: v for k, v in entry.data.items() if k not in stripped}
        data[CONF_AUTH_METHOD] = AUTH_METHOD_NONE
        # Force the reload even though the removed keys are the only change.
        data[CONF_RECONFIGURE_GENERATION] = uuid.uuid4().hex
        return self.async_update_and_abort(
            entry, data=data, **self._retitle(entry, AUTH_METHOD_NONE)
        )

    @callback
    def _save_entry(self) -> ConfigFlowResult:
        """Generate new entry."""
        data = {
            CONF_HOST: self._host,
            CONF_NAME: self._name,
            CONF_PORT: self._tv_info.ws_port,
            CONF_WS_NAME: self._ws_name,
            CONF_AUTH_METHOD: self._auth_method,
        }
        if self._token:
            data[CONF_TOKEN] = self._token

        # Store OAuth token data if using OAuth
        if self._auth_method == AUTH_METHOD_OAUTH and self._oauth_data:
            data[CONF_OAUTH_TOKEN] = self._oauth_data["token"]
            # Store auth_implementation to enable token refresh
            # This is required for async_get_config_entry_implementation to work
            data["auth_implementation"] = DOMAIN

        for key, attr in {
            CONF_ID: ATTR_DEVICE_ID,
            CONF_DEVICE_NAME: ATTR_DEVICE_NAME,
            CONF_DEVICE_MODEL: ATTR_DEVICE_MODEL,
            CONF_DEVICE_OS: ATTR_DEVICE_OS,
            CONF_MAC: ATTR_DEVICE_MAC,
        }.items():
            if attr in self._device_info:
                data[key] = self._device_info[attr]

        title = self._name
        if self._api_key and self._device_id:
            data[CONF_API_KEY] = self._api_key
            data[CONF_DEVICE_ID] = self._device_id
            if self._st_entry_unique_id:
                data[CONF_ST_ENTRY_UNIQUE_ID] = self._st_entry_unique_id
            if self._auth_method == AUTH_METHOD_OAUTH:
                title += " (OAuth)"
            else:
                title += " (SmartThings)"

        options = None
        if self._ping_port:
            options = {CONF_PING_PORT: self._ping_port}

        _LOGGER.info("Configured new entity %s with host %s", title, self._host)
        # create_entry.default is "Successfully configured {name}"; without the
        # placeholder the frontend showed a formatjs MISSING_VALUE error (#302).
        return self.async_create_entry(
            title=title,
            data=data,
            options=options,
            description_placeholders={"name": self._name},
        )

    # =========================================================================
    # Form helpers
    # =========================================================================

    @callback
    def _show_local_form(self, errors: str | None = None) -> ConfigFlowResult:
        """Show the local-only configuration form (no SmartThings fields)."""
        base_err = errors or self._error
        self._error = None
        data = self._user_data or {}
        return self.async_show_form(
            step_id="local",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST, default=data.get(CONF_HOST, "")): str,
                    vol.Required(CONF_NAME, default=data.get(CONF_NAME, "")): str,
                    vol.Optional(
                        CONF_USE_HA_NAME, default=data.get(CONF_USE_HA_NAME, False)
                    ): bool,
                }
            ),
            errors={CONF_BASE: base_err} if base_err else None,
        )

    @callback
    def _show_manual_form(self, errors: str | None = None) -> ConfigFlowResult:
        """Show the manual configuration form."""
        base_err = errors or self._error
        self._error = None

        data = self._user_data or {}
        st_entries = get_smartthings_entries(self.hass)

        init_schema = {
            vol.Required(CONF_HOST, default=data.get(CONF_HOST, "")): str,
            vol.Required(CONF_NAME, default=data.get(CONF_NAME, "")): str,
            vol.Optional(
                CONF_USE_HA_NAME, default=data.get(CONF_USE_HA_NAME, False)
            ): bool,
            vol.Optional(
                CONF_API_KEY,
                description={"suggested_value": data.get(CONF_API_KEY, "")},
            ): str,
        }

        if st_entries:
            st_unique_id = data.get(CONF_ST_ENTRY_UNIQUE_ID)
            sugg_val = st_unique_id if st_unique_id in st_entries else None
            init_schema.update(
                {
                    vol.Optional(
                        CONF_ST_ENTRY_UNIQUE_ID,
                        description={"suggested_value": sugg_val},
                    ): SelectSelector(_dict_to_select(st_entries)),
                }
            )

        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema(init_schema),
            errors={CONF_BASE: base_err} if base_err else None,
            description_placeholders={
                "st_tokens_url": "https://account.smartthings.com/tokens",
            },
        )

    @callback
    def _show_connection_form(self, errors: str | None = None) -> ConfigFlowResult:
        """Show the connection (IP + port) reconfigure form."""
        base_err = errors or self._error
        self._error = None

        data = self._get_reconfigure_entry().data

        schema = {
            vol.Required(CONF_HOST, default=data.get(CONF_HOST, "")): str,
            vol.Optional(
                CONF_PORT,
                description={"suggested_value": data.get(CONF_PORT, DEFAULT_PORT)},
            ): vol.All(vol.Coerce(int), vol.In([8001, 8002])),
        }

        return self.async_show_form(
            step_id="reconfigure_connection",
            data_schema=vol.Schema(schema),
            errors={CONF_BASE: base_err} if base_err else None,
        )

    async def _async_show_auth_form(
        self, errors: str | None = None
    ) -> ConfigFlowResult:
        """Show the authentication reconfigure form with a method selector."""
        base_err = errors or self._error
        self._error = None

        entry = self._get_reconfigure_entry()
        data = entry.data
        st_entries = get_smartthings_entries(self.hass)
        oauth_available = await self._async_oauth_available()

        current_auth = data.get(CONF_AUTH_METHOD, AUTH_METHOD_PAT)

        auth_options = {}
        if oauth_available:
            auth_options[AUTH_METHOD_OAUTH] = "🔐 OAuth2 (Recommended)"
        auth_options[AUTH_METHOD_PAT] = "🔑 Personal Access Token (PAT)"
        if st_entries:
            auth_options[AUTH_METHOD_ST_ENTRY] = "🔗 Use SmartThings Integration"
        # Let a user who no longer wants the cloud drop SmartThings entirely and
        # run local WebSocket / IP Control only (#258). Picking this strips every
        # stored credential; the PAT / ST fields below are ignored for it.
        auth_options[AUTH_METHOD_NONE] = "🚫 No SmartThings (local only)"

        default_method = current_auth
        if default_method not in auth_options:
            default_method = AUTH_METHOD_OAUTH if oauth_available else AUTH_METHOD_PAT

        schema = {
            vol.Required(
                CONF_AUTH_METHOD_SELECT, default=default_method
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[
                        SelectOptionDict(value=k, label=v)
                        for k, v in auth_options.items()
                    ],
                    mode=SelectSelectorMode.LIST,
                )
            ),
        }

        st_unique_id = data.get(CONF_ST_ENTRY_UNIQUE_ID)
        use_st_key = st_entries is not None and st_unique_id in st_entries

        sugg_val = data.get(CONF_API_KEY, "") if not use_st_key else ""
        schema[
            vol.Optional(CONF_API_KEY, description={"suggested_value": sugg_val})
        ] = str

        if st_entries:
            sugg_val = st_unique_id if use_st_key else None
            schema[
                vol.Optional(
                    CONF_ST_ENTRY_UNIQUE_ID,
                    description={"suggested_value": sugg_val},
                )
            ] = SelectSelector(_dict_to_select(st_entries))

        return self.async_show_form(
            step_id="reconfigure_auth",
            data_schema=vol.Schema(schema),
            errors={CONF_BASE: base_err} if base_err else None,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlowHandler:
        """Get the options flow for this handler."""
        return OptionsFlowHandler(config_entry)


# Alias for backward compatibility
SamsungTVConfigFlow = SamsungTVSmartOAuth2FlowHandler


class OptionsFlowHandler(OptionsFlow):
    """Handle an option flow for Samsung TV Smart."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        """Initialize options flow."""
        self._entry_id = config_entry.entry_id
        self._adv_chk = False
        self._std_options = config_entry.options.copy()
        self._adv_options = {
            key: values
            for key, values in config_entry.options.items()
            if key in ADVANCED_OPTIONS
        }
        self._sync_ent_opt = {
            key: values
            for key, values in config_entry.options.items()
            if key in [CONF_SYNC_TURN_OFF, CONF_SYNC_TURN_ON]
        }
        # Kept apart like the advanced options: the basic form replaces
        # _std_options wholesale, which dropped these on every save.
        self._folder_opt = {
            key: values
            for key, values in config_entry.options.items()
            if key in ART_FOLDER_OPTIONS
        }
        self._app_list = self._std_options.get(CONF_APP_LIST)
        self._channel_list = self._std_options.get(CONF_CHANNEL_LIST)
        self._channel_logo_map = self._std_options.get(CONF_CHANNEL_LOGO_MAP, {})
        self._source_list = self._std_options.get(CONF_SOURCE_LIST)
        api_key = config_entry.data.get(CONF_API_KEY)
        st_dev = config_entry.data.get(CONF_DEVICE_ID)
        self._use_st = api_key and st_dev

    @callback
    def _save_entry(self, data) -> ConfigFlowResult:
        """Save configuration options."""
        data.update(self._adv_options)
        data.update(self._sync_ent_opt)
        data.update(self._folder_opt)
        entry_data = {k: v for k, v in data.items() if v is not None}
        for key, value in entry_data.items():
            if key in ENUM_OPTIONS:
                entry_data[key] = int(value)
        entry_data[CONF_APP_LIST] = self._app_list or {}
        entry_data[CONF_CHANNEL_LIST] = self._channel_list or {}
        entry_data[CONF_SOURCE_LIST] = self._source_list or {}

        return self.async_create_entry(title="", data=entry_data)

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        """Handle initial options flow."""
        if user_input is not None:
            if self._adv_chk or user_input.pop(CONF_SHOW_ADV_OPT, False):
                self._adv_chk = True
                self._std_options = user_input
                return await self.async_step_menu()
            return self._save_entry(data=user_input)
        return self._async_option_form()

    def _power_on_methods(self) -> dict:
        """Power-on methods, including IP Control only when it is active."""
        methods = dict(POWER_ON_METHODS)
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if (
            entry
            and entry.data.get(CONF_IP_CONTROL_TOKEN)
            and self._std_options.get(CONF_ENABLE_IP_CONTROL, True)
        ):
            methods[PowerOnMethod.IPControl.value] = (
                "IP Control (reliable, no SmartThings)"
            )
        return methods

    @callback
    def _async_option_form(self):
        """Return configuration form for options."""
        options = _validate_options(self._std_options)

        opt_schema = {
            vol.Required(
                CONF_LOGO_OPTION,
                default=options.get(CONF_LOGO_OPTION, str(LOGO_OPTION_DEFAULT.value)),
            ): SelectSelector(_dict_to_select(LOGO_OPTIONS)),
            vol.Required(
                CONF_USE_LOCAL_LOGO,
                default=options.get(CONF_USE_LOCAL_LOGO, True),
            ): bool,
            vol.Required(
                CONF_USE_CHANNEL_LOGOS,
                default=options.get(CONF_USE_CHANNEL_LOGOS, False),
            ): bool,
        }

        # IP Control pairing and its enable/art-mode toggles now live in the
        # Reconfigure flow (Settings -> Devices -> Reconfigure), alongside the
        # rest of the connection setup, instead of here in Options.

        if not self._app_list:
            opt_schema.update(
                {
                    vol.Required(
                        CONF_APP_LOAD_METHOD,
                        default=options.get(
                            CONF_APP_LOAD_METHOD, str(AppLoadMethod.All.value)
                        ),
                    ): SelectSelector(_dict_to_select(APP_LOAD_METHODS)),
                }
            )

        if self._use_st:
            data_schema = vol.Schema(
                {
                    vol.Required(
                        CONF_USE_ST_STATUS_INFO,
                        default=options.get(CONF_USE_ST_STATUS_INFO, True),
                    ): bool,
                    vol.Required(
                        CONF_USE_ST_CHANNEL_INFO,
                        default=options.get(CONF_USE_ST_CHANNEL_INFO, True),
                    ): bool,
                    vol.Required(
                        CONF_SHOW_CHANNEL_NR,
                        default=options.get(CONF_SHOW_CHANNEL_NR, False),
                    ): bool,
                }
            ).extend(opt_schema)
            data_schema = data_schema.extend(
                {
                    vol.Required(
                        CONF_POWER_ON_METHOD,
                        default=options.get(
                            CONF_POWER_ON_METHOD, str(PowerOnMethod.WOL.value)
                        ),
                    ): SelectSelector(_dict_to_select(self._power_on_methods())),
                }
            )
        else:
            data_schema = vol.Schema(opt_schema)
            # Even without SmartThings, expose the power-on method selector when
            # IP Control is enabled, so its SmartThings-free power path can be
            # chosen (the list is then WOL + IP Control).
            if PowerOnMethod.IPControl.value in self._power_on_methods():
                data_schema = data_schema.extend(
                    {
                        vol.Required(
                            CONF_POWER_ON_METHOD,
                            default=options.get(
                                CONF_POWER_ON_METHOD,
                                str(PowerOnMethod.WOL.value),
                            ),
                        ): SelectSelector(_dict_to_select(self._power_on_methods())),
                    }
                )

        if not self._adv_chk:
            data_schema = data_schema.extend(
                {vol.Required(CONF_SHOW_ADV_OPT, default=False): bool}
            )

        return self.async_show_form(step_id="init", data_schema=data_schema)

    async def async_step_menu(self, _=None):
        """Handle advanced options menu."""
        return self.async_show_menu(
            step_id="menu",
            menu_options=[
                "source_list",
                "app_list",
                "channel_list",
                "channel_logo_map",
                "sync_ent",
                "init",
                "adv_opt",
                "art_identify",
                "art_folder_sync",
                "save_exit",
            ],
        )

    async def _async_llm_model_selector(self, data):
        """Model field: a live dropdown when the provider can be queried.

        Falls back to free text when no key is stored yet or the provider is
        unreachable — the field must never become un-fillable just because the
        network is down. ``custom_value`` stays on so a model missing from the
        list (brand new, or a fine-tune) can still be typed in.
        """
        from .art_identify import async_list_models  # noqa: PLC0415 - lazy

        provider = data.get(CONF_ART_LLM_PROVIDER)
        api_key = data.get(CONF_ART_LLM_API_KEY)
        if not provider or not api_key:
            return str

        try:
            models = await async_list_models(
                async_get_clientsession(self.hass), provider, api_key
            )
        except Exception as ex:  # noqa: BLE001 - never block the form
            _LOGGER.debug("Could not list %s models for the form: %s", provider, ex)
            return str

        if not models:
            return str

        current = data.get(CONF_ART_LLM_MODEL)
        if current and current not in models:
            # Keep a retired/pinned model selectable so the form shows the
            # truth instead of silently swapping it for something else.
            models = [current, *models]
        return SelectSelector(
            SelectSelectorConfig(
                options=[SelectOptionDict(value=m, label=m) for m in models],
                mode=SelectSelectorMode.DROPDOWN,
                custom_value=True,
            )
        )

    async def _async_pick_llm_model(self, data) -> str | None:
        """Best model for the configured provider/key, or None if unknown."""
        from .art_identify import async_pick_default_model  # noqa: PLC0415 - lazy

        provider = data.get(CONF_ART_LLM_PROVIDER)
        api_key = data.get(CONF_ART_LLM_API_KEY)
        if not provider or not api_key:
            return None
        return await async_pick_default_model(
            async_get_clientsession(self.hass), provider, api_key
        )

    async def async_step_art_identify(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure the (opt-in) artwork identification pipeline.

        The API keys are secrets, so — like the ST/IP tokens — they are written
        to entry.data (not entry.options) via async_update_entry, independently
        of the options _save_entry path. The enable/personal toggles and the
        provider/model live there too so a single reload picks everything up.
        """
        entry = self.hass.config_entries.async_get_entry(self._entry_id)

        if user_input is not None:
            new_data = dict(entry.data)
            new_data[CONF_ART_IDENTIFY_ENABLE] = user_input.get(
                CONF_ART_IDENTIFY_ENABLE, False
            )
            new_data[CONF_ART_IDENTIFY_PERSONAL] = user_input.get(
                CONF_ART_IDENTIFY_PERSONAL, False
            )
            new_data[CONF_ART_LLM_PROVIDER] = user_input.get(CONF_ART_LLM_PROVIDER)
            # Keep a previously-saved key when the field is left blank, so the
            # user doesn't have to re-type secrets to toggle the feature.
            for key in (
                CONF_ART_VISION_API_KEY,
                CONF_ART_LLM_API_KEY,
                CONF_ART_LLM_MODEL,
            ):
                value = (user_input.get(key) or "").strip()
                if value:
                    new_data[key] = value
                elif key == CONF_ART_LLM_MODEL:
                    # Blank model: resolve the best model this key can
                    # actually use, rather than pinning a constant that the
                    # provider will eventually retire (issue #188).
                    picked = await self._async_pick_llm_model(new_data)
                    if picked:
                        new_data[key] = picked
                    else:
                        new_data.pop(key, None)
            self.hass.config_entries.async_update_entry(entry, data=new_data)
            return await self.async_step_menu()

        data = entry.data
        schema = {
            vol.Required(
                CONF_ART_IDENTIFY_ENABLE,
                default=data.get(CONF_ART_IDENTIFY_ENABLE, False),
            ): bool,
            vol.Optional(
                CONF_ART_VISION_API_KEY,
                default=data.get(CONF_ART_VISION_API_KEY, ""),
            ): str,
            vol.Required(
                CONF_ART_LLM_PROVIDER,
                default=data.get(CONF_ART_LLM_PROVIDER, ART_LLM_PROVIDERS[0]),
            ): SelectSelector(_dict_to_select({p: p for p in ART_LLM_PROVIDERS})),
            vol.Optional(
                CONF_ART_LLM_API_KEY,
                default=data.get(CONF_ART_LLM_API_KEY, ""),
            ): str,
            vol.Optional(
                CONF_ART_LLM_MODEL,
                default=data.get(CONF_ART_LLM_MODEL, ""),
            ): await self._async_llm_model_selector(data),
            vol.Required(
                CONF_ART_IDENTIFY_PERSONAL,
                default=data.get(CONF_ART_IDENTIFY_PERSONAL, False),
            ): bool,
        }
        return self.async_show_form(
            step_id="art_identify",
            data_schema=vol.Schema(schema),
        )

    async def async_step_art_folder_sync(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure folder sync: mirror a folder of images to My Photos.

        Stored in the options with the rest; applied live (no reload) when the
        options are saved.
        """
        errors: dict[str, str] = {}
        if user_input is not None:
            folder = (user_input.get(CONF_ART_FOLDER_PATH) or "").strip()
            enabled = user_input.get(CONF_ART_FOLDER_SYNC, False)
            if enabled and not folder:
                errors[CONF_ART_FOLDER_PATH] = "folder_required"
            elif enabled and not await self.hass.async_add_executor_job(
                os.path.isdir, folder
            ):
                errors[CONF_ART_FOLDER_PATH] = "folder_not_found"
            else:
                self._folder_opt = {
                    key: user_input[key]
                    for key in ART_FOLDER_OPTIONS
                    if key in user_input
                }
                self._folder_opt[CONF_ART_FOLDER_PATH] = folder
                self._folder_opt[CONF_ART_FOLDER_INTERVAL] = int(
                    user_input.get(
                        CONF_ART_FOLDER_INTERVAL, DEFAULT_ART_FOLDER_INTERVAL
                    )
                )
                return await self.async_step_menu()

        opts = {**self._folder_opt, **(user_input or {})}
        schema = {
            vol.Required(
                CONF_ART_FOLDER_SYNC,
                default=opts.get(CONF_ART_FOLDER_SYNC, False),
            ): bool,
            vol.Optional(
                CONF_ART_FOLDER_PATH,
                default=opts.get(CONF_ART_FOLDER_PATH, ""),
            ): TextSelector(),
            vol.Required(
                CONF_ART_FOLDER_MATTE,
                default=opts.get(CONF_ART_FOLDER_MATTE, DEFAULT_ART_FOLDER_MATTE),
            ): TextSelector(),
            vol.Required(
                CONF_ART_FOLDER_PORTRAIT_FILL,
                default=opts.get(
                    CONF_ART_FOLDER_PORTRAIT_FILL, DEFAULT_ART_FOLDER_PORTRAIT_FILL
                ),
            ): SelectSelector(
                SelectSelectorConfig(
                    options=list(ART_FOLDER_PORTRAIT_FILL_MODES),
                    translation_key=CONF_ART_FOLDER_PORTRAIT_FILL,
                    mode=SelectSelectorMode.LIST,
                )
            ),
            vol.Required(
                CONF_ART_FOLDER_DELETE,
                default=opts.get(CONF_ART_FOLDER_DELETE, DEFAULT_ART_FOLDER_DELETE),
            ): SelectSelector(
                SelectSelectorConfig(
                    options=list(ART_FOLDER_DELETE_MODES),
                    translation_key=CONF_ART_FOLDER_DELETE,
                    mode=SelectSelectorMode.LIST,
                )
            ),
            vol.Required(
                CONF_ART_FOLDER_SLIDESHOW,
                default=opts.get(
                    CONF_ART_FOLDER_SLIDESHOW, DEFAULT_ART_FOLDER_SLIDESHOW
                ),
            ): SelectSelector(
                SelectSelectorConfig(
                    options=list(ART_FOLDER_SLIDESHOW_OPTIONS),
                    translation_key=CONF_ART_FOLDER_SLIDESHOW,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_ART_FOLDER_SHUFFLE,
                default=opts.get(CONF_ART_FOLDER_SHUFFLE, True),
            ): bool,
            vol.Required(
                CONF_ART_FOLDER_INTERVAL,
                default=opts.get(CONF_ART_FOLDER_INTERVAL, DEFAULT_ART_FOLDER_INTERVAL),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=1,
                    max=1440,
                    step=1,
                    unit_of_measurement="min",
                    mode=NumberSelectorMode.BOX,
                )
            ),
        }
        return self.async_show_form(
            step_id="art_folder_sync",
            data_schema=vol.Schema(schema),
            errors=errors,
        )

    async def async_step_save_exit(self, _) -> ConfigFlowResult:
        """Handle save and exit flow."""
        return self._save_entry(data=self._std_options)

    async def async_step_source_list(self, user_input=None):
        """Handle sources list flow."""
        errors: dict[str, str] | None = None
        if user_input is not None:
            valid_list = _validate_tv_list(user_input[CONF_SOURCE_LIST])
            if valid_list is not None:
                self._source_list = valid_list
                return await self.async_step_menu()
            errors = {CONF_BASE: "invalid_tv_list"}

        data_schema = vol.Schema(
            {
                vol.Optional(
                    CONF_SOURCE_LIST, default=self._source_list
                ): ObjectSelector()
            }
        )
        return self.async_show_form(
            step_id="source_list", data_schema=data_schema, errors=errors
        )

    async def async_step_app_list(self, user_input=None) -> ConfigFlowResult:
        """Handle apps list flow."""
        errors: dict[str, str] | None = None
        if user_input is not None:
            valid_list = _validate_tv_list(user_input[CONF_APP_LIST])
            if valid_list is not None:
                self._app_list = valid_list
                return await self.async_step_menu()
            errors = {CONF_BASE: "invalid_tv_list"}

        data_schema = vol.Schema(
            {vol.Optional(CONF_APP_LIST, default=self._app_list): ObjectSelector()}
        )
        return self.async_show_form(
            step_id="app_list", data_schema=data_schema, errors=errors
        )

    async def async_step_channel_list(self, user_input=None) -> ConfigFlowResult:
        """Handle channels list flow."""
        errors: dict[str, str] | None = None
        if user_input is not None:
            valid_list = _validate_tv_list(user_input[CONF_CHANNEL_LIST])
            if valid_list is not None:
                self._channel_list = valid_list
                return await self.async_step_menu()
            errors = {CONF_BASE: "invalid_tv_list"}

        data_schema = vol.Schema(
            {
                vol.Optional(
                    CONF_CHANNEL_LIST, default=self._channel_list
                ): ObjectSelector()
            }
        )
        return self.async_show_form(
            step_id="channel_list", data_schema=data_schema, errors=errors
        )

    async def async_step_channel_logo_map(self, user_input=None) -> ConfigFlowResult:
        """Configure channel number to channel name mappings for logo lookup."""
        errors: dict[str, str] | None = None
        if user_input is not None:
            channel_logo_map = _validate_channel_logo_map(
                user_input.get(CONF_CHANNEL_LOGO_MAP, {})
            )
            if channel_logo_map is not None:
                self._channel_logo_map = channel_logo_map
                self._adv_options[CONF_CHANNEL_LOGO_MAP] = channel_logo_map
                return await self.async_step_menu()
            errors = {CONF_BASE: "invalid_channel_logo_map"}

        data_schema = vol.Schema(
            {
                vol.Optional(
                    CONF_CHANNEL_LOGO_MAP, default=self._channel_logo_map
                ): ObjectSelector()
            }
        )
        return self.async_show_form(
            step_id="channel_logo_map", data_schema=data_schema, errors=errors
        )

    async def async_step_sync_ent(self, user_input=None) -> ConfigFlowResult:
        """Handle syncronized entity flow."""
        if user_input is not None:
            self._sync_ent_opt = user_input
            return await self.async_step_menu()
        return self._async_sync_ent_form()

    @callback
    def _async_sync_ent_form(self) -> ConfigFlowResult:
        """Return configuration form for syncronized entity."""
        select_entities = EntitySelectorConfig(
            domain=_async_get_domains_service(self.hass, SERVICE_TURN_ON),
            exclude_entities=_async_get_entry_entities(self.hass, self._entry_id),
            multiple=True,
        )
        options = _validate_options(self._sync_ent_opt)

        data_schema = vol.Schema(
            {
                vol.Optional(
                    CONF_SYNC_TURN_OFF,
                    description={
                        "suggested_value": options.get(CONF_SYNC_TURN_OFF, [])
                    },
                ): EntitySelector(select_entities),
                vol.Optional(
                    CONF_SYNC_TURN_ON,
                    description={"suggested_value": options.get(CONF_SYNC_TURN_ON, [])},
                ): EntitySelector(select_entities),
            }
        )
        return self.async_show_form(step_id="sync_ent", data_schema=data_schema)

    async def async_step_adv_opt(self, user_input=None) -> ConfigFlowResult:
        """Handle advanced options flow."""
        if user_input is not None:
            apps = _validate_rest_app_list(user_input.get(CONF_REST_APP_LIST, {}))
            if apps is None:
                return self._async_adv_opt_form(
                    errors={CONF_REST_APP_LIST: "invalid_rest_app_list"},
                    user_input=user_input,
                )
            self._adv_options = {**user_input, CONF_REST_APP_LIST: apps}
            return await self.async_step_menu()
        return self._async_adv_opt_form()

    def _live_source_names(self) -> list[str]:
        """The source_list this entry's media player currently publishes.

        That attribute is sources + apps + channels, which is exactly the set
        async_select_source accepts, and it is what the user sees in the UI.
        """
        for entity_id in _async_get_entry_entities(self.hass, self._entry_id):
            if not entity_id.startswith(f"{MP_DOMAIN}."):
                continue
            state = self.hass.states.get(entity_id)
            names = state.attributes.get("source_list") if state else None
            if names:
                return sorted(str(name) for name in names)
        return []

    def _art_exit_source_selector(self) -> SelectSelector | TextSelector:
        """Sources and apps to pick from, or a free text field.

        The CONFIGURED lists are usually empty: a source list left blank is
        discovered from SmartThings at runtime and never written back to the
        options. So this offered a bare text box to exactly the users who most
        need the list, and a KEY typed here in place of a source NAME passes
        the form and only fails later at the TV — reported on a QE55LS03D,
        where `KEY_HDMI3` in this field logged "Unsupported source" and the
        panel went nowhere. Fall back to what the media player publishes.
        """
        names = sorted({*(self._source_list or {}), *(self._app_list or {})})
        if not names:
            names = self._live_source_names()
        if not names:
            return TextSelector()
        return SelectSelector(
            SelectSelectorConfig(
                options=names,
                custom_value=True,
                mode=SelectSelectorMode.DROPDOWN,
            )
        )

    @callback
    def _async_adv_opt_form(self, errors=None, user_input=None) -> ConfigFlowResult:
        """Return configuration form for advanced options."""
        select_entities = EntitySelectorConfig(domain=BS_DOMAIN)
        options = _validate_options(
            user_input if user_input is not None else self._adv_options
        )

        data_schema = vol.Schema(
            {
                vol.Required(
                    CONF_APP_LAUNCH_METHOD,
                    default=options.get(
                        CONF_APP_LAUNCH_METHOD, str(AppLaunchMethod.Standard.value)
                    ),
                ): SelectSelector(_dict_to_select(APP_LAUNCH_METHODS)),
                vol.Optional(
                    CONF_REST_APP_LIST,
                    description={
                        "suggested_value": options.get(
                            CONF_REST_APP_LIST, DEFAULT_REST_APP_LIST
                        )
                    },
                ): ObjectSelector(),
                vol.Required(
                    CONF_REST_APP_POLL_INTERVAL,
                    default=options.get(
                        CONF_REST_APP_POLL_INTERVAL, DEFAULT_REST_APP_POLL_INTERVAL
                    ),
                ): vol.All(vol.Coerce(int), vol.Range(min=5, max=3600)),
                vol.Required(
                    CONF_WOL_REPEAT,
                    default=min(options.get(CONF_WOL_REPEAT, 1), MAX_WOL_REPEAT),
                ): vol.All(vol.Coerce(int), vol.Clamp(min=1, max=MAX_WOL_REPEAT)),
                vol.Required(
                    CONF_PING_PORT, default=options.get(CONF_PING_PORT, 0)
                ): vol.All(vol.Coerce(int), vol.Clamp(min=0, max=65535)),
                vol.Optional(
                    CONF_EXT_POWER_ENTITY,
                    description={
                        "suggested_value": options.get(CONF_EXT_POWER_ENTITY, "")
                    },
                ): EntitySelector(select_entities),
                vol.Optional(
                    CONF_EXTERNAL_AUDIO_ENTITY,
                    description={
                        "suggested_value": options.get(CONF_EXTERNAL_AUDIO_ENTITY, "")
                    },
                ): EntitySelector(
                    EntitySelectorConfig(
                        domain=MP_DOMAIN,
                        exclude_entities=_async_get_entry_entities(
                            self.hass, self._entry_id
                        ),
                    )
                ),
                vol.Required(
                    CONF_USE_MUTE_CHECK,
                    default=options.get(CONF_USE_MUTE_CHECK, False),
                ): bool,
                vol.Required(
                    CONF_DUMP_APPS,
                    default=options.get(CONF_DUMP_APPS, False),
                ): bool,
                vol.Required(
                    CONF_TOGGLE_ART_MODE,
                    default=options.get(CONF_TOGGLE_ART_MODE, False),
                ): bool,
                vol.Required(
                    CONF_REPORT_ART_MODE_AS_OFF,
                    default=options.get(
                        CONF_REPORT_ART_MODE_AS_OFF, DEFAULT_REPORT_ART_MODE_AS_OFF
                    ),
                ): bool,
                vol.Required(
                    CONF_ART_ON_NON_FRAME,
                    default=options.get(CONF_ART_ON_NON_FRAME, False),
                ): bool,
                vol.Optional(
                    CONF_ART_EXIT_SOURCE,
                    description={
                        "suggested_value": options.get(CONF_ART_EXIT_SOURCE, "")
                    },
                ): self._art_exit_source_selector(),
                vol.Required(
                    CONF_CONTENT_LIST_INTERVAL,
                    default=options.get(
                        CONF_CONTENT_LIST_INTERVAL, DEFAULT_CONTENT_LIST_INTERVAL
                    ),
                ): vol.All(
                    vol.Coerce(int),
                    vol.Clamp(
                        min=MIN_CONTENT_LIST_INTERVAL,
                        max=MAX_CONTENT_LIST_INTERVAL,
                    ),
                ),
                vol.Required(
                    CONF_ST_POLL_ON_INTERVAL,
                    default=options.get(
                        CONF_ST_POLL_ON_INTERVAL, DEFAULT_ST_POLL_ON_INTERVAL
                    ),
                ): vol.All(
                    vol.Coerce(int),
                    # 0 = ask SmartThings only at power-on (#490); 1..MIN-1 is
                    # raised to MIN where the value is read
                    # (clamp_st_poll_on_interval).
                    vol.Clamp(
                        min=ST_POLL_ON_DISABLED,
                        max=MAX_ST_POLL_ON_INTERVAL,
                    ),
                ),
                # 0 = do not poll SmartThings while the TV is off (#487). The
                # form accepts 0..MAX so it stays a plain serialisable number
                # field; 1..MIN-1 is raised to MIN where the value is read
                # (clamp_st_poll_off_interval).
                vol.Required(
                    CONF_ST_POLL_OFF_INTERVAL,
                    default=options.get(
                        CONF_ST_POLL_OFF_INTERVAL, DEFAULT_ST_POLL_OFF_INTERVAL
                    ),
                ): vol.All(
                    vol.Coerce(int),
                    vol.Clamp(
                        min=ST_POLL_OFF_DISABLED,
                        max=MAX_ST_POLL_OFF_INTERVAL,
                    ),
                ),
                vol.Required(
                    CONF_IP_CONTROL_POLL_INTERVAL,
                    default=options.get(
                        CONF_IP_CONTROL_POLL_INTERVAL,
                        DEFAULT_IP_CONTROL_POLL_INTERVAL,
                    ),
                ): vol.All(
                    vol.Coerce(int),
                    vol.Clamp(
                        min=MIN_IP_CONTROL_POLL_INTERVAL,
                        max=MAX_IP_CONTROL_POLL_INTERVAL,
                    ),
                ),
            }
        )
        return self.async_show_form(
            step_id="adv_opt", data_schema=data_schema, errors=errors
        )


# =========================================================================
# Helper functions
# =========================================================================


def _validate_options(options: dict) -> dict:
    """Validate options format."""
    valid_options = {}
    for opt_key, opt_val in options.items():
        if opt_key in [CONF_SYNC_TURN_OFF, CONF_SYNC_TURN_ON]:
            if not isinstance(opt_val, list):
                continue
        if opt_key in ENUM_OPTIONS:
            valid_options[opt_key] = str(opt_val)
        else:
            valid_options[opt_key] = opt_val
    return valid_options


def _validate_rest_app_list(value: Any) -> dict[str, str] | None:
    """Reject app IDs that cannot be used as REST path components."""
    if not isinstance(value, dict):
        return None
    apps = {}
    seen_ids = set()
    for name, app_id in value.items():
        if not isinstance(name, str) or not isinstance(app_id, str):
            return None
        name, app_id = name.strip(), app_id.strip()
        if (
            not name
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", app_id)
            or name in apps
            or app_id in seen_ids
        ):
            return None
        apps[name] = app_id
        seen_ids.add(app_id)
    return apps


def _validate_tv_list(input_list: dict[str, Any]) -> dict[str, str] | None:
    """Validate TV list from object selector."""
    valid_list = {}
    for name_val, id_val in input_list.items():
        if not id_val:
            continue
        if isinstance(id_val, Number):
            id_val = str(id_val)
        if not isinstance(id_val, str):
            return None
        valid_list[name_val] = id_val
    return valid_list


def _validate_channel_logo_map(value: Any) -> dict[str, str] | None:
    """Validate channel-number to channel-name logo mappings."""
    if not isinstance(value, dict):
        return None

    channel_logo_map = {}
    for channel, name in value.items():
        if not isinstance(channel, str) or not isinstance(name, str):
            return None
        channel = channel.strip()
        name = name.strip()
        if not channel or not name or channel in channel_logo_map:
            return None
        channel_logo_map[channel] = name
    return channel_logo_map


def _dict_to_select(opt_dict: dict) -> SelectSelectorConfig:
    """Convert a dict to a SelectSelectorConfig."""
    return SelectSelectorConfig(
        options=[SelectOptionDict(value=str(k), label=v) for k, v in opt_dict.items()],
        mode=SelectSelectorMode.DROPDOWN,
    )


def _async_get_domains_service(hass: HomeAssistant, service_name: str) -> list[str]:
    """Fetch list of domain that provide a specific service."""
    return [
        domain
        for domain, service in hass.services.async_services().items()
        if service_name in service
    ]


def _async_get_entry_entities(hass: HomeAssistant, entry_id: str) -> list[str]:
    """Get the entities related to current entry."""
    return [
        entry.entity_id
        for entry in (er.async_entries_for_config_entry(er.async_get(hass), entry_id))
    ]
