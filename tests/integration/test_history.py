"""History, costs, voices and page, with a made-up Deepgram."""

import asyncio
import base64
import io
import json
import wave
from pathlib import Path

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant import config_entries
from homeassistant.components.config import config_entries as config_views
from homeassistant.components.frontend import DATA_PANELS
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_integration import (  # noqa: F401 - fixtures
    AUTH_URL,
    DOMAIN,
    ENTITY,
    LIVIA,
    FLUX_URL,
    MODELS_URL,
    THALIA,
    _custom,
    _frontend,
    deepgram,
    entry,
    get_entity,
    hear,
    seconds,
)

API = "https://api.deepgram.com/v1"
PROJECT = f"{API}/projects/p1"
PAGE = "deepgram-streaming-tts"
DENIED = {
    "category": "INSUFFICIENT_PERMISSIONS",
    "details": "The key needs the 'usage:read' scope for this",
}
NO_BILLING = {**DENIED, "details": "The key needs the 'billing:read' scope for this"}
COMMANDS = {
    "list": {},
    "subscribe": {},
    "voices": {},
    "account": {},
    "clear": {},
    "delete": {"turn_id": "0" * 16},
    "audio": {"turn_id": "0" * 16},
    "set_voice": {"voice": THALIA},
    "try": {"voice": THALIA},
}


@pytest.fixture(autouse=True)
def _account(_custom, monkeypatch, request):  # noqa: F811
    """No waiting for the costs, and a key without permissions."""
    from custom_components.deepgram_streaming_tts import history

    monkeypatch.setattr(history, "COST_DELAYS", (0, 0, 0))
    if "deepgram" not in request.fixturenames:  # which has a server for everything
        mock = request.getfixturevalue("aioclient_mock")
        mock.get(f"{API}/projects", status=403, json=DENIED)
        mock.get(MODELS_URL, status=503)
        mock.get(FLUX_URL, status=503)


def add(entry, text="La luce è accesa.", length=1, requests=("r1",), **facts):  # noqa: F811
    """Put a turn in the history as the entity does, and return it."""
    from custom_components.deepgram_streaming_tts import client

    record = client.Record(
        text=text, sentences=1, characters=1000, audio_s=length, first_ms=400, **facts
    )
    record.request_ids = list(requests)
    record.audio.extend(bytes(length * client.BYTES_PER_SECOND))
    entry.runtime_data.async_add(record, LIVIA)
    return entry.runtime_data.turns[-1]


async def settle(hass):
    await hass.async_block_till_done(wait_background_tasks=True)


async def set_options(hass, entry, **options):  # noqa: F811
    hass.config_entries.async_update_entry(entry, options={**entry.options, **options})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass)


def allow_costs(aioclient_mock, **answer):
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API}/projects", json={"projects": [{"project_id": "p1"}]})
    aioclient_mock.get(f"{PROJECT}/requests/r1", **answer)


def cost(usd):
    return {"json": {"response": {"details": {"usd": usd}}}}


@pytest.mark.parametrize(
    ("answer", "usd"),
    [
        (cost(0.5)["json"], 0.5),  # what Deepgram sends
        ({"request": cost(0.5)["json"]}, 0.5),  # what it documents
        (None, None),  # a request it does not know, or not yet
        ({"request": None}, None),
    ],
)
async def test_answer_with_the_cost(hass, aioclient_mock, answer, usd):
    from custom_components.deepgram_streaming_tts import api

    allow_costs(aioclient_mock, text=json.dumps(answer))
    assert await api.DeepgramAccount(hass, "k").async_cost("r1") == usd


def folder(hass):
    return Path(hass.config.path(DOMAIN, "audio"))


@pytest.fixture
async def ask(hass, entry, hass_ws_client):  # noqa: F811
    client = await hass_ws_client(hass)

    async def ask(command, **data):
        await client.send_json_auto_id({"type": f"{DOMAIN}/{command}", **data})
        return await client.receive_json()

    ask.client = client
    return ask


async def test_a_turn_is_kept(hass, deepgram, entry, hass_storage):  # noqa: F811
    await hear(hass, "Prima frase. Sono le 9:30.")
    deepgram["status"] = 503
    with pytest.raises(HomeAssistantError):
        await hear(hass, "Altra frase.")
    good, bad = entry.runtime_data.turns
    assert (good["text"], good["voice"]) == ("Prima frase. Sono le 9:30.", LIVIA)
    assert (good["sentences"], good["audio_s"], good["error"]) == (2, 2, None)
    assert sorted(good["request_ids"]) == ["r1", "r2"]
    # What was sent counts, with the number written out
    assert good["characters"] == sum(map(len, deepgram["asked"][:2]))
    assert good["estimate"] == pytest.approx(good["characters"] * 0.03 / 1000)
    assert (bad["text"], bad["error"]) == ("Altra frase.", "Deepgram answered HTTP 503")
    assert (bad["estimate"], bad["first_ms"], bad["request_ids"]) == (0, None, [])
    [total] = entry.runtime_data.totals.values()
    assert (total["turns"], total["failures"], total["billed"]) == (2, 1, 1)

    assert await hass.config_entries.async_unload(entry.entry_id)
    saved = hass_storage[f"{DOMAIN}.history"]["data"]
    assert [turn["id"] for turn in saved["turns"]] == [good["id"], bad["id"]]
    assert "secret" not in json.dumps(saved)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert [turn["id"] for turn in entry.runtime_data.turns] == [good["id"], bad["id"]]


async def test_a_stopped_text_is_kept(hass, deepgram, entry):  # noqa: F811
    deepgram["gate"] = asyncio.Event()

    async def writer():
        yield "Prima frase. Ultima frase."

    entity = get_entity(hass)
    speech = entity._wav(writer(), LIVIA)
    await anext(speech)
    await anext(speech)
    await speech.aclose()
    deepgram["gate"].set()
    [turn] = entry.runtime_data.turns
    assert turn["error"] == "Stopped before the end"
    assert turn["characters"] == len("Prima frase.")


async def test_an_error_of_the_history_does_not_touch_the_speech(
    hass, deepgram, entry, monkeypatch, caplog  # noqa: F811
):
    def broken(*_):
        raise ValueError("parola segreta")

    monkeypatch.setattr(entry.runtime_data, "_add", broken)
    _, sound = await hear(hass, "Prima frase.")
    assert seconds(sound) == pytest.approx(1, abs=0.1)
    assert "not kept in the history (ValueError)" in caplog.text
    assert "segreta" not in caplog.text


async def test_trimming_keeps_the_totals(hass, entry):  # noqa: F811
    history = entry.runtime_data
    ids = [add(entry, repeats=1)["id"] for _ in range(205)]
    assert [turn["id"] for turn in history.turns] == ids[-200:]
    [total] = history.totals.values()
    assert (total["turns"], total["characters"], total["repeats"]) == (205, 205000, 205)
    assert total["estimate"] == pytest.approx(205 * 0.03)

    history.totals |= {f"20{year}-01": dict(total) for year in range(60, 90)}
    add(entry)
    assert len(history.totals) == 24
    assert min(history.totals) == "2066-01"


async def test_audio(hass, entry, ask):  # noqa: F811
    turn = add(entry)
    await settle(hass)
    assert not turn["audio"] and not folder(hass).exists()

    await set_options(hass, entry, save_audio=True)
    ids = [add(entry)["id"] for _ in range(52)]
    long = add(entry, length=61)
    await settle(hass)
    assert not long["audio"]
    # The last 50 turns, of which the long one has none
    assert {file.stem for file in folder(hass).iterdir()} == set(ids[-49:])
    assert (await ask("audio", turn_id=ids[0]))["error"]["code"] == "not_found"
    answer = await ask("audio", turn_id=ids[-1])
    with wave.open(io.BytesIO(base64.b64decode(answer["result"]["wav"]))) as wav:
        assert wav.getnframes() == 24000

    assert (await ask("delete", turn_id=ids[-1]))["success"]
    assert not (folder(hass) / f"{ids[-1]}.wav").exists()

    await set_options(hass, entry, save_audio=False)
    assert not folder(hass).parent.exists()
    assert entry.runtime_data.turns
    assert not any(turn["audio"] for turn in entry.runtime_data.turns)


async def test_the_saved_audio_is_what_was_spoken(hass, deepgram, entry, ask):  # noqa: F811
    await set_options(hass, entry, save_audio=True)
    await hear(hass, "Prima frase. Seconda frase.")
    await settle(hass)
    [turn] = entry.runtime_data.turns
    answer = await ask("audio", turn_id=turn["id"])
    assert seconds(base64.b64decode(answer["result"]["wav"])) == 2


@pytest.mark.parametrize("turn_id", ["../../secrets", "0" * 16 + "\n", "0" * 15 + "/", ""])
async def test_only_our_ids_reach_the_disk(hass, entry, ask, turn_id):  # noqa: F811
    from custom_components.deepgram_streaming_tts import history

    for command in ("audio", "delete"):
        answer = await ask(command, turn_id=turn_id)
        assert answer["error"]["code"] == "invalid_format"
    assert await entry.runtime_data.async_get_audio(turn_id) is None
    with pytest.raises(ValueError):
        history._file(folder(hass), turn_id)


async def test_clear(hass, entry, ask, hass_storage):  # noqa: F811
    await set_options(hass, entry, save_audio=True)
    add(entry)
    await settle(hass)
    assert folder(hass).exists()
    assert (await ask("clear"))["success"]
    assert (entry.runtime_data.turns, entry.runtime_data.totals) == ([], {})
    assert not folder(hass).exists()
    assert f"{DOMAIN}.history" not in hass_storage


async def test_clear_while_the_audio_is_being_saved(hass, entry, ask):  # noqa: F811
    await set_options(hass, entry, save_audio=True)
    for _ in range(3):
        add(entry)
    await entry.runtime_data.async_clear()
    await settle(hass)
    assert not folder(hass).exists()


async def test_history_off_deletes_everything(hass, entry, ask, hass_storage):  # noqa: F811
    from custom_components.deepgram_streaming_tts.client import Record

    await set_options(hass, entry, save_audio=True)
    add(entry)
    await settle(hass)
    await set_options(hass, entry, history=False)
    assert not folder(hass).exists()
    assert f"{DOMAIN}.history" not in hass_storage
    entry.runtime_data.async_add(Record(), LIVIA)
    result = (await ask("list"))["result"]
    assert (result["turns"], result["settings"]["history"]) == ([], False)


async def test_the_page_stays_during_a_reload(hass, entry, aioclient_mock):  # noqa: F811
    seen = []

    @callback
    def look(_):
        panel = hass.data[DATA_PANELS].get(PAGE)
        seen.append(panel and panel.to_response()["title"])

    hass.bus.async_listen("panels_updated", look)
    await set_options(hass, entry, price=0.5)
    await set_options(hass, entry, sidebar=False)
    await set_options(hass, entry, sidebar=True)
    assert seen == ["Deepgram TTS", None, "Deepgram TTS"]

    disabled = config_entries.ConfigEntryDisabler.USER
    await hass.config_entries.async_set_disabled_by(entry.entry_id, disabled)
    assert PAGE not in hass.data[DATA_PANELS]
    await hass.config_entries.async_set_disabled_by(entry.entry_id, None)
    assert PAGE in hass.data[DATA_PANELS]
    await hass.config_entries.async_set_disabled_by(entry.entry_id, disabled)
    await hass.config_entries.async_remove(entry.entry_id)
    assert PAGE not in hass.data[DATA_PANELS]


async def test_the_flows_as_the_page_uses_them(
    hass, entry, hass_client, hass_ws_client, aioclient_mock  # noqa: F811
):
    config_views.async_setup(hass)  # the whole component needs more packages
    client = await hass_client()
    page = await hass_ws_client(hass)
    await page.send_json_auto_id({"type": f"{DOMAIN}/list"})
    entry_id = (await page.receive_json())["result"]["entry_id"]
    assert entry_id == entry.entry_id

    async def post(path, data):
        response = await client.post(f"/api/config/config_entries/{path}", json=data)
        return response.status, await response.json()

    _, form = await post("options/flow", {"handler": entry_id})
    fields = {field["name"]: field for field in form["data_schema"]}
    kinds = {name: next(iter(field["selector"])) for name, field in fields.items()}
    assert set(kinds.values()) == {"boolean", "number", "select"}
    assert fields["history"]["default"] is True
    answers = {name: field["default"] for name, field in fields.items()}
    path = f"options/flow/{form['flow_id']}"
    status, body = await post(path, answers | {"price": -1})
    assert status == 400 and "price" in body["errors"]
    status, done = await post(path, answers | {"sidebar": False})
    await settle(hass)
    assert (status, done["type"]) == (200, "create_entry")
    assert hass.data[DATA_PANELS][PAGE].to_response()["title"] is None

    aioclient_mock.get(AUTH_URL, status=401)
    _, form = await post("flow", {"handler": DOMAIN, "entry_id": entry_id})
    assert (form["step_id"], form["data_schema"][0]["selector"]["text"]["type"]) == (
        "reconfigure",
        "password",
    )
    _, form = await post(f"flow/{form['flow_id']}", {"api_key": "bad"})
    assert form["errors"] == {"base": "invalid_auth"}
    response = await client.delete(f"/api/config/config_entries/flow/{form['flow_id']}")
    assert response.status == 200
    assert not hass.config_entries.flow.async_progress()


async def test_remove_deletes_everything(hass, entry, aioclient_mock, hass_storage):  # noqa: F811
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API}/projects", status=403, json=DENIED)
    aioclient_mock.get(MODELS_URL, json=MODELS)
    await set_options(hass, entry, save_audio=True)
    add(entry)
    await settle(hass)
    assert PAGE in hass.data[DATA_PANELS]
    assert f"{DOMAIN}.voices" in hass_storage
    await hass.config_entries.async_remove(entry.entry_id)
    await settle(hass)
    assert PAGE not in hass.data[DATA_PANELS]
    assert not folder(hass).parent.exists()
    assert not [name for name in hass_storage if name.startswith(DOMAIN)]


async def test_commands_are_for_administrators(
    hass, entry, hass_ws_client, hass_read_only_access_token  # noqa: F811
):
    client = await hass_ws_client(hass, hass_read_only_access_token)
    turn = add(entry)
    for command, data in COMMANDS.items():
        await client.send_json_auto_id({"type": f"{DOMAIN}/{command}", **data})
        assert (await client.receive_json())["error"]["code"] == "unauthorized"
    assert entry.runtime_data.turns == [turn]


async def test_commands_without_the_entry(hass, entry, ask):  # noqa: F811
    assert await hass.config_entries.async_unload(entry.entry_id)
    for command, data in COMMANDS.items():
        if command != "subscribe":
            assert (await ask(command, **data))["error"]["code"] == "not_found"


async def test_live_updates_survive_a_reload(hass, entry, ask):  # noqa: F811
    assert (await ask("subscribe"))["success"]
    turn = add(entry)
    event = (await ask.client.receive_json())["event"]
    assert (event["turn"]["id"], len(event["totals"])) == (turn["id"], 1)
    await set_options(hass, entry, price=0.5)
    assert (await ask.client.receive_json())["event"] == {}
    add(entry)
    event = (await ask.client.receive_json())["event"]
    assert event["turn"]["estimate"] == pytest.approx(0.5)


async def test_real_cost_replaces_the_estimate(hass, entry, aioclient_mock):  # noqa: F811
    allow_costs(aioclient_mock, **cost(0.0005))
    turn = add(entry)
    await settle(hass)
    assert turn["usd"] == 0.0005
    [total] = entry.runtime_data.totals.values()
    assert (total["real_turns"], total["real"]) == (1, 0.0005)
    assert total["real_estimate"] == pytest.approx(total["estimate"])


async def test_cost_that_comes_late(hass, entry, aioclient_mock):  # noqa: F811
    allow_costs(aioclient_mock, status=404)
    turn = add(entry)
    await settle(hass)
    calls = [call for call in aioclient_mock.mock_calls if "/requests/" in str(call[1])]
    assert len(calls) == 3 and turn["usd"] is None  # tried, but not for ever

    allow_costs(aioclient_mock, **cost(0.0005))
    entry.runtime_data.async_update_costs()
    await settle(hass)
    assert turn["usd"] == 0.0005


async def test_the_cost_of_every_request_is_needed(hass, entry, aioclient_mock):  # noqa: F811
    allow_costs(aioclient_mock, **cost(0.0005))
    aioclient_mock.get(f"{PROJECT}/requests/r2", status=404)
    turn = add(entry, requests=("r1", "r2"))
    unknown = add(entry, requests=("r1", None))
    await settle(hass)
    assert (turn["usd"], unknown["usd"]) == (None, None)

    allow_costs(aioclient_mock, **cost(0.0005))
    aioclient_mock.get(f"{PROJECT}/requests/r2", **cost(0.0002))
    entry.runtime_data.async_update_costs()
    await settle(hass)
    assert turn["usd"] == pytest.approx(0.0007)
    assert unknown["usd"] is None


async def test_key_without_permissions(hass, entry, ask, aioclient_mock, caplog):  # noqa: F811
    allow_costs(aioclient_mock, status=403, json=DENIED)
    aioclient_mock.get(f"{PROJECT}/usage/breakdown", status=403, json=DENIED)
    aioclient_mock.get(f"{PROJECT}/billing/breakdown", status=403, json=NO_BILLING)
    aioclient_mock.get(f"{PROJECT}/balances", status=403, json=NO_BILLING)

    def asked(what):
        return sum(what in str(call[1]) for call in aioclient_mock.mock_calls)

    turns = [add(entry)]
    await settle(hass)
    turns.append(add(entry))
    await settle(hass)
    assert [turn["usd"] for turn in turns] == [None, None]
    assert asked("/requests/") == 1  # not again for each turn

    figures = (await ask("account"))["result"]
    assert figures["missing"] == ["billing:read", "usage:read"]
    assert (figures["usd"], figures["usage"], figures["balances"]) == (None, None, None)
    assert not figures["failed"]
    await ask("account")
    assert asked("/balances") == 1
    assert not [r for r in caplog.records if r.name.startswith("custom_components") and r.levelno > 20]
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)

    # The key has been changed at Deepgram: the refresh button asks again
    allow_costs(aioclient_mock, **cost(0.0005))
    days = [{"dollars": 1.5, "grouping": {}}, {"dollars": 0.25, "grouping": {}}]
    aioclient_mock.get(f"{PROJECT}/billing/breakdown", json={"results": days})
    hours = {"hours": 2, "requests": 7, "tts_characters": 90}
    aioclient_mock.get(f"{PROJECT}/usage/breakdown", json={"results": [hours, hours]})
    balances = [{"amount": 187.5, "units": "usd"}]
    aioclient_mock.get(f"{PROJECT}/balances", json={"balances": balances})
    figures = (await ask("account", refresh=True))["result"]
    assert figures == {
        "balances": balances,
        "usd": 1.75,
        "usage": {"hours": 4, "requests": 14, "tts_characters": 180},
        "failed": False,
        "missing": [],
    }
    await settle(hass)
    assert [turn["usd"] for turn in turns] == [0.0005, 0.0005]


async def test_only_one_permission(hass, entry, ask, aioclient_mock):  # noqa: F811
    allow_costs(aioclient_mock, **cost(0.0005))
    aioclient_mock.get(f"{PROJECT}/usage/breakdown", json={"results": "odd"})
    aioclient_mock.get(f"{PROJECT}/billing/breakdown", status=403, text="no")
    aioclient_mock.get(f"{PROJECT}/balances", status=500)
    figures = (await ask("account"))["result"]
    assert (figures["missing"], figures["failed"]) == (["billing:read"], True)
    turn = add(entry)
    await settle(hass)
    assert turn["usd"] == 0.0005


def listed(name, languages, architecture="aura-2", accent="Italian"):
    return {
        "canonical_name": name,
        "architecture": architecture,
        "languages": languages,
        "metadata": {"accent": accent},
    }


MODELS = {
    "stt": [{"canonical_name": "nova-3-general", "architecture": "nova-3"}],
    "tts": [
        listed("aura-asteria-en", ["en", "en-US"], "aura", "American"),
        listed("aura-2-nuova-it", ["it", "it-IT"]),
        listed(LIVIA, ["it", "it-IT"], accent="<b>"),
        listed("aura-3-domani-it", ["it"], "aura-3"),
        listed("aura-2-../../x-it", ["it"]),
    ],
}


FLUX_MODELS = {
    "tts": [
        listed("flux-chiara-it", ["it"], "flux-tts"),
        listed("flux-sofia-sv", ["sv"], "flux-tts", "Swedish"),
        listed("flux-domani-it", ["it"], "flux-3"),
        listed("aura-2-falsa-it", ["it"]),
    ],
}


async def test_voices(hass, entry, ask, aioclient_mock, hass_storage):  # noqa: F811
    names = [item["voice"] for item in (await ask("voices"))["result"]]
    assert {LIVIA, THALIA} < set(names)  # those built in, with Deepgram out of reach

    aioclient_mock.clear_requests()
    aioclient_mock.get(MODELS_URL, json=MODELS)
    aioclient_mock.get(FLUX_URL, json=FLUX_MODELS)
    assert (await ask("voices"))["result"] == [
        {"voice": LIVIA, "label": "Livia", "language": "it"},
        {"voice": "aura-2-nuova-it", "label": "Nuova (Italian)", "language": "it"},
        {"voice": "flux-chiara-it", "label": "Chiara (Italian, Flux)", "language": "it"},
        {"voice": "flux-sofia-sv", "label": "Sofia (Swedish, Flux)", "language": "sv"},
        {"voice": "aura-asteria-en", "label": "Asteria (American, Aura 1)", "language": "en"},
    ]
    assert "Authorization" not in aioclient_mock.mock_calls[-1][3]
    await ask("voices")
    assert aioclient_mock.call_count == 2  # not read at each visit
    for wrong in ("aura-3-domani-it", "nova-3-general", ""):
        assert (await ask("set_voice", voice=wrong))["error"]["code"] == "not_found"
        assert (await ask("try", voice=wrong))["error"]["code"] == "not_found"
    entity = get_entity(hass)
    assert (await ask("set_voice", voice="aura-2-nuova-it"))["success"]
    assert entry.options == {"voice": "aura-2-nuova-it"}
    assert entity is get_entity(hass)  # no reload: a speech would stop
    assert entity.default_options == {"voice": "aura-2-nuova-it"}
    assert entity.async_get_supported_voices("it")[0].voice_id == "aura-2-nuova-it"
    assert "fr" not in entity.supported_languages
    assert "sv" in entity.supported_languages  # only Flux speaks it

    # After a restart without Deepgram there is the last good list
    hass.data.pop(f"{DOMAIN}_voices")
    aioclient_mock.clear_requests()
    aioclient_mock.get(MODELS_URL, exc=TimeoutError)
    aioclient_mock.get(f"{API}/projects", status=403, json=DENIED)
    await set_options(hass, entry)
    assert len((await ask("voices"))["result"]) == 5

    # When only one list can be read, the voices of the other stay
    aioclient_mock.clear_requests()
    aioclient_mock.get(MODELS_URL, status=503)
    aioclient_mock.get(FLUX_URL, json={"tts": [listed("flux-vito-it", ["it"], "flux-tts")]})
    names = [item["voice"] for item in (await ask("voices"))["result"]]
    assert names == [LIVIA, "aura-2-nuova-it", "flux-vito-it", "aura-asteria-en"]


async def test_flux_alone(hass, entry, ask, aioclient_mock):  # noqa: F811
    aioclient_mock.clear_requests()
    aioclient_mock.get(MODELS_URL, status=503)
    aioclient_mock.get(FLUX_URL, json=FLUX_MODELS)
    names = [item["voice"] for item in (await ask("voices"))["result"]]
    assert {LIVIA, THALIA, "flux-chiara-it"} < set(names)  # Aura's are those built in


async def test_flux_has_its_price(hass, deepgram, entry):  # noqa: F811
    await hear(hass, "Sono le 9:30.", voice="flux-chiara-it")
    [turn] = entry.runtime_data.turns
    assert deepgram["asked"] == ["Sono le 9:30."]
    assert turn["estimate"] == pytest.approx(13 * 0.045 / 1000)


async def test_try(hass, deepgram, entry, ask):  # noqa: F811
    answer = await ask("try", voice=THALIA)
    with wave.open(io.BytesIO(base64.b64decode(answer["result"]["wav"]))) as wav:
        assert wav.getnframes() == 24000
    assert deepgram["voices"] == [THALIA]
    [turn] = entry.runtime_data.turns  # it costs, so it is in the list
    assert (turn["voice"], turn["text"]) == (THALIA, deepgram["asked"][0])
    deepgram["status"] = 503
    answer = await ask("try", voice=THALIA)
    assert answer["error"]["code"] == "home_assistant_error"


async def test_saved_data_that_cannot_be_read(hass, hass_storage):
    hass_storage[f"{DOMAIN}.history"] = {"version": 1, "data": {"turns": [{"id": 5}]}}
    hass_storage[f"{DOMAIN}.voices"] = {"version": 1, "data": {LIVIA: 5}}
    broken = MockConfigEntry(domain=DOMAIN, data={"api_key": "secret", "voice": LIVIA})
    broken.add_to_hass(hass)
    assert await hass.config_entries.async_setup(broken.entry_id)
    assert broken.runtime_data.turns == []
    assert "it" in get_entity(hass).supported_languages


async def test_page(hass, entry, hass_client_no_auth):  # noqa: F811
    panel = hass.data[DATA_PANELS][PAGE].to_response()
    assert (panel["title"], panel["require_admin"]) == ("Deepgram TTS", True)
    assert panel["config_panel_domain"] is None
    client = await hass_client_no_auth()
    url = panel["config"]["_panel_custom"]["module_url"]
    version = json.loads(
        (Path(__file__).parents[2] / f"custom_components/{DOMAIN}/manifest.json").read_text()
    )["version"]
    assert f"?v={version}-" in url
    response = await client.get(url)
    assert response.status == 200
    text = await response.text()
    assert "innerHTML" not in text
    assert "deepgram-streaming-tts-panel" in text

    await set_options(hass, entry, sidebar=False)
    assert hass.data[DATA_PANELS][PAGE].to_response()["title"] is None
    assert await async_setup_component(hass, DOMAIN, {})
