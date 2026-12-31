"""Deepgram Streaming TTS inside a real Home Assistant, against a made-up Deepgram.

Needs Linux and ``pytest-homeassistant-custom-component``; skipped without it:

    python -m pytest --asyncio-mode=auto tests/integration
"""

import asyncio
from functools import partial
from pathlib import Path

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

import custom_components
import pytest_socket
from aiohttp import web
from homeassistant import config_entries
from homeassistant.components import stt
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, mock_component

DOMAIN = "deepgram_streaming_tts"
ENTITY = "stt.deepgram_streaming"
AUTH_URL = "https://api.deepgram.com/v1/auth/token"
MODELS_URL = "https://api.deepgram.com/v1/models"
METADATA = stt.SpeechMetadata(
    language="it",
    format=stt.AudioFormats.WAV,
    codec=stt.AudioCodecs.PCM,
    bit_rate=stt.AudioBitRates.BITRATE_16,
    sample_rate=stt.AudioSampleRates.SAMPLERATE_16000,
    channel=stt.AudioChannels.CHANNEL_MONO,
)
FIGURES = {"last_path", "last_connect_ms", "last_finish_ms", "last_audio_s"}


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations, monkeypatch):
    # The test package ships its own empty `custom_components`; add ours to it.
    ours = str(Path(__file__).parents[2] / "custom_components")
    monkeypatch.setattr(custom_components, "__path__", [ours])


@pytest.fixture(autouse=True)
def _frontend(hass):
    """The frontend needs a package of 50 MB; its list of panels works without."""
    mock_component(hass, "frontend")


async def start_flow(hass):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )


async def test_new_key(hass, aioclient_mock):
    aioclient_mock.get(AUTH_URL, status=401)
    form = await start_flow(hass)
    assert (form["type"], form["step_id"]) == (FlowResultType.FORM, "user")

    answer = {"api_key": " new ", "model": "nova-2"}
    form = await hass.config_entries.flow.async_configure(form["flow_id"], answer)
    assert form["errors"] == {"base": "invalid_auth"}

    aioclient_mock.clear_requests()
    aioclient_mock.get(AUTH_URL, status=503)
    form = await hass.config_entries.flow.async_configure(form["flow_id"], answer)
    assert form["errors"] == {"base": "cannot_connect"}

    blank = {"api_key": " ", "model": "nova-2"}
    form = await hass.config_entries.flow.async_configure(form["flow_id"], blank)
    assert form["errors"] == {"api_key": "key_missing"}

    aioclient_mock.clear_requests()
    aioclient_mock.get(AUTH_URL, json={})
    done = await hass.config_entries.flow.async_configure(form["flow_id"], answer)
    await hass.async_block_till_done()
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["data"] == {"api_key": "new", "model": "nova-2"}
    assert aioclient_mock.mock_calls[-1][3]["Authorization"] == "Token new"

    state = hass.states.get(ENTITY)
    assert {name: state.attributes[name] for name in FIGURES} == dict.fromkeys(FIGURES)

    again = await start_flow(hass)
    assert (again["type"], again["reason"]) == (
        FlowResultType.ABORT,
        "single_instance_allowed",
    )


@pytest.mark.parametrize("answer", [{}, {"api_key": ""}])
async def test_key_of_the_other_integration(hass, aioclient_mock, answer):
    aioclient_mock.get(AUTH_URL, json={})
    other = MockConfigEntry(domain="deepgram_stt", data={"api_key": "old"})
    other.add_to_hass(hass)
    form = await start_flow(hass)
    assert form["step_id"] == "reuse"
    assert "old" not in str(form["data_schema"].schema)
    assert not form["description_placeholders"]

    # The key taken is the one of the moment the form is sent
    hass.config_entries.async_update_entry(other, data={"api_key": "current"})
    done = await hass.config_entries.flow.async_configure(
        form["flow_id"], {**answer, "model": "nova-3"}
    )
    await hass.async_block_till_done()
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["data"] == {"api_key": "current", "model": "nova-3"}


async def test_other_key_can_still_be_given(hass, aioclient_mock):
    aioclient_mock.get(AUTH_URL, json={})
    MockConfigEntry(domain="deepgram_stt", data={"api_key": "old"}).add_to_hass(hass)
    form = await start_flow(hass)
    done = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"api_key": "mine", "model": "nova-3"}
    )
    await hass.async_block_till_done()
    assert done["data"]["api_key"] == "mine"


@pytest.fixture
async def entry(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={"api_key": "secret", "model": "nova-3"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_options(hass, entry, aioclient_mock):
    aioclient_mock.get(MODELS_URL, status=503)
    entity = stt.async_get_speech_to_text_entity(hass, ENTITY)
    assert entity.unique_id == f"{entry.entry_id}_stt"
    if hasattr(stt, "DEFAULT_AUDIO_PROCESSING"):  # not in older Home Assistant
        assert entity.audio_processing == stt.DEFAULT_AUDIO_PROCESSING
    assert "it" in entity.supported_languages and "zu" in entity.supported_languages

    form = await hass.config_entries.options.async_init(entry.entry_id)
    assert {str(key): key.default() for key in form["data_schema"].schema} == {
        "model": "nova-3",
        "smart_format": False,
        "punctuate": False,
        "numerals": True,
        "history": True,
        "save_audio": False,
        "sidebar": True,
        "price_live": 0.0077,
        "price_recorded": 0.0043,
    }
    options = {"model": "nova-2", "smart_format": True, "punctuate": False, "numerals": True}
    done = await hass.config_entries.options.async_configure(form["flow_id"], options)
    await hass.async_block_till_done()
    assert done["type"] is FlowResultType.CREATE_ENTRY
    entity = stt.async_get_speech_to_text_entity(hass, ENTITY)
    assert "zu" not in entity.supported_languages  # reloaded with the other model


async def test_device_opens_the_page(hass, entry):
    device = dr.async_get(hass).async_get(er.async_get(hass).async_get(ENTITY).device_id)
    assert device.configuration_url == "homeassistant://deepgram-streaming-tts"
    assert hass.states.get(ENTITY).name == "Deepgram Streaming"


async def test_change_key(hass, entry, aioclient_mock):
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
    assert entry.data == {"api_key": "next", "model": "nova-3"}


async def test_reauth(hass, entry, aioclient_mock):
    aioclient_mock.get(AUTH_URL, json={})
    form = await entry.start_reauth_flow(hass)
    assert form["step_id"] == "reauth_confirm"
    done = await hass.config_entries.flow.async_configure(form["flow_id"], {"api_key": "next"})
    await hass.async_block_till_done()
    assert done["reason"] == "reauth_successful"
    assert entry.data == {"api_key": "next", "model": "nova-3"}


@pytest.fixture
async def deepgram(hass, entry, monkeypatch):
    """A live endpoint; its ``status`` can be set to refuse."""
    pytest_socket.enable_socket()
    fake = {"status": 101, "query": None}

    async def live(request):
        fake["query"] = dict(request.query)
        if fake["status"] != 101:
            return web.Response(status=fake["status"])
        ws = web.WebSocketResponse()
        await ws.prepare(request)

        async def say(text, final):
            alternatives = [{"transcript": text}]
            await ws.send_json(
                {"type": "Results", "is_final": final, "channel": {"alternatives": alternatives}}
            )

        await ws.receive()
        await say("Accendi", False)
        await say("Accendi la luce", True)
        async for message in ws:
            if message.type is web.WSMsgType.TEXT:
                await say("in cucina.", True)
                await ws.send_json({"type": "Metadata"})
                await ws.close()
        return ws

    async def recorded(request):
        return web.Response(status=fake["status"])

    app = web.Application()
    app.router.add_get("/", live)
    app.router.add_post("/", recorded)
    runner = web.AppRunner(app, shutdown_timeout=0.1)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    # The costs are asked here too, and not found
    monkeypatch.setattr(
        "custom_components.deepgram_streaming_tts.api.API_URL", f"http://127.0.0.1:{port}/v1"
    )
    module = __import__("custom_components.deepgram_streaming_tts.stt", fromlist=["stt"])
    monkeypatch.setattr(
        module,
        "DeepgramClient",
        partial(
            module.DeepgramClient,
            live_url=f"ws://127.0.0.1:{port}/",
            recorded_url=f"http://127.0.0.1:{port}/",
        ),
    )
    yield fake
    await runner.cleanup()


async def speech():
    for _ in range(50):
        await asyncio.sleep(0.002)
        yield bytes(320)


async def test_turn(hass, deepgram):
    entity = stt.async_get_speech_to_text_entity(hass, ENTITY)
    result = await entity.internal_async_process_audio_stream(METADATA, speech())
    assert result == stt.SpeechResult(
        "Accendi la luce in cucina.", stt.SpeechResultState.SUCCESS
    )
    assert deepgram["query"]["language"] == "it"
    assert (await entity.async_process_audio_stream(METADATA, speech())) == result

    attributes = hass.states.get(ENTITY).attributes
    assert attributes["last_path"] == "streaming"
    assert attributes["last_audio_s"] == 0.5
    assert isinstance(attributes["last_connect_ms"], int)
    assert isinstance(attributes["last_finish_ms"], int)
    assert "cucina" not in str(attributes)


async def test_turn_with_progress(hass, deepgram):
    if not hasattr(stt, "PartialSpeechResult"):
        pytest.skip("this Home Assistant has no progress")
    entity = stt.async_get_speech_to_text_entity(hass, ENTITY)
    seen = [
        result
        async for result in entity.internal_async_process_audio_stream_with_progress(
            METADATA, speech()
        )
    ]
    assert seen == [
        stt.PartialSpeechResult("Accendi"),
        stt.PartialSpeechResult("Accendi la luce"),
        stt.PartialSpeechResult("Accendi la luce in cucina."),
        stt.SpeechResult("Accendi la luce in cucina.", stt.SpeechResultState.SUCCESS),
    ]


@pytest.mark.parametrize(("status", "reauth"), [(401, 1), (503, 0)])
async def test_failed_turn(hass, deepgram, status, reauth):
    deepgram["status"] = status
    entity = stt.async_get_speech_to_text_entity(hass, ENTITY)
    result = await entity.internal_async_process_audio_stream(METADATA, speech())
    await hass.async_block_till_done()
    assert result == stt.SpeechResult(None, stt.SpeechResultState.ERROR)
    assert hass.states.get(ENTITY).attributes["last_path"] is None
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == ["reauth"] * reauth
