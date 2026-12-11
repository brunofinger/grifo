"""Recognize what a selection is (a link, a sum, JSON…) and the action that fits it.

Pure rules, run on the whole selection only. Nothing here reaches the network or the disk;
math is parsed with `ast`, never `eval`.
"""

from __future__ import annotations

import ast
import json
import math
import operator
import re
from collections.abc import Callable
from dataclasses import dataclass, field

MAX_LENGTH = 2000  # longer selections are not recognized

LINK = "link"
EMAIL = "email"
MATH = "math"
DURATION = "duration"
UNIT = "unit"
JSON = "json"
COLOR = "color"
PATH = "path"

OPEN_LINK = "open_link"
WRITE_EMAIL = "write_email"
COPY_VALUE = "copy_value"
FORMAT_JSON = "format_json"
OPEN_FOLDER = "open_folder"
RECOGNIZED_KEYS = frozenset({OPEN_LINK, WRITE_EMAIL, COPY_VALUE, FORMAT_JSON, OPEN_FOLDER})

METRIC = "metric"
IMPERIAL = "imperial"
UNIT_SYSTEMS = (METRIC, IMPERIAL)


@dataclass(frozen=True)
class Recognized:
    """What the selection was recognized as.

    Attributes:
        kind: `LINK`, `EMAIL`, `MATH`, `DURATION`, `UNIT`, `JSON`, `COLOR` or `PATH`.
        key: The action it offers (`OPEN_LINK`, `WRITE_EMAIL`, `COPY_VALUE`,
            `FORMAT_JSON` or `OPEN_FOLDER`).
        label: What the bar shows for it, e.g. `= 13.8` or `Open link`.
        value: What the action uses: the address, the result, the formatted JSON…
    """

    kind: str
    key: str
    label: str
    value: str = field(repr=False)


# --- links and addresses ----------------------------------------------------------------

_LINK = re.compile(r"(?:https?://|www\.)[^\s<>\"]+\.[^\s<>\"]+|https?://[^\s<>\"]+", re.I)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")


def _link(text: str) -> Recognized | None:
    """Recognize a web address.

    Args:
        text: The trimmed selection.

    Returns:
        Open link, with `https://` added to a `www.` address.
    """
    if not _LINK.fullmatch(text):
        return None
    url = text if text.lower().startswith("http") else f"https://{text}"
    return Recognized(LINK, OPEN_LINK, "Open link", url)


def _email(text: str) -> Recognized | None:
    """Recognize an email address.

    Args:
        text: The trimmed selection.

    Returns:
        Write an email, with a `mailto:` address.
    """
    if not _EMAIL.fullmatch(text):
        return None
    return Recognized(EMAIL, WRITE_EMAIL, "Write an email", f"mailto:{text}")


# --- numbers ----------------------------------------------------------------------------

_THOUSANDS = re.compile(r"\d{1,3}(?:,\d{3})+(?!\d)")


def _plain_numbers(text: str) -> str:
    """Turn decimal commas into points and drop thousands separators.

    `1,5` is one and a half; `1,000` is a thousand; with a point too (`1,000.5`) the commas
    are thousands separators.

    Args:
        text: Text with numbers.

    Returns:
        The text with numbers Python can read.
    """
    if "." in text:
        return text.replace(",", "")
    text = _THOUSANDS.sub(lambda m: m.group().replace(",", ""), text)
    return text.replace(",", ".")


def _number(value: float, places: int) -> str:
    """Write a number without needless zeros.

    Args:
        value: The number.
        places: The most decimal places.

    Returns:
        E.g. `13.8`, `4`, `-1.1`.
    """
    text = f"{value:.{places}f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


# --- math -------------------------------------------------------------------------------

_OPERATORS: dict[type, Callable[..., float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}
_MATH_CHARS = re.compile(r"[\d\s.,+\-*/%^()x×÷]+")
_HAS_OPERATOR = re.compile(r"\d\s*[+\-*/%^x×÷]\s*[\d(]|\)\s*[+\-*/%^x×÷]")
MAX_POWER = 100
# Dates (2024-12-11, 11/12/2024), phone numbers and ranges (555-0199, 10-20): not sums.
_NOT_A_SUM = re.compile(r"\d+(?:[-/.]\d+){2,}|\d+-\d+")


def _evaluate(node: ast.AST) -> float:
    """Work out a parsed sum, allowing only numbers and arithmetic.

    Args:
        node: A node of the parsed expression.

    Returns:
        Its value.

    Raises:
        ValueError: For anything but numbers and arithmetic, or a huge power.
        ZeroDivisionError: For a division by zero.
    """
    if isinstance(node, ast.Expression):
        return _evaluate(node.body)
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPERATORS:
        return _OPERATORS[type(node.op)](_evaluate(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
        left, right = _evaluate(node.left), _evaluate(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_POWER:
            raise ValueError("power too large")
        return _OPERATORS[type(node.op)](left, right)
    raise ValueError("not arithmetic")


def _math(text: str) -> Recognized | None:
    """Recognize a sum such as `12*1.15` or `1,5 + 2` and work it out.

    Args:
        text: The trimmed selection.

    Returns:
        Copy value, labeled with the result (`= 13.8`).
    """
    if not _MATH_CHARS.fullmatch(text) or not _HAS_OPERATOR.search(text):
        return None
    if _NOT_A_SUM.fullmatch(text):
        return None
    source = _plain_numbers(text).replace("^", "**")
    source = re.sub(r"[x×]", "*", source).replace("÷", "/")
    try:
        value = _evaluate(ast.parse(source, mode="eval"))
    except (SyntaxError, ValueError, ZeroDivisionError, OverflowError):
        return None
    if not math.isfinite(value):
        return None
    result = _number(value, 10)
    return Recognized(MATH, COPY_VALUE, f"= {result}", result)


# --- durations --------------------------------------------------------------------------

_DURATION_TERM = r"\d+\s*h(?:\s*\d{1,2}(?:\s*min|m)?)?|\d+\s*(?:min|m)"
_DURATION = re.compile(rf"(?:{_DURATION_TERM})(?:\s*[+-]\s*(?:{_DURATION_TERM}))+", re.I)
_TERM = re.compile(rf"([+-]?)\s*({_DURATION_TERM})", re.I)


def _minutes(term: str) -> int:
    """Count the minutes of one duration, such as `3h20`, `2h` or `45min`.

    Args:
        term: The duration.

    Returns:
        Its length in minutes.
    """
    numbers = [int(n) for n in re.findall(r"\d+", term)]
    if "h" in term.lower():
        return numbers[0] * 60 + (numbers[1] if len(numbers) > 1 else 0)
    return numbers[0]


def _duration(text: str) -> Recognized | None:
    """Recognize a sum of durations such as `3h20 + 45min`.

    Args:
        text: The trimmed selection.

    Returns:
        Copy value, labeled with the total (`= 4h05`).
    """
    if not _DURATION.fullmatch(text):
        return None
    total = sum((-1 if sign == "-" else 1) * _minutes(term) for sign, term in _TERM.findall(text))
    sign = "-" if total < 0 else ""
    hours, minutes = divmod(abs(total), 60)
    result = f"{sign}{hours}h{minutes:02d}" if hours else f"{sign}{minutes}min"
    return Recognized(DURATION, COPY_VALUE, f"= {result}", result)


# --- units ------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Unit:
    """One unit and how to turn it into the other system.

    Attributes:
        symbol: How the result writes it.
        system: `METRIC` or `IMPERIAL`.
        target: The symbol of the unit of the other system it becomes.
        factor: Multiplies a value to get the target unit (not for temperatures).
        places: Decimal places of a result in this unit.
    """

    symbol: str
    system: str
    target: str
    factor: float = 1.0
    places: int = 2


_UNITS = {
    u.symbol: u
    for u in (
        _Unit("mm", METRIC, "in", 1 / 25.4),
        _Unit("cm", METRIC, "in", 1 / 2.54),
        _Unit("m", METRIC, "ft", 1 / 0.3048),
        _Unit("km", METRIC, "mi", 1 / 1.609344),
        _Unit("in", IMPERIAL, "cm", 2.54),
        _Unit("ft", IMPERIAL, "m", 0.3048),
        _Unit("yd", IMPERIAL, "m", 0.9144),
        _Unit("mi", IMPERIAL, "km", 1.609344),
        _Unit("g", METRIC, "oz", 1 / 28.349523125),
        _Unit("kg", METRIC, "lb", 1 / 0.45359237),
        _Unit("oz", IMPERIAL, "g", 28.349523125),
        _Unit("lb", IMPERIAL, "kg", 0.45359237),
        _Unit("ml", METRIC, "fl oz", 1 / 29.5735295625),
        _Unit("l", METRIC, "gal", 1 / 3.785411784),
        _Unit("fl oz", IMPERIAL, "ml", 29.5735295625),
        _Unit("gal", IMPERIAL, "l", 3.785411784),
        _Unit("km/h", METRIC, "mph", 1 / 1.609344),
        _Unit("mph", IMPERIAL, "km/h", 1.609344),
        _Unit("°C", METRIC, "°F", places=1),
        _Unit("°F", IMPERIAL, "°C", places=1),
    )
}
_ALIASES = {
    "inch": "in",
    "inches": "in",
    '"': "in",
    "feet": "ft",
    "foot": "ft",
    "'": "ft",
    "miles": "mi",
    "mile": "mi",
    "lbs": "lb",
    "pounds": "lb",
    "kmh": "km/h",
    "kph": "km/h",
    "c": "°C",
    "ºc": "°C",
    "°c": "°C",
    "f": "°F",
    "ºf": "°F",
    "°f": "°F",
    "floz": "fl oz",
}
_QUANTITY = re.compile(r"(-?\d+(?:[.,]\d+)?)\s*([a-zA-Z°º\"'/ ]+?)\.?")


def _unit_named(name: str) -> _Unit | None:
    """Find a unit by how it was written.

    Args:
        name: E.g. `mi`, `Miles`, `°F`, `km/h`.

    Returns:
        The unit, or `None` when it is not one Grifo converts.
    """
    clean = " ".join(name.split())
    key = _ALIASES.get(clean.lower(), clean)
    return _UNITS.get(key) or _UNITS.get(key.lower())


def _convert(value: float, unit: _Unit) -> float:
    """Turn a value into the unit's target.

    Args:
        value: The value.
        unit: Its unit.

    Returns:
        The value in `unit.target`.
    """
    if unit.symbol == "°C":
        return value * 9 / 5 + 32
    if unit.symbol == "°F":
        return (value - 32) * 5 / 9
    return value * unit.factor


def _quantity(text: str, units: str) -> Recognized | None:
    """Recognize a number with a unit of the other system, such as `5 mi` with metric.

    Args:
        text: The trimmed selection.
        units: The user's system, `METRIC` or `IMPERIAL`.

    Returns:
        Copy value, labeled with the conversion (`8.05 km`).
    """
    match = _QUANTITY.fullmatch(text)
    if match is None:
        return None
    unit = _unit_named(match.group(2))
    if unit is None or unit.system == units:
        return None
    value = _convert(float(match.group(1).replace(",", ".")), unit)
    target = _UNITS[unit.target]
    result = f"{_number(value, target.places)} {target.symbol}"
    return Recognized(UNIT, COPY_VALUE, result, result)


# --- JSON, colors, paths ------------------------------------------------------------------


def _json(text: str) -> Recognized | None:
    """Recognize a JSON object or list.

    Args:
        text: The trimmed selection.

    Returns:
        Format JSON, with the text indented by 2 spaces, keys in their order.
    """
    if text[:1] not in "{[":
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    formatted = json.dumps(data, indent=2, ensure_ascii=False)
    return Recognized(JSON, FORMAT_JSON, "Format JSON", formatted)


_HEX = re.compile(r"#(?:[0-9a-f]{3}|[0-9a-f]{6})", re.I)
_RGB = re.compile(r"rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)", re.I)


def _color(text: str) -> Recognized | None:
    """Recognize a hex or `rgb()` color and write it the other way.

    Args:
        text: The trimmed selection.

    Returns:
        Copy value, labeled with the other format (`rgb(255, 136, 0)` or `#ff8800`).
    """
    if _HEX.fullmatch(text):
        digits = text[1:]
        if len(digits) == 3:
            digits = "".join(c * 2 for c in digits)
        r, g, b = (int(digits[i : i + 2], 16) for i in (0, 2, 4))
        result = f"rgb({r}, {g}, {b})"
    elif match := _RGB.fullmatch(text):
        channels = [int(c) for c in match.groups()]
        if max(channels) > 255:
            return None
        result = "#" + "".join(f"{c:02x}" for c in channels)
    else:
        return None
    return Recognized(COLOR, COPY_VALUE, result, result)


_PATH = re.compile(r"(?:[a-z]:\\|\\\\[^\\/:*?\"<>|\r\n]+\\)[^/:*?\"<>|\r\n]*", re.I)


def _path(text: str) -> Recognized | None:
    """Recognize a Windows file or folder path.

    Args:
        text: The trimmed selection, quotes allowed around it.

    Returns:
        Open folder, with the folder: the path itself, or the one holding a file (a last
        part with an extension).
    """
    path = text.strip('"')
    if not _PATH.fullmatch(path):
        return None
    head, _, last = path.rstrip("\\").rpartition("\\")
    folder = head if "." in last and head else path
    if re.fullmatch(r"[a-z]:", folder, re.I):
        folder += "\\"
    return Recognized(PATH, OPEN_FOLDER, "Open folder", folder)


def recognize(text: str, units: str = METRIC) -> Recognized | None:
    """Tell what a selection is, when it is one of the kinds Grifo knows.

    Args:
        text: The whole selection.
        units: The user's unit system, `METRIC` or `IMPERIAL`.

    Returns:
        What it is and the action that fits; `None` for plain text, a blank or a selection
        longer than `MAX_LENGTH`.
    """
    clean = text.strip()
    if not clean or len(clean) > MAX_LENGTH:
        return None
    for rule in (_json, _link, _email, _color, _path, _duration, _math):
        found = rule(clean)
        if found is not None:
            return found
    return _quantity(clean, units)
