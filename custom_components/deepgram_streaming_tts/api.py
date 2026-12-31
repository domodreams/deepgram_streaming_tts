"""What Deepgram says about the account and the models.

Nothing here is needed to transcribe. A key made only for transcribing cannot
read these figures: that is normal, not an error.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .client import USER_AGENT, DeepgramError
from .const import CONF_MODEL, DOMAIN, SUPPORTED_LANGUAGES, get_languages, get_settings

_LOGGER = logging.getLogger(__name__)

API_URL = "https://api.deepgram.com/v1"
TIMEOUT = aiohttp.ClientTimeout(total=10)
FIGURES_MAX_AGE = 600

MODELS_TIMEOUT = aiohttp.ClientTimeout(total=5)
MODELS_MAX_AGE = 3600
MODELS_KEY = f"{DOMAIN}_models"
ARCHITECTURES = tuple(SUPPORTED_LANGUAGES)  # what the client is known to work with

PROJECTS = "projects"
REQUESTS = "requests"
BALANCES = "balances"
USAGE = "usage/breakdown"
BILLING = "billing/breakdown"
SCOPES = {
    PROJECTS: "project:read",
    REQUESTS: "usage:read",
    USAGE: "usage:read",
    BALANCES: "billing:read",
    BILLING: "billing:read",
}
SCOPE = re.compile(r"'([a-z_]+:[a-z_]+)'")
SAFE_NAME = re.compile(r"[0-9A-Za-z-]{1,64}")


def _number(value: Any) -> float:
    """Return an amount, or raise TypeError."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError
    if not math.isfinite(value):
        raise TypeError
    return float(value)


class DeepgramAccount:
    """Reads the costs and the figures of the project of a key."""

    def __init__(self, hass: HomeAssistant, api_key: str) -> None:
        """Initialize the account."""
        self._hass = hass
        self._headers = {"Authorization": f"Token {api_key}", "User-Agent": USER_AGENT}
        self._project: str | None = None
        self._denied: dict[str, str] = {}
        self._figures: dict[str, Any] | None = None
        self._figures_time = 0.0
        self._lock = asyncio.Lock()

    @property
    def missing(self) -> list[str]:
        """The permissions found missing so far."""
        return sorted(set(self._denied.values()))

    @property
    def costs_denied(self) -> bool:
        """Whether the key cannot read what a request cost."""
        return PROJECTS in self._denied or REQUESTS in self._denied

    async def _get(
        self, what: str, path: str, params: dict[str, str] | None = None
    ) -> Any:
        """Return an answer; None if not allowed or not there."""
        if what in self._denied:
            return None
        try:
            async with async_get_clientsession(self._hass).get(
                f"{API_URL}/{path}",
                params=params,
                headers=self._headers,
                timeout=TIMEOUT,
            ) as response:
                if response.status == 403:
                    scope = SCOPE.search(await response.text())
                    self._denied[what] = scope[1] if scope else SCOPES[what]
                    return None
                if response.status == 404:
                    return None
                if response.status != 200:
                    raise DeepgramError(f"Deepgram answered HTTP {response.status}")
                return await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise DeepgramError(
                f"Deepgram unreachable ({type(err).__name__})"
            ) from None

    async def _get_of_project(
        self, what: str, path: str, params: dict[str, str] | None = None
    ) -> Any:
        if self._project is None:
            data = await self._get(PROJECTS, "projects")
            try:
                project = data["projects"][0]["project_id"]
                if SAFE_NAME.fullmatch(project):
                    self._project = project
            except (KeyError, IndexError, TypeError):
                pass
        if self._project is None:
            return None
        return await self._get(what, f"projects/{self._project}/{path}", params)

    async def async_cost(self, request_id: str) -> float | None:
        """Return the USD charged for a request; None if not known (yet)."""
        data = await self._get_of_project(REQUESTS, f"requests/{request_id}")
        try:
            # The documentation puts it inside "request", the real answer does not;
            # for a request it does not know, or not yet, Deepgram answers null
            request = data.get("request", data)
            return _number(request["response"]["details"]["usd"])
        except (KeyError, TypeError, AttributeError):
            return None

    async def async_figures(self, refresh: bool = False) -> dict[str, Any]:
        """Return the balance and this month's figures of the whole project."""
        async with self._lock:
            if refresh:
                self._denied.clear()
                self._figures = None
            age = time.monotonic() - self._figures_time
            if self._figures is None or age > FIGURES_MAX_AGE:
                figures = await self._async_read_figures()
                self._figures = None if figures["failed"] else figures
                self._figures_time = time.monotonic()
            else:
                figures = self._figures
        return figures | {"missing": self.missing}

    async def _async_read_figures(self) -> dict[str, Any]:
        today = dt_util.utcnow().date()
        month = {"start": today.replace(day=1).isoformat(), "end": today.isoformat()}
        figures: dict[str, Any] = {
            "balances": None,
            "usd": None,
            "usage": None,
            "failed": False,
        }

        async def read(what: str, params: dict[str, str] | None = None) -> Any:
            try:
                return await self._get_of_project(what, what, params)
            except DeepgramError as err:
                _LOGGER.debug("Account figures not read: %s", err)
                figures["failed"] = True
                return None

        # One before the others, which then know the project
        balances = await read(BALANCES)
        usage, billing = await asyncio.gather(read(USAGE, month), read(BILLING, month))
        try:
            figures["balances"] = [
                {"amount": _number(item["amount"]), "units": str(item.get("units", ""))}
                for item in balances["balances"]
            ]
        except (KeyError, TypeError, AttributeError):
            pass
        try:
            figures["usd"] = sum(_number(item["dollars"]) for item in billing["results"])
        except (KeyError, TypeError):
            pass
        try:
            figures["usage"] = {
                name: sum(_number(item.get(name, 0)) for item in usage["results"])
                for name in ("hours", "requests", "tts_characters")
            }
        except (KeyError, TypeError, AttributeError):
            pass
        return figures


def _parse_models(data: Any) -> dict[str, list[str]]:
    """Return the languages of the models that do both live audio and recordings.

    Each model is in the list more than once: by version, and separately for
    live audio (streaming) and for recordings (batch).
    """
    found: dict[str, dict[str, set[str]]] = {}
    for item in data["stt"]:
        name = item.get("canonical_name")
        if (
            item.get("architecture") not in ARCHITECTURES
            or not isinstance(name, str)
            or not SAFE_NAME.fullmatch(name)
            or name.endswith("-general")  # the same as nova-3 and nova-2
        ):
            continue
        codes = {str(code).split("-")[0] for code in item.get("languages") or ()}
        for way in ("streaming", "batch"):
            if item.get(way):
                found.setdefault(name, {}).setdefault(way, set()).update(codes)
    models = {
        name: sorted(ways.get("streaming", set()) & ways.get("batch", set()) - {"multi"})
        for name, ways in sorted(found.items())
    }
    return {name: languages for name, languages in models.items() if languages}


async def async_get_models(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, list[str]]:
    """Return the models to choose from, with their languages.

    Without an answer from Deepgram: the fixed ones and the one in use.
    """
    read_at, listed = hass.data.get(MODELS_KEY, (0.0, {}))
    if not listed or time.monotonic() - read_at > MODELS_MAX_AGE:
        try:
            async with async_get_clientsession(hass).get(
                f"{API_URL}/models",
                headers={"User-Agent": USER_AGENT},
                timeout=MODELS_TIMEOUT,
            ) as response:
                response.raise_for_status()
                listed = _parse_models(await response.json(content_type=None))
            hass.data[MODELS_KEY] = (time.monotonic(), listed)
        except Exception as err:  # noqa: BLE001 - the list is only a convenience
            _LOGGER.debug("List of the models not read (%s)", type(err).__name__)
    settings = get_settings(entry)
    models = {name: list(codes) for name, codes in SUPPORTED_LANGUAGES.items()}
    for name, codes in listed.items():
        models.setdefault(name, codes)
    models.setdefault(settings[CONF_MODEL], get_languages(settings))
    return models
