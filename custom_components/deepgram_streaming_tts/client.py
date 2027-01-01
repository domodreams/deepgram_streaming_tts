"""Speak a text with Deepgram while it arrives. Nothing here needs Home Assistant.

Each sentence is a request of its own, so the first one is heard while the others
are still being made. The Aura voices often stop in the middle of the last word when
a sentence ends with a number. The audio tells: a whole sentence fades out, a cut one
is still loud. Such a sentence is kept until it is complete, and asked again if cut.
The Flux voices do not stop early, but their audio comes at little more than the speed
of speech, and now and then at half of it: some is put aside before the first word.
"""

from __future__ import annotations

import asyncio
import logging
import re
import struct
import sys
import time
from array import array
from collections.abc import AsyncGenerator, AsyncIterable
from contextlib import aclosing
from dataclasses import dataclass, field

import aiohttp

from .text import ABRUPT, prepare, split

_LOGGER = logging.getLogger(__name__)

SPEAK_URL = "https://api.deepgram.com/{version}/speak"  # v1 for Aura, v2 for Flux
SPEAK_URL_EU = SPEAK_URL.replace("api.", "api.eu.", 1)  # Deepgram's servers in Europe
AUTH_URL = "https://api.deepgram.com/v1/auth/token"
USER_AGENT = "deepgram-streaming-tts"
KEY_TIMEOUT = aiohttp.ClientTimeout(total=10)
SPEAK_TIMEOUT = aiohttp.ClientTimeout(total=120, sock_connect=5, sock_read=10)

SAMPLE_RATE = 24000
BYTES_PER_SECOND = SAMPLE_RATE * 2
TAIL = BYTES_PER_SECOND // 10  # the last 100 ms, where a cut shows
FADE = SAMPLE_RATE // 100  # samples, 10 ms
LOUD = 400  # whole sentences end far below

MAX_HOLD_S = 5  # the longest wait for a head start, from the first audio
CHARACTERS_PER_SECOND = 15  # of speech, more or less, in every voice tried

LOOK_AHEAD = 2  # sentences asked for while another is passed on
MAX_ATTEMPTS = 4
MAX_REPEAT_S = 6  # no new attempt after this time
RETRY_DELAY = 0.2

VOICE = re.compile(r"(?:aura(?:-2)?|flux)-[a-z0-9]{1,40}-[a-z]{2,3}")
REQUEST_ID = re.compile(r"[0-9A-Za-z-]{1,64}")


class DeepgramError(Exception):
    """The request failed."""

    temporary = False  # whether another try may help


class DeepgramAuthError(DeepgramError):
    """Deepgram rejected the API key."""


class DeepgramTemporaryError(DeepgramError):
    """The request failed, but may work if repeated."""

    temporary = True


@dataclass
class Record:
    """What happened while a text was spoken."""

    keep_audio: bool = False
    started_at: float = field(default_factory=time.time)
    text: str = ""
    sentences: int = 0
    lost: int = 0  # sentences missing, or left halfway by an error
    repeats: int = 0  # times a sentence was asked again because cut
    cuts: int = 0  # sentences whose end is still cut
    characters: int = 0  # sent, repeats included
    request_ids: list[str | None] = field(default_factory=list)
    first_ms: int | None = None  # from the first request to the first audio
    total_ms: int | None = None
    audio_s: float = 0.0
    audio: bytearray = field(default_factory=bytearray)
    error: str | None = None


@dataclass
class _Sentence:
    text: str
    risky: bool
    audio: asyncio.Queue[bytes | None] = field(default_factory=asyncio.Queue)
    error: DeepgramError | None = None
    size: int = 0  # bytes that have arrived
    first_at: float = 0.0

    def add(self, audio: bytes) -> None:
        """Queue audio that has arrived."""
        self.first_at = self.first_at or time.monotonic()
        self.size += len(audio)
        self.audio.put_nowait(audio)

    def lacks(self) -> float:
        """Return the seconds to have in hand so that the rest arrives in time."""
        arrived = self.size / BYTES_PER_SECOND
        rest = len(self.text) / CHARACTERS_PER_SECOND - arrived
        elapsed = time.monotonic() - self.first_at
        return max(0.0, rest * (elapsed / arrived - 1)) if arrived else 0.0


def wav_header(size: int | None = None) -> bytes:
    """Return the header of a WAV file; without a size, of one still being made."""
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        0xFFFFFFFF if size is None else size + 36,
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        SAMPLE_RATE,
        BYTES_PER_SECOND,
        2,
        16,
        b"data",
        0xFFFFFFFF if size is None else size,
    )


def _samples(audio: bytes | bytearray) -> array[int]:
    samples = array("h", bytes(audio))
    if sys.byteorder == "big":
        samples.byteswap()
    return samples


def loudness_at_end(audio: bytes | bytearray) -> int:
    """Return the loudest sample of the last 100 ms."""
    tail = _samples(audio[-TAIL:])
    return max(max(tail), -min(tail)) if tail else 0


def fade_out(audio: bytearray) -> None:
    """Soften the last 10 ms, so that a cut does not click."""
    tail = _samples(audio[-FADE * 2 :])
    for index, sample in enumerate(tail):
        tail[index] = int(sample * (len(tail) - 1 - index) / len(tail))
    if sys.byteorder == "big":
        tail.byteswap()
    audio[len(audio) - len(tail) * 2 :] = tail.tobytes()


def voice_language(voice: str) -> str:
    """Return the language a voice speaks."""
    return voice.rsplit("-", 1)[-1]


def is_flux(voice: str) -> bool:
    """Return whether a voice is of Flux, the models after Aura."""
    return voice.startswith("flux-")


def _headers(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Token {api_key}", "User-Agent": USER_AGENT}


def _check_status(status: int) -> None:
    if status in (401, 403):
        raise DeepgramAuthError("Deepgram rejected the API key")
    if status >= 500 or status == 429:
        raise DeepgramTemporaryError(f"Deepgram answered HTTP {status}")
    if status >= 400:
        raise DeepgramError(f"Deepgram answered HTTP {status}")


def _ms_since(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


async def async_validate_key(
    session: aiohttp.ClientSession, api_key: str, *, url: str = AUTH_URL
) -> None:
    """Raise unless Deepgram accepts the key."""
    try:
        async with session.get(
            url, headers=_headers(api_key), timeout=KEY_TIMEOUT
        ) as response:
            _check_status(response.status)
    except (aiohttp.ClientError, TimeoutError) as err:
        raise DeepgramError(f"Deepgram unreachable ({type(err).__name__})") from None


class DeepgramClient:
    """Speaks texts with one key; holds no state between them."""

    def __init__(
        self, session: aiohttp.ClientSession, api_key: str, *, url: str = SPEAK_URL
    ) -> None:
        """Initialize the client."""
        self._session = session
        self._headers = _headers(api_key)
        self._url = url

    async def speak(
        self,
        stream: AsyncIterable[str],
        voice: str,
        record: Record | None = None,
        head_start: float = 0.0,
    ) -> AsyncGenerator[bytes]:
        """Yield the audio of a text, 16-bit mono samples, in order.

        With a head start, the first audio is passed on only when there are that many
        seconds of it, or more if it is arriving too slowly to be heard without stops.

        A sentence that fails is left out; the error is raised only if nothing
        could be spoken, or if the key is wrong. No audio at all and no error:
        there was nothing to say.
        """
        record = record or Record()
        sentences: asyncio.Queue[_Sentence | None] = asyncio.Queue()
        places = asyncio.Semaphore(1 + LOOK_AHEAD)
        tasks: list[asyncio.Task[None]] = []
        started = 0.0
        size = 0
        held = bytearray()  # the head start, until it is enough
        held_since = 0.0

        async def listen() -> AsyncGenerator[str]:
            async for piece in stream:
                record.text += piece
                yield piece

        async def plan() -> None:
            nonlocal started
            language = voice_language(voice)
            flux = is_flux(voice)
            try:
                async for sentence in split(listen(), language):
                    for text, risky in prepare(sentence, language, flux):
                        await places.acquire()
                        started = started or time.monotonic()
                        record.sentences += 1
                        item = _Sentence(text, risky)
                        tasks.append(
                            asyncio.create_task(self._fetch(item, voice, record))
                        )
                        sentences.put_nowait(item)
            finally:
                sentences.put_nowait(None)

        def ready(item: _Sentence, complete: bool) -> bool:
            """Tell if what is held can be passed on."""
            nonlocal head_start
            if head_start:
                seconds = len(held) / BYTES_PER_SECOND
                waited = time.monotonic() - held_since if held else 0.0
                if complete:
                    # The next sentence is part of the wait, a text not written yet is not
                    enough = sentences.empty()
                else:
                    enough = seconds >= max(head_start, item.lacks())
                if not held or not (enough or waited >= MAX_HOLD_S):
                    return False
                head_start = 0.0
            return True

        def pass_on() -> bytes:
            """Empty what is held, and write it down as heard."""
            nonlocal size
            audio = bytes(held)
            held.clear()
            if record.first_ms is None:
                record.first_ms = _ms_since(started)
            size += len(audio)
            record.audio_s = round(size / BYTES_PER_SECOND, 2)
            if record.keep_audio:
                record.audio += audio
            return audio

        planner = asyncio.create_task(plan())
        error: DeepgramError | None = None
        try:
            while item := await sentences.get():
                audio: bytes | None = b""
                while audio is not None:
                    left = held_since + MAX_HOLD_S - time.monotonic() if held else None
                    try:
                        audio = await asyncio.wait_for(item.audio.get(), left)
                    except TimeoutError:
                        audio = b""
                    if audio and not held:
                        held_since = time.monotonic()
                    held += audio or b""
                    if ready(item, audio is None) and held:
                        yield pass_on()
                places.release()
                if item.error:
                    error = item.error
                    record.lost += 1
                    record.error = str(error)
                    if isinstance(error, DeepgramAuthError):
                        break
            if held:
                yield pass_on()
            if item is None:
                await planner  # an error of whoever writes the text
            if error and (not size or isinstance(error, DeepgramAuthError)):
                raise error
        finally:
            planner.cancel()
            for task in tasks:
                task.cancel()
            await asyncio.gather(planner, *tasks, return_exceptions=True)
            if started:
                record.total_ms = _ms_since(started)
            _LOGGER.debug(
                "Spoken: %s characters, %s sentences, %s s of audio, first after "
                "%s ms, all in %s ms, repeats %s, cuts %s, lost %s",
                record.characters,
                record.sentences,
                record.audio_s,
                record.first_ms,
                record.total_ms,
                record.repeats,
                record.cuts,
                record.lost,
            )

    async def _fetch(self, item: _Sentence, voice: str, record: Record) -> None:
        """Put the audio of a sentence in its queue, then None."""
        try:
            await self._ask(item, voice, record)
        except DeepgramError as err:
            item.error = err
        except Exception as err:  # noqa: BLE001 - whoever waits must be told
            item.error = DeepgramError(f"Unexpected error ({type(err).__name__})")
        finally:
            item.audio.put_nowait(None)

    async def _ask(self, item: _Sentence, voice: str, record: Record) -> None:
        """Ask for a sentence, and again if it is cut or the request fails."""
        started = time.monotonic()
        best: bytearray | None = None  # the least cut of the whole attempts
        loudness = 0
        attempts = 0
        retried = False
        while True:
            held = bytearray()  # not passed on yet
            passed_on = False
            error: DeepgramError | None = None
            try:
                request = self._request(item.text, voice, record)
                async with aclosing(request) as chunks:
                    async for chunk in chunks:
                        held += chunk
                        ready = (len(held) - TAIL) // 2 * 2
                        if not item.risky and ready > 0:
                            item.add(bytes(held[:ready]))
                            del held[:ready]
                            passed_on = True
                if not held:
                    raise DeepgramTemporaryError("Deepgram sent no audio")
            except DeepgramError as err:
                error = err
            del held[len(held) // 2 * 2 :]
            if error:
                if best is None and error.temporary and not passed_on and not retried:
                    retried = True
                    await asyncio.sleep(RETRY_DELAY)
                    continue
                break
            attempts += 1
            loud = loudness_at_end(held)
            if best is None or loud < loudness:
                best, loudness = held, loud
            if (
                not item.risky
                or loudness <= LOUD
                or attempts == MAX_ATTEMPTS
                or time.monotonic() - started > MAX_REPEAT_S
            ):
                break
            record.repeats += 1
        abrupt = is_flux(voice) or voice_language(voice) in ABRUPT
        if best is not None and loudness > LOUD and not abrupt:
            record.cuts += 1
        audio = held if best is None else best
        if best is None or loudness > LOUD:
            fade_out(audio)
        if audio:
            item.add(bytes(audio))
        if best is None and error:
            raise error

    async def _request(
        self, text: str, voice: str, record: Record
    ) -> AsyncGenerator[bytes]:
        """Yield the audio of one request as it arrives."""
        params = {
            "model": voice,
            "encoding": "linear16",
            "container": "none",
            "sample_rate": str(SAMPLE_RATE),
        }
        try:
            async with self._session.post(
                self._url.format(version="v2" if is_flux(voice) else "v1"),
                params=params,
                json={"text": text},
                headers=self._headers,
                timeout=SPEAK_TIMEOUT,
            ) as response:
                _check_status(response.status)
                request_id = response.headers.get("dg-request-id", "")
                record.request_ids.append(
                    request_id if REQUEST_ID.fullmatch(request_id) else None
                )
                record.characters += len(text)
                async for chunk in response.content.iter_any():
                    yield chunk
        except (aiohttp.ClientError, TimeoutError) as err:
            raise DeepgramTemporaryError(
                f"Deepgram unreachable ({type(err).__name__})"
            ) from None
