"""From a text that arrives in pieces to the sentences to ask Deepgram for."""

from __future__ import annotations

import re
from collections.abc import AsyncGenerator, AsyncIterable

from . import italian

MAX_CHARACTERS = 2000  # of a request, set by Deepgram
MAX_WAIT = 1000  # characters without the end of a sentence, before cutting anyway
RISKY_WORDS = 4  # a number among the last words: the voice may be cut
ABRUPT = ("en",)  # these voices end whole sentences abruptly: it is not a cut

_STOP = re.compile(
    r"(?P<stop>[.!?…]+)(?P<closers>[\"'”’»)\]*_`]*)(?=\s)"
    r"|[。！？।۔]+[」』）]*"
    r"|(?P<line>\n)"
)
_LAST_WORD = re.compile(r"[^\s(\[\"'“‘«„*_`]*\Z")
_NEW_ITEM = re.compile(r"[-*•+>#|]|\d{1,3}[.)]\s")
_MAYBE_ITEM = re.compile(r"\d{1,3}[.)]?")

# These abbreviations never end a sentence
_NEVER_LAST = frozenset(
    "sig sigg sig.ra sig.na dott dott.ssa dr prof prof.ssa ing avv geom rag arch p.es "
    "mr mrs ms st e.g i.e hr dipl z.b d.h bzw evtl ggf mme mlle p.ex "
    "sr sra srta ud uds p.ej dhr mevr bijv d.w.z".split()
)
# These do, if a capital letter follows
_MAYBE_LAST = frozenset(
    "ecc es etc usw enz ca vs min max sec tel approx str cfr jr co inc ltd".split()
)
# These do, unless a number follows
_BEFORE_NUMBER = frozenset("n no nr num nro núm art pag pág vol cap fig par".split())
_GERMAN_MONTH = re.compile(
    r"(?:jan|feb|mär|apr|mai|jun|jul|aug|sep|okt|nov|dez)", re.IGNORECASE
)

_FENCE = re.compile(r"^[ \t]*(?:```|~~~)\S*", re.MULTILINE)
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)\s]*(?:\s[^)]*)?\)")
_LINE_START = re.compile(r"^[ \t]*(?:(?:[-*•+]|#{1,6}|>+)[ \t]+)+", re.MULTILINE)
_MARKS = re.compile(r"\*\*|__|~~|`|(?<![\w*])[*_](?=\S)|(?<=\S)[*_](?![\w*])")
_CELLS = re.compile(r"(?:\s*\|\s*)+")
_EMOJI = re.compile(
    "[\U0001f000-\U0001faff\U000e0020-\U000e007f\u2190-\u21ff\u2300-\u23ff"
    "\u2600-\u27bf\u2b00-\u2bff\u200d\u20e3\ufe0f]+"
)


def _find_end(text: str, final: bool, language: str) -> int | None:
    """Return where the first sentence ends; None if that is not known yet."""
    for match in _STOP.finditer(text):
        end = match.end()
        before = text[: match.start()]
        after = text[end:].lstrip()
        goes_on = after[:1].islower()
        number = after[:1].isdigit()
        unknown = not after and not final

        if match["line"]:
            if unknown or (not final and _MAYBE_ITEM.fullmatch(after)):
                return None
            blank_line = "\n" in text[end : len(text) - len(after)]
            if blank_line or _NEW_ITEM.match(after) or not (goes_on or number):
                return end
            continue  # one sentence on two lines

        if match["stop"] == "." and not match["closers"]:
            word = _LAST_WORD.search(before)[0]
            name = word.lower()
            if name in _NEVER_LAST or re.fullmatch(r"[A-Za-z]", word):
                continue
            if word.isdigit() and len(word) <= 3 and before.strip() == word:
                continue  # the number of a list
            if name in _BEFORE_NUMBER:
                if unknown:
                    return None
                if number:
                    continue
            if name in _MAYBE_LAST or "." in word:
                if unknown:
                    return None
                if goes_on or number:
                    continue
            if language == "de" and word.isdigit() and len(word) <= 2:
                if len(after) < 3 and not final:
                    return None
                if goes_on or _GERMAN_MONTH.match(after):
                    continue  # "am 29. Dezember"
        elif match["stop"] and (len(match["stop"]) > 1 or match["closers"]):
            if unknown:
                return None
            if goes_on:
                continue  # "Ciao!" disse
        return end
    return None


def _find_cut(text: str, limit: int) -> int:
    """Return where to cut a text that is too long."""
    for mark in (r"[,;:]\s", r"\s"):
        places = [match.end() for match in re.finditer(mark, text[:limit])]
        if places and places[-1] > limit // 2:
            return places[-1]
    return limit


def clean(text: str) -> str:
    """Take away what is not to be read aloud: the signs of Markdown and emojis."""
    text = _FENCE.sub("", text)
    text = _LINK.sub(r"\1", text)
    text = _LINE_START.sub("", text)
    if text.lstrip().startswith("|"):
        text = _CELLS.sub(", ", text).strip(" ,")
    text = _MARKS.sub("", text)
    text = _EMOJI.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r" (?=[.,;:!?](?: |\Z))", "", text)


def _is_risky(text: str, language: str) -> bool:
    """Return whether a number is near the end, where the voices may stop too early."""
    return language not in ABRUPT and any(
        any(char.isdigit() for char in word)
        or (language == "it" and italian.is_number(word.strip(".,;:!?…\"'”»)")))
        for word in text.split()[-RISKY_WORDS:]
    )


def prepare(
    sentence: str, language: str, flux: bool = False
) -> list[tuple[str, bool]]:
    """Return what to send for a sentence, and whether its end may be cut.

    Usually one text; more if it is too long, none if there is nothing to say.
    Flux reads the numbers well by itself, and does not cut them.
    """
    text = clean(sentence)
    if not any(char.isalnum() for char in text):
        return []
    risky = not flux and _is_risky(text, language)
    if language == "it" and not flux:
        text = italian.spell(text)
    if text[-1].isalnum() and language not in ("ja", "zh"):
        text += "."
    pieces = []
    while len(text) > MAX_CHARACTERS:
        cut = _find_cut(text, MAX_CHARACTERS)
        pieces.append(text[:cut].strip())
        text = text[cut:].strip()
    pieces.append(text)
    return [
        (
            piece,
            not flux
            and (_is_risky(piece, language) or (risky and piece is pieces[-1])),
        )
        for piece in pieces
        if piece
    ]


async def split(stream: AsyncIterable[str], language: str) -> AsyncGenerator[str]:
    """Yield each sentence as soon as it is complete."""
    waiting = ""

    def take(final: bool) -> str | None:
        nonlocal waiting
        waiting = waiting.lstrip()
        end = _find_end(waiting, final, language)
        if (end or len(waiting)) > MAX_WAIT:
            end = _find_cut(waiting, MAX_WAIT)
        elif end is None:
            if not final or not waiting:
                return None
            end = len(waiting)
        sentence, waiting = waiting[:end], waiting[end:]
        return sentence

    async for piece in stream:
        waiting += piece
        while sentence := take(final=False):
            yield sentence
    while sentence := take(final=True):
        yield sentence
