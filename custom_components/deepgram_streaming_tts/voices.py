"""The voices of Deepgram.

They come from its public lists, one for Aura and one for Flux, read in the background
and kept on disk. Without them there are a few that are built in: speaking never waits
for a list.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from . import api
from .client import USER_AGENT, VOICE, is_flux, voice_language
from .const import BUILT_IN_VOICES, DOMAIN

_LOGGER = logging.getLogger(__name__)

TIMEOUT = aiohttp.ClientTimeout(total=5)
MAX_AGE = 3600
KEY = f"{DOMAIN}_voices"  # in hass.data: when the lists were read, and the voices
ARCHITECTURES = {"v1": ("aura-2", "aura"), "v2": ("flux-tts",)}  # of each list
LANGUAGE = re.compile(r"[a-z]{2,3}(?:-[A-Z]{2}|-[0-9]{3})?")
ACCENT = re.compile(r"[\w ()'-]{1,30}")

type Voices = dict[str, dict[str, Any]]  # canonical name: label and languages


def _store(hass: HomeAssistant) -> Store[Voices]:
    return Store(hass, 1, f"{DOMAIN}.voices")


def _label(voice: str, accent: Any = None) -> str:
    notes = []
    if isinstance(accent, str) and ACCENT.fullmatch(accent):
        notes.append(accent)
    if is_flux(voice):
        notes.append("Flux")
    elif not voice.startswith("aura-2-"):
        notes.append("Aura 1")
    name = voice.split("-")[-2].capitalize()
    return f"{name} ({', '.join(notes)})" if notes else name


def _parse(data: Any, architectures: tuple[str, ...]) -> Voices:
    voices = {}
    for item in data["tts"]:
        name = item.get("canonical_name")
        if (
            item.get("architecture") not in architectures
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


async def _async_read(hass: HomeAssistant, version: str) -> Voices:
    """Return the voices of a list; none if it cannot be read."""
    url = f"{api.API_URL.removesuffix('v1')}{version}/models"
    try:
        async with async_get_clientsession(hass).get(
            url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT
        ) as response:
            response.raise_for_status()
            return _parse(
                await response.json(content_type=None), ARCHITECTURES[version]
            )
    except Exception as err:  # noqa: BLE001 - the list is only a convenience
        _LOGGER.debug("List of the voices not read (%s)", type(err).__name__)
        return {}


async def async_refresh_voices(hass: HomeAssistant) -> None:
    """Read the lists of Deepgram, if those here are not recent."""
    read_at, before = hass.data.get(KEY, (None, {}))
    if read_at is not None and time.monotonic() - read_at < MAX_AGE:
        return
    aura, flux = await asyncio.gather(
        *(_async_read(hass, version) for version in ARCHITECTURES)
    )
    if not aura and not flux:
        return
    # In place of a list that was not read, its voices of before; the next time it is
    # asked for again
    voices = {
        **(aura or {name: before[name] for name in before if not is_flux(name)}),
        **(flux or {name: before[name] for name in before if is_flux(name)}),
    }
    hass.data[KEY] = (time.monotonic() if aura and flux else None, voices)
    if voices != before:
        try:
            await _store(hass).async_save(voices)
        except Exception as err:  # noqa: BLE001 - they are read again at the next start
            _LOGGER.warning("List of the voices not saved (%s)", type(err).__name__)


async def async_erase_voices(hass: HomeAssistant) -> None:
    """Delete the list from the disk."""
    hass.data.pop(KEY, None)
    await _store(hass).async_remove()


@callback
def async_get_voices(hass: HomeAssistant, chosen: str | None = None) -> Voices:
    """Return the voices known now, the chosen one always among them.

    The best ones to begin with come first: those built in, then Aura 2, then Flux.
    """
    voices = dict(hass.data.get(KEY, (None, {}))[1])
    if all(is_flux(name) for name in voices):  # the list of Aura was never read
        built_in = {
            name: {"label": _label(name), "languages": languages}
            for name, languages in BUILT_IN_VOICES.items()
        }
        voices = built_in | voices
    if chosen and chosen not in voices:
        voices[chosen] = {
            "label": _label(chosen),
            "languages": [voice_language(chosen)],
        }
    first = list(BUILT_IN_VOICES)
    return dict(
        sorted(
            voices.items(),
            key=lambda item: (
                first.index(item[0]) if item[0] in first else len(first),
                not item[0].startswith("aura-2-"),
                not is_flux(item[0]),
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
