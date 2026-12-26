"""Numbers as English words for Misaki (Kokoro's phoneme converter). Misaki asks for `from num2words import num2words`; the package of that name is LGPL,
which the app does not ship (scripts/make_notices.py refuses copyleft), so this small module answers the same calls: cardinal, ordinal and
year for whole numbers, and digit-by-digit decimals. American style ("one hundred twenty three", no "and")."""

ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen",
        "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
SCALES = [(10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (10**3, "thousand")]
IRREGULAR = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}


def _below_thousand(n: int) -> str:
    words = []
    if n >= 100:
        words += [ONES[n // 100], "hundred"]
        n %= 100
    if n >= 20:
        words.append(TENS[n // 10] + (f"-{ONES[n % 10]}" if n % 10 else ""))
    elif n or not words:
        words.append(ONES[n])
    return " ".join(words)


def cardinal(n: int) -> str:
    if n < 0:
        return "minus " + cardinal(-n)
    if n < 1000:
        return _below_thousand(n)
    parts = []
    for size, name in SCALES:
        if n >= size:
            parts.append(f"{cardinal(n // size)} {name}")
            n %= size
    if n:
        parts.append(_below_thousand(n))
    return " ".join(parts)


def ordinal(n: int) -> str:
    head, sep, last = cardinal(n).rpartition(" ")
    prefix, dash, piece = last.rpartition("-")   # "twenty-one": the part that changes is "one"
    piece = IRREGULAR.get(piece) or (piece[:-1] + "ieth" if piece.endswith("y") else piece + "th")
    return head + sep + prefix + dash + piece


def year(n: int) -> str:
    if 1100 <= n <= 9999 and not 2000 <= n <= 2009:
        high, low = divmod(n, 100)
        if low == 0:
            return f"{cardinal(high)} hundred"
        return f"{cardinal(high)} {'oh ' + ONES[low] if low < 10 else cardinal(low)}"
    return cardinal(n)


def num2words(value, to: str = "cardinal", lang: str = "en", **_ignored) -> str:
    if isinstance(value, float) and not value.is_integer():
        whole, _, fraction = repr(abs(value)).partition(".")
        return ("minus " if value < 0 else "") + f"{cardinal(int(whole))} point " + " ".join(ONES[int(d)] for d in fraction)
    n = int(value)
    return {"ordinal": ordinal, "year": year}.get(to, cardinal)(n)
