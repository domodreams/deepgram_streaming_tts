"""The turns of the last days, their costs, and the recordings if wanted.

Nothing here may slow a command down or make it fail.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
from collections.abc import Coroutine
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import DeepgramAccount
from .client import DeepgramError, Options, Piece, Record, to_wav
from .const import (
    CONF_HISTORY,
    CONF_PRICE_LIVE,
    CONF_PRICE_RECORDED,
    CONF_SAVE_AUDIO,
    DOMAIN,
    get_settings,
)

_LOGGER = logging.getLogger(__name__)

SIGNAL = f"{DOMAIN}_history"
SAVE_DELAY = 10
MAX_TURNS = 200
MAX_MONTHS = 24
MAX_RECORDINGS = 50
MAX_RECORDING_S = 60
COST_DELAYS = (5, 30, 120, 600)  # the cost of a request is not there at once
MAX_COSTS = 50  # looked up again at the start and when asked

TURN_ID = re.compile(r"[0-9a-f]{16}")
NEW_MONTH = {
    "turns": 0,
    "failures": 0,
    "audio_s": 0.0,
    "estimate": 0.0,  # of all the turns
    "billed": 0,  # turns that cost something
    "real_turns": 0,  # of these, how many have the real cost
    "real": 0.0,  # their real cost
    "real_estimate": 0.0,  # their part of the estimate, which it replaces
}


def _store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.history", private=True)


def _folder(hass: HomeAssistant) -> Path:
    return Path(hass.config.path(DOMAIN, "audio"))


def _file(folder: Path, turn_id: str) -> Path:
    if not TURN_ID.fullmatch(turn_id):
        raise ValueError("Not the id of a turn")
    return folder / f"{turn_id}.wav"


def _write(file: Path, audio: bytearray) -> None:
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with open(descriptor, "wb") as output:
        output.write(to_wav(bytes(audio)))


def _sweep(folder: Path, keep: set[str]) -> set[str]:
    """Delete the other recordings and return the ones that are there."""
    left = set()
    for file in folder.glob("*.wav"):
        if file.stem in keep:
            left.add(file.stem)
        else:
            file.unlink(missing_ok=True)
    if not left:
        with suppress(OSError):
            folder.rmdir()
            folder.parent.rmdir()
    return left


async def async_erase(hass: HomeAssistant) -> None:
    """Delete everything from the disk."""
    await _store(hass).async_remove()
    await hass.async_add_executor_job(_sweep, _folder(hass), set())


def _confidence(pieces: list[Piece]) -> float | None:
    """Return the mean over the words, or over the pieces without words."""
    values = [value for piece in pieces for _, value in piece.words] or [
        piece.confidence for piece in pieces if piece.confidence is not None
    ]
    return round(sum(values) / len(values), 4) if values else None


class History:
    """The turns and the monthly totals of the config entry."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, account: DeepgramAccount
    ) -> None:
        """Initialize the history."""
        self._hass = hass
        self._entry = entry
        self.account = account
        settings = get_settings(entry)
        self.enabled: bool = settings[CONF_HISTORY]
        self._save_audio: bool = self.enabled and settings[CONF_SAVE_AUDIO]
        self._price_live: float = settings[CONF_PRICE_LIVE]
        self._price_recorded: float = settings[CONF_PRICE_RECORDED]
        self._store = _store(hass)
        self._folder = _folder(hass)
        self._audio_lock = asyncio.Lock()
        self._cost_tasks: set[asyncio.Task[None]] = set()
        self._closed = False
        self.turns: list[dict[str, Any]] = []  # oldest first
        self.totals: dict[str, dict[str, Any]] = {}

    async def async_load(self) -> None:
        """Read what is saved, or delete it if it is no longer wanted."""
        try:
            if not self.enabled:
                await async_erase(self._hass)
                return
            if data := await self._store.async_load():
                self.turns = [turn for turn in data["turns"] if TURN_ID.fullmatch(turn["id"])]
                self.totals = {
                    month: NEW_MONTH | total for month, total in data["totals"].items()
                }
            await self._async_sweep()
        except Exception as err:  # noqa: BLE001 - transcribing works without it
            _LOGGER.warning("History not read (%s)", type(err).__name__)

    async def async_close(self) -> None:
        """Save, and write nothing more."""
        self._closed = True
        async with self._audio_lock:
            if self.enabled:
                await self._store.async_save(self._data())

    def _data(self) -> dict[str, Any]:
        return {"turns": list(self.turns), "totals": dict(self.totals)}

    @callback
    def _changed(self, turn: dict[str, Any] | None = None) -> None:
        """Save later, and tell the page; without a turn it reads all again."""
        if self._closed:
            return
        self._store.async_delay_save(self._data, SAVE_DELAY)
        self._notify(turn)

    @callback
    def _notify(self, turn: dict[str, Any] | None = None) -> None:
        async_dispatcher_send(
            self._hass, SIGNAL, {"turn": turn, "totals": self.totals} if turn else {}
        )

    @callback
    def async_add(self, record: Record, options: Options) -> None:
        """Keep a turn that has ended, well or not."""
        if not self.enabled or self._closed:
            return
        try:
            self._add(record, options)
        except Exception as err:  # noqa: BLE001 - the command must go on
            _LOGGER.warning("Command not kept in the history (%s)", type(err).__name__)

    @callback
    def _add(self, record: Record, options: Options) -> None:
        started = dt_util.as_local(dt_util.utc_from_timestamp(record.started_at))
        estimate = (
            record.live_s * self._price_live + record.recorded_s * self._price_recorded
        ) / 60
        turn = {
            "id": secrets.token_hex(8),
            "at": record.started_at,
            "month": started.strftime("%Y-%m"),
            **asdict(options),
            "path": record.path,
            "text": record.text,
            "pieces": [asdict(piece) for piece in record.pieces],
            "confidence": _confidence(record.pieces),
            "error": record.error,
            "live_error": record.live_error,
            "connect_ms": record.connect_ms,
            "finish_ms": record.finish_ms,
            "audio_s": record.audio_s,
            "live_s": round(record.live_s, 2),
            "recorded_s": round(record.recorded_s, 2),
            "live_request_id": record.live_request_id,
            "recorded_request_id": record.recorded_request_id,
            "estimate": estimate,
            "usd": None,
            "audio": False,
        }
        self.turns.append(turn)
        del self.turns[:-MAX_TURNS]

        total = self.totals.setdefault(turn["month"], dict(NEW_MONTH))
        total["turns"] += 1
        total["failures"] += record.error is not None
        total["audio_s"] += record.audio_s
        total["estimate"] += estimate
        total["billed"] += estimate > 0
        for month in sorted(self.totals)[:-MAX_MONTHS]:
            del self.totals[month]
        self._changed(turn)

        if self._save_audio and 0 < record.audio_s <= MAX_RECORDING_S:
            # Not a task of the entry: a write must not be left halfway
            self._hass.async_create_task(
                self._async_guard(self._async_save_audio(turn, record.audio))
            )
        if not self.account.costs_denied:
            self._start_cost_task(self._async_follow_cost(turn))

    async def _async_guard(self, work: Coroutine[Any, Any, None]) -> None:
        """Run a side job; its errors are only logged, without their text."""
        try:
            await work
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("History: %s failed (%s)", work.__name__, type(err).__name__)

    # Recordings

    async def _async_save_audio(self, turn: dict[str, Any], audio: bytearray) -> None:
        async with self._audio_lock:
            if self._closed or not self._get(turn["id"]):
                return
            file = _file(self._folder, turn["id"])
            await self._hass.async_add_executor_job(_write, file, audio)
            turn["audio"] = True
        await self._async_sweep()
        self._changed(turn)

    async def _async_sweep(self) -> None:
        """Leave on disk only the recordings of the last turns."""
        async with self._audio_lock:
            keep = {
                turn["id"]
                for turn in self.turns[-MAX_RECORDINGS:]
                if turn["audio"] and self._save_audio
            }
            left = await self._hass.async_add_executor_job(_sweep, self._folder, keep)
            for turn in self.turns:
                turn["audio"] = turn["id"] in left

    async def async_get_audio(self, turn_id: str) -> bytes | None:
        """Return the WAV file of a turn."""
        turn = self._get(turn_id)
        if not turn or not turn["audio"]:
            return None
        file = _file(self._folder, turn["id"])
        try:
            return await self._hass.async_add_executor_job(file.read_bytes)
        except OSError:
            return None

    # Costs

    @callback
    def _start_cost_task(self, work: Coroutine[Any, Any, None]) -> None:
        task = self._entry.async_create_background_task(
            self._hass, self._async_guard(work), f"{DOMAIN} cost"
        )
        self._cost_tasks.add(task)
        task.add_done_callback(self._cost_tasks.discard)

    async def _async_follow_cost(self, turn: dict[str, Any]) -> None:
        """Ask for the real cost of a turn until it is there."""
        for delay in COST_DELAYS:
            await asyncio.sleep(delay)
            if self.account.costs_denied:
                return
            with suppress(DeepgramError):  # the next time, maybe
                if await self._async_read_cost(turn):
                    return

    @callback
    def async_update_costs(self) -> None:
        """Look for the real costs that are still missing."""
        self._start_cost_task(self._async_update_costs())

    async def _async_update_costs(self) -> None:
        missing = [turn for turn in self.turns if turn["usd"] is None]
        with suppress(DeepgramError):
            for turn in reversed(missing[-MAX_COSTS:]):
                await self._async_read_cost(turn)
                if self.account.costs_denied:
                    return

    async def _async_read_cost(self, turn: dict[str, Any]) -> bool:
        """Return whether there is nothing more to ask about a turn."""
        requests = [
            turn[f"{way}_request_id"]
            for way in ("live", "recorded")
            if turn[f"{way}_s"] > 0
        ]
        if not requests or None in requests:
            return True
        usd = 0.0
        for request_id in requests:
            cost = await self.account.async_cost(request_id)
            if cost is None:
                return False
            usd += cost
        if turn["usd"] is None:  # not found by another task in the meantime
            turn["usd"] = usd
            if total := self.totals.get(turn["month"]):
                total["real_turns"] += 1
                total["real"] += usd
                total["real_estimate"] += turn["estimate"]
            self._changed(turn if self._get(turn["id"]) else None)
        return True

    # What the page asks

    def _get(self, turn_id: str) -> dict[str, Any] | None:
        return next((turn for turn in self.turns if turn["id"] == turn_id), None)

    async def async_delete(self, turn_id: str) -> bool:
        """Delete a turn. The totals stay: it has been paid."""
        if not (turn := self._get(turn_id)):
            return False
        self.turns.remove(turn)
        await self._async_sweep()
        await self._store.async_save(self._data())
        self._notify()
        return True

    async def async_clear(self) -> None:
        """Delete the turns, the totals and the recordings."""
        for task in self._cost_tasks:
            task.cancel()
        self.turns.clear()
        self.totals.clear()
        await self._async_sweep()
        await self._store.async_remove()
        self._notify()
