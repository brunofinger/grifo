"""Palette actions: the default list, the result types and the local (non-AI) actions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import quote


class Kind(StrEnum):
    """Type of an action, used by the interface for labels and behavior."""

    LOCAL = "local"
    AI = "ai"
    OPEN_URL = "open_url"


@dataclass(frozen=True)
class Action:
    """An action shown in the palette.

    Attributes:
        key: Stable identifier (e.g. `ai_fix`, `ai_translate:English`).
        name: Name shown in the list.
        description: Short text under the name; also used by the search.
        kind: Type of the action.
        icon: Icon file name without `.svg`; empty means the interface picks one by key.
        ask_hint: The instruction of a custom action that uses `{ask}` (the palette asks
            for the answer before running, showing this as the hint); `""` otherwise.
    """

    key: str
    name: str
    description: str
    kind: Kind
    icon: str = ""
    ask_hint: str = ""


CUSTOM_PREFIX = "custom:"
# Key of the instruction typed in the palette ("Ask AI"); never part of the action list.
ASK_KEY = "ai_ask"
# Key of the palette's "Last result" row; it shows a stored result and runs nothing.
LAST_KEY = "last_result"
# Key of the palette's "Copy text" row, for text read from the screen; it runs nothing.
COPY_KEY = "copy_text"
# Key of the local action that speaks the text.
SPEAK_KEY = "read_aloud"
ASK_DESCRIPTION = "Ask AI"
CLIPBOARD_EMPTY = "Copy something first: this action uses the clipboard"
DEFAULT_CUSTOM_ICON = "sparkles"
# Icons a custom action can use; one `.svg` per name in `ui/assets/icons` (a test checks).
ICON_NAMES = (
    "book",
    "briefcase",
    "bulb",
    "language",
    "letter-case-lower",
    "letter-case-upper",
    "list-details",
    "map-pin",
    "mood-smile",
    "player-play",
    "search",
    "sparkles",
    "text-wrap-disabled",
    "wand",
    "world",
)


TEXT_SLOT = "{text}"
LINK_NEEDS_TEXT = "The link needs {text} where the text goes"
LINK_NEEDS_WEB = "The link must start with https:// or http://"


@dataclass(frozen=True)
class CustomAction:
    """An action the user created in Settings: an AI instruction or a link.

    Attributes:
        id: Stable key, `custom:` followed by 8 hex digits (or a word, for the links Grifo
            comes with); generated once, never reused.
        name: Name shown in the list.
        description: Short text under the name; may be empty.
        instructions: The task sent to the AI, followed by the selected text; `""` for a
            link.
        icon: Icon file name without `.svg`.
        url: A link with `{text}` where the selected text goes; `""` for an AI action.
    """

    id: str
    name: str
    description: str
    instructions: str
    icon: str = DEFAULT_CUSTOM_ICON
    url: str = ""

    def to_action(self) -> Action:
        """Turn it into a palette action.

        Returns:
            An action whose key is the custom action's `id`: `Kind.OPEN_URL` for a link,
            `Kind.AI` otherwise.
        """
        kind = Kind.OPEN_URL if self.url else Kind.AI
        return Action(self.id, self.name, self.description, kind, self.icon)


def check_url(url: str) -> str:
    """Check a link typed for a link action.

    Args:
        url: The link, e.g. `https://www.youtube.com/results?search_query={text}`.

    Returns:
        The link, trimmed.

    Raises:
        ActionError: `LINK_NEEDS_WEB` when it is not a web address, `LINK_NEEDS_TEXT`
            when it has no `{text}`.
    """
    url = url.strip()
    if not url.lower().startswith(("https://", "http://")):
        raise ActionError(LINK_NEEDS_WEB)
    if TEXT_SLOT not in url:
        raise ActionError(LINK_NEEDS_TEXT)
    return url


def fill_url(template: str, text: str) -> str:
    """Put the selected text in a link.

    Args:
        template: The link, with `{text}` where the text goes.
        text: The selected text.

    Returns:
        The link with every `{text}` replaced by the trimmed, URL-encoded text.
    """
    return template.replace(TEXT_SLOT, quote(text.strip(), safe=""))


GOOGLE_KEY = "custom:google"
# The links Grifo comes with; added once to the custom actions (`url_actions_added`).
DEFAULT_URL_ACTIONS = (
    CustomAction(
        GOOGLE_KEY,
        "Search Google",
        "Opens the search in the browser",
        "",
        "search",
        "https://www.google.com/search?q={text}",
    ),
    CustomAction(
        "custom:youtube",
        "Search YouTube",
        "Opens the videos in the browser",
        "",
        "player-play",
        "https://www.youtube.com/results?search_query={text}",
    ),
    CustomAction(
        "custom:wikipedia",
        "Search Wikipedia",
        "Opens the article search in the browser",
        "",
        "book",
        "https://en.wikipedia.org/w/index.php?search={text}",
    ),
    CustomAction(
        "custom:maps",
        "Search Google Maps",
        "Opens the place on the map",
        "",
        "map-pin",
        "https://www.google.com/maps/search/?api=1&query={text}",
    ),
)


def ask_action(typed: str) -> Action:
    """Build the palette action that runs a typed instruction.

    Args:
        typed: The instruction typed in the search box.

    Returns:
        An AI action with key `ASK_KEY` named after the instruction.
    """
    return Action(ASK_KEY, typed, ASK_DESCRIPTION, Kind.AI, DEFAULT_CUSTOM_ICON)


@dataclass(frozen=True)
class TextResult:
    """Result with a single text (can be copied or replace the selection).

    Attributes:
        value: The resulting text.
    """

    value: str


@dataclass(frozen=True)
class LabeledText:
    """One item of a multi-text result.

    Attributes:
        label: Item label (e.g. the language).
        value: Item text.
    """

    label: str
    value: str


@dataclass(frozen=True)
class MultiResult:
    """Result with several labeled texts (e.g. Translate to all languages).

    Attributes:
        items: The items, in display order.
    """

    items: list[LabeledText]


@dataclass(frozen=True)
class OpenUrlResult:
    """Result that asks to open an address in the browser.

    Attributes:
        url: The address to open.
    """

    url: str


@dataclass(frozen=True)
class SpeakResult:
    """Result that asks to read a text aloud.

    Attributes:
        text: The text to speak.
    """

    text: str


Result = TextResult | MultiResult | OpenUrlResult | SpeakResult

ERROR_KINDS = ("generic", "not_configured", "sign_in", "usage_limit")


class ActionError(Exception):
    """Error shown to the user in the palette.

    Attributes:
        kind: Which button the interface offers: `generic` (none), `not_configured`
            (Open Settings), `sign_in` (Sign in with ChatGPT) or `usage_limit`
            (Manage usage).
    """

    def __init__(self, message: str, kind: str = "generic"):
        """Create the error.

        Args:
            message: Message shown as is.
            kind: One of `ERROR_KINDS`.

        Raises:
            ValueError: If `kind` is not a known value.
        """
        if kind not in ERROR_KINDS:
            raise ValueError(f"invalid kind: {kind}")
        super().__init__(message)
        self.kind = kind


TRANSLATE_PREFIX = "ai_translate:"

_AI_BEFORE_LANGUAGES = [("ai_fix", "Fix text", "Fixes spelling and grammar")]
_AI_AFTER_LANGUAGES = [
    ("ai_improve", "Improve text", "Makes the text clearer"),
    ("ai_formal", "More formal", "Rewrites in a formal tone"),
    ("ai_casual", "More casual", "Rewrites in a casual tone"),
    ("ai_summarize", "Summarize", "Short summary"),
    ("ai_explain", "Explain", "Explains in plain language"),
]
_LOCAL = [
    ("uppercase", "Uppercase", "Converts to UPPERCASE", Kind.LOCAL),
    ("lowercase", "Lowercase", "Converts to lowercase", Kind.LOCAL),
    ("remove_line_breaks", "Remove line breaks", "Joins the lines into one paragraph", Kind.LOCAL),
    (SPEAK_KEY, "Read aloud", "Speaks the text with a Windows voice", Kind.LOCAL),
]


def default_actions(languages: list[str]) -> list[Action]:
    """Build the palette's action list, in display order.

    Args:
        languages: Languages configured for translation; each one becomes a
            "Translate to <language>" action.

    Returns:
        The AI actions first and the local ones last. "Translate to all languages" only
        appears with 2 or more languages.
    """
    actions = [Action(k, n, d, Kind.AI) for k, n, d in _AI_BEFORE_LANGUAGES]
    actions += [
        Action(f"{TRANSLATE_PREFIX}{lang}", f"Translate to {lang}", "AI translation", Kind.AI)
        for lang in languages
    ]
    if len(languages) >= 2:
        actions.append(
            Action(
                "ai_translate_all",
                "Translate to all languages",
                "One translation per language",
                Kind.AI,
            )
        )
    actions += [Action(k, n, d, Kind.AI) for k, n, d in _AI_AFTER_LANGUAGES]
    actions += [Action(k, n, d, kind) for k, n, d, kind in _LOCAL]
    return actions


def remove_line_breaks(text: str) -> str:
    """Join the lines into a single paragraph.

    Args:
        text: Text with line breaks, tabs or repeated spaces.

    Returns:
        The text with every run of whitespace replaced by one space, trimmed.
    """
    return re.sub(r"\s+", " ", text).strip()


def run_local(key: str, text: str) -> TextResult | SpeakResult:
    """Run an action that does not use AI.

    Args:
        key: Action key (`uppercase`, `lowercase`, `remove_line_breaks` or `read_aloud`).
        text: Selected text.

    Returns:
        The transformed text, or the text to speak for `read_aloud`.

    Raises:
        ActionError: If the key is not a local action.
    """
    match key:
        case "uppercase":
            return TextResult(text.upper())
        case "lowercase":
            return TextResult(text.lower())
        case "remove_line_breaks":
            return TextResult(remove_line_breaks(text))
        case "read_aloud":
            return SpeakResult(text)
    raise ActionError(f"Unknown action: {key}")
