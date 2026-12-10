"""The last text result, kept only in memory so the palette can show it again."""

from __future__ import annotations

from grifo.core.actions import MultiResult, Result, TextResult

Remembered = tuple[str, TextResult | MultiResult]


class LastResult:
    """Holds the last text result until Grifo quits; it is never written to disk or logged."""

    def __init__(self) -> None:
        """Start with nothing remembered."""
        self._last: Remembered | None = None

    def remember(self, title: str, result: Result | Exception) -> None:
        """Keep a result, replacing the one before; anything without text is ignored.

        Args:
            title: The name of the action that returned it.
            result: What the action returned; only `TextResult` and `MultiResult` are kept.
        """
        if isinstance(result, TextResult | MultiResult):
            self._last = (title, result)

    def get(self) -> Remembered | None:
        """Return the last result.

        Returns:
            The action name and its result, or `None` if there is none yet.
        """
        return self._last

    def clear(self) -> None:
        """Forget the last result."""
        self._last = None
