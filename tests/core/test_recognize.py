import pytest

from grifo.core.recognize import (
    COLOR,
    COPY_VALUE,
    DURATION,
    EMAIL,
    FORMAT_JSON,
    IMPERIAL,
    JSON,
    LINK,
    MATH,
    MAX_LENGTH,
    METRIC,
    OPEN_FOLDER,
    OPEN_LINK,
    PATH,
    UNIT,
    WRITE_EMAIL,
    Recognized,
    recognize,
)


def found(text, units=METRIC):
    r = recognize(text, units)
    return None if r is None else (r.kind, r.key, r.label, r.value)


@pytest.mark.parametrize(
    ("text", "url"),
    [
        ("https://x.com/a?b=1", "https://x.com/a?b=1"),
        ("  http://example.org  ", "http://example.org"),
        ("www.example.com/page", "https://www.example.com/page"),
        ("https://localhost", "https://localhost"),
    ],
)
def test_links(text, url):
    assert found(text) == (LINK, OPEN_LINK, "Open link", url)


def test_email():
    assert found("ana.souza+news@mail.example.com") == (
        EMAIL,
        WRITE_EMAIL,
        "Write an email",
        "mailto:ana.souza+news@mail.example.com",
    )


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("12*1.15", "13.8"),
        ("1,5 + 2", "3.5"),
        ("(3 + 4) x 2", "14"),
        ("10 ÷ 4", "2.5"),
        ("2^10", "1024"),
        ("1,000 + 1", "1001"),
        ("1,000.5 * 2", "2001"),
        ("-3 + 1", "-2"),
        ("10 % 3", "1"),
        ("0.1 + 0.2", "0.3"),
        ("-0.0 * 1", "0"),
    ],
)
def test_sums(text, result):
    assert found(text) == (MATH, COPY_VALUE, f"= {result}", result)


@pytest.mark.parametrize(
    "text",
    [
        "2024",
        "2024-12-11",
        "11/12/2024",
        "555-0199",
        "1 / 0",
        "2 ** 1000",
        "9^999",
        "(1 + 2",
        "1 + + ",
        "__import__('os')",
        "1e308 * 1e308",
        "1 + (7 // 2)",  # floor division is not offered
        "9^99 * 9^99 * 9^99 * 9^99",  # too large: infinite
    ],
)
def test_not_sums(text):
    assert recognize(text) is None


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("3h20 + 45min", "4h05"),
        ("1h - 15m", "45min"),
        ("2h + 3h", "5h00"),
        ("10min - 1h", "-50min"),
        ("1h30m + 1h45m", "3h15"),
    ],
)
def test_durations(text, result):
    assert found(text) == (DURATION, COPY_VALUE, f"= {result}", result)


@pytest.mark.parametrize(
    ("text", "units", "result"),
    [
        ("5 mi", METRIC, "8.05 km"),
        ("30 °F", METRIC, "-1.1 °C"),
        ("30F", METRIC, "-1.1 °C"),
        ("6 feet", METRIC, "1.83 m"),
        ("2,5 lbs", METRIC, "1.13 kg"),
        ("100 km/h", IMPERIAL, "62.14 mph"),
        ("20 °C", IMPERIAL, "68 °F"),
        ("1 l", IMPERIAL, "0.26 gal"),
        ("12 fl  oz", METRIC, "354.88 ml"),
        ("5 Miles.", METRIC, "8.05 km"),
    ],
)
def test_units(text, units, result):
    assert found(text, units) == (UNIT, COPY_VALUE, result, result)


@pytest.mark.parametrize("text", ["5 mi", "5 parsecs", "mi 5"])
def test_units_already_in_the_users_system_or_unknown(text):
    assert recognize(text, IMPERIAL) is None


def test_json_keeps_the_key_order():
    r = recognize('{"b":1,"a":[1,2],"ç":"é"}')
    assert (r.kind, r.key, r.label) == (JSON, FORMAT_JSON, "Format JSON")
    assert r.value == '{\n  "b": 1,\n  "a": [\n    1,\n    2\n  ],\n  "ç": "é"\n}'


def test_broken_json_is_plain_text():
    assert recognize('{"a": }') is None


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("#ff8800", "rgb(255, 136, 0)"),
        ("#F80", "rgb(255, 136, 0)"),
        ("rgb(255, 136, 0)", "#ff8800"),
        ("RGB(1,2,3)", "#010203"),
    ],
)
def test_colors(text, result):
    assert found(text) == (COLOR, COPY_VALUE, result, result)


def test_an_rgb_channel_over_255_is_not_a_color():
    assert recognize("rgb(256, 0, 0)") is None


@pytest.mark.parametrize(
    ("text", "folder"),
    [
        (r"C:\Users\x\a.txt", r"C:\Users\x"),
        (r"C:\Users\x\Documents", r"C:\Users\x\Documents"),
        (r'"C:\Program Files\App\app.exe"', r"C:\Program Files\App"),
        ("C:\\", "C:\\"),
        (r"C:\a.txt", "C:\\"),
        (r"\\server\share\file.docx", r"\\server\share"),
    ],
)
def test_paths(text, folder):
    assert found(text) == (PATH, OPEN_FOLDER, "Open folder", folder)


@pytest.mark.parametrize(
    "text", ["", "   ", "A plain sentence.", "x" * (MAX_LENGTH + 1), "C:", "C:/x"]
)
def test_plain_text_is_nothing(text):
    assert recognize(text) is None


def test_the_value_is_not_in_the_repr():
    assert "secret" not in repr(Recognized(LINK, OPEN_LINK, "Open link", "secret"))
