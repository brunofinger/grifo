"""Images taken from the screen, and the rules for reading their text (pure)."""

from __future__ import annotations

from dataclasses import dataclass, field

NO_TEXT_FOUND = "No text found in that area"
READ_FAILED = "Windows could not read the text in that area"
NO_OCR_LANGUAGE = (
    "Windows has no language that can read text from images. Add one in Windows Settings → "
    "Time & language → Language & region."
)
BYTES_PER_PIXEL = 4


@dataclass(frozen=True)
class ScreenImage:
    """A piece of the screen. It is never saved or logged.

    Attributes:
        width: Width in pixels.
        height: Height in pixels.
        rgba: The pixels, 4 bytes each, row by row without padding (left out of `repr`).
    """

    width: int
    height: int
    rgba: bytes = field(repr=False)

    def __post_init__(self) -> None:
        """Check that the pixels match the size.

        Raises:
            ValueError: If the image is empty or the number of bytes is wrong.
        """
        if self.width < 1 or self.height < 1:
            raise ValueError("empty image")
        if len(self.rgba) != self.width * self.height * BYTES_PER_PIXEL:
            raise ValueError("the pixels do not match the size")


def choose_language(wanted: str, installed: list[str]) -> str | None:
    """Choose the language to read in.

    Args:
        wanted: The language tag chosen in Settings (e.g. `pt-BR`), or `""` for Automatic.
        installed: The tags Windows can read, the user's first.

    Returns:
        The wanted tag if it is installed (whatever its capitals), else the first installed
        one, else `None`.
    """
    for tag in installed:
        if tag.lower() == wanted.strip().lower():
            return tag
    return installed[0] if installed else None


def fit(image: ScreenImage, smallest: int, largest: int) -> ScreenImage:
    """Make an image's sides fit what the reader accepts.

    Args:
        image: The image.
        smallest: The least pixels per side; a smaller image gets a border in the color of
            its first pixel.
        largest: The most pixels per side; a larger image loses rows and columns evenly.

    Returns:
        The same image when it already fits, otherwise a new one.
    """
    step = -(-max(image.width, image.height) // largest)
    if step > 1:
        stride = image.width * BYTES_PER_PIXEL
        pixels = memoryview(image.rgba)
        rows = [
            pixels[y * stride : (y + 1) * stride].cast("I")[::step].tobytes()
            for y in range(0, image.height, step)
        ]
        image = ScreenImage(len(rows[0]) // BYTES_PER_PIXEL, len(rows), b"".join(rows))
    width, height = max(image.width, smallest), max(image.height, smallest)
    if (width, height) == (image.width, image.height):
        return image
    left, top = (width - image.width) // 2, (height - image.height) // 2
    border = image.rgba[:BYTES_PER_PIXEL]
    stride = image.width * BYTES_PER_PIXEL
    before, after = border * left, border * (width - image.width - left)
    middle = b"".join(
        before + image.rgba[y * stride : (y + 1) * stride] + after for y in range(image.height)
    )
    above, below = border * width * top, border * width * (height - image.height - top)
    return ScreenImage(width, height, above + middle + below)
