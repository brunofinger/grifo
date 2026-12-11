"""Grifo's look: design tokens, the Qt Style Sheet built from them and the live theme.

The values follow `.design/system.md` ("Warm Fluent"): warm paper neutrals, the Windows
accent color (brick red when there is none) and light/dark following the system.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

FALLBACK_ACCENT = "#B3361F"
INK = "#1F1C17"
WHITE = "#FFFFFF"
MIN_CONTRAST = 4.5
FONT = '"Segoe UI Variable Text", "Segoe UI", sans-serif'
MONO = '"Cascadia Mono", Consolas, monospace'
BACKDROP_ALPHA = 0.82


@dataclass(frozen=True)
class Tokens:
    """The colors of one theme (see `.design/system.md`).

    Attributes:
        dark: Whether this is the dark theme.
        bg: Window background.
        surface: Fields, cards and result text.
        hover: Hovered rows and buttons.
        border: Field and card borders.
        divider: Thin separators.
        text: Body text.
        muted: Descriptions, captions and icons.
        danger: Error text.
        favorite: The favorite star (gold, at least 3:1 against `bg` and `surface`).
        accent: Selected row and primary button.
        on_accent: Text on `accent`.
        accent_text: Links and focus lines, readable on `bg`.
    """

    dark: bool
    bg: str
    surface: str
    hover: str
    border: str
    divider: str
    text: str
    muted: str
    danger: str
    favorite: str
    accent: str
    on_accent: str
    accent_text: str


_NEUTRALS = {
    False: {
        "bg": "#F7F4EE",
        "surface": "#FFFDF9",
        "hover": "#EDE8DF",
        "border": "#DED7CA",
        "divider": "#E7E0D2",
        "text": INK,
        "muted": "#6E675B",
        "danger": "#C42B1C",
        "favorite": "#B97F00",
    },
    True: {
        "bg": "#1E1B18",
        "surface": "#29251F",
        "hover": "#2E2A24",
        "border": "#3A342D",
        "divider": "#332E28",
        "text": "#F1ECE4",
        "muted": "#A89F91",
        "danger": "#FF99A4",
        "favorite": "#F5C04A",
    },
}


def luminance(color: str) -> float:
    """Compute the WCAG relative luminance of a color.

    Args:
        color: A `#RRGGBB` color.

    Returns:
        A value from 0 (black) to 1 (white).
    """
    q = QColor(color)

    def channel(value: int) -> float:
        """Linearize one sRGB channel.

        Args:
            value: Channel value, 0–255.

        Returns:
            The linear value.
        """
        c = value / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(q.red()) + 0.7152 * channel(q.green()) + 0.0722 * channel(q.blue())


def contrast(a: str, b: str) -> float:
    """Compute the WCAG contrast ratio between two colors.

    Args:
        a: A `#RRGGBB` color.
        b: Another `#RRGGBB` color.

    Returns:
        The ratio, from 1 to 21.
    """
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def mix(color: str, toward: str, amount: float) -> str:
    """Blend a color toward another one.

    Args:
        color: The starting `#RRGGBB` color.
        toward: The `#RRGGBB` color to blend in.
        amount: 0 keeps `color`, 1 gives `toward`.

    Returns:
        The blended `#RRGGBB` color (upper case).
    """
    a, b = QColor(color), QColor(toward)
    channels = (
        round(x + (y - x) * amount)
        for x, y in ((a.red(), b.red()), (a.green(), b.green()), (a.blue(), b.blue()))
    )
    return "#" + "".join(f"{c:02X}" for c in channels)


def on_color(fill: str) -> str:
    """Choose the text color for a filled background.

    Args:
        fill: The background `#RRGGBB` color.

    Returns:
        White or ink, whichever contrasts more with `fill`.
    """
    return WHITE if contrast(fill, WHITE) >= contrast(fill, INK) else INK


def readable_on(color: str, bg: str, dark: bool) -> str:
    """Move a color toward ink (light theme) or white (dark theme) until it is readable.

    Args:
        color: The `#RRGGBB` accent.
        bg: The `#RRGGBB` background it sits on.
        dark: Whether the theme is dark.

    Returns:
        The first blend, in 10% steps, with at least `MIN_CONTRAST` against `bg`.
    """
    target = WHITE if dark else INK
    for step in range(11):
        candidate = mix(color, target, step / 10)
        if contrast(candidate, bg) >= MIN_CONTRAST:
            return candidate
    return target  # pragma: no cover (ink and white always pass on these backgrounds)


def make_tokens(dark: bool, accent: str | None = None) -> Tokens:
    """Build the tokens for a mode and accent.

    Args:
        dark: Whether to build the dark theme.
        accent: The Windows accent as `#RRGGBB`, or `None` for the brick fallback.

    Returns:
        The tokens.
    """
    base = _NEUTRALS[dark]
    fill = QColor(accent or FALLBACK_ACCENT).name().upper()
    return Tokens(
        dark=dark,
        accent=fill,
        on_accent=on_color(fill),
        accent_text=readable_on(fill, base["bg"], dark),
        **base,
    )


def rgba(color: str, alpha: float) -> str:
    """Write a color with transparency for a style sheet.

    Args:
        color: A `#RRGGBB` color.
        alpha: Opacity from 0 to 1.

    Returns:
        An `rgba(r, g, b, a)` string.
    """
    q = QColor(color)
    return f"rgba({q.red()}, {q.green()}, {q.blue()}, {round(alpha * 255)})"


def stylesheet(dark: bool = False, accent: str | None = None, tokens: Tokens | None = None) -> str:
    """Build the application's Qt Style Sheet.

    Args:
        dark: Whether to use the dark theme (ignored when `tokens` is given).
        accent: The accent color (ignored when `tokens` is given).
        tokens: Ready-made tokens.

    Returns:
        The style sheet text.
    """
    t = tokens or make_tokens(dark, accent)
    return f"""
* {{ font-family: {FONT}; font-size: 13px; }}
QWidget {{ color: {t.text}; }}
#settings, QDialog {{ background: {t.bg}; }}
QToolTip {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.border}; }}

#card {{ background: {t.bg}; border: 1px solid {t.border}; border-radius: 8px; }}
#card[backdrop="true"] {{ background: {rgba(t.bg, BACKDROP_ALPHA)}; border: none; }}
#footerLine {{ background: {t.divider}; max-height: 1px; min-height: 1px; border: none; }}
#strip {{ color: {t.muted}; font-family: {MONO}; font-size: 12px; }}
#footer, #empty, #actionDescription, #apiHelp, #testStatus, #favoritesHint {{
    color: {t.muted};
}}
#footer, #actionDescription, #apiHelp, #favoritesHint {{ font-size: 12px; }}
#favoritesHint {{ padding: 0 4px; }}
#favoriteStar {{ color: {t.favorite}; font-size: 12px; }}
QWidget[selected="true"] #favoriteStar {{ color: {t.on_accent}; }}
#actionsList {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 8px; }}
#actionsList > QWidget > QWidget {{ background: {t.surface}; }}
#sectionLabel {{ color: {t.muted}; font-size: 12px; padding: 8px 4px 2px 4px; }}
#noFavorites {{ color: {t.muted}; padding: 6px 4px; }}
#favoriteToggle {{ background: transparent; border: none; border-radius: 4px; padding: 2px; }}
#favoriteToggle:hover {{ background: {t.hover}; }}
#pageScroll, #pageScroll > QWidget > QWidget {{ background: transparent; border: none; }}
#barButton {{ background: transparent; border: none; border-radius: 6px; padding: 5px; }}
#barButton:hover {{ background: {t.hover}; }}
#favoriteToggle:focus {{ border: 1px solid {t.accent_text}; }}
#actionItem {{ border-radius: 4px; border: 1px solid transparent; }}
#actionItem[clickable="true"]:hover {{ background: {t.hover}; }}
#actionItem:focus {{ border: 1px solid {t.accent_text}; }}
#actionItem[dragging="true"] {{ background: {t.hover}; border: 1px solid {t.border}; }}
#actionName, #blockLabel {{ font-weight: 600; }}
#resultTitle, #welcomeTitle {{ font-weight: 600; font-size: 15px; }}
#aiTag {{
    color: {t.muted}; border: 1px solid {t.border}; border-radius: 3px;
    padding: 0 5px; font-size: 11px;
}}
QWidget[selected="true"] QLabel {{ color: {t.on_accent}; }}
QWidget[selected="true"] #actionDescription {{ color: {t.on_accent}; }}
QWidget[selected="true"] #aiTag {{ color: {t.on_accent}; border-color: {t.on_accent}; }}
#errorMessage, #hotkeyError, #saveError, #signInError, #modelsError {{ color: {t.danger}; }}

QLineEdit, QPlainTextEdit, QComboBox {{
    background: {t.surface}; border: 1px solid {t.border}; border-radius: 4px;
    padding: 5px 8px; selection-background-color: {t.accent}; selection-color: {t.on_accent};
}}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{
    border-bottom: 2px solid {t.accent_text};
}}
QLineEdit:disabled {{ color: {t.muted}; background: {t.bg}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{
    background: {t.surface}; border: 1px solid {t.border}; outline: 0;
    selection-background-color: {t.accent}; selection-color: {t.on_accent};
}}

QListWidget {{ background: transparent; border: none; outline: 0; }}
QListWidget::item {{ border-radius: 4px; padding: 2px; }}
QListWidget::item:hover {{ background: {t.hover}; }}
QListWidget::item:selected {{ background: {t.accent}; color: {t.on_accent}; }}
#languages {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 4px; }}

QPushButton {{
    background: {t.surface}; border: 1px solid {t.border}; border-radius: 4px;
    padding: 5px 14px; color: {t.text};
}}
QPushButton:hover {{ background: {t.hover}; }}
QPushButton:pressed {{ background: {t.divider}; }}
QPushButton:focus {{ border: 1px solid {t.accent_text}; }}
QPushButton:disabled {{ color: {t.muted}; background: {t.bg}; }}
QPushButton:default, QPushButton[primary="true"] {{
    background: {t.accent}; color: {t.on_accent}; border: 1px solid {t.accent};
}}
QPushButton:default:focus, QPushButton[primary="true"]:focus {{
    border: 1px solid {t.text};
}}
QPushButton:default:disabled {{
    background: {t.hover}; color: {t.muted}; border-color: {t.border};
}}
QPushButton#usageLink, QPushButton[link="true"] {{
    background: transparent; border: none; color: {t.accent_text}; padding: 0 4px;
}}
QPushButton#usageLink:hover, QPushButton[link="true"]:hover {{ text-decoration: underline; }}

QGroupBox {{
    background: {t.surface}; border: 1px solid {t.border}; border-radius: 8px;
    margin-top: 24px; padding: 12px 12px 8px 12px; font-weight: 600;
}}
QGroupBox::title {{ subcontrol-origin: margin; left: 4px; top: 2px; color: {t.text}; }}
QGroupBox QWidget {{ font-weight: 400; }}
QCheckBox {{ spacing: 8px; }}

QTabWidget::pane {{ border: none; border-top: 1px solid {t.divider}; top: -1px; }}
QTabBar::tab {{
    background: transparent; color: {t.muted}; padding: 6px 14px; margin-right: 2px;
    border: none; border-bottom: 2px solid transparent;
}}
QTabBar::tab:hover {{ color: {t.text}; }}
QTabBar::tab:selected {{ color: {t.text}; border-bottom: 2px solid {t.accent_text}; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{
    background: {t.border}; border-radius: 3px; min-height: 24px; margin: 2px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; }}

QMenu {{ background: {t.surface}; border: 1px solid {t.border}; padding: 4px; }}
QMenu::item {{ padding: 6px 24px 6px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background: {t.hover}; color: {t.text}; }}
QMenu::separator {{ height: 1px; background: {t.divider}; margin: 4px 8px; }}
"""


_current = make_tokens(False)


def current() -> Tokens:
    """Return the tokens in use (light with the fallback accent until a `Theme` applies).

    Returns:
        The tokens.
    """
    return _current


def system_accent(palette: QPalette, platform: str = sys.platform) -> str | None:
    """Read the Windows accent color that Qt puts in the palette.

    Args:
        palette: The application palette.
        platform: `sys.platform` (other systems have no Windows accent).

    Returns:
        The accent as `#RRGGBB`, or `None` outside Windows.
    """
    if platform != "win32":
        return None
    return palette.color(QPalette.ColorRole.Accent).name().upper()


def system_is_dark() -> bool:
    """Tell whether Windows is in dark mode.

    Returns:
        `True` when the system color scheme is dark.
    """
    return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark


class Theme(QObject):
    """Applies the style sheet and re-applies it when the mode or the accent changes.

    Attributes:
        changed: Emitted after new tokens are applied.
    """

    changed = Signal()

    def __init__(
        self,
        app: QApplication,
        *,
        is_dark: Callable[[], bool] = system_is_dark,
        accent: Callable[[], str | None] | None = None,
    ):
        """Set up the theme (call `apply` to use it).

        Args:
            app: The Qt application.
            is_dark: Reads the system mode.
            accent: Reads the system accent; defaults to `system_accent` on the app palette.
        """
        super().__init__(app)
        self._app = app
        self._is_dark = is_dark
        self._accent = accent or (lambda: system_accent(app.palette()))
        app.setStyle("Fusion")
        app.installEventFilter(self)
        QGuiApplication.styleHints().colorSchemeChanged.connect(self.apply)

    def apply(self, *_: object) -> Tokens:
        """Build the tokens from the system and apply the style sheet if anything changed.

        Args:
            *_: Ignored (the color scheme signal sends the new scheme).

        Returns:
            The tokens in use.
        """
        global _current
        tokens = make_tokens(self._is_dark(), self._accent())
        if tokens != _current or not self._app.styleSheet():
            _current = tokens
            self._app.setStyleSheet(stylesheet(tokens=tokens))
            self.changed.emit()
        return tokens

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt name)
        """Re-apply when Windows changes the palette (a new accent color).

        Args:
            watched: The object that received the event.
            event: The event.

        Returns:
            Always `False`, so the event goes on.
        """
        if watched is self._app and event.type() == QEvent.Type.ApplicationPaletteChange:
            self.apply()
        return False
