"""The text-to-speech entity."""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator, AsyncIterable
from contextlib import aclosing
from typing import Any

from homeassistant.components.tts import (
    ATTR_VOICE,
    TextToSpeechEntity,
    TTSAudioRequest,
    TTSAudioResponse,
    TtsAudioType,
    Voice,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .client import (
    BYTES_PER_SECOND,
    SPEAK_URL,
    SPEAK_URL_EU,
    VOICE,
    DeepgramAuthError,
    DeepgramClient,
    DeepgramError,
    Record,
    is_flux,
    wav_header,
)
from .const import (
    CONF_EU_SERVER,
    CONF_HEAD_START,
    CONF_VOICE,
    DOMAIN,
    PANEL_URL,
    get_settings,
)
from .voices import async_find_voice, async_get_voices

_LOGGER = logging.getLogger(__name__)

SILENCE = bytes(BYTES_PER_SECOND // 10)  # for a text with nothing to say


class _DefaultVoice(str):
    """The voice of the options, as opposed to one that was asked for.

    Home Assistant adds it to every request, also to those in another language.
    """

    __slots__ = ()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the entity of a config entry."""
    async_add_entities([DeepgramStreamEntity(entry)])


async def async_speak(
    hass: HomeAssistant,
    entry: ConfigEntry,
    stream: AsyncIterable[str],
    voice: str,
    record: Record,
) -> AsyncGenerator[bytes]:
    """Yield the audio of a text, and keep what happened in the history."""
    settings = get_settings(entry)
    client = DeepgramClient(
        async_get_clientsession(hass),
        entry.data[CONF_API_KEY],
        url=SPEAK_URL_EU if settings[CONF_EU_SERVER] else SPEAK_URL,
    )
    # It is not there during a reload
    history = getattr(entry, "runtime_data", None)
    record.keep_audio = bool(history and history.save_audio)
    head_start = settings[CONF_HEAD_START] if is_flux(voice) else 0.0
    ended = False
    try:
        speech = client.speak(stream, voice, record, head_start)
        async with aclosing(speech) as chunks:
            async for chunk in chunks:
                yield chunk
        ended = True
    except DeepgramAuthError as err:
        ended = True
        _LOGGER.warning("Deepgram rejected the API key; it must be entered again")
        entry.async_start_reauth(hass)
        if not record.audio_s:
            raise HomeAssistantError(str(err)) from None
    except DeepgramError as err:
        ended = True
        raise HomeAssistantError(f"Speech failed: {err}") from None
    finally:
        if not ended:
            record.error = record.error or "Stopped before the end"
        if history and record.sentences:
            history.async_add(record, voice)


class DeepgramStreamEntity(TextToSpeechEntity):
    """Speaks with Deepgram while the text arrives.

    The preferred formats are not among its options: Home Assistant then converts
    the audio by itself, also while it is being made.
    """

    # Not only the name of the device: Home Assistant refuses to speak without one
    _attr_name = "Deepgram Streaming"
    _attr_supported_options = [ATTR_VOICE]

    def __init__(self, entry: ConfigEntry) -> None:
        """Initialize the entity."""
        self._entry = entry
        self._last: Record | None = None
        self._attr_unique_id = f"{entry.entry_id}_tts"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Deepgram Streaming",
            manufacturer="Deepgram",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=f"homeassistant://{PANEL_URL}",  # its button opens the page
        )

    @property
    def _voice(self) -> str:
        """Return the voice of the options; the page changes it without a reload."""
        return get_settings(self._entry)[CONF_VOICE]

    @property
    def supported_languages(self) -> list[str]:
        """Return the languages of all the voices."""
        voices = async_get_voices(self.hass, self._voice)
        return sorted({code for voice in voices.values() for code in voice["languages"]})

    @property
    def default_language(self) -> str:
        """Return the language of the default voice."""
        return async_get_voices(self.hass, self._voice)[self._voice]["languages"][0]

    @property
    def default_options(self) -> dict[str, Any]:
        """Return the default voice.

        It has to be here: Home Assistant keeps the audio by text and options, and
        would go on with the voice of before.
        """
        return {ATTR_VOICE: _DefaultVoice(self._voice)}

    @callback
    def async_get_supported_voices(self, language: str) -> list[Voice] | None:
        """Return the voices of a language, the best first choice at the top."""
        voices = async_get_voices(self.hass, self._voice)
        names = [name for name in voices if language in voices[name]["languages"]]
        names.sort(key=lambda name: name != self._voice)
        return [Voice(name, voices[name]["label"]) for name in names] or None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the figures of the last request."""
        last = self._last
        return {
            "last_first_audio_ms": last.first_ms if last else None,
            "last_total_ms": last.total_ms if last else None,
            "last_audio_s": last.audio_s if last else None,
            "last_sentences": last.sentences if last else None,
            "last_repeats": last.repeats if last else None,
            "last_cuts": last.cuts if last else None,
        }

    async def async_stream_tts_audio(self, request: TTSAudioRequest) -> TTSAudioResponse:
        """Speak a text that may still be arriving."""
        return TTSAudioResponse(
            "wav",
            self._wav(request.message_gen, self._choose(request.language, request.options)),
        )

    async def async_get_tts_audio(
        self, message: str, language: str, options: dict[str, Any]
    ) -> TtsAudioType:
        """Speak a whole text."""

        async def whole() -> AsyncGenerator[str]:
            yield message

        voice = self._choose(language, options)
        audio = b"".join([chunk async for chunk in self._pcm(whole(), voice)])
        return "wav", wav_header(len(audio)) + audio

    def _choose(self, language: str, options: dict[str, Any]) -> str:
        """Return the voice of a request: it wins over the language."""
        voice = options.get(ATTR_VOICE) or _DefaultVoice(self._voice)
        if isinstance(voice, _DefaultVoice):
            return async_find_voice(self.hass, language, str(voice))
        # It may be newer than the list here: Deepgram tells
        if not VOICE.fullmatch(str(voice)):
            raise HomeAssistantError("This is not a voice of Deepgram")
        return voice

    async def _wav(self, stream: AsyncIterable[str], voice: str) -> AsyncGenerator[bytes]:
        yield wav_header()
        async with aclosing(self._pcm(stream, voice)) as chunks:
            async for chunk in chunks:
                yield chunk

    async def _pcm(self, stream: AsyncIterable[str], voice: str) -> AsyncGenerator[bytes]:
        record = Record()
        speech = async_speak(self.hass, self._entry, stream, voice, record)
        try:
            async with aclosing(speech) as chunks:
                async for chunk in chunks:
                    yield chunk
            if not record.audio_s:
                yield SILENCE
        finally:
            if record.sentences:
                record.audio = bytearray()  # the history has its own
                self._last = record
                self.async_write_ha_state()
