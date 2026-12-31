"""Deepgram live transcription, without Home Assistant.

One turn: the audio is read and sent while the person speaks, and the text is
ready shortly after the last word. A copy of the audio is kept, so that when
the live connection fails the same command is sent again as a recording.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import re
import time
import wave
from collections.abc import AsyncGenerator, AsyncIterable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

LIVE_URL = "wss://api.deepgram.com/v1/listen"
RECORDED_URL = "https://api.deepgram.com/v1/listen"
AUTH_URL = "https://api.deepgram.com/v1/auth/token"
USER_AGENT = "deepgram_streaming_tts/0.2.1"

SAMPLE_RATE = 16000
BYTES_PER_SECOND = SAMPLE_RATE * 2
MESSAGE_BYTES = BYTES_PER_SECOND // 20  # 50 ms
MAX_AUDIO_BYTES = 20 * 1024 * 1024
ENDPOINTING_MS = 300

CONNECT_TIMEOUT = 5.0
SEND_TIMEOUT = 5.0
FINISH_TIMEOUT = 5.0
KEEPALIVE_INTERVAL = 4.0  # Deepgram hangs up after about 12 s without messages
# The text is already here when we hang up: do not make the person wait for it.
CLOSE_TIMEOUT = 0.25
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30, connect=10)

REQUEST_ID = re.compile(r"[0-9A-Za-z-]{1,64}")

STREAMING = "streaming"
FALLBACK = "fallback"


class DeepgramError(Exception):
    """Deepgram could not be reached, or did not answer as it should."""


class DeepgramAuthError(DeepgramError):
    """Deepgram rejected the API key."""


@dataclass(frozen=True)
class Options:
    """What we ask of the transcription."""

    model: str
    language: str
    smart_format: bool = False
    punctuate: bool = False
    numerals: bool = True

    def params(self) -> dict[str, str]:
        """Return the query parameters shared by both endpoints."""
        return {
            "model": self.model,
            "language": self.language,
            "smart_format": str(self.smart_format).lower(),
            "punctuate": str(self.punctuate).lower(),
            "numerals": str(self.numerals).lower(),
        }


@dataclass
class Piece:
    """A piece of text; ``final`` is false if Deepgram never confirmed it."""

    text: str
    confidence: float | None = None
    words: list[tuple[str, float]] = field(default_factory=list)
    final: bool = True


@dataclass
class Record:
    """The facts of a turn. Filled in as it goes, so a failed turn has them too."""

    started_at: float = field(default_factory=time.time)
    path: str = STREAMING
    audio: bytearray = field(default_factory=bytearray, repr=False)
    connect_ms: int | None = None
    finish_ms: int | None = None
    """From the end of the audio to the text, or to the failure."""
    text: str = ""
    pieces: list[Piece] = field(default_factory=list)
    error: str | None = None
    live_error: str | None = None
    """Why the recording was sent."""
    live_request_id: str | None = None
    recorded_request_id: str | None = None
    # Both can be billed for the same command
    live_s: float = 0
    recorded_s: float = 0

    @property
    def audio_s(self) -> float:
        """Length of the audio."""
        return round(len(self.audio) / BYTES_PER_SECOND, 2)


@dataclass(frozen=True)
class Transcript:
    """The final text of a turn and how long it took."""

    text: str
    path: str
    audio_s: float
    connect_ms: int | None
    finish_ms: int
    """From the end of the audio to the text."""
    record: Record


@dataclass
class _Turn:
    """What the tasks of one turn share."""

    options: Options
    record: Record
    started: float = field(default_factory=time.monotonic)
    more_audio: asyncio.Event = field(default_factory=asyncio.Event)
    ended: float | None = None
    close_sent: bool = False
    interim: Piece | None = None
    progress: asyncio.Queue[str | None] = field(default_factory=asyncio.Queue)

    @property
    def audio(self) -> bytearray:
        """The copy of the audio."""
        return self.record.audio

    @property
    def pieces(self) -> list[Piece]:
        """Every final piece, then the piece still open, if any."""
        return [*self.record.pieces, *([self.interim] if self.interim else [])]

    @property
    def text(self) -> str:
        """The text of the pieces."""
        return " ".join(piece.text for piece in self.pieces)

    def add_result(self, message: dict[str, Any]) -> None:
        """Take in a Results message."""
        try:
            piece = _piece(message["channel"]["alternatives"][0])
        except (KeyError, IndexError, TypeError, AttributeError):
            return
        before = self.text
        piece.final = bool(message.get("is_final"))
        if piece.final:
            # An empty final also replaces the interim text it closes
            self.interim = None
            if piece.text:
                self.record.pieces.append(piece)
        else:
            self.interim = piece if piece.text else None
        if self.text and self.text != before:
            self.progress.put_nowait(self.text)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _piece(alternative: dict[str, Any]) -> Piece:
    """Read an alternative; only its text has to be there."""
    piece = Piece(
        alternative["transcript"].strip(), _number(alternative.get("confidence"))
    )
    words = alternative.get("words")
    for word in words if isinstance(words, list) else ():
        if isinstance(word, dict) and isinstance(word.get("word"), str):
            confidence = _number(word.get("confidence"))
            if confidence is not None:
                piece.words.append((word["word"], confidence))
    return piece


def _request_id(source: Any, key: str = "request_id") -> str | None:
    """Return the id in a Metadata object or in the headers of an answer."""
    value = source.get(key) if isinstance(source, Mapping) else None
    return value if isinstance(value, str) and REQUEST_ID.fullmatch(value) else None


def _safe_text(err: Exception) -> str:
    """Name an error; the text of aiohttp errors can carry the request headers."""
    return (str(err) if isinstance(err, DeepgramError) else "") or type(err).__name__


def _headers(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Token {api_key}", "User-Agent": USER_AGENT}


def _check_status(status: int) -> None:
    if status in (401, 403):
        raise DeepgramAuthError("Deepgram rejected the API key")
    if status >= 400:
        raise DeepgramError(f"Deepgram answered HTTP {status}")


def to_wav(audio: bytes) -> bytes:
    """Return the audio as a WAV file, adding the header to raw PCM."""
    if audio[:4] == b"RIFF" and audio[8:12] == b"WAVE":
        return audio
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(audio)
    return buffer.getvalue()


async def _cancel(*tasks: asyncio.Task[Any]) -> None:
    """Cancel the tasks and wait until they are gone."""
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def async_validate_key(
    session: aiohttp.ClientSession, api_key: str, *, url: str = AUTH_URL
) -> None:
    """Raise unless Deepgram accepts the key."""
    try:
        async with session.get(
            url, headers=_headers(api_key), timeout=REQUEST_TIMEOUT
        ) as response:
            _check_status(response.status)
    except (aiohttp.ClientError, TimeoutError) as err:
        raise DeepgramError(f"Deepgram unreachable ({type(err).__name__})") from None


class DeepgramClient:
    """Transcribes one turn at a time per call; holds no state between turns."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        api_key: str,
        *,
        live_url: str = LIVE_URL,
        recorded_url: str = RECORDED_URL,
        connect_timeout: float = CONNECT_TIMEOUT,
        finish_timeout: float = FINISH_TIMEOUT,
        keepalive_interval: float = KEEPALIVE_INTERVAL,
    ) -> None:
        """Initialize the client."""
        self._session = session
        self._api_key = api_key
        self._live_url = live_url
        self._recorded_url = recorded_url
        self._connect_timeout = connect_timeout
        self._finish_timeout = finish_timeout
        self._keepalive_interval = keepalive_interval

    async def transcribe(
        self,
        stream: AsyncIterable[bytes],
        options: Options,
        record: Record | None = None,
    ) -> AsyncGenerator[str | Transcript]:
        """Yield the text as it grows, then exactly one Transcript.

        Pass a new ``record`` to read the facts of the turn also when it fails.
        Close the generator (``contextlib.aclosing``) to abandon the turn.
        """
        turn = _Turn(options, record or Record())
        work = asyncio.create_task(self._work(turn, stream))
        work.add_done_callback(lambda _: turn.progress.put_nowait(None))
        try:
            while (text := await turn.progress.get()) is not None:
                yield text
            yield work.result()
        finally:
            await _cancel(work)

    async def _work(self, turn: _Turn, stream: AsyncIterable[bytes]) -> Transcript:
        """Run the turn to its text."""
        record = turn.record
        reader = asyncio.create_task(self._read(turn, stream))
        live = asyncio.create_task(self._live(turn))
        try:
            await asyncio.wait({reader, live}, return_when=asyncio.FIRST_COMPLETED)
            if reader.done():
                reader.result()  # an error of the audio source goes to the caller
            if reader.done() and not turn.audio:
                text = ""
            else:
                try:
                    text = await live
                except DeepgramAuthError:
                    raise
                except Exception as err:  # noqa: BLE001 - whatever broke, keep the command
                    # Never the traceback: aiohttp errors carry the request headers
                    record.live_error = _safe_text(err)
                    _LOGGER.warning(
                        "Live transcription failed (%s), sending the recording instead",
                        record.live_error,
                    )
                    record.path = FALLBACK
                    await reader
                    text = await self._send_recording(turn) if turn.audio else ""
        except Exception as err:
            record.error = _safe_text(err)
            raise
        finally:
            now = time.monotonic()
            record.finish_ms = round((now - (turn.ended or now)) * 1000)
            await _cancel(reader, live)

        record.text = text
        result = Transcript(
            text=text,
            path=record.path,
            audio_s=record.audio_s,
            connect_ms=record.connect_ms,
            finish_ms=record.finish_ms,
            record=record,
        )
        _LOGGER.debug(
            "Turn: audio %.2f s, connected in %s ms, text %d ms after the audio, %s",
            result.audio_s,
            result.connect_ms,
            result.finish_ms,
            result.path,
        )
        return result

    async def _read(self, turn: _Turn, stream: AsyncIterable[bytes]) -> None:
        """Collect the audio, whatever the connection is doing."""
        async for chunk in stream:
            if len(turn.audio) + len(chunk) > MAX_AUDIO_BYTES:
                _LOGGER.warning("Audio too long, transcribing only its first part")
                break
            turn.audio.extend(chunk)
            turn.more_audio.set()
        turn.ended = time.monotonic()
        turn.more_audio.set()

    async def _live(self, turn: _Turn) -> str:
        """Transcribe over the WebSocket."""
        ws = await self._connect(turn)
        sender = asyncio.create_task(self._send(turn, ws))
        receiver = asyncio.create_task(self._receive(turn, ws))
        try:
            await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
            if not receiver.done():
                await sender
                try:
                    async with asyncio.timeout(self._finish_timeout):
                        await receiver
                except TimeoutError:
                    if not turn.text:
                        raise DeepgramError("no answer after the audio") from None
                    _LOGGER.debug("No end from Deepgram, using what it sent so far")
            else:
                receiver.result()
            turn.record.pieces, turn.interim = turn.pieces, None
            return turn.text
        finally:
            await _cancel(sender, receiver)
            with suppress(aiohttp.ClientError, OSError):
                await ws.close()

    async def _connect(self, turn: _Turn) -> aiohttp.ClientWebSocketResponse:
        params = turn.options.params() | {
            "encoding": "linear16",
            "sample_rate": str(SAMPLE_RATE),
            "channels": "1",
            "interim_results": "true",
            "endpointing": str(ENDPOINTING_MS),
        }
        try:
            async with asyncio.timeout(self._connect_timeout):
                ws = await self._session.ws_connect(
                    self._live_url,
                    params=params,
                    headers=_headers(self._api_key),
                    timeout=aiohttp.ClientWSTimeout(ws_close=CLOSE_TIMEOUT),
                )
        except aiohttp.WSServerHandshakeError as err:
            turn.record.live_request_id = _request_id(err.headers, "dg-request-id")
            _check_status(err.status)
            raise DeepgramError("Deepgram refused the live connection") from None
        turn.record.connect_ms = round((time.monotonic() - turn.started) * 1000)
        # aiohttp has no public way to the headers; the messages bring the id as well
        headers = getattr(getattr(ws, "_response", None), "headers", None)
        turn.record.live_request_id = _request_id(headers, "dg-request-id")
        return ws

    async def _send(self, turn: _Turn, ws: aiohttp.ClientWebSocketResponse) -> None:
        """Send the audio from its first byte, then say that it is over."""
        sent = 0
        while True:
            turn.more_audio.clear()
            ended = turn.ended is not None
            while len(turn.audio) - sent >= (1 if ended else MESSAGE_BYTES):
                message = bytes(turn.audio[sent : sent + MESSAGE_BYTES])
                async with asyncio.timeout(SEND_TIMEOUT):
                    await ws.send_bytes(message)
                sent += len(message)
                turn.record.live_s = sent / BYTES_PER_SECOND
            if ended:
                break
            try:
                async with asyncio.timeout(self._keepalive_interval):
                    await turn.more_audio.wait()
            except TimeoutError:
                await ws.send_str(json.dumps({"type": "KeepAlive"}))
        turn.close_sent = True
        async with asyncio.timeout(SEND_TIMEOUT):
            await ws.send_str(json.dumps({"type": "CloseStream"}))

    async def _receive(self, turn: _Turn, ws: aiohttp.ClientWebSocketResponse) -> None:
        """Take in the results until Deepgram has sent them all."""
        async for message in ws:
            if message.type is not aiohttp.WSMsgType.TEXT:
                continue
            try:
                data = json.loads(message.data)
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            kind = data.get("type")
            if kind in ("Results", "Metadata"):
                source = data if kind == "Metadata" else data.get("metadata")
                if request_id := _request_id(source):
                    turn.record.live_request_id = request_id
            if kind == "Results":
                turn.add_result(data)
            elif kind == "Metadata" and turn.close_sent:
                return
            elif kind == "Error":
                raise DeepgramError("Deepgram reported an error")
        # 0 and 1005: closed without a code
        if not turn.close_sent or ws.close_code not in (0, 1000, 1005):
            raise DeepgramError(f"connection closed early, code {ws.close_code}")

    async def _send_recording(self, turn: _Turn) -> str:
        """Transcribe the kept audio with the pre-recorded endpoint."""
        record = turn.record
        record.recorded_s = len(turn.audio) / BYTES_PER_SECOND
        try:
            async with self._session.post(
                self._recorded_url,
                params=turn.options.params(),
                data=to_wav(bytes(turn.audio)),
                headers=_headers(self._api_key) | {"Content-Type": "audio/wav"},
                timeout=REQUEST_TIMEOUT,
            ) as response:
                record.recorded_request_id = _request_id(
                    response.headers, "dg-request-id"
                )
                if response.status >= 400:
                    record.recorded_s = 0  # refused, so not billed
                _check_status(response.status)
                data = await response.json(content_type=None)
            if request_id := _request_id(data.get("metadata")):
                record.recorded_request_id = request_id
            piece = _piece(data["results"]["channels"][0]["alternatives"][0])
            record.pieces = [piece] if piece.text else []
            return piece.text
        except aiohttp.ClientConnectorError as err:
            record.recorded_s = 0
            raise DeepgramError(
                f"Deepgram unreachable ({type(err).__name__})"
            ) from None
        except (aiohttp.ClientError, TimeoutError) as err:
            raise DeepgramError(
                f"Deepgram unreachable ({type(err).__name__})"
            ) from None
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise DeepgramError("Deepgram sent an unexpected answer") from None
