"""The voices of Deepgram.

They come from its public list, read in the background and kept on disk. Without it
there are a few that are built in: speaking never waits for the list.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from . import api
from .client import USER_AGENT, VOICE, voice_language
from .const import BUILT_IN_VOICES, DOMAIN

_LOGGER = logging.getLogger(__name__)

TIMEOUT = aiohttp.ClientTimeout(total=5)
MAX_AGE = 3600
KEY = f"{DOMAIN}_voices"  # in hass.data: when the list was read, and the list
ARCHITECTURES = ("aura-2", "aura")
LANGUAGE = re.compile(r"[a-z]{2,3}(?:-[A-Z]{2}|-[0-9]{3})?")
ACCENT = re.compile(r"[\w ()'-]{1,30}")

type Voices = dict[str, dict[str, Any]]  # canonical name: label and languages


def _store(hass: HomeAssistant) -> Store[Voices]:
    return Store(hass, 1, f"{DOMAIN}.voices")


def _label(voice: str, accent: Any = None) -> str:
    notes = []
    if isinstance(accent, str) and ACCENT.fullmatch(accent):
        notes.append(accent)
    if not voice.startswith("aura-2-"):
        notes.append("Aura 1")
    name = voice.split("-")[-2].capitalize()
    return f"{name} ({', '.join(notes)})" if notes else name


def _parse(data: Any) -> Voices:
    voices = {}
    for item in data["tts"]:
        name = item.get("canonical_name")
        if (
            item.get("architecture") not in ARCHITECTURES
            or not isinstance(name, str)
            or not VOICE.fullmatch(name)
        ):
            continue
        languages = [
            code
            for code in item.get("languages") or ()
            if isinstance(code, str) and LANGUAGE.fullmatch(code)
        ]
        voices[name] = {
            "label": _label(name, (item.get("metadata") or {}).get("accent")),
            "languages": languages or [voice_language(name)],
        }
    return voices


async def async_load_voices(hass: HomeAssistant) -> None:
    """Take the last good list from the disk."""
    if KEY in hass.data:
        return
    voices: Voices = {}
    try:
        for name, voice in (await _store(hass).async_load() or {}).items():
            if VOICE.fullmatch(name):
                languages = [str(code) for code in voice["languages"]]
                voices[name] = {"label": str(voice["label"]), "languages": languages}
    except Exception as err:  # noqa: BLE001 - there are the ones built in
        _LOGGER.warning("List of the voices not read (%s)", type(err).__name__)
    hass.data[KEY] = (None, voices)


async def async_refresh_voices(hass: HomeAssistant) -> None:
    """Read the list of Deepgram, if the one here is not recent."""
    read_at, before = hass.data.get(KEY, (None, {}))
    if read_at is not None and time.monotonic() - read_at < MAX_AGE:
        return
    try:
        async with async_get_clientsession(hass).get(
            f"{api.API_URL}/models",
            headers={"User-Agent": USER_AGENT},
            timeout=TIMEOUT,
        ) as response:
            response.raise_for_status()
            voices = _parse(await response.json(content_type=None))
        if not voices:
            return
        hass.data[KEY] = (time.monotonic(), voices)
        if voices != before:
            await _store(hass).async_save(voices)
    except Exception as err:  # noqa: BLE001 - the list is only a convenience
        _LOGGER.debug("List of the voices not read (%s)", type(err).__name__)


async def async_erase_voices(hass: HomeAssistant) -> None:
    """Delete the list from the disk."""
    hass.data.pop(KEY, None)
    await _store(hass).async_remove()


@callback
def async_get_voices(hass: HomeAssistant, chosen: str | None = None) -> Voices:
    """Return the voices known now, the chosen one always among them.

    The best ones to begin with come first: those built in, then Aura 2.
    """
    voices = dict(hass.data.get(KEY, (None, {}))[1])
    if not voices:
        voices = {
            name: {"label": _label(name), "languages": languages}
            for name, languages in BUILT_IN_VOICES.items()
        }
    if chosen and chosen not in voices:
        voices[chosen] = {
            "label": _label(chosen),
            "languages": [voice_language(chosen)],
        }
    built_in = list(BUILT_IN_VOICES)
    return dict(
        sorted(
            voices.items(),
            key=lambda item: (
                built_in.index(item[0]) if item[0] in built_in else len(built_in),
                not item[0].startswith("aura-2-"),
                item[0],
            ),
        )
    )


@callback
def async_find_voice(hass: HomeAssistant, language: str, chosen: str) -> str:
    """Return the chosen voice if it speaks a language, else the first that does."""
    voices = async_get_voices(hass, chosen)
    if language in voices[chosen]["languages"]:
        return chosen
    base = language.split("-")[0]
    fitting = [name for name in voices if language in voices[name]["languages"]] or [
        name for name in voices if voice_language(name) == base
    ]
    return chosen if chosen in fitting or not fitting else fitting[0]


@callback
def async_first_voice(hass: HomeAssistant) -> str:
    """Return the voice to propose: one of the language of Home Assistant."""
    first = next(iter(async_get_voices(hass)))
    return async_find_voice(hass, hass.config.language, first)
