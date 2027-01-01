"""Deepgram Streaming TTS inside a real Home Assistant, against a made-up Deepgram.

Needs Linux, ffmpeg and ``pytest-homeassistant-custom-component``; skipped without
the last one:

    python -m pytest --asyncio-mode=auto tests/integration
"""

import asyncio
import io
import subprocess
import wave
from pathlib import Path

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

import custom_components
import pytest_socket
from aiohttp import web
from homeassistant import config_entries
from homeassistant.components import tts
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, mock_component

DOMAIN = "deepgram_streaming_tts"
ENTITY = "tts.deepgram_streaming"
AUTH_URL = "https://api.deepgram.com/v1/auth/token"
MODELS_URL = "https://api.deepgram.com/v1/models"
FLUX_URL = "https://api.deepgram.com/v2/models"
THALIA, LIVIA = "aura-2-thalia-en", "aura-2-livia-it"
FIGURES = {
    "last_first_audio_ms",
    "last_total_ms",
    "last_audio_s",
    "last_sentences",
    "last_repeats",
    "last_cuts",
}
SECOND = b"\x00\x04" * 21600 + bytes(4800)  # of sound, quiet at the end


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations, monkeypatch):
    # The test package ships its own empty `custom_components`; add ours to it.
    ours = str(Path(__file__).parents[2] / "custom_components")
    monkeypatch.setattr(custom_components, "__path__", [ours])


@pytest.fixture(autouse=True)
def _frontend(hass, tmp_path):
    """The frontend needs a package of 50 MB; its list of panels works without."""
    mock_component(hass, "frontend")
    hass.config.config_dir = str(tmp_path)  # Home Assistant keeps the spoken texts there


async def start_flow(hass):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )


async def test_new_key(hass, aioclient_mock):
    aioclient_mock.get(MODELS_URL, status=503)
    aioclient_mock.get(FLUX_URL, status=503)
    aioclient_mock.get(AUTH_URL, status=401)
    form = await start_flow(hass)
    assert (form["type"], form["step_id"]) == (FlowResultType.FORM, "user")

    answer = {"api_key": " new ", "voice": LIVIA}
    form = await hass.config_entries.flow.async_configure(form["flow_id"], answer)
    assert form["errors"] == {"base": "invalid_auth"}

    aioclient_mock.clear_requests()
    aioclient_mock.get(MODELS_URL, status=503)
    aioclient_mock.get(FLUX_URL, status=503)
    aioclient_mock.get(AUTH_URL, status=503)
    form = await hass.config_entries.flow.async_configure(form["flow_id"], answer)
    assert form["errors"] == {"base": "cannot_connect"}

    blank = {"api_key": " ", "voice": LIVIA}
    form = await hass.config_entries.flow.async_configure(form["flow_id"], blank)
    assert form["errors"] == {"api_key": "key_missing"}

    aioclient_mock.clear_requests()
    aioclient_mock.get(MODELS_URL, status=503)
    aioclient_mock.get(FLUX_URL, status=503)
    aioclient_mock.get(AUTH_URL, json={})
    done = await hass.config_entries.flow.async_configure(form["flow_id"], answer)
    await hass.async_block_till_done()
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["data"] == {"api_key": "new", "voice": LIVIA}
    [check] = [call for call in aioclient_mock.mock_calls if str(call[1]) == AUTH_URL]
    assert check[3]["Authorization"] == "Token new"

    state = hass.states.get(ENTITY)
    assert {name: state.attributes[name] for name in FIGURES} == dict.fromkeys(FIGURES)

    again = await start_flow(hass)
    assert (again["type"], again["reason"]) == (
        FlowResultType.ABORT,
        "single_instance_allowed",
    )


@pytest.mark.parametrize(
    ("language", "voice"), [("en", THALIA), ("it", LIVIA), ("fi", THALIA)]
)
async def test_the_proposed_voice(hass, aioclient_mock, language, voice):
    aioclient_mock.get(MODELS_URL, exc=TimeoutError)
    hass.config.language = language
    form = await start_flow(hass)
    defaults = {str(key): key.default for key in form["data_schema"].schema}
    assert defaults["voice"]() == voice


@pytest.mark.parametrize("answer", [{}, {"api_key": ""}])
async def test_key_of_the_other_integrations(hass, aioclient_mock, answer):
    aioclient_mock.get(MODELS_URL, status=503)
    aioclient_mock.get(FLUX_URL, status=503)
    aioclient_mock.get(AUTH_URL, json={})
    MockConfigEntry(domain="deepgram_stt", data={"api_key": "last"}).add_to_hass(hass)
    MockConfigEntry(domain="deepgram_tts", data={"api_key": "old"}).add_to_hass(hass)
    form = await start_flow(hass)
    assert form["step_id"] == "reuse"
    assert "old" not in str(form["data_schema"].schema)
    assert not form["description_placeholders"]

    # The key taken is the one of the moment the form is sent
    companion = MockConfigEntry(domain="deepgram_streaming_stt", data={"api_key": "first"})
    companion.add_to_hass(hass)
    done = await hass.config_entries.flow.async_configure(
        form["flow_id"], {**answer, "voice": THALIA}
    )
    await hass.async_block_till_done()
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["data"] == {"api_key": "first", "voice": THALIA}


async def test_another_key_can_still_be_given(hass, aioclient_mock):
    aioclient_mock.get(MODELS_URL, status=503)
    aioclient_mock.get(FLUX_URL, status=503)
    aioclient_mock.get(AUTH_URL, json={})
    MockConfigEntry(domain="deepgram_tts", data={"api_key": "old"}).add_to_hass(hass)
    form = await start_flow(hass)
    done = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"api_key": "mine", "voice": THALIA}
    )
    await hass.async_block_till_done()
    assert done["data"]["api_key"] == "mine"


@pytest.fixture
async def entry(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={"api_key": "secret", "voice": LIVIA})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def get_entity(hass):
    return hass.data["entity_components"]["tts"].get_entity(ENTITY)


async def test_options(hass, aioclient_mock, entry):
    aioclient_mock.get(MODELS_URL, status=503)
    aioclient_mock.get(FLUX_URL, status=503)
    entity = get_entity(hass)
    assert entity.unique_id == f"{entry.entry_id}_tts"
    assert entity.default_language == "it"
    assert {"it", "it-IT", "en", "ja"} <= set(entity.supported_languages)
    names = [voice.voice_id for voice in entity.async_get_supported_voices("it")]
    assert names == [LIVIA, "aura-2-elio-it"]
    assert entity.async_get_supported_voices("zu") is None

    form = await hass.config_entries.options.async_init(entry.entry_id)
    assert {str(key): key.default() for key in form["data_schema"].schema} == {
        "voice": LIVIA,
        "history": True,
        "save_audio": False,
        "sidebar": True,
        "eu_server": False,
        "head_start": 1.0,
        "price": 0.03,
        "price_flux": 0.045,
    }
    done = await hass.config_entries.options.async_configure(
        form["flow_id"], {"voice": "aura-2-julius-de", "save_audio": True}
    )
    await hass.async_block_till_done()
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert get_entity(hass).default_language == "de"
    assert entry.runtime_data.save_audio


async def test_device_opens_the_page(hass, entry):
    device = dr.async_get(hass).async_get(er.async_get(hass).async_get(ENTITY).device_id)
    assert device.configuration_url == "homeassistant://deepgram-streaming-tts"
    assert hass.states.get(ENTITY).name == "Deepgram Streaming"


async def test_change_key(hass, aioclient_mock, entry):
    aioclient_mock.get(AUTH_URL, status=401)
    form = await entry.start_reconfigure_flow(hass)
    assert form["step_id"] == "reconfigure"
    assert "secret" not in str(form["data_schema"].schema)
    form = await hass.config_entries.flow.async_configure(form["flow_id"], {"api_key": "bad"})
    assert form["errors"] == {"base": "invalid_auth"}
    assert entry.data["api_key"] == "secret"

    aioclient_mock.clear_requests()
    aioclient_mock.get(AUTH_URL, json={})
    done = await hass.config_entries.flow.async_configure(form["flow_id"], {"api_key": "next"})
    await hass.async_block_till_done()
    assert done["reason"] == "reconfigure_successful"
    assert entry.data == {"api_key": "next", "voice": LIVIA}


async def test_reauth(hass, aioclient_mock, entry):
    aioclient_mock.get(AUTH_URL, json={})
    form = await entry.start_reauth_flow(hass)
    assert form["step_id"] == "reauth_confirm"
    done = await hass.config_entries.flow.async_configure(form["flow_id"], {"api_key": "next"})
    await hass.async_block_till_done()
    assert done["reason"] == "reauth_successful"
    assert entry.data == {"api_key": "next", "voice": LIVIA}


@pytest.fixture
async def deepgram(hass, entry, monkeypatch):
    """The speech of Deepgram: a second of sound for each text.

    Its ``status`` can be set to refuse, and ``gate`` to keep the last text waiting.
    """
    pytest_socket.enable_socket()
    fake = {"status": 200, "asked": [], "voices": [], "paths": [], "gate": None}

    async def speak(request):
        said = (await request.json())["text"]
        fake["asked"].append(said)
        fake["voices"].append(request.query["model"])
        fake["paths"].append(request.path)
        if fake["status"] != 200:
            return web.Response(status=fake["status"])
        if fake["gate"] and "Ultima" in said:
            await fake["gate"].wait()
        return web.Response(body=SECOND, headers={"dg-request-id": f"r{len(fake['asked'])}"})

    app = web.Application()
    app.router.add_post("/", speak)
    app.router.add_post("/eu", speak)
    runner = web.AppRunner(app, shutdown_timeout=0.1)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    # The costs are asked here too, and not found
    monkeypatch.setattr(
        "custom_components.deepgram_streaming_tts.api.API_URL", f"http://127.0.0.1:{port}/v1"
    )
    module = __import__("custom_components.deepgram_streaming_tts.tts", fromlist=["tts"])
    monkeypatch.setattr(module, "SPEAK_URL", f"http://127.0.0.1:{port}/")
    monkeypatch.setattr(module, "SPEAK_URL_EU", f"http://127.0.0.1:{port}/eu")
    yield fake
    await runner.cleanup()


def ask_for(hass, message, language=None, **options):
    """Ask Home Assistant for a text, or for one still being written."""
    stream = tts.async_create_stream(hass, ENTITY, language=language, options=options or None)
    if isinstance(message, str):
        stream.async_set_message(message)
    else:
        stream.async_set_message_stream(message)
    return stream


async def hear(hass, message, language=None, **options):
    stream = ask_for(hass, message, language, **options)
    return stream, b"".join([chunk async for chunk in stream.async_stream_result()])


async def test_the_servers_in_europe(hass, deepgram, entry):
    await hear(hass, "Buongiorno a tutti.")
    hass.config_entries.async_update_entry(entry, options={"eu_server": True})
    await hass.async_block_till_done()
    await hear(hass, "Buonasera a tutti.")
    assert deepgram["paths"] == ["/", "/eu"]


def seconds(sound):
    """Let ffmpeg read a whole file, and return how long it is."""
    done = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", "pipe:", "-f", "s16le", "-ar", "24000", "-ac", "1", "-"],
        input=sound,
        capture_output=True,
        check=True,
    )
    assert not done.stderr
    return len(done.stdout) / 48000


async def test_a_text(hass, deepgram):
    stream, sound = await hear(hass, "Prima frase. Sono le 9:30.")
    assert stream.extension == "mp3"
    assert seconds(sound) == pytest.approx(2, abs=0.1)
    assert deepgram["asked"] == ["Prima frase.", "Sono le nove e trenta."]
    attributes = hass.states.get(ENTITY).attributes
    assert (attributes["last_audio_s"], attributes["last_sentences"]) == (2, 2)
    assert (attributes["last_repeats"], attributes["last_cuts"]) == (0, 0)
    assert 0 <= attributes["last_first_audio_ms"] <= attributes["last_total_ms"]
    assert "frase" not in str(attributes)


async def test_the_mp3_begins_before_the_text_ends(hass, deepgram):
    deepgram["gate"] = asyncio.Event()

    async def writer():
        # Before Home Assistant 2026.9 ffmpeg wants about 5 seconds before it begins
        for word in ("Prima ", "frase. ", *["Altra ", "frase. "] * 6):
            yield word
        await deepgram["gate"].wait()
        yield "Ultima frase."

    stream = ask_for(hass, writer())
    chunks = stream.async_stream_result()
    sound = await asyncio.wait_for(anext(chunks), 10)
    assert sound and "Ultima frase." not in deepgram["asked"]
    deepgram["gate"].set()
    sound += b"".join([chunk async for chunk in chunks])
    assert seconds(sound) == pytest.approx(8, abs=0.1)


async def test_a_wav_can_be_asked_for(hass, deepgram):
    _, sound = await hear(hass, "Prima frase.", preferred_format="wav")
    assert seconds(sound) == pytest.approx(1, abs=0.05)
    result = await get_entity(hass).async_get_tts_audio("Prima frase.", "it", {})
    with wave.open(io.BytesIO(result[1])) as wav:
        assert (result[0], wav.getnframes(), wav.getframerate()) == ("wav", 24000, 24000)


async def test_which_voice(hass, entry, deepgram):
    await hear(hass, "Uno.")
    await hear(hass, "Due.", "en")
    await hear(hass, "Tre.", "it", voice="aura-2-elio-it")
    await hear(hass, "Quattro.", "it", voice="aura-2-new-it")  # not in the list yet
    with pytest.raises(HomeAssistantError):
        await hear(hass, "Cinque.", "it", voice="../../projects")
    assert deepgram["voices"] == [LIVIA, THALIA, "aura-2-elio-it", "aura-2-new-it"]


async def test_the_new_voice_speaks_what_the_old_one_had_said(hass, entry, deepgram):
    await hear(hass, "Buongiorno.")
    await hear(hass, "Buongiorno.")
    assert deepgram["voices"] == [LIVIA]  # Home Assistant keeps what was spoken
    options = {"voice": "aura-2-elio-it"}
    hass.config_entries.async_update_entry(entry, options=options)
    await hear(hass, "Buongiorno.")
    assert deepgram["voices"] == [LIVIA, "aura-2-elio-it"]


async def test_nothing_to_say(hass, deepgram):
    _, sound = await hear(hass, "🎉")
    assert seconds(sound) < 0.3
    assert deepgram["asked"] == []


@pytest.mark.parametrize(("status", "reauth"), [(401, 1), (503, 0)])
async def test_failed(hass, deepgram, status, reauth):
    deepgram["status"] = status
    with pytest.raises(HomeAssistantError):
        await hear(hass, "Buongiorno.")
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).attributes["last_first_audio_ms"] is None
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == ["reauth"] * reauth


async def test_setup_without_deepgram(hass, aioclient_mock):
    aioclient_mock.get(MODELS_URL, exc=TimeoutError)
    alone = MockConfigEntry(domain=DOMAIN, data={"api_key": "secret", "voice": LIVIA})
    alone.add_to_hass(hass)
    assert await hass.config_entries.async_setup(alone.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(ENTITY)
    assert await hass.config_entries.async_unload(alone.entry_id)
    assert hass.states.get(ENTITY).state == "unavailable"
