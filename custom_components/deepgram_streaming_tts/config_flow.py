"""Config flow of Deepgram Streaming TTS."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_API_KEY
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .client import DeepgramAuthError, DeepgramError, async_validate_key
from .const import (
    CONF_HEAD_START,
    CONF_PRICE,
    CONF_PRICE_FLUX,
    CONF_VOICE,
    DEFAULT_SWITCHES,
    DOMAIN,
    NAME,
    OTHER_DOMAINS,
    PANEL_URL,
    get_settings,
)
from .voices import (
    Voices,
    async_first_voice,
    async_get_voices,
    async_load_voices,
    async_refresh_voices,
)

_LOGGER = logging.getLogger(__name__)

KEY_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
HEAD_START_SELECTOR = NumberSelector(
    NumberSelectorConfig(
        min=0,
        max=5,
        step=0.25,
        unit_of_measurement="s",
        mode=NumberSelectorMode.SLIDER,
    )
)
PRICE_SELECTOR = NumberSelector(
    NumberSelectorConfig(
        min=0,
        step="any",
        unit_of_measurement="USD/1000",
        mode=NumberSelectorMode.BOX,
    )
)


def _voice_selector(voices: Voices) -> SelectSelector:
    names = sorted(voices, key=lambda name: (name.rsplit("-", 1)[-1], name))
    return SelectSelector(
        SelectSelectorConfig(
            options=[
                SelectOptionDict(
                    value=name,
                    label=f"{name.rsplit('-', 1)[-1]} · {voices[name]['label']}",
                )
                for name in names
            ],
            mode=SelectSelectorMode.DROPDOWN,
        )
    )


class DeepgramStreamConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the key and the voice."""

    VERSION = 1

    @callback
    def _other_key(self) -> str:
        """Return the key of another Deepgram integration, if there is one."""
        for domain in OTHER_DOMAINS:
            for entry in self.hass.config_entries.async_entries(domain):
                if key := str(entry.data.get(CONF_API_KEY) or "").strip():
                    return key
        return ""

    async def _async_check(self, key: str) -> dict[str, str]:
        """Return the form errors for a key."""
        if not key:
            return {CONF_API_KEY: "key_missing"}
        try:
            await async_validate_key(async_get_clientsession(self.hass), key)
        except DeepgramAuthError:
            return {"base": "invalid_auth"}
        except DeepgramError:
            return {"base": "cannot_connect"}
        except Exception:
            _LOGGER.exception("Unexpected error while checking the Deepgram key")
            return {"base": "unknown"}
        return {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set up with a new key, or with the one already in Home Assistant."""
        if user_input is None and self._other_key():
            return await self.async_step_reuse()
        return await self._async_setup_form("user", user_input)

    async def async_step_reuse(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set up where the key may be left blank."""
        return await self._async_setup_form("reuse", user_input)

    async def _async_setup_form(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            key = user_input.get(CONF_API_KEY, "").strip()
            if not key and step_id == "reuse":
                key = self._other_key()
            errors = await self._async_check(key)
            if not errors:
                return self.async_create_entry(
                    title=NAME,
                    data={CONF_API_KEY: key, CONF_VOICE: user_input[CONF_VOICE]},
                )
        await async_load_voices(self.hass)
        await async_refresh_voices(self.hass)
        key_field = vol.Optional if step_id == "reuse" else vol.Required
        voice = (user_input or {}).get(CONF_VOICE) or async_first_voice(self.hass)
        selector = _voice_selector(async_get_voices(self.hass, voice))
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema(
                {
                    key_field(CONF_API_KEY): KEY_SELECTOR,
                    vol.Required(CONF_VOICE, default=voice): selector,
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Deepgram rejected the key."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new key."""
        return await self._async_key_form(
            "reauth_confirm", self._get_reauth_entry(), user_input
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change a key that works, for instance for one with more permissions."""
        return await self._async_key_form(
            "reconfigure", self._get_reconfigure_entry(), user_input
        )

    async def _async_key_form(
        self, step_id: str, entry: ConfigEntry, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            key = user_input[CONF_API_KEY].strip()
            errors = await self._async_check(key)
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_API_KEY: key}
                )
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema({vol.Required(CONF_API_KEY): KEY_SELECTOR}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowWithReload:
        """Return the options flow."""
        return DeepgramStreamOptionsFlow()


class DeepgramStreamOptionsFlow(OptionsFlowWithReload):
    """Voice, history and prices."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show or save the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        await async_refresh_voices(self.hass)
        now = get_settings(self.config_entry)
        selectors = {
            CONF_VOICE: _voice_selector(async_get_voices(self.hass, now[CONF_VOICE])),
            **dict.fromkeys(DEFAULT_SWITCHES, BooleanSelector()),
            CONF_HEAD_START: HEAD_START_SELECTOR,
            CONF_PRICE: PRICE_SELECTOR,
            CONF_PRICE_FLUX: PRICE_SELECTOR,
        }
        fields = {
            vol.Required(name, default=now[name]): selector
            for name, selector in selectors.items()
        }
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(fields),
            description_placeholders={"page": f"/{PANEL_URL}"},
        )
