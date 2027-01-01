"""The client of Deepgram Streaming TTS against a made-up Deepgram on this machine.

It needs only pytest and aiohttp:

    uv run --no-project --python 3.13 --with pytest --with aiohttp python -m pytest tests/client

The part inside Home Assistant is in tests/integration.
"""

import asyncio
import importlib
import io
import logging
import pathlib
import sys
import time
import types
import unittest
import wave
from contextlib import aclosing

import pytest

try:
    import aiohttp
    from aiohttp import web
except ImportError:  # SkipTest is understood by pytest and by unittest discover
    raise unittest.SkipTest("needs aiohttp") from None

HERE = pathlib.Path(__file__).parents[2] / "custom_components/deepgram_streaming_tts"
package = types.ModuleType("deepgram_client")  # without its __init__, which needs Home Assistant
package.__path__ = [str(HERE)]
sys.modules[package.__name__] = package
dg = importlib.import_module("deepgram_client.client")
text = importlib.import_module("deepgram_client.text")
italian = importlib.import_module("deepgram_client.italian")

KEY = "k3y-of-the-tests"
VOICE = "aura-2-livia-it"


@pytest.fixture(autouse=True)
def _sockets():
    """pytest-socket, where Home Assistant's test plugin brings it, forbids them."""
    try:
        import pytest_socket
    except ImportError:
        return
    pytest_socket.enable_socket()


def sound(mark, end=0, seconds=0.3):
    """Audio at the level `mark`, whose last 100 ms are at the level `end`."""
    tail = dg.SAMPLE_RATE // 10
    body = mark.to_bytes(2, "little") * (int(dg.SAMPLE_RATE * seconds) - tail)
    return body + end.to_bytes(2, "little") * tail


class FakeDeepgram:
    """Answers each text with what `answers` has for it, one after the other.

    An answer is a sound, a status, or a function that writes the response.
    """

    def __init__(self):
        self.answers = {}
        self.asked = []
        self.requests = []
        self.versions = []
        self.running = self.most = 0
        self.dropped = 0

    async def speak(self, request):
        said = (await request.json())["text"]
        self.requests.append((dict(request.query), request.headers["Authorization"]))
        self.versions.append(request.match_info["version"])
        turn = self.asked.count(said)
        self.asked.append(said)
        answers = self.answers.get(said, [sound(1000)])
        answer = answers[min(turn, len(answers) - 1)]
        if isinstance(answer, int):
            return web.Response(status=answer, text="the body must not be shown")
        response = web.StreamResponse(headers={"dg-request-id": f"id-{len(self.asked)}"})
        self.running += 1
        self.most = max(self.most, self.running)
        try:
            await response.prepare(request)
            if callable(answer):
                await answer(request, response)
            else:
                await response.write(answer)
        except (asyncio.CancelledError, ConnectionError):
            self.dropped += 1
            raise
        finally:
            self.running -= 1
        return response


def run(work):
    """Run a test with the made-up Deepgram and a client of it."""

    async def main():
        fake = FakeDeepgram()
        app = web.Application()
        app.router.add_post("/{version}", fake.speak)
        runner = web.AppRunner(app, shutdown_timeout=0.1, handler_cancellation=True)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        try:
            async with aiohttp.ClientSession() as session:
                client = dg.DeepgramClient(session, KEY, url=f"http://127.0.0.1:{port}/{{version}}")
                await asyncio.wait_for(work(fake, client), 20)
        finally:
            await runner.cleanup()

    asyncio.run(main())


async def pieces(*items, delay=0):
    for item in items:
        yield item
        await asyncio.sleep(delay)


async def speak(client, *items, voice=VOICE, **options):
    record = dg.Record(**options)
    chunks = [chunk async for chunk in client.speak(pieces(*items), voice, record)]
    return b"".join(chunks), record


# The audio


def test_order_and_request():
    async def work(fake, client):
        async def slow(request, response):
            await asyncio.sleep(0.2)
            await response.write(sound(1000))

        fake.answers = {"Prima frase.": [slow], "Seconda frase.": [sound(2000)]}
        audio, record = await speak(
            client, "Prima fra", "se. Seconda frase. Ter", "za frase.", keep_audio=True
        )
        assert audio == sound(1000) + sound(2000) + sound(1000)
        assert record.audio == audio
        query, authorization = fake.requests[0]
        assert query == {
            "model": VOICE,
            "encoding": "linear16",
            "container": "none",
            "sample_rate": "24000",
        }
        assert authorization == f"Token {KEY}"
        assert record.text == "Prima frase. Seconda frase. Terza frase."
        assert (record.sentences, record.lost, record.repeats, record.cuts) == (3, 0, 0, 0)
        assert record.characters == sum(map(len, fake.asked))
        assert sorted(record.request_ids) == ["id-1", "id-2", "id-3"]
        assert record.audio_s == 0.9
        assert 200 <= record.first_ms <= record.total_ms

    run(work)


def test_an_ordinary_sentence_is_heard_while_it_arrives():
    async def work(fake, client):
        go_on = asyncio.Event()

        async def halfway(request, response):
            await response.write(sound(1000))
            await go_on.wait()
            await response.write(sound(2000))

        fake.answers = {"Buongiorno a tutti.": [halfway]}
        async with aclosing(client.speak(pieces("Buongiorno a tutti."), VOICE)) as speech:
            first = await asyncio.wait_for(anext(speech), 5)
            assert not go_on.is_set() and first
            go_on.set()
            rest = b"".join([chunk async for chunk in speech])
        assert first + rest == sound(1000) + sound(2000)

    run(work)


def test_the_first_sentence_does_not_wait_for_the_text():
    async def work(fake, client):
        written = asyncio.Event()

        async def text_still_coming():
            yield "Buongiorno a tutti. E poi"
            await written.wait()
            yield " altro."

        async with aclosing(client.speak(text_still_coming(), VOICE)) as speech:
            assert await asyncio.wait_for(anext(speech), 5)
            written.set()
            assert [chunk async for chunk in speech]

    run(work)


def test_look_ahead_is_bounded():
    async def work(fake, client):
        async def slow(request, response):
            await asyncio.sleep(0.05)
            await response.write(sound(1000))

        names = "uva mela pera fico kiwi noce lime pesca".split()
        fake.answers = {f"Frase {name}.": [slow] for name in names}
        speech = client.speak(pieces(" ".join(f"Frase {name}." for name in names)), VOICE)
        async with aclosing(speech):
            await anext(speech)
            await asyncio.sleep(0.4)  # whoever listens is slow
            assert len(fake.asked) <= 2 + dg.LOOK_AHEAD
            [_ async for _ in speech]
        assert sorted(fake.asked) == sorted(fake.answers)
        assert fake.most <= 1 + dg.LOOK_AHEAD

    run(work)


# The cuts


def test_a_cut_number_is_asked_again():
    async def work(fake, client):
        said = "Sono le nove e trenta."
        fake.answers = {said: [sound(1000, 9000), sound(2000, 30)]}
        audio, record = await speak(client, "Sono le 9:30.")
        assert audio == sound(2000, 30)  # nothing of the first one was heard
        assert fake.asked == [said] * 2
        assert (record.repeats, record.cuts, record.sentences) == (1, 0, 1)
        assert record.characters == 2 * len(said)
        assert record.request_ids == ["id-1", "id-2"]

    run(work)


def test_the_attempts_end_and_the_least_cut_is_kept():
    async def work(fake, client):
        said = "Ci sono ventuno gradi."
        levels = [9000, 3000, 7000, 8000, 10]
        fake.answers = {said: [sound(1000 + n, level) for n, level in enumerate(levels)]}
        audio, record = await speak(client, "Ci sono 21 gradi.")
        assert len(fake.asked) == dg.MAX_ATTEMPTS == 4
        assert (record.repeats, record.cuts) == (3, 1)
        fade = dg.FADE * 2
        assert audio[:-fade] == sound(1001, 3000)[:-fade]
        last = [abs(sample) for sample in dg._samples(audio[-fade:])]
        assert last == sorted(last, reverse=True) and last[-1] == 0 and last[0] > 2900

    run(work)


def test_no_new_attempt_after_a_while(monkeypatch):
    monkeypatch.setattr(dg, "MAX_REPEAT_S", 0)

    async def work(fake, client):
        fake.answers = {"Sono sette.": [sound(1000, 9000)]}
        _, record = await speak(client, "Sono 7.")
        assert (len(fake.asked), record.cuts) == (1, 1)

    run(work)


def test_an_ordinary_sentence_is_not_asked_again():
    async def work(fake, client):
        fake.answers = {"Buongiorno a tutti.": [sound(1000, 9000)]}
        audio, record = await speak(client, "Buongiorno a tutti.")
        assert len(fake.asked) == 1 and len(audio) == len(sound(1000))
        assert (record.repeats, record.cuts) == (0, 1)
        assert dg.loudness_at_end(audio[-4:]) < 100

    run(work)


def test_an_abrupt_english_end_is_not_a_cut():
    async def work(fake, client):
        said = "The alarm is set for 7:15."
        fake.answers = {said: [sound(1000, 1200)]}
        _, record = await speak(client, said, voice="aura-2-thalia-en")
        assert len(fake.asked) == 1
        assert (record.repeats, record.cuts) == (0, 0)

    run(work)


# The failures


def test_one_quick_retry():
    async def work(fake, client):
        fake.answers = {"Buongiorno a tutti.": [503, sound(1000)]}
        audio, record = await speak(client, "Buongiorno a tutti.")
        assert audio == sound(1000)
        assert (len(fake.asked), record.error, record.repeats) == (2, None, 0)
        fake.asked.clear()
        fake.answers = {"Buongiorno a tutti.": [503]}
        with pytest.raises(dg.DeepgramTemporaryError, match="HTTP 503"):
            await speak(client, "Buongiorno a tutti.")
        assert len(fake.asked) == 2

    run(work)


def test_a_line_that_drops_in_the_middle():
    async def work(fake, client):
        async def drop(request, response):
            await response.write(sound(1500, 1500))
            await asyncio.sleep(0.05)
            request.transport.abort()

        fake.answers = {"Prima frase.": [drop]}
        audio, record = await speak(client, "Prima frase. Seconda frase.")
        assert fake.asked.count("Prima frase.") == 1  # half of it was heard already
        assert audio[-len(sound(1000)) :] == sound(1000)
        first = audio[: -len(sound(1000))]
        assert len(first) == len(sound(1500)) and dg.loudness_at_end(first[-2:]) == 0
        assert record.lost == 1 and "unreachable" in record.error

    run(work)


def test_a_failed_sentence_is_left_out():
    async def work(fake, client):
        fake.answers = {"Seconda frase.": [400]}
        audio, record = await speak(client, "Prima frase. Seconda frase. Terza frase.")
        assert audio == sound(1000) * 2
        assert (record.lost, record.error) == (1, "Deepgram answered HTTP 400")
        assert fake.asked.count("Seconda frase.") == 1

    run(work)


@pytest.mark.parametrize("status", [401, 403])
def test_a_rejected_key_stops(status):
    async def work(fake, client):
        fake.answers = {"Prima frase.": [status]}
        with pytest.raises(dg.DeepgramAuthError):
            await speak(client, "Prima frase. Seconda frase. Terza frase. Quarta. Quinta.")
        assert len(fake.asked) <= 1 + dg.LOOK_AHEAD

    run(work)


def test_an_answer_without_audio():
    async def work(fake, client):
        fake.answers = {"Buongiorno.": [b""]}
        with pytest.raises(dg.DeepgramError, match="no audio"):
            await speak(client, "Buongiorno.")

    run(work)


def test_an_error_of_whoever_writes_the_text():
    async def work(fake, client):
        async def broken():
            yield "Prima frase. Sec"
            raise RuntimeError("of the writer")

        heard = b""
        with pytest.raises(RuntimeError, match="of the writer"):
            async for chunk in client.speak(broken(), VOICE):
                heard += chunk
        assert heard == sound(1000)

    run(work)


def test_nothing_to_say():
    async def work(fake, client):
        audio, record = await speak(client, " ", "\n", "🎉 **", "...")
        assert (audio, fake.asked, record.sentences, record.total_ms) == (b"", [], 0, None)

    run(work)


def test_stopping_closes_the_requests():
    async def work(fake, client):
        async def endless(request, response):
            while True:
                await response.write(sound(1000))
                await asyncio.sleep(0.01)

        fake.answers = {"Prima frase.": [endless], "Seconda frase.": [endless]}
        speech = client.speak(pieces("Prima frase. Seconda frase."), VOICE)
        await anext(speech)
        await asyncio.sleep(0.05)
        await speech.aclose()
        await asyncio.sleep(0.2)
        assert (fake.running, fake.dropped) == (0, 2)
        assert len(asyncio.all_tasks()) < 6

        async def listen():
            async with aclosing(client.speak(pieces("Prima frase."), VOICE)) as again:
                async for _ in again:
                    pass

        task = asyncio.create_task(listen())
        await asyncio.sleep(0.1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0.2)
        assert fake.running == 0

    run(work)


def test_nothing_private_in_the_log(caplog):
    caplog.set_level(logging.DEBUG)

    async def work(fake, client):
        fake.answers = {"Parola segreta.": [503]}
        with pytest.raises(dg.DeepgramError) as error:
            await speak(client, "Parola segreta.")
        await speak(client, "Altra parola segreta.")
        ours = [r.getMessage() for r in caplog.records if r.name.startswith("deepgram")]
        assert len(ours) == 2
        for line in [*ours, str(error.value)]:
            assert KEY not in line and "segreta" not in line and "body" not in line

    run(work)


def test_unreachable():
    async def main():
        async with aiohttp.ClientSession() as session:
            client = dg.DeepgramClient(session, KEY, url="http://127.0.0.1:9/")
            started = time.monotonic()
            with pytest.raises(dg.DeepgramTemporaryError, match="unreachable"):
                await speak(client, "Buongiorno.")
            assert time.monotonic() - started < 15

    asyncio.run(main())


def test_wav():
    audio = sound(1000)
    with wave.open(io.BytesIO(dg.wav_header(len(audio)) + audio)) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, 24000)
        assert wav.readframes(wav.getnframes()) == audio
    assert len(dg.wav_header()) == 44


# The text


def sentences(whole, language="it", size=None):
    async def main():
        parts = [whole] if size is None else [
            whole[at : at + size] for at in range(0, len(whole), size)
        ]
        found = [item async for item in text.split(pieces(*parts), language)]
        return [text.clean(item) for item in found if item.strip()]

    return asyncio.run(main())


SPLITS = [
    ("it", ["Ciao!", "Come stai?", "Bene."]),
    ("it", ["Fuori ci sono 21.5 gradi.", "Dentro 20,5."]),
    ("it", ["La sveglia è alle 7.30.", "Poi alle 8:15.", "Va bene?"]),
    ("it", ["Il sig. Rossi e la dott.ssa Bianchi arrivano, ecc. ecc. domani.", "Bene."]),
    ("it", ["Guarda su www.esempio.it/casa.html per altro.", "Oppure no."]),
    ("it", ["Il volume n. 5 è qui.", "Altro."]),
    ("it", ["Costa 1.250,50 euro.", "Poco."]),
    ("it", ["Aspetta... arrivo subito.", "Ecco."]),
    ("it", ["Ha detto «Va bene.» e poi è uscito.", "Fine."]),
    ("en", ["Dr. Smith is here at 5 p.m. with Mr. Jones.", "Good."]),
    ("en", ["Version 1.2.3 is out.", "It is 72.5 degrees."]),
    ("de", ["Am 29. Dezember ist Schluss.", "Ja."]),
    ("ja", ["こんにちは。", "元気ですか？", "はい。"]),
]


@pytest.mark.parametrize("size", [None, 1, 3, 7])
@pytest.mark.parametrize(("language", "expected"), SPLITS)
def test_split(language, expected, size):
    whole = ("" if language == "ja" else " ").join(expected)
    assert sentences(whole, language, size) == expected


@pytest.mark.parametrize("size", [None, 1, 5])
def test_split_a_list(size):
    whole = "Ecco:\n1. Latte\n2. Pane\n- **Uova**\n\n# Titolo\nUna riga che\nva a capo."
    assert sentences(whole, "it", size) == [
        "Ecco:",
        "1. Latte",
        "2. Pane",
        "Uova",
        "Titolo",
        "Una riga che va a capo.",
    ]


def test_long_texts():
    whole = "parola " * 1000
    found = sentences(whole)
    assert " ".join(found).split() == whole.split()
    assert max(map(len, found)) <= text.MAX_WAIT
    parts = text.prepare(whole.strip() + ".", "en")
    assert all(len(part) <= text.MAX_CHARACTERS for part, _ in parts)
    assert " ".join(part for part, _ in parts).rstrip(".").split() == whole.split()
    [(first, _), (rest, _)] = text.prepare("x" * 2500, "en")
    assert (len(first), len(rest)) == (2000, 501)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("**Luce** _accesa_ in `cucina`!", "Luce accesa in cucina!"),
        ("## Meteo", "Meteo"),
        ("Leggi [la guida](https://esempio.it/a) ora 😀.", "Leggi la guida ora."),
        ("| Sala | 21 |", "Sala, 21"),
        ("snake_case e 2 * 3 * 4", "snake_case e 2 * 3 * 4"),
        ("Fa caldo ☀️ oggi", "Fa caldo oggi"),
    ],
)
def test_clean(before, after):
    assert text.clean(before) == after


@pytest.mark.parametrize(
    ("sentence", "language", "risky"),
    [
        ("Sono le 9:30.", "it", True),
        ("La temperatura è di ventuno gradi.", "it", True),
        ("Alle 9 è suonata la sveglia di tutta la casa.", "it", False),
        ("Buongiorno a tutti.", "it", False),
        ("Grazie mille.", "it", False),
        ("Today is December 29, 2026.", "en", False),
        ("Es sind 21 Grad.", "de", True),
        ("Good morning everyone.", "en", False),
    ],
)
def test_risky(sentence, language, risky):
    [(_, found)] = text.prepare(sentence, language)
    assert found is risky


def test_full_stop():
    assert text.prepare("Luce accesa", "it") == [("Luce accesa.", False)]
    assert text.prepare("Luce accesa!", "it") == [("Luce accesa!", False)]
    assert text.prepare("はい", "ja") == [("はい", False)]
    assert text.prepare("你好", "zh", flux=True) == [("你好", False)]


# Flux


def test_flux_gets_the_numbers_as_they_are():
    said = "Sono le 7:45."
    assert text.prepare(said, "it", flux=True) == [(said, False)]
    parts = text.prepare("parola " * 300 + "29.", "it", flux=True)
    assert len(parts) == 2 and not any(risky for _, risky in parts)


def test_each_family_has_its_address():
    async def work(fake, client):
        await speak(client, "Ciao.", voice="aura-2-livia-it")
        await speak(client, "Ciao.", voice="flux-chiara-it")
        assert fake.versions == ["v1", "v2"]
        assert [query["model"] for query, _ in fake.requests] == [
            "aura-2-livia-it",
            "flux-chiara-it",
        ]

    run(work)


def test_flux_is_neither_held_nor_asked_again():
    async def work(fake, client):
        gate = asyncio.Event()

        async def slow(request, response):
            await response.write(sound(1000, 1000))
            await gate.wait()
            await response.write(sound(1000, 20000))  # a loud end

        fake.answers["Oggi è il 29."] = [slow]
        record = dg.Record()
        stream = client.speak(pieces("Oggi è il 29."), "flux-chiara-it", record)
        assert await asyncio.wait_for(anext(stream), 5)  # before the end is known
        gate.set()
        assert [chunk async for chunk in stream]
        assert (len(fake.asked), record.repeats, record.cuts) == (1, 0, 0)

    run(work)


def test_sentences_of_other_scripts():
    async def work():
        return [item async for item in text.split(pieces("नमस्ते। आप कैसे हैं?"), "hi")]

    assert len(asyncio.run(work())) == 2


# The Italian numbers


@pytest.mark.parametrize(
    ("number", "said"),
    [
        (0, "zero"),
        (3, "tre"),
        (17, "diciassette"),
        (21, "ventuno"),
        (23, "ventitré"),
        (28, "ventotto"),
        (80, "ottanta"),
        (100, "cento"),
        (101, "centouno"),
        (108, "centotto"),
        (180, "centottanta"),
        (203, "duecentotré"),
        (999, "novecentonovantanove"),
        (1000, "mille"),
        (1984, "mille novecentottantaquattro"),
        (2000, "duemila"),
        (2026, "duemila ventisei"),
        (23000, "ventitremila"),
        (999999, "novecentonovantanovemila novecentonovantanove"),
    ],
)
def test_words(number, said):
    assert italian.words(number) == said


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("Sono le 9:30", "Sono le nove e trenta"),
        ("alle 13:05", "alle tredici e cinque"),
        ("alle 8:00", "alle otto"),
        ("il 1 gennaio 2027", "il primo gennaio duemila ventisette"),
        ("il 31 dicembre", "il trentuno dicembre"),
        ("21,5 gradi", "ventuno virgola cinque gradi"),
        ("21.5 gradi", "ventuno virgola cinque gradi"),
        ("2,05", "due virgola zero cinque"),
        ("-3 gradi", "meno tre gradi"),
        ("umidità al 45%", "umidità al quarantacinque per cento"),
        ("1 luce", "1 luce"),
        ("nel 1984.", "nel mille novecentottantaquattro."),
        # Not numbers to read as such
        ("192.168.1.10", "192.168.1.10"),
        ("il 31/12/2026", "il 31/12/2026"),
        ("007", "007"),
        ("3331234567", "3331234567"),
        ("A4 e mp3", "A4 e mp3"),
    ],
)
def test_spell(before, after):
    assert italian.spell(before) == after


def test_is_number():
    for number in (0, 2, 13, 21, 23, 48, 180, 1984, 2026):
        assert all(italian.is_number(word) for word in italian.words(number).split()[-1:])
    for word in ("mille", "uno", "casa", "centro", "settembre", "treno", "sera"):
        assert not italian.is_number(word)


# The head start


def paced(gap, *parts):
    """An answer whose parts of audio arrive one every `gap` seconds."""

    async def answer(request, response):
        for part in parts:
            await response.write(part)
            await asyncio.sleep(gap)

    return answer


async def first_wait(client, stream, head_start):
    """Return the seconds until the first audio, that audio, and the rest."""
    begin = time.monotonic()
    async with aclosing(client.speak(stream, "flux-chiara-it", None, head_start)) as speech:
        first = await anext(speech)
        waited = time.monotonic() - begin
        return waited, first, b"".join([chunk async for chunk in speech])


PART = sound(1000, 1000, 0.25)


def test_the_head_start_is_put_aside():
    async def work(fake, client):
        fake.answers = {"Ciao a tutti.": [paced(0.05, *[PART] * 8)]}
        _, first, rest = await first_wait(client, pieces("Ciao a tutti."), 1.0)
        assert dg.BYTES_PER_SECOND <= len(first) < 2 * dg.BYTES_PER_SECOND
        assert len(first + rest) == 8 * len(PART)
        _, first, _ = await first_wait(client, pieces("Ciao a tutti."), 0.0)
        assert len(first) < dg.BYTES_PER_SECOND // 2

    run(work)


def test_slow_audio_gets_a_longer_head_start():
    async def work(fake, client):
        said = "Questa frase dura circa due secondi."  # 2.4 s, at half the speed of speech
        fake.answers = {said: [paced(0.5, *[PART] * 10)]}
        _, first, _ = await first_wait(client, pieces(said), 0.25)
        assert len(first) >= 4 * len(PART) * 0.9

    run(work)


def test_the_wait_for_the_head_start_ends(monkeypatch):
    monkeypatch.setattr(dg, "MAX_HOLD_S", 0.3)

    async def work(fake, client):
        fake.answers = {"Ciao a tutti.": [paced(1.5, PART, PART)]}  # nothing for a while
        waited, first, rest = await first_wait(client, pieces("Ciao a tutti."), 1.0)
        assert 0.25 < waited < 1.2
        assert len(first + rest) == 2 * len(PART)

    run(work)


def test_short_texts_are_heard_whole():
    async def work(fake, client):
        waited, first, rest = await first_wait(client, pieces("Ciao. Fatto."), 5.0)
        assert first + rest == sound(1000) * 2 and waited < 2

        async def fails():
            yield "Ciao a tutti. E "
            raise ValueError("the writer")

        heard = []
        with pytest.raises(ValueError, match="the writer"):
            async for chunk in client.speak(fails(), "flux-chiara-it", None, 5.0):
                heard.append(chunk)
        assert b"".join(heard) == sound(1000)

    run(work)


def test_the_head_start_does_not_wait_for_the_text():
    async def work(fake, client):
        written = asyncio.Event()

        async def text_still_coming():
            yield "Buongiorno a tutti. E poi"
            await written.wait()
            yield " altro."

        async with aclosing(
            client.speak(text_still_coming(), "flux-chiara-it", None, 5.0)
        ) as speech:
            assert await asyncio.wait_for(anext(speech), 2) == sound(1000)
            written.set()
            assert [chunk async for chunk in speech]

    run(work)
