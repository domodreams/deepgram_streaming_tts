"""Numbers written out in Italian, before the text goes to an Italian voice.

The voices often stop in the middle of a long number at the end of a sentence.
With the words apart ("duemila ventisei") and a full stop they do it less often;
the client deals with the times they still do.
"""

from __future__ import annotations

import re

_UNITS = (
    "zero uno due tre quattro cinque sei sette otto nove dieci undici dodici tredici "
    "quattordici quindici sedici diciassette diciotto diciannove"
).split()
_TENS = "venti trenta quaranta cinquanta sessanta settanta ottanta novanta".split()
_MONTHS = (
    "gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|"
    "novembre|dicembre"
)

# A number that is not part of a code, an address, a date with slashes or a name
_START = r"(?<![\w.,:/-])"
_END = r"(?![\w/:-]|[.,][0-9])"
_TIME = re.compile(
    rf"{_START}([01]?[0-9]|2[0-3]):([0-5][0-9])(?::[0-5][0-9])?{_END}"
)
_FIRST = re.compile(rf"{_START}1(?=\s+(?:{_MONTHS})\b)", re.IGNORECASE)
_NUMBER = re.compile(rf"(?<![\w.,:/])(?<!\w-)(-?)([0-9]+)(?:[.,]([0-9]+))?{_END}")

# Any number made of words
_WORD = re.compile(
    f"(?:{'|'.join(_UNITS)}|tré|{'|'.join(f'{ten}?' for ten in _TENS)}"
    "|cento?|mille|mila)+",
    re.IGNORECASE,
)
_SELDOM_NUMBERS = ("uno", "mille")  # "grazie mille"


def _below_thousand(n: int) -> str:
    if n < 20:
        return _UNITS[n]
    if n < 100:
        tens, unit = _TENS[n // 10 - 2], n % 10
        if unit == 0:
            return tens
        if unit in (1, 8):
            tens = tens[:-1]
        return tens + ("tré" if unit == 3 else _UNITS[unit])
    hundreds = ("" if n < 200 else _UNITS[n // 100]) + "cento"
    rest = n % 100
    if rest == 0:
        return hundreds
    if rest == 8 or rest // 10 == 8:
        hundreds = hundreds[:-1]
    return hundreds + ("tré" if rest == 3 else _below_thousand(rest))


def words(n: int) -> str:
    """Return a whole number from 0 to 999999, with the thousands apart."""
    if n < 1000:
        return _below_thousand(n)
    thousands, rest = divmod(n, 1000)
    if thousands == 1:
        head = "mille"
    else:
        head = _below_thousand(thousands).replace("tré", "tre") + "mila"
    return f"{head} {_below_thousand(rest)}" if rest else head


def _time(match: re.Match[str]) -> str:
    hour, minute = int(match[1]), int(match[2])
    said = "una" if hour == 1 else words(hour)
    return f"{said} e {words(minute)}" if minute else said


def _number(match: re.Match[str]) -> str:
    minus, whole, decimals = match.groups()
    if len(whole) > 6 or (len(whole) > 1 and whole[0] == "0"):
        return match[0]  # more a code than a number
    if whole == "1" and decimals is None:
        return match[0]  # "un", "una" or "uno": the voice knows better
    said = words(int(whole))
    if decimals is not None:
        rest = decimals.lstrip("0")
        tail = ["zero"] * (len(decimals) - len(rest))
        if len(rest) > 3:
            tail += [_UNITS[int(digit)] for digit in rest]
        elif rest:
            tail.append(words(int(rest)))
        said += " virgola " + " ".join(tail)
    return f"meno {said}" if minus else said


def spell(text: str) -> str:
    """Write out the times and the numbers of a text."""
    text = _TIME.sub(_time, text)
    text = _FIRST.sub("primo", text)
    text = _NUMBER.sub(_number, text)
    return re.sub(r"(?<=\w)\s?%", " per cento", text)


def is_number(word: str) -> bool:
    """Return whether a word is a number written out."""
    return bool(_WORD.fullmatch(word)) and word.lower() not in _SELDOM_NUMBERS
