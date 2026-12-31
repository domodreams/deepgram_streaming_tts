"""The page with the history, and the commands it uses. Administrators only."""

from __future__ import annotations

import base64
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components import frontend, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.loader import async_get_integration

from .client import Record, voice_language, wav_header
from .const import (
    CONF_HISTORY,
    CONF_SAVE_AUDIO,
    CONF_SIDEBAR,
    CONF_VOICE,
    DOMAIN,
    PANEL_URL,
    SAMPLES,
    get_settings,
)
from .history import SIGNAL, TURN_ID, History
from .tts import async_speak
from .voices import async_get_voices, async_refresh_voices

PANEL_ELEMENT = "deepgram-streaming-tts-panel"
SCRIPT_URL = f"/{DOMAIN}/panel.js"
SCRIPT = Path(__file__).with_name("panel.js")

TURN_ID_SCHEMA = vol.All(str, vol.Match(rf"^{TURN_ID.pattern}\Z"))


async def async_setup_page(hass: HomeAssistant) -> None:
    """Do what lasts until Home Assistant stops."""
    await hass.http.async_register_static_paths(
        [StaticPathConfig(SCRIPT_URL, str(SCRIPT), cache_headers=True)]
    )
    for command in (
        ws_list,
        ws_subscribe,
        ws_audio,
        ws_clear,
        ws_delete,
        ws_voices,
        ws_set_voice,
        ws_try,
        ws_account,
    ):
        websocket_api.async_register_command(hass, command)


async def async_add_panel(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Add the page; without a title it is not in the sidebar."""
    version = (await async_get_integration(hass, DOMAIN)).version
    changed = int((await hass.async_add_executor_job(SCRIPT.stat)).st_mtime)
    # No config_panel_domain: it would take the place of the options
    frontend.async_register_built_in_panel(
        hass,
        component_name="custom",
        sidebar_title="Deepgram TTS" if get_settings(entry)[CONF_SIDEBAR] else None,
        sidebar_icon="mdi:account-voice",
        frontend_url_path=PANEL_URL,
        config={
            "_panel_custom": {
                "name": PANEL_ELEMENT,
                "module_url": f"{SCRIPT_URL}?v={version}-{changed}",
                "embed_iframe": False,
                "trust_external": False,
            }
        },
        require_admin=True,
        update=True,  # it is still there after a reload
    )


@callback
def async_remove_panel(hass: HomeAssistant) -> None:
    """Remove the page."""
    frontend.async_remove_panel(hass, PANEL_URL, warn_if_unknown=False)


@callback
def _find(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> tuple[ConfigEntry, History] | tuple[None, None]:
    """Return the entry and its history, or answer that there is none."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if history := getattr(entry, "runtime_data", None):
            return entry, history
    connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Not loaded")
    return None, None


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/list"})
@websocket_api.require_admin
@callback
def ws_list(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the turns, oldest first, the totals and the settings."""
    entry, history = _find(hass, connection, msg)
    if entry:
        settings = get_settings(entry)
        names = (CONF_VOICE, CONF_HISTORY, CONF_SAVE_AUDIO)
        connection.send_result(
            msg["id"],
            {
                "entry_id": entry.entry_id,
                "turns": history.turns,
                "totals": history.totals,
                "settings": {name: settings[name] for name in names},
            },
        )


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@websocket_api.require_admin
@callback
def ws_subscribe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send the new and the changed turns; an empty event means: read all again."""

    @callback
    def forward(event: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], event))

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL, forward)
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/audio", vol.Required("turn_id"): TURN_ID_SCHEMA}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_audio(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the saved audio of a turn."""
    entry, history = _find(hass, connection, msg)
    if not entry:
        return
    if (audio := await history.async_get_audio(msg["turn_id"])) is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "No recording")
        return
    connection.send_result(msg["id"], {"wav": base64.b64encode(audio).decode()})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/clear"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_clear(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete the whole history."""
    entry, history = _find(hass, connection, msg)
    if entry:
        await history.async_clear()
        connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/delete", vol.Required("turn_id"): TURN_ID_SCHEMA}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_delete(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete a turn."""
    entry, history = _find(hass, connection, msg)
    if not entry:
        return
    if await history.async_delete(msg["turn_id"]):
        connection.send_result(msg["id"])
    else:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "No such turn")


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/voices"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_voices(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the voices to choose from."""
    entry, _ = _find(hass, connection, msg)
    if not entry:
        return
    await async_refresh_voices(hass)
    voices = async_get_voices(hass, get_settings(entry)[CONF_VOICE])
    connection.send_result(
        msg["id"],
        [
            {
                "voice": name,
                "label": voice["label"],
                "language": voice_language(name),
            }
            for name, voice in voices.items()
        ],
    )


@callback
def _find_voice(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> tuple[ConfigEntry, str] | tuple[None, None]:
    """Return the entry and the voice asked for, or answer what is missing."""
    entry, _ = _find(hass, connection, msg)
    if not entry:
        return None, None
    if msg["voice"] not in async_get_voices(hass, get_settings(entry)[CONF_VOICE]):
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown voice")
        return None, None
    return entry, msg["voice"]


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/set_voice", vol.Required("voice"): str}
)
@websocket_api.require_admin
@callback
def ws_set_voice(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Change the default voice, from the next text on."""
    entry, voice = _find_voice(hass, connection, msg)
    if entry:
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_VOICE: voice}
        )
        connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/try", vol.Required("voice"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_try(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Speak a short sentence with a voice. It costs like any other text."""
    entry, voice = _find_voice(hass, connection, msg)
    if not entry:
        return

    async def sample() -> AsyncGenerator[str]:
        yield SAMPLES.get(voice_language(voice), SAMPLES["en"])

    speech = async_speak(hass, entry, sample(), voice, Record())
    try:
        audio = b"".join([chunk async for chunk in speech])
    except HomeAssistantError as err:
        connection.send_error(msg["id"], websocket_api.ERR_HOME_ASSISTANT_ERROR, str(err))
        return
    wav = wav_header(len(audio)) + audio
    connection.send_result(msg["id"], {"wav": base64.b64encode(wav).decode()})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/account",
        vol.Optional("refresh", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_account(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the figures of the whole Deepgram project."""
    entry, history = _find(hass, connection, msg)
    if not entry:
        return
    figures = await history.account.async_figures(msg["refresh"])
    if msg["refresh"]:
        history.async_update_costs()
    connection.send_result(msg["id"], figures)
