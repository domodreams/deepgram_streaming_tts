"""The speech-to-text entity."""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator, AsyncIterable
from contextlib import aclosing
from typing import Any

from homeassistant.components.stt import (
    AudioBitRates,
    AudioChannels,
    AudioCodecs,
    AudioFormats,
    AudioSampleRates,
    SpeechMetadata,
    SpeechResult,
    SpeechResultState,
    SpeechToTextEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .client import (
    DeepgramAuthError,
    DeepgramClient,
    DeepgramError,
    Options,
    Record,
    Transcript,
)
from .const import (
    CONF_MODEL,
    DEFAULT_FORMAT,
    DOMAIN,
    PANEL_URL,
    get_languages,
    get_settings,
)

try:
    from homeassistant.components.stt import PartialSpeechResult
except ImportError:  # Home Assistant without progress; it never asks for it
    PartialSpeechResult = None

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the entity of a config entry."""
    async_add_entities([DeepgramStreamEntity(entry)])


class DeepgramStreamEntity(SpeechToTextEntity):
    """Transcribes with Deepgram while the audio arrives.

    It does not detect the end of speech: Home Assistant does, which is what
    the default ``audio_processing`` says.
    """

    _attr_has_entity_name = True
    _attr_name = None  # the name of the device

    def __init__(self, entry: ConfigEntry) -> None:
        """Initialize the entity."""
        self._entry = entry
        self._last: Transcript | None = None
        self._attr_unique_id = f"{entry.entry_id}_stt"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Deepgram Streaming",
            manufacturer="Deepgram",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=f"homeassistant://{PANEL_URL}",  # its button opens the page
        )

    @property
    def supported_languages(self) -> list[str]:
        """Return the languages of the chosen model."""
        return get_languages(get_settings(self._entry))

    @property
    def supported_formats(self) -> list[AudioFormats]:
        """Return the supported formats."""
        return [AudioFormats.WAV]

    @property
    def supported_codecs(self) -> list[AudioCodecs]:
        """Return the supported codecs."""
        return [AudioCodecs.PCM]

    @property
    def supported_bit_rates(self) -> list[AudioBitRates]:
        """Return the supported bit rates."""
        return [AudioBitRates.BITRATE_16]

    @property
    def supported_sample_rates(self) -> list[AudioSampleRates]:
        """Return the supported sample rates."""
        return [AudioSampleRates.SAMPLERATE_16000]

    @property
    def supported_channels(self) -> list[AudioChannels]:
        """Return the supported channels."""
        return [AudioChannels.CHANNEL_MONO]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the figures of the last turn; empty ones if it failed."""
        last = self._last
        return {
            "last_path": last.path if last else None,
            "last_connect_ms": last.connect_ms if last else None,
            "last_finish_ms": last.finish_ms if last else None,
            "last_audio_s": last.audio_s if last else None,
        }

    async def async_process_audio_stream(
        self, metadata: SpeechMetadata, stream: AsyncIterable[bytes]
    ) -> SpeechResult:
        """Transcribe a turn."""
        async with aclosing(self._transcribe(metadata, stream)) as results:
            async for result in results:
                if isinstance(result, SpeechResult):
                    return result
        raise RuntimeError("The turn ended without a result")

    async def async_process_audio_stream_with_progress(
        self, metadata: SpeechMetadata, stream: AsyncIterable[bytes]
    ) -> AsyncGenerator[Any]:
        """Transcribe a turn, yielding the text as it grows."""
        async with aclosing(self._transcribe(metadata, stream)) as results:
            async for result in results:
                if isinstance(result, SpeechResult):
                    yield result
                elif PartialSpeechResult is not None:
                    yield PartialSpeechResult(text=result)

    async def _transcribe(
        self, metadata: SpeechMetadata, stream: AsyncIterable[bytes]
    ) -> AsyncGenerator[str | SpeechResult]:
        """Yield the growing text, then the result."""
        self._last = None
        client = DeepgramClient(
            async_get_clientsession(self.hass), self._entry.data[CONF_API_KEY]
        )
        # Read at each turn: the page changes the model without a reload
        settings = get_settings(self._entry)
        options = Options(
            model=settings[CONF_MODEL],
            language=metadata.language,
            **{name: settings[name] for name in DEFAULT_FORMAT},
        )
        record = Record()
        final = SpeechResult(None, SpeechResultState.ERROR)
        try:
            async with aclosing(client.transcribe(stream, options, record)) as results:
                async for result in results:
                    if isinstance(result, Transcript):
                        self._last = result
                        final = SpeechResult(result.text, SpeechResultState.SUCCESS)
                    else:
                        yield result
        except DeepgramAuthError:
            _LOGGER.warning("Deepgram rejected the API key; it must be entered again")
            self._entry.async_start_reauth(self.hass)
        except DeepgramError as err:
            _LOGGER.error("Transcription failed: %s", err)
        except Exception:
            self._keep(record, options)
            raise
        self._keep(record, options)
        self.async_write_ha_state()
        yield final

    def _keep(self, record: Record, options: Options) -> None:
        """Give the turn to the history, which is not there during a reload."""
        if history := getattr(self._entry, "runtime_data", None):
            history.async_add(record, options)
