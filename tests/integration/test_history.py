"""History, costs, models and page, with a made-up Deepgram."""

import asyncio
import base64
import io
import json
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant import config_entries
from homeassistant.components import stt
from homeassistant.components.config import config_entries as config_views
from homeassistant.components.frontend import DATA_PANELS
from homeassistant.core import callback
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_integration import (  # noqa: F401 - fixtures
    AUTH_URL,
    DOMAIN,
    ENTITY,
    METADATA,
    MODELS_URL,
    _custom,
    _frontend,
    deepgram,
    entry,
    speech,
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
    "models": {},
    "account": {},
    "clear": {},
    "delete": {"turn_id": "0" * 16},
    "audio": {"turn_id": "0" * 16},
    "set_model": {"model": "nova-2"},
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


def client_module():
    from custom_components.deepgram_streaming_tts import client

    return client


def add(entry, text="accendi la luce", seconds=6, **facts):  # noqa: F811
    """Put a turn in the history as the entity does, and return it."""
    client = client_module()
    record = client.Record(text=text, live_s=seconds, live_request_id="r1", **facts)
    record.audio.extend(bytes(seconds * client.BYTES_PER_SECOND))
    record.pieces = [client.Piece(text, 0.9, [("accendi", 0.8), ("luce", 0.6)])]
    entry.runtime_data.async_add(record, client.Options("nova-3", "it"))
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
    return {"json": {"response": {"details": {"usd": usd, "duration": 6}}}}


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

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{api.API_URL}/projects", json={"projects": [{"project_id": "p1"}]})
    aioclient_mock.get(f"{api.API_URL}/projects/p1/requests/r1", text=json.dumps(answer))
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
    entity = stt.async_get_speech_to_text_entity(hass, ENTITY)
    await entity.internal_async_process_audio_stream(METADATA, speech())
    deepgram["status"] = 503
    await entity.internal_async_process_audio_stream(METADATA, speech())
    good, bad = entry.runtime_data.turns
    assert (good["text"], good["path"], good["error"]) == (
        "Accendi la luce in cucina.",
        "streaming",
        None,
    )
    assert [piece["text"] for piece in good["pieces"]] == ["Accendi la luce", "in cucina."]
    assert (good["model"], good["language"], good["numerals"]) == ("nova-3", "it", True)
    assert good["estimate"] == pytest.approx(0.5 / 60 * 0.0077)
    assert (bad["text"], bad["path"], bad["error"]) == (
        "",
        "fallback",
        "Deepgram answered HTTP 503",
    )
    assert bad["estimate"] == 0
    [total] = entry.runtime_data.totals.values()
    assert (total["turns"], total["failures"], total["billed"]) == (2, 1, 1)

    assert await hass.config_entries.async_unload(entry.entry_id)
    saved = hass_storage[f"{DOMAIN}.history"]["data"]
    assert [turn["id"] for turn in saved["turns"]] == [good["id"], bad["id"]]
    assert "secret" not in json.dumps(saved)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert [turn["id"] for turn in entry.runtime_data.turns] == [good["id"], bad["id"]]


async def test_an_abandoned_turn_is_not_kept(hass, deepgram, entry):  # noqa: F811
    async def endless():
        while True:
            await asyncio.sleep(0.01)
            yield bytes(320)

    entity = stt.async_get_speech_to_text_entity(hass, ENTITY)
    task = asyncio.create_task(entity.async_process_audio_stream(METADATA, endless()))
    await asyncio.sleep(0.1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert entry.runtime_data.turns == []


async def test_an_error_of_the_history_does_not_touch_the_turn(
    hass, deepgram, entry, monkeypatch, caplog  # noqa: F811
):
    def broken(*_):
        raise ValueError("parola segreta")

    monkeypatch.setattr(entry.runtime_data, "_add", broken)
    entity = stt.async_get_speech_to_text_entity(hass, ENTITY)
    result = await entity.internal_async_process_audio_stream(METADATA, speech())
    assert result.result is stt.SpeechResultState.SUCCESS
    assert "not kept in the history (ValueError)" in caplog.text
    assert "segreta" not in caplog.text


async def test_trimming_keeps_the_totals(hass, entry):  # noqa: F811
    history = entry.runtime_data
    ids = [add(entry)["id"] for _ in range(205)]
    assert [turn["id"] for turn in history.turns] == ids[-200:]
    [total] = history.totals.values()
    assert total["turns"] == 205
    assert total["estimate"] == pytest.approx(205 * 0.1 * 0.0077)

    history.totals |= {f"20{year}-01": dict(total) for year in range(60, 90)}
    add(entry)
    assert len(history.totals) == 24
    assert min(history.totals) == "2066-01"


async def test_audio(hass, entry, ask):  # noqa: F811
    turn = add(entry)
    await settle(hass)
    assert not turn["audio"] and not folder(hass).exists()

    await set_options(hass, entry, save_audio=True)
    ids = [add(entry, seconds=1)["id"] for _ in range(52)]
    long = add(entry, seconds=61)
    await settle(hass)
    assert not long["audio"]
    # The last 50 turns, of which the long one has none
    assert {file.stem for file in folder(hass).iterdir()} == set(ids[-49:])
    assert (await ask("audio", turn_id=ids[0]))["error"]["code"] == "not_found"
    answer = await ask("audio", turn_id=ids[-1])
    with wave.open(io.BytesIO(base64.b64decode(answer["result"]["wav"]))) as wav:
        assert wav.getnframes() == 16000

    assert (await ask("delete", turn_id=ids[-1]))["success"]
    assert not (folder(hass) / f"{ids[-1]}.wav").exists()

    await set_options(hass, entry, save_audio=False)
    assert not folder(hass).parent.exists()
    assert entry.runtime_data.turns
    assert not any(turn["audio"] for turn in entry.runtime_data.turns)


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
    await set_options(hass, entry, save_audio=True)
    add(entry)
    await settle(hass)
    await set_options(hass, entry, history=False)
    assert not folder(hass).exists()
    assert f"{DOMAIN}.history" not in hass_storage
    client = client_module()
    entry.runtime_data.async_add(client.Record(), client.Options("nova-3", "it"))
    result = (await ask("list"))["result"]
    assert (result["turns"], result["settings"]["history"]) == ([], False)


async def test_the_page_stays_during_a_reload(hass, entry, aioclient_mock):  # noqa: F811
    seen = []

    @callback
    def look(_):
        panel = hass.data[DATA_PANELS].get(PAGE)
        seen.append(panel and panel.to_response()["title"])

    hass.bus.async_listen("panels_updated", look)
    await set_options(hass, entry, price_live=0.5)
    await set_options(hass, entry, sidebar=False)
    await set_options(hass, entry, sidebar=True)
    assert seen == ["Deepgram", None, "Deepgram"]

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
    status, body = await post(path, answers | {"price_live": -1})
    assert status == 400 and "price_live" in body["errors"]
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


async def test_remove_deletes_everything(hass, entry, hass_storage):  # noqa: F811
    await set_options(hass, entry, save_audio=True)
    add(entry)
    await settle(hass)
    assert PAGE in hass.data[DATA_PANELS]
    await hass.config_entries.async_remove(entry.entry_id)
    await settle(hass)
    assert PAGE not in hass.data[DATA_PANELS]
    assert not folder(hass).parent.exists()
    assert f"{DOMAIN}.history" not in hass_storage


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
    await set_options(hass, entry, price_live=0.5)
    assert (await ask.client.receive_json())["event"] == {}
    add(entry)
    event = (await ask.client.receive_json())["event"]
    assert event["turn"]["estimate"] == pytest.approx(0.05)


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


async def test_fallback_needs_both_costs(hass, entry, aioclient_mock):  # noqa: F811
    allow_costs(aioclient_mock, **cost(0.0005))
    aioclient_mock.get(f"{PROJECT}/requests/r2", status=404)
    turn = add(entry, path="fallback", recorded_s=6, recorded_request_id="r2")
    await settle(hass)
    assert turn["estimate"] == pytest.approx(0.1 * (0.0077 + 0.0043))
    assert turn["usd"] is None

    allow_costs(aioclient_mock, **cost(0.0005))
    aioclient_mock.get(f"{PROJECT}/requests/r2", **cost(0.0002))
    entry.runtime_data.async_update_costs()
    await settle(hass)
    assert turn["usd"] == pytest.approx(0.0007)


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


def listed(name, languages, architecture="nova-3", ways=("streaming", "batch")):
    return [
        {
            "canonical_name": name,
            "architecture": architecture,
            "languages": languages,
            "streaming": way == "streaming",
            "batch": way == "batch",
        }
        for way in ways
    ]


MODELS = {
    "stt": [
        *listed("nova-3-general", ["it"]),
        *listed("nova-3-medical", ["en", "en-US", "multi"], ways=["streaming"]),
        *listed("nova-3-medical", ["en-GB", "de"], ways=["batch"]),
        *listed("nova-3-live", ["en"], ways=["streaming"]),
        *listed("nova-4", ["it"], "nova-4"),
    ]
}


async def test_models(hass, entry, ask, aioclient_mock):  # noqa: F811
    aioclient_mock.clear_requests()
    aioclient_mock.get(MODELS_URL, json=MODELS)
    assert (await ask("models"))["result"] == [
        {"model": "nova-3", "lost": []},
        {"model": "nova-2", "lost": []},
        {"model": "nova-3-medical", "lost": []},
    ]
    assert "Authorization" not in aioclient_mock.mock_calls[-1][3]
    answer = await ask("set_model", model="nova-4")
    assert answer["error"]["code"] == "not_found"
    assert (await ask("set_model", model="nova-3-medical"))["success"]
    assert entry.options == {"model": "nova-3-medical", "languages": ["en"]}
    entity = stt.async_get_speech_to_text_entity(hass, ENTITY)
    assert entity.supported_languages == ["en"]

    # The list is not there any more, the model in use still is
    hass.data.pop(f"{DOMAIN}_models")
    aioclient_mock.clear_requests()
    aioclient_mock.get(MODELS_URL, exc=TimeoutError)
    await set_options(hass, entry)
    entity = stt.async_get_speech_to_text_entity(hass, ENTITY)
    assert entity.supported_languages == ["en"]
    assert "nova-3-medical" in [item["model"] for item in (await ask("models"))["result"]]
    form = await hass.config_entries.options.async_init(entry.entry_id)
    done = await hass.config_entries.options.async_configure(
        form["flow_id"], {"model": "nova-3-medical"}
    )
    await settle(hass)
    assert done["data"]["languages"] == ["en"]

    assert (await ask("set_model", model="nova-3"))["success"]
    assert "languages" not in entry.options


async def test_model_chosen_in_the_options(hass, entry, aioclient_mock):  # noqa: F811
    aioclient_mock.clear_requests()
    aioclient_mock.get(MODELS_URL, json=MODELS)
    form = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        form["flow_id"], {"model": "nova-3-medical", "save_audio": True}
    )
    await settle(hass)
    assert entry.options["languages"] == ["en"]
    assert entry.options["save_audio"] is True


async def test_assistants_that_lose_the_engine(hass, entry, ask, aioclient_mock, monkeypatch):  # noqa: F811
    from custom_components.deepgram_streaming_tts import panel

    monkeypatch.setattr(panel, "_pipelines", lambda *_: [("Casa", "it"), ("Home", "en")])
    aioclient_mock.clear_requests()
    aioclient_mock.get(MODELS_URL, json=MODELS)
    lost = {item["model"]: item["lost"] for item in (await ask("models"))["result"]}
    assert lost == {"nova-3": [], "nova-2": [], "nova-3-medical": ["Casa"]}


async def test_pipelines_that_use_the_entity(hass, entry, monkeypatch):  # noqa: F811
    from custom_components.deepgram_streaming_tts import panel

    # The real one needs packages that the tests do not install
    pipelines = [
        SimpleNamespace(name="Casa", stt_engine=ENTITY, stt_language="it", language="it"),
        SimpleNamespace(name="Altro", stt_engine="stt.other", stt_language="it", language="it"),
    ]
    module = SimpleNamespace(async_get_pipelines=lambda _: pipelines)
    monkeypatch.setitem(sys.modules, "homeassistant.components.assist_pipeline", module)
    assert panel._pipelines(hass, entry) == []
    hass.config.components.add("assist_pipeline")
    assert panel._pipelines(hass, entry) == [("Casa", "it")]


async def test_upgrade_from_0_1_0(hass, aioclient_mock):
    options = {"model": "nova-2", "smart_format": True, "punctuate": False, "numerals": False}
    old = MockConfigEntry(
        domain=DOMAIN, data={"api_key": "secret", "model": "nova-3"}, options=options
    )
    old.add_to_hass(hass)
    assert await hass.config_entries.async_setup(old.entry_id)
    await settle(hass)
    assert old.options == options
    assert old.runtime_data.enabled
    entity = stt.async_get_speech_to_text_entity(hass, ENTITY)
    assert "zu" not in entity.supported_languages
    # Setting up reads nothing from the network
    assert aioclient_mock.mock_calls == []


async def test_saved_data_that_cannot_be_read(hass, hass_storage):
    hass_storage[f"{DOMAIN}.history"] = {"version": 1, "data": {"turns": [{"id": 5}]}}
    broken = MockConfigEntry(domain=DOMAIN, data={"api_key": "secret", "model": "nova-3"})
    broken.add_to_hass(hass)
    assert await hass.config_entries.async_setup(broken.entry_id)
    assert broken.runtime_data.turns == []


async def test_page(hass, entry, hass_client_no_auth):  # noqa: F811
    panel = hass.data[DATA_PANELS][PAGE].to_response()
    assert (panel["title"], panel["require_admin"]) == ("Deepgram", True)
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
