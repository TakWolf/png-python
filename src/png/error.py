from __future__ import annotations

from typing import Self


class PngError(Exception):
    pass


class PngValidationError(PngError, ValueError):
    """The current data cannot be represented by the supported PNG model."""


class PngParseError(PngError):
    """The input datastream is corrupt or has an unsupported structure."""


class PngUnsupportedError(PngError):
    """The requested feature has not been implemented yet."""


class PngLimitError(PngParseError):
    """An application read policy was exceeded; the PNG may still be valid."""

    limit: str
    maximum: int
    actual: int

    def __init__(self, limit: str, maximum: int, actual: int) -> None:
        self.limit = limit
        self.maximum = maximum
        self.actual = actual
        super().__init__(f'{limit} exceeded: maximum {maximum}, observed {actual}')

    def __reduce__(self) -> tuple[type[Self], tuple[str, int, int], dict[str, object]]:
        return type(self), (self.limit, self.maximum, self.actual), {**self.__dict__, 'args': self.args}


class PngCrcError(PngParseError):
    chunk_type: bytes
    expected: int
    actual: int

    def __init__(self, chunk_type: bytes, expected: int, actual: int) -> None:
        self.chunk_type = chunk_type
        self.expected = expected
        self.actual = actual
        super().__init__(f'CRC mismatch for {chunk_type!r}: stored {expected:08x}, calculated {actual:08x}')

    def __reduce__(self) -> tuple[type[Self], tuple[bytes, int, int], dict[str, object]]:
        return type(self), (self.chunk_type, self.expected, self.actual), {**self.__dict__, 'args': self.args}
