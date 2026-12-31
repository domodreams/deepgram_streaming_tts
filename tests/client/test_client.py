"""Deepgram Streaming TTS against a made-up Deepgram on this machine.

The client needs only pytest and aiohttp:

    uv run --no-project --python 3.13 --with pytest --with aiohttp python -m pytest tests/client

The part inside Home Assistant is in tests/integration.
"""

import asyncio
import importlib.util
import io
import json
import logging
import pathlib
import sys
import time
import unittest
import wave
from contextlib import aclosing
from dataclasses import asdict

import pytest

try:
    import aiohttp
    from aiohttp import web
except ImportError:  # SkipTest is understood by pytest and by unittest discover
    raise unittest.SkipTest("needs aiohttp") from None

HERE = pathlib.Path(__file__).parents[2] / "custom_components/deepgram_streaming_tts"
spec = importlib.util.spec_from_file_location("deepgram_client", HERE / "client.py")
dg = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = dg  # dataclasses look their module up
spec.loader.exec_module(dg)

KEY = "k3y-of-the-tests"
OPTIONS = dg.Options(model="nova-3", language="it")
CHUNK = 320  # 10 ms, as the pipeline sends them


@pytest.fixture(autouse=True)
def _sockets():
    """pytest-socket, where Home Assistant's test plugin brings it, forbids them."""
    try:
        import pytest_socket
    except ImportError:
        return
    pytest_socket.enable_socket()


def sound(seconds):
    """Audio in which every sample is different, so a gap or a swap shows."""
    count = int(dg.SAMPLE_RATE * seconds)
    return b"".join((n % 65536).to_bytes(2, "little") for n in range(count))


def results(text, final=True, confidence=None):
    alternative = {"transcript": text}
    if confidence is not None:
        words = [{"word": word, "confidence": confidence} for word in text.split()]
        alternative |= {"confidence": confidence, "words": words}
    return {
        "type": "Results",
        "is_final": final,
        "speech_final": final,
        "channel": {"alternatives": [alternative]},
        "metadata": {"request_id": "live-from-results"},
    }


class FakeDeepgram:
    """Both endpoints. The behaviour of the live one is set by the attributes."""

    def __init__(self):
        self.during = []  # sent at the first audio
        self.after = []  # sent after CloseStream
        self.handshake_status = 101
        self.handshake_delay = 0
        self.drop_after = None  # bytes of audio, then the line goes dead
        self.close_code = 1000
        self.end = True  # Metadata and close after CloseStream
        self.recorded = "dalla registrazione"
        self.recorded_status = 200
        self.frames = []  # sizes of audio messages and types of text ones
        self.audio = b""
        self.query = self.auth = None
        self.posts = []
        self.live_closed = asyncio.Event()

    async def live(self, request):
        self.query, self.auth = dict(request.query), request.headers["Authorization"]
        await asyncio.sleep(self.handshake_delay)
        headers = {"dg-request-id": "live-from-headers"}
        if self.handshake_status != 101:
            return web.Response(status=self.handshake_status, headers=headers)
        ws = web.WebSocketResponse()
        ws.headers.update(headers)
        await ws.prepare(request)
        try:
            async for message in ws:
                if message.type is aiohttp.WSMsgType.BINARY:
                    if not self.audio:
                        for item in self.during:
                            await ws.send_json(item)
                    self.audio += message.data
                    self.frames.append(len(message.data))
                    if self.drop_after and len(self.audio) >= self.drop_after:
                        request.transport.abort()
                        return ws
                    continue
                kind = json.loads(message.data)["type"]
                self.frames.append(kind)
                if kind == "CloseStream":
                    for item in self.after:
                        await ws.send_json(item)
                    if self.end:
                        if self.close_code == 1000:
                            await ws.send_json({"type": "Metadata"})
                        await ws.close(code=self.close_code)
        finally:
            self.live_closed.set()
        return ws

    async def post(self, request):
        self.posts.append((dict(request.query), request.headers, await request.read()))
        answer = {
            "metadata": {"request_id": "recorded-id"},
            "results": {"channels": [{"alternatives": [{"transcript": self.recorded}]}]},
        }
        return web.json_response(answer, status=self.recorded_status)

    def posted_audio(self):
        [(_, headers, body)] = self.posts
        assert headers["Content-Type"] == "audio/wav"
        with wave.open(io.BytesIO(body)) as wav:
            assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, 16000)
            return wav.readframes(wav.getnframes())


async def speak(audio, pace=0.0005):
    for start in range(0, len(audio), CHUNK):
        await asyncio.sleep(pace)
        yield audio[start : start + CHUNK]


def run(scenario, **client_args):
    """Run ``scenario(fake, client)`` and check that it leaves no task behind."""

    async def main():
        fake = FakeDeepgram()
        app = web.Application()
        app.router.add_get("/v1/listen", fake.live)
        app.router.add_post("/v1/listen", fake.post)
        runner = web.AppRunner(app, shutdown_timeout=0.1)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        address = f"127.0.0.1:{site._server.sockets[0].getsockname()[1]}/v1/listen"
        try:
            async with aiohttp.ClientSession() as session:
                client = dg.DeepgramClient(
                    session,
                    KEY,
                    **{"live_url": f"ws://{address}", "recorded_url": f"http://{address}"}
                    | client_args,
                )
                outcome = await scenario(fake, client)
                assert own_tasks() == []
                return outcome
        finally:
            await runner.cleanup()

    return asyncio.run(asyncio.wait_for(main(), 20))


def own_tasks():
    """Tasks still running code of the client."""
    return [
        task
        for task in asyncio.all_tasks()
        if getattr(task.get_coro(), "__qualname__", "").startswith("DeepgramClient")
    ]


async def turn(client, stream, options=OPTIONS):
    """All partial texts, and the transcript."""
    partials = []
    async with aclosing(client.transcribe(stream, options)) as items:
        async for item in items:
            partials.append(item)
    return partials[:-1], partials[-1]


def test_every_final_piece_is_joined_and_progress_grows():
    audio = sound(1.03)

    async def scenario(fake, client):
        fake.during = [
            results("accendi", final=False),
            results("Accendi la luce"),
            results("", final=True),
            results("in cu", final=False),
        ]
        fake.after = [results("in cucina"), results("e in sala.")]
        partials, final = await turn(client, speak(audio))
        assert final.text == "Accendi la luce in cucina e in sala."
        assert final.path == dg.STREAMING
        assert final.audio_s == 1.03
        assert final.connect_ms is not None
        assert 0 <= final.finish_ms < 1000
        assert partials == [
            "accendi",
            "Accendi la luce",
            "Accendi la luce in cu",
            "Accendi la luce in cucina",
            "Accendi la luce in cucina e in sala.",
        ]
        assert fake.audio == audio
        assert fake.posts == []

    run(scenario)


def test_what_is_asked_and_in_which_order():
    async def scenario(fake, client):
        fake.after = [results("ciao")]
        await turn(client, speak(sound(0.52)))
        assert fake.auth == f"Token {KEY}"
        assert fake.query == {
            "model": "nova-3",
            "language": "it",
            "smart_format": "false",
            "punctuate": "false",
            "numerals": "true",
            "encoding": "linear16",
            "sample_rate": "16000",
            "channels": "1",
            "interim_results": "true",
            "endpointing": "300",
        }
        # 50 ms at a time, the 20 ms left over, and only then the end, once
        assert fake.frames == [1600] * 10 + [640, "CloseStream"]

    run(scenario)


def test_interim_text_is_used_when_the_end_never_comes():
    async def scenario(fake, client):
        fake.during = [results("spegni"), results("tutto", final=False)]
        fake.end = False
        _, final = await turn(client, speak(sound(0.2)))
        assert (final.text, final.path) == ("spegni tutto", dg.STREAMING)
        assert final.finish_ms >= 300

    run(scenario, finish_timeout=0.3)


def test_no_answer_at_all_sends_the_recording():
    audio = sound(0.2)

    async def scenario(fake, client):
        fake.end = False
        _, final = await turn(client, speak(audio))
        assert (final.text, final.path) == (fake.recorded, dg.FALLBACK)
        assert fake.posted_audio() == audio

    run(scenario, finish_timeout=0.2)


def test_nothing_is_lost_while_connecting():
    audio = sound(0.5)

    async def scenario(fake, client):
        fake.handshake_delay = 0.6  # the person has already finished
        fake.after = [results("tutto")]
        _, final = await turn(client, speak(audio))
        assert (final.text, final.path) == ("tutto", dg.STREAMING)
        assert final.connect_ms >= 590
        assert fake.audio == audio

    run(scenario)


def test_dropped_line_sends_the_whole_recording():
    audio = sound(1)

    async def scenario(fake, client):
        fake.during = [results("a metà")]
        fake.drop_after = 9600
        _, final = await turn(client, speak(audio))
        assert (final.text, final.path) == (fake.recorded, dg.FALLBACK)
        assert final.connect_ms is not None
        assert fake.posted_audio() == audio
        assert fake.posts[0][0] == OPTIONS.params()

    run(scenario)


def test_server_error_at_the_end_sends_the_recording():
    async def scenario(fake, client):
        fake.after = [results("solo una parte")]
        fake.close_code = 1011
        _, final = await turn(client, speak(sound(0.2)))
        assert (final.text, final.path) == (fake.recorded, dg.FALLBACK)

    run(scenario)


@pytest.mark.parametrize("status", [400, 429, 503])
def test_refused_connection_sends_the_recording(status):
    audio = sound(0.3)

    async def scenario(fake, client):
        fake.handshake_status = status
        _, final = await turn(client, speak(audio))
        assert (final.text, final.path) == (fake.recorded, dg.FALLBACK)
        assert final.connect_ms is None
        assert fake.posted_audio() == audio

    run(scenario)


def test_connection_too_slow_sends_the_recording():
    async def scenario(fake, client):
        fake.handshake_delay = 1
        _, final = await turn(client, speak(sound(0.1)))
        assert final.path == dg.FALLBACK

    run(scenario, connect_timeout=0.2)


def test_unreachable_everywhere_is_an_error():
    async def scenario(fake, client):
        with pytest.raises(dg.DeepgramError) as error:
            await turn(client, speak(sound(0.1)))
        assert not isinstance(error.value, dg.DeepgramAuthError)

    run(scenario, live_url="ws://127.0.0.1:1/", recorded_url="http://127.0.0.1:1/")


@pytest.mark.parametrize("status", [401, 403])
def test_rejected_key_stops_at_once(status):
    async def scenario(fake, client):
        fake.handshake_status = status
        started = time.monotonic()
        with pytest.raises(dg.DeepgramAuthError):
            await turn(client, speak(sound(1), pace=0.05))
        assert time.monotonic() - started < 2  # the audio alone lasts 5 s
        assert fake.posts == []

    run(scenario)


def test_silence_is_an_empty_text():
    async def scenario(fake, client):
        fake.after = [results("")]
        partials, final = await turn(client, speak(bytes(32000)))
        assert (partials, final.text, final.path) == ([], "", dg.STREAMING)
        assert fake.posts == []

    run(scenario)


def test_no_audio_is_an_empty_text_without_waiting():
    async def scenario(fake, client):
        fake.handshake_delay = 1
        started = time.monotonic()
        _, final = await turn(client, speak(b""))
        assert (final.text, final.audio_s) == ("", 0)
        assert time.monotonic() - started < 0.5

    run(scenario)


def test_pause_without_audio_keeps_the_line_open():
    async def pausing():
        yield bytes(1600)
        await asyncio.sleep(0.35)
        yield bytes(1600)

    async def scenario(fake, client):
        fake.after = [results("eccomi")]
        _, final = await turn(client, pausing())
        assert final.text == "eccomi"
        assert fake.frames == [1600, "KeepAlive", "KeepAlive", "KeepAlive", 1600, "CloseStream"]

    run(scenario, keepalive_interval=0.1)


def test_error_of_the_audio_reaches_the_caller():
    async def broken():
        yield bytes(3200)
        await asyncio.sleep(0.1)
        raise ValueError("microphone gone")

    async def scenario(fake, client):
        with pytest.raises(ValueError, match="microphone gone"):
            await turn(client, broken())
        assert own_tasks() == []
        await asyncio.wait_for(fake.live_closed.wait(), 1)
        assert "CloseStream" not in fake.frames
        assert fake.posts == []

    run(scenario)


@pytest.mark.parametrize("delay", [0, 5])
def test_cancelling_closes_everything(delay):
    """While the audio flows, and while still connecting."""
    closed = []

    async def endless():
        try:
            while True:
                await asyncio.sleep(0.01)
                yield bytes(CHUNK)
        finally:
            closed.append(True)

    async def scenario(fake, client):
        fake.handshake_delay = delay
        task = asyncio.create_task(turn(client, endless()))
        await asyncio.sleep(0.3)
        assert len(own_tasks()) >= 3
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert own_tasks() == []
        assert closed == [True]
        if not delay:
            await asyncio.wait_for(fake.live_closed.wait(), 1)
        assert fake.posts == []

    run(scenario)


def test_abandoning_the_progress_closes_everything():
    async def scenario(fake, client):
        fake.during = [results("ehi", final=False)]
        async with aclosing(client.transcribe(speak(sound(5), 0.01), OPTIONS)) as items:
            async for item in items:
                assert item == "ehi"
                break
        assert own_tasks() == []
        await asyncio.wait_for(fake.live_closed.wait(), 1)

    run(scenario)


def test_the_copy_of_the_audio_is_limited(monkeypatch):
    monkeypatch.setattr(dg, "MAX_AUDIO_BYTES", 3200)

    async def scenario(fake, client):
        fake.after = [results("inizio")]
        _, final = await turn(client, speak(sound(1)))
        assert (final.text, len(fake.audio)) == ("inizio", 3200)

    run(scenario)


def test_log_has_the_figures_but_no_key_and_no_text(caplog):
    caplog.set_level(logging.DEBUG)

    async def scenario(fake, client):
        fake.after = [results("parola segreta")]
        await turn(client, speak(sound(0.1)))
        fake.handshake_status = 503
        await turn(client, speak(sound(0.1)))

    run(scenario)
    ours = [record for record in caplog.records if record.name == dg.__name__]
    lines = [r.getMessage() for r in ours if r.levelno == logging.DEBUG]
    assert len(lines) == 2
    assert lines[0].startswith("Turn: audio 0.10 s, connected in ")
    assert [line.rsplit(" ", 1)[1] for line in lines] == [dg.STREAMING, dg.FALLBACK]
    assert KEY not in caplog.text
    assert "segreta" not in caplog.text
    assert "registrazione" not in caplog.text


def test_record_of_a_turn():
    async def scenario(fake, client):
        fake.during = [results("accendi la", confidence=0.9)]
        fake.after = [results("luce", confidence=0.5), results("")]
        before = time.time()
        _, final = await turn(client, speak(sound(0.5)))
        record = final.record
        assert before <= record.started_at <= time.time()
        assert [asdict(piece) for piece in record.pieces] == [
            {
                "text": "accendi la",
                "confidence": 0.9,
                "words": [("accendi", 0.9), ("la", 0.9)],
                "final": True,
            },
            {"text": "luce", "confidence": 0.5, "words": [("luce", 0.5)], "final": True},
        ]
        assert (record.text, record.path) == ("accendi la luce", dg.STREAMING)
        assert (record.audio_s, record.live_s, record.recorded_s) == (0.5, 0.5, 0)
        assert (record.connect_ms, record.finish_ms) == (final.connect_ms, final.finish_ms)
        assert record.live_request_id == "live-from-results"
        assert (record.recorded_request_id, record.error, record.live_error) == (None,) * 3

    run(scenario)


def test_record_marks_the_text_that_was_never_final():
    async def scenario(fake, client):
        fake.during = [results("spegni"), results("tutto", final=False)]
        fake.end = False
        _, final = await turn(client, speak(sound(0.2)))
        assert [(p.text, p.final) for p in final.record.pieces] == [
            ("spegni", True),
            ("tutto", False),
        ]

    run(scenario, finish_timeout=0.1)


def test_record_of_a_fallback_counts_both_requests():
    async def scenario(fake, client):
        fake.drop_after = 9600
        _, final = await turn(client, speak(sound(1)))
        record = final.record
        assert record.path == dg.FALLBACK
        assert 0.3 <= record.live_s <= 1
        assert record.recorded_s == 1
        assert [piece.text for piece in record.pieces] == [fake.recorded]
        assert record.live_request_id == "live-from-headers"  # no message ever came
        assert record.recorded_request_id == "recorded-id"
        assert record.live_error and record.error is None

    run(scenario)


@pytest.mark.parametrize(
    ("status", "path", "error"),
    [
        (401, dg.STREAMING, "Deepgram rejected the API key"),
        (503, dg.FALLBACK, "Deepgram answered HTTP 503"),
    ],
)
def test_record_of_a_failed_turn(status, path, error):
    record = dg.Record()

    async def scenario(fake, client):
        fake.handshake_status = fake.recorded_status = status
        with pytest.raises(dg.DeepgramError):
            async with aclosing(client.transcribe(speak(sound(0.3)), OPTIONS, record)) as items:
                async for _ in items:
                    pass

    run(scenario)
    assert (record.path, record.error, record.text) == (path, error, "")
    assert (record.live_s, record.recorded_s) == (0, 0)  # refused: nothing to pay
    assert record.live_request_id == "live-from-headers"
    assert record.finish_ms is not None
    if path == dg.FALLBACK:
        assert record.audio_s == 0.3


def test_record_of_an_unreachable_deepgram_has_no_key():
    record = dg.Record()

    async def scenario(fake, client):
        with pytest.raises(dg.DeepgramError):
            async with aclosing(client.transcribe(speak(sound(0.1)), OPTIONS, record)) as items:
                async for _ in items:
                    pass

    run(scenario, live_url="ws://127.0.0.1:1/", recorded_url="http://127.0.0.1:1/")
    assert "ClientConnectorError" in record.error
    assert (record.recorded_s, record.recorded_request_id) == (0, None)
    assert KEY not in repr(record)


def test_malformed_facts_do_not_lose_the_text():
    message = results("ciao")
    message["metadata"] = "?"
    message["channel"]["alternatives"][0] |= {
        "confidence": "high",
        "words": [None, {"word": 1, "confidence": 1}, {"word": "ciao"}],
    }

    async def scenario(fake, client):
        fake.after = [message]
        _, final = await turn(client, speak(sound(0.1)))
        assert final.record.pieces == [dg.Piece("ciao")]
        assert final.record.live_request_id == "live-from-headers"

    run(scenario)


def test_translations_have_the_same_strings():
    def keys(value, path=""):
        if isinstance(value, str):
            return {path}
        return {key for name in value for key in keys(value[name], f"{path}/{name}")}

    def load(name):
        return json.loads((HERE / name).read_text("utf-8"))

    assert load("translations/en.json") == load("strings.json")
    assert keys(load("translations/it.json")) == keys(load("strings.json"))
