"""Little-endian reader for id Tech 4 / ETQW generated binaries."""

from __future__ import annotations

import struct

import numpy as np


class FormatError(ValueError):
    """Raised when a file does not match the expected ETQW layout."""


class BinReader:
    """Sequential reader over an in-memory buffer with bounds checking."""

    __slots__ = ("data", "pos", "end")

    def __init__(self, data: bytes, pos: int = 0) -> None:
        self.data = data
        self.pos = pos
        self.end = len(data)

    def _take(self, size: int) -> int:
        start = self.pos
        if size < 0 or start + size > self.end:
            raise FormatError(
                f"unexpected end of data at offset {start} (wanted {size} bytes, "
                f"{self.end - start} left)"
            )
        self.pos = start + size
        return start

    def at_end(self) -> bool:
        return self.pos >= self.end

    def skip(self, size: int) -> None:
        self._take(size)

    def bytes(self, size: int) -> bytes:
        start = self._take(size)
        return self.data[start:start + size]

    def u8(self) -> int:
        return self.data[self._take(1)]

    def bool(self) -> bool:
        return self.data[self._take(1)] != 0

    def i16(self) -> int:
        return struct.unpack_from("<h", self.data, self._take(2))[0]

    def i32(self) -> int:
        return struct.unpack_from("<i", self.data, self._take(4))[0]

    def u32(self) -> int:
        return struct.unpack_from("<I", self.data, self._take(4))[0]

    def f32(self) -> float:
        return struct.unpack_from("<f", self.data, self._take(4))[0]

    def floats(self, count: int) -> tuple[float, ...]:
        return struct.unpack_from(f"<{count}f", self.data, self._take(4 * count))

    def count(self, item_size: int = 1, what: str = "count") -> int:
        """Read an element count and reject values the buffer cannot hold."""
        value = self.i32()
        if value < 0 or value * item_size > self.end - self.pos:
            raise FormatError(f"invalid {what} {value} at offset {self.pos - 4}")
        return value

    def string(self) -> str:
        length = self.count(what="string length")
        return self.bytes(length).decode("latin-1")

    def counted_floats(self) -> tuple[float, ...]:
        """A float array prefixed by its own element count."""
        return self.floats(self.count(4, "float count"))

    def array(self, dtype, count: int) -> np.ndarray:
        dt = np.dtype(dtype)
        start = self._take(dt.itemsize * count)
        return np.frombuffer(self.data, dtype=dt, count=count, offset=start)
