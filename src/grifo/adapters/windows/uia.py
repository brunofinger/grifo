"""Reads the selection of the focused program through UI Automation (Windows only).

No copy and no clipboard: the program itself says what is selected. Many programs do (Notepad,
Word, Edge, Chrome); others do not, and then Grifo copies the selection on click, as before.
The calls run on one COM thread of their own; a call that takes longer than the time limit
is answered with "unknown" and left to finish in the background.
"""

from __future__ import annotations

import contextlib
import logging
import queue
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from grifo.core.ports import SelectionInfo

log = logging.getLogger(__name__)

TIMEOUT_S = 0.15
MAX_CHARS = 20_000  # the most characters read from a selection
RETRY_S = 0.05  # a browser builds its UI Automation tree once a client first asks
_TEXT_PATTERN_ID = 10014  # UIA_TextPatternId


@dataclass
class _Request:
    """One read handed to the COM thread.

    Attributes:
        done: Set by the COM thread when `info` is ready.
        info: The answer.
    """

    done: threading.Event = field(default_factory=threading.Event)
    info: SelectionInfo = field(default_factory=SelectionInfo)


def _read_focused(automation: Any, uia: Any) -> SelectionInfo:
    """Ask UI Automation for the focused element's selection (on the COM thread).

    Args:
        automation: The `IUIAutomation` object.
        uia: The generated `UIAutomationClient` module.

    Returns:
        The selection and whether the element is a password field.
    """
    element = automation.GetFocusedElement()
    if not element:  # None, or a NULL COM pointer
        return SelectionInfo()
    if element.CurrentIsPassword:
        return SelectionInfo(password=True)
    pattern = element.GetCurrentPattern(_TEXT_PATTERN_ID)
    if not pattern:
        return SelectionInfo()
    ranges = pattern.QueryInterface(uia.IUIAutomationTextPattern).GetSelection()
    if not ranges:
        return SelectionInfo()
    text = "".join(ranges.GetElement(i).GetText(MAX_CHARS) for i in range(ranges.Length))
    return SelectionInfo(text[:MAX_CHARS] or None)


def _answer(automation: Any, uia: Any) -> SelectionInfo:
    """Read the focused element, asking once more when the first answer says nothing.

    Chromium browsers build their UI Automation tree only once a client first asks, so
    their first answer may name an element without text, even on a password field.

    Args:
        automation: The `IUIAutomation` object.
        uia: The generated `UIAutomationClient` module.

    Returns:
        The selection, the password flag, or an empty `SelectionInfo` after two tries.
    """
    info = SelectionInfo()
    for attempt in range(2):
        if attempt:
            time.sleep(RETRY_S)
        try:
            info = _read_focused(automation, uia)
        except Exception as exc:  # a program's broken UI Automation must not stop Grifo
            log.info("UI Automation could not read the selection: %s", type(exc).__name__)
            continue
        if info.text is not None or info.password:
            return info
    return info


def _connect() -> tuple[Any, Any]:  # pragma: no cover - Windows only (test-windows.ps1)
    """Start COM on this thread and create UI Automation.

    Returns:
        The `IUIAutomation` object and the generated `UIAutomationClient` module.
    """
    if "comtypes" not in sys.modules:
        # Importing comtypes starts COM on the importing thread, by default in the
        # single-threaded mode; UI Automation clients should use the multithreaded one.
        sys.coinit_flags = 0  # type: ignore[attr-defined]  # COINIT_MULTITHREADED
    import comtypes
    import comtypes.client

    with contextlib.suppress(OSError):  # already started on this thread by the import
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    uia = comtypes.client.GetModule("UIAutomationCore.dll")
    return comtypes.client.CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation), uia


class UiaSelectionReader:
    """`SelectionReader` over UI Automation, through `comtypes`."""

    def __init__(
        self, timeout_s: float = TIMEOUT_S, connect: Callable[[], tuple[Any, Any]] = _connect
    ) -> None:
        """Create the reader (the COM thread starts on the first read).

        Args:
            timeout_s: The longest a read may block its caller, in seconds.
            connect: Creates UI Automation on the COM thread (tests pass a fake).
        """
        self._timeout_s = timeout_s
        self._connect = connect
        self._requests: queue.Queue[_Request] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._busy = threading.Event()

    def read(self) -> SelectionInfo:
        """Read the focused program's selection.

        Returns:
            What could be read within the time limit; empty when it took too long, when
            the last read is still running, or when the program does not say.
        """
        if self._busy.is_set():
            return SelectionInfo()
        if self._thread is None:
            self._thread = threading.Thread(target=self._serve, daemon=True, name="uia")
            self._thread.start()
        request = _Request()
        self._busy.set()
        self._requests.put(request)
        if not request.done.wait(self._timeout_s):
            log.info("UI Automation took too long to read the selection")
            return SelectionInfo()
        return request.info

    def _serve(self) -> None:
        """COM thread: create UI Automation once, then answer every request.

        Any failure of a program's UI Automation (COM errors included) only means the
        selection is unknown; it is logged by type, never with text.
        """
        try:
            automation, uia = self._connect()
        except Exception as exc:  # COM errors are not OSError
            log.warning("UI Automation is not available: %s", type(exc).__name__)
            automation = uia = None
        while True:
            request = self._requests.get()
            try:
                if automation is not None:
                    request.info = _answer(automation, uia)
            finally:
                request.done.set()
                self._busy.clear()
