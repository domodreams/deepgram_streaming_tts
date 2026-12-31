"""Constants of Deepgram Streaming TTS.

The language lists come from ha-deepgram-stt, see NOTICE.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

DOMAIN = "deepgram_streaming_tts"
OTHER_DOMAIN = "deepgram_stt"  # the integration whose key can be reused
NAME = "Deepgram Streaming TTS"
PANEL_URL = "deepgram-streaming-tts"  # the page with the history

CONF_HISTORY = "history"
CONF_LANGUAGES = "languages"  # of a chosen model that is not in SUPPORTED_LANGUAGES
CONF_MODEL = "model"
CONF_NUMERALS = "numerals"
CONF_PRICE_LIVE = "price_live"
CONF_PRICE_RECORDED = "price_recorded"
CONF_PUNCTUATE = "punctuate"
CONF_SAVE_AUDIO = "save_audio"
CONF_SIDEBAR = "sidebar"
CONF_SMART_FORMAT = "smart_format"
# Commands, not prose: with either of the first two on, a pause becomes a full stop
# ("soggiorno. A 21 gradi") and Home Assistant no longer recognizes the sentence.
DEFAULT_FORMAT = {CONF_SMART_FORMAT: False, CONF_PUNCTUATE: False, CONF_NUMERALS: True}
DEFAULT_SWITCHES = {
    **DEFAULT_FORMAT,
    CONF_HISTORY: True,
    CONF_SAVE_AUDIO: False,
    CONF_SIDEBAR: True,
}
# USD per minute: Deepgram's regular list prices of Nova-3 with one language
DEFAULT_PRICES = {CONF_PRICE_LIVE: 0.0077, CONF_PRICE_RECORDED: 0.0043}

MODEL_NOVA2 = "nova-2"
MODEL_NOVA3 = "nova-3"
MODELS = (MODEL_NOVA3, MODEL_NOVA2)
DEFAULT_MODEL = MODEL_NOVA3

NOVA3_LANGUAGES = (
    "af", "ar", "as", "be", "bn", "bs", "bg", "ca", "zh", "hr", "cs", "da", "nl", "en",
    "et", "fi", "fr", "de", "el", "gl", "gu", "he", "hi", "hu", "hy", "id", "it", "ja",
    "ka", "kk", "kn", "ko", "lv", "lt", "mk", "mn", "mr", "ms", "ne", "no", "fa", "pa",
    "pl", "ps", "pt", "ro", "ru", "sr", "sk", "sl", "es", "sv", "tl", "ta", "te", "th",
    "tr", "uk", "ur", "vi", "xh", "zu",
)

NOVA2_LANGUAGES = (
    "bg", "ca", "zh", "hr", "cs", "da", "nl", "en", "et", "fi", "fr", "de", "el", "hi",
    "hu", "id", "it", "ja", "ko", "lv", "lt", "ms", "no", "pl", "pt", "ro", "ru", "sk",
    "es", "sv", "th", "tr", "uk", "vi",
)

SUPPORTED_LANGUAGES = {
    MODEL_NOVA3: NOVA3_LANGUAGES,
    MODEL_NOVA2: NOVA2_LANGUAGES,
}


def get_settings(entry: ConfigEntry) -> dict[str, Any]:
    """Return the data and options of an entry, complete with the defaults."""
    return {
        CONF_MODEL: DEFAULT_MODEL,
        **DEFAULT_SWITCHES,
        **DEFAULT_PRICES,
        **entry.data,
        **entry.options,
    }


def get_languages(settings: dict[str, Any]) -> list[str]:
    """Return the languages of the chosen model."""
    known = SUPPORTED_LANGUAGES.get(settings[CONF_MODEL])
    return list(known or settings.get(CONF_LANGUAGES) or ("en",))


def model_options(model: str, models: dict[str, list[str]]) -> dict[str, Any]:
    """Return the options that choose a model; its languages must not need the network."""
    if model in SUPPORTED_LANGUAGES or model not in models:
        return {CONF_MODEL: model}
    return {CONF_MODEL: model, CONF_LANGUAGES: models[model]}
