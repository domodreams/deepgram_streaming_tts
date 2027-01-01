"""Constants of Deepgram Streaming TTS."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

DOMAIN = "deepgram_streaming_tts"
# The integrations whose key can be reused, the first found
OTHER_DOMAINS = ("deepgram_streaming_stt", "deepgram_tts", "deepgram_stt")
NAME = "Deepgram Streaming TTS"
PANEL_URL = "deepgram-streaming-tts"  # the page with the history

CONF_EU_SERVER = "eu_server"
CONF_HEAD_START = "head_start"
CONF_HISTORY = "history"
CONF_PRICE = "price"
CONF_PRICE_FLUX = "price_flux"
CONF_SAVE_AUDIO = "save_audio"
CONF_SIDEBAR = "sidebar"
CONF_VOICE = "voice"
DEFAULT_SWITCHES = {
    CONF_HISTORY: True,
    CONF_SAVE_AUDIO: False,
    CONF_SIDEBAR: True,
    CONF_EU_SERVER: False,
}
DEFAULT_HEAD_START = 1.0  # seconds of audio put aside before the first word, Flux only
DEFAULT_PRICE = 0.030  # USD per 1000 characters: Deepgram's list price of Aura-2
DEFAULT_PRICE_FLUX = 0.045  # the same, of Flux

# Until the list of Deepgram has been read once; the first of a language is its default
BUILT_IN_VOICES = {
    "aura-2-thalia-en": ["en", "en-US"],
    "aura-2-draco-en": ["en", "en-GB"],
    "aura-2-livia-it": ["it", "it-IT"],
    "aura-2-elio-it": ["it", "it-IT"],
    "aura-2-celeste-es": ["es", "es-CO"],
    "aura-2-julius-de": ["de", "de-DE"],
    "aura-2-agathe-fr": ["fr", "fr-FR"],
    "aura-2-beatrix-nl": ["nl", "nl-NL"],
    "aura-2-ama-ja": ["ja", "ja-JP"],
}
DEFAULT_VOICE = "aura-2-thalia-en"

SAMPLES = {
    "en": "Hello, this is how I sound at home.",
    "it": "Ciao, in casa la mia voce è questa.",
    "es": "Hola, así suena mi voz en casa.",
    "de": "Hallo, so klinge ich bei dir zu Hause.",
    "fr": "Bonjour, voici ma voix à la maison.",
    "nl": "Hallo, zo klink ik bij jou thuis.",
    "ja": "こんにちは。これが私の声です。",
    "pt": "Olá, é assim que eu falo em casa.",
    "ru": "Привет, вот так я звучу у вас дома.",
    "hi": "नमस्ते, घर में मेरी आवाज़ ऐसी सुनाई देती है।",
    "zh": "你好，这就是我的声音。",
    "ko": "안녕하세요, 이것이 제 목소리입니다.",
    "pl": "Cześć, tak brzmi mój głos w domu.",
    "sv": "Hej, så här låter jag hemma hos dig.",
    "da": "Hej, sådan lyder jeg hjemme hos dig.",
    "no": "Hei, slik høres jeg ut hjemme hos deg.",
    "tr": "Merhaba, evde sesim böyle.",
}


def get_settings(entry: ConfigEntry) -> dict[str, Any]:
    """Return the data and options of an entry, complete with the defaults."""
    return {
        CONF_VOICE: DEFAULT_VOICE,
        **DEFAULT_SWITCHES,
        CONF_HEAD_START: DEFAULT_HEAD_START,
        CONF_PRICE: DEFAULT_PRICE,
        CONF_PRICE_FLUX: DEFAULT_PRICE_FLUX,
        **entry.data,
        **entry.options,
    }
