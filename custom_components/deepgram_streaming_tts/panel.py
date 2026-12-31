"""The page with the history, and the commands it uses. Administrators only."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components import frontend, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.loader import async_get_integration

from .api import async_get_models
from .const import (
    CONF_HISTORY,
    CONF_LANGUAGES,
    CONF_MODEL,
    CONF_SAVE_AUDIO,
    CONF_SIDEBAR,
    DOMAIN,
    PANEL_URL,
    get_settings,
    model_options,
)
from .history import SIGNAL, TURN_ID, History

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
        ws_models,
        ws_set_model,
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
        sidebar_title="Deepgram" if get_settings(entry)[CONF_SIDEBAR] else None,
        sidebar_icon="mdi:waveform",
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
        names = (CONF_MODEL, CONF_HISTORY, CONF_SAVE_AUDIO)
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
    """Return the recording of a turn."""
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


@callback
def _pipelines(hass: HomeAssistant, entry: ConfigEntry) -> list[tuple[str, str]]:
    """Return name and language of the assistants that use our entity."""
    if "assist_pipeline" not in hass.config.components:
        return []
    from homeassistant.components.assist_pipeline import async_get_pipelines

    entity_id = er.async_get(hass).async_get_entity_id(
        "stt", DOMAIN, f"{entry.entry_id}_stt"
    )
    return [
        (pipeline.name, pipeline.stt_language or pipeline.language)
        for pipeline in async_get_pipelines(hass)
        if entity_id and pipeline.stt_engine == entity_id
    ]


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/models"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_models(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the models and, for each, the assistants whose language it lacks."""
    entry, _ = _find(hass, connection, msg)
    if not entry:
        return
    models = await async_get_models(hass, entry)
    pipelines = _pipelines(hass, entry)
    connection.send_result(
        msg["id"],
        [
            {
                "model": model,
                "lost": [name for name, language in pipelines if language not in languages],
            }
            for model, languages in models.items()
        ],
    )


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/set_model", vol.Required("model"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_set_model(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Change the model, from the next command on."""
    entry, _ = _find(hass, connection, msg)
    if not entry:
        return
    models = await async_get_models(hass, entry)
    if msg["model"] not in models:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown model")
        return
    options = {name: entry.options[name] for name in entry.options if name != CONF_LANGUAGES}
    hass.config_entries.async_update_entry(
        entry, options=options | model_options(msg["model"], models)
    )
    connection.send_result(msg["id"])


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
