"""Fakes shared by the tests (no real keyboard or clipboard)."""


class FakeDesktop:
    """Records every call; `send_copy` puts `copied` on the clipboard after `copy_delay_ms`."""

    def __init__(
        self,
        clipboard=None,
        copied=None,
        copy_delay_ms=0,
        modifiers_ms=0,
        word=None,
        caret=None,
        can_activate=True,
        fill_delay_ms=0,
        program="notepad.exe",
        fullscreen=False,
    ):
        self.clipboard = clipboard
        self.copied = copied
        self.foreground = 77  # handle of the program the user is in
        self.can_activate = can_activate  # whether Windows lets Grifo give the focus back
        self.caret = caret  # where the text cursor is, or None
        self.word = word  # what Ctrl+C copies once the word before the cursor is selected
        self.copy_delay_ms = copy_delay_ms
        self.fill_delay_ms = fill_delay_ms  # between emptying the clipboard and filling it
        self.emptied = False
        self.modifiers_ms = modifiers_ms
        self.seq = 1
        self.now = 0
        self.pending_copy_at = None
        self.calls = []
        self.program = program  # the program of the foreground window
        self.fullscreen = fullscreen

    def _tick(self):
        if self.pending_copy_at is None or self.now < self.pending_copy_at:
            return
        if self.fill_delay_ms and not self.emptied:  # a copy empties the clipboard first
            self.emptied = True
            self.clipboard = None
            self.seq += 1
        if self.now >= self.pending_copy_at + self.fill_delay_ms:
            self.pending_copy_at = None
            self.emptied = False
            self.clipboard = self.copied
            self.seq += 1

    def get_clipboard(self):
        self.calls.append("get_clipboard")
        return self.clipboard

    def set_clipboard(self, text):
        self.calls.append(("set_clipboard", text))
        self.clipboard = text
        self.seq += 1

    def clear_clipboard(self):
        self.calls.append("clear_clipboard")
        self.clipboard = None
        self.seq += 1

    def clipboard_sequence(self):
        self._tick()
        return self.seq

    def modifiers_down(self):
        return self.now < self.modifiers_ms

    def send_copy(self):
        self.calls.append(("send_copy", self.now))
        if self.copied is not None and not self.modifiers_down():  # else it is not Ctrl+C
            self.pending_copy_at = self.now + self.copy_delay_ms

    def send_paste(self):
        self.calls.append(("send_paste", self.now))

    def caret_position(self):
        self.calls.append("caret_position")
        return self.caret

    def foreground_window(self):
        self.calls.append("foreground_window")
        return self.foreground

    def window_facts(self, handle):
        from grifo.core.ports import WindowFacts

        self.calls.append(("window_facts", handle))
        return WindowFacts(self.program, self.fullscreen)

    def activate_window(self, handle):
        self.calls.append(("activate_window", handle))
        return self.can_activate

    def send_select_word_left(self):
        self.calls.append("send_select_word_left")
        self.copied = self.word

    def sleep(self, ms):
        self.calls.append(("sleep", ms))
        self.now += ms


class FakeInputWatcher:
    """Behaves like `WindowsInputWatcher` without hooks: tests send the events."""

    def __init__(self, fail=False):
        self.fail = fail  # whether `start` is refused, as Windows may refuse a hook
        self.on_mouse = self.on_key = None
        self.starts = self.stops = 0

    def double_click_ms(self):
        return 500

    def start(self, on_mouse, on_key):
        if self.fail:
            raise OSError("hook refused")
        self.starts += 1
        self.on_mouse, self.on_key = on_mouse, on_key

    def stop(self):
        self.stops += 1
        self.on_mouse = self.on_key = None

    @property
    def watching(self):
        return self.on_mouse is not None

    def select(self, x=100, y=100, to_x=160):
        """Drag over text from (x, y) to (to_x, y), as the hooks would report it."""
        from grifo.core.gesture import DOWN, UP, MouseEvent

        self.on_mouse(MouseEvent(DOWN, x, y, 0, ibeam=True))
        self.on_mouse(MouseEvent(UP, to_x, y, 80))

    def select_with_keys(self):
        """Select with Shift+Right twice, then let Shift go, as the hooks would report it."""
        from grifo.core.gesture import MODS_UP, SELECT_KEY

        self.on_key(SELECT_KEY)
        self.on_key(SELECT_KEY)
        self.on_key(MODS_UP)

    def press_key(self):
        """Press a key that neither selects nor is a modifier (typing)."""
        from grifo.core.gesture import OTHER_KEY

        self.on_key(OTHER_KEY)


class FakeSelectionReader:
    """Behaves like `UiaSelectionReader`: answers with what the test set, counting reads."""

    def __init__(self, text=None, password=False):
        self.text = text  # what the program reports as selected, or None
        self.password = password  # whether a password field has the focus
        self.reads = 0

    def read(self):
        from grifo.core.ports import SelectionInfo

        self.reads += 1
        return SelectionInfo(self.text, self.password)
