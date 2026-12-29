"""Megatextures (``megatextures/<map>_lit.mega``): the terrain's unique texture.

Every 128x128 tile is a headerless baseline JPEG scan (4:2:0, standard Huffman
and quantization tables, one quality per tile) whose channels are Y, Co and Cg
instead of Y, Cb and Cr. Decoding that in Python would take minutes, so runs of
tiles are wrapped as ordinary JPEG files, which any native decoder can read.
"""

from __future__ import annotations

import struct
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import numpy as np

from .binreader import FormatError

TILE_SIZE = 128
COARSEST_LEVEL_SIZE = 2048

_FORMAT_RGB, _FORMAT_RGBA = 1, 2
_MCUS_PER_TILE = (TILE_SIZE // 16) ** 2
_MAX_JPEG_TILES = 65535 // TILE_SIZE

_ZIGZAG = (
    0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48,
    41, 34, 27, 20, 13, 6, 7, 14, 21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15,
    23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63,
)  # fmt: skip
_LUMA_QUANT = (
    16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55,
    14, 13, 16, 24, 40, 57, 69, 56, 14, 17, 22, 29, 51, 87, 80, 62,
    18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92,
    49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99,
)  # fmt: skip
_CHROMA_QUANT = (
    17, 18, 24, 47, 99, 99, 99, 99, 18, 21, 26, 66, 99, 99, 99, 99,
    24, 26, 56, 99, 99, 99, 99, 99, 47, 66, 99, 99, 99, 99, 99, 99,
) + (99,) * 32  # fmt: skip

_DC_VALUES = bytes(range(12))
_LUMA_DC_BITS = bytes((0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0))
_CHROMA_DC_BITS = bytes((0, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0))
_LUMA_AC_BITS = bytes((0, 2, 1, 3, 3, 2, 4, 3, 5, 5, 4, 4, 0, 0, 1, 125))
_CHROMA_AC_BITS = bytes((0, 2, 1, 2, 4, 4, 3, 4, 7, 5, 4, 4, 0, 1, 2, 119))
_LUMA_AC_VALUES = bytes.fromhex(
    "01020300041105122131410613516107227114328191a1082342b1c11552d1f0"
    "2433627282090a161718191a25262728292a3435363738393a43444546474849"
    "4a535455565758595a636465666768696a737475767778797a83848586878889"
    "8a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5"
    "c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8"
    "f9fa"
)
_CHROMA_AC_VALUES = bytes.fromhex(
    "000102031104052131061241510761711322328108144291a1b1c109233352f0"
    "156272d10a162434e125f11718191a262728292a35363738393a434445464748"
    "494a535455565758595a636465666768696a737475767778797a828384858687"
    "88898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3"
    "c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae2e3e4e5e6e7e8e9eaf2f3f4f5f6f7f8"
    "f9fa"
)


@dataclass(frozen=True)
class TileRun:
    """Vertically adjacent tiles packed into one JPEG, 128 pixels wide."""

    column: int
    row: int
    count: int
    jpeg: bytes


@dataclass(frozen=True)
class MegaLevel:
    size: int
    format: int
    offsets: np.ndarray  # (tiles, tiles)
    lengths: np.ndarray  # (tiles, tiles)


class MegaTextureFile:
    """Random access to the resolution levels of a ``.mega`` file."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._file = open(path, "rb")
        try:
            self.levels = self._read_index()
        except BaseException:
            self._file.close()
            raise

    def __enter__(self) -> "MegaTextureFile":
        return self

    def __exit__(self, *_exc) -> None:
        self._file.close()

    def _ints(self, count: int) -> tuple[int, ...]:
        data = self._file.read(4 * count)
        if len(data) != 4 * count:
            raise FormatError(f"{self.path}: truncated megatexture header")
        return struct.unpack(f"<{count}i", data)

    def _read_index(self) -> list[MegaLevel]:
        if self._file.read(4) != b"MEGA":
            raise FormatError(f"{self.path}: not a megatexture file")
        version, resolution, _compression = self._ints(3)
        if version not in (8, 9):
            raise FormatError(f"{self.path}: unsupported megatexture version {version}")
        if not COARSEST_LEVEL_SIZE <= resolution <= 1 << 18 or resolution & (resolution - 1):
            raise FormatError(f"{self.path}: invalid megatexture resolution {resolution}")
        count = (resolution // COARSEST_LEVEL_SIZE).bit_length()
        formats = self._ints(count)
        self._ints(1 if version == 8 else count)
        levels = []
        for index, kind in enumerate(formats):
            size = resolution >> index
            tiles = size // TILE_SIZE
            raw = self._file.read(tiles * tiles * 8)
            if len(raw) != tiles * tiles * 8:
                raise FormatError(f"{self.path}: truncated megatexture index")
            table = np.frombuffer(raw, dtype="<u4").reshape(tiles, tiles, 2)
            levels.append(MegaLevel(size, kind, table[..., 0], table[..., 1]))
        return levels

    @property
    def sizes(self) -> list[int]:
        """Resolutions that can be decoded, largest first."""
        return [level.size for level in self.levels if level.format == _FORMAT_RGB]

    def best_level(self, size: int) -> MegaLevel:
        """The largest plain color level that is not larger than ``size``."""
        usable = [level for level in self.levels if level.format == _FORMAT_RGB]
        if not usable:
            raise FormatError(f"{self.path}: no plain color level to decode")
        return next((level for level in usable if level.size <= size), usable[-1])

    def runs(self, level: MegaLevel) -> Iterator[TileRun]:
        tiles = level.size // TILE_SIZE
        for column in range(tiles):
            row = 0
            pending: list[bytes] = []
            quality: bytes | None = None
            for current in range(tiles):
                self._file.seek(int(level.offsets[current, column]))
                data = self._file.read(int(level.lengths[current, column]) + 3)
                if len(data) < 4:
                    raise FormatError(f"{self.path}: missing megatexture tile data")
                if pending and (data[:3] != quality or len(pending) == _MAX_JPEG_TILES):
                    yield TileRun(column, row, len(pending), _wrap_jpeg(pending, quality))
                    row, pending = current, []
                quality = data[:3]
                pending.append(data[3:])
            yield TileRun(column, row, len(pending), _wrap_jpeg(pending, quality or b"\0\0\0"))

    def decode(
        self,
        level: MegaLevel,
        decode_jpeg: Callable[[bytes], np.ndarray],
        on_progress: Callable[[float], None] | None = None,
    ) -> np.ndarray:
        """RGB pixels of a level, top row first, as ``(size, size, 3)`` uint8.

        ``decode_jpeg`` must return the three stored channels without applying a
        color transform.
        """
        out = np.empty((level.size, level.size, 3), dtype=np.uint8)
        tiles = level.size // TILE_SIZE
        for run in self.runs(level):
            pixels = decode_jpeg(run.jpeg)
            height = run.count * TILE_SIZE
            if pixels.shape != (height, TILE_SIZE, 3) or pixels.dtype != np.uint8:
                raise FormatError(f"{self.path}: unexpected decoded tile {pixels.shape}")
            x, y = run.column * TILE_SIZE, run.row * TILE_SIZE
            out[y : y + height, x : x + TILE_SIZE] = ycocg_to_rgb(pixels)
            if on_progress and run.row + run.count == tiles:
                on_progress((run.column + 1) / tiles)
        return out


def ycocg_to_rgb(pixels: np.ndarray) -> np.ndarray:
    wide = pixels.astype(np.int16)
    y, co, cg = wide[..., 0], wide[..., 1] - 128, wide[..., 2] - 128
    base = y - cg
    rgb = np.stack([base + co, y + cg, base - co], axis=-1)
    return np.clip(rgb, 0, 255).astype(np.uint8)


def _segment(marker: int, payload: bytes) -> bytes:
    return struct.pack(">BBH", 0xFF, marker, len(payload) + 2) + payload


def _quant_segment(slot: int, table: tuple[int, ...], quality: int) -> bytes:
    if quality <= 0:
        scale = 5000
    elif quality < 50:
        scale = 5000 // quality
    else:
        scale = max(200 - 2 * quality, 0)
    # Rounded down, unlike libjpeg, which rounds to the nearest value.
    values = [min(max(v * scale // 100, 1), 255) for v in table]
    return _segment(0xDB, bytes([slot]) + bytes(values[i] for i in _ZIGZAG))


_HUFFMAN = b"".join(
    _segment(0xC4, bytes([slot]) + bits + values)
    for slot, bits, values in (
        (0x00, _LUMA_DC_BITS, _DC_VALUES),
        (0x10, _LUMA_AC_BITS, _LUMA_AC_VALUES),
        (0x01, _CHROMA_DC_BITS, _DC_VALUES),
        (0x11, _CHROMA_AC_BITS, _CHROMA_AC_VALUES),
    )
)


def _wrap_jpeg(tiles: list[bytes], quality: bytes) -> bytes:
    """A complete JPEG from tile scans; each tile is one restart interval."""
    parts = [
        b"\xff\xd8",
        # Adobe marker with transform 0: decoders must not convert the channels.
        _segment(0xEE, b"Adobe" + struct.pack(">HHHB", 100, 0, 0, 0)),
        _quant_segment(0, _LUMA_QUANT, quality[0]),
        _quant_segment(1, _CHROMA_QUANT, quality[1]),
        _segment(
            0xC0,
            struct.pack(">BHHB", 8, len(tiles) * TILE_SIZE, TILE_SIZE, 3)
            + bytes((1, 0x22, 0, 2, 0x11, 1, 3, 0x11, 1)),
        ),
        _HUFFMAN,
        _segment(0xDD, struct.pack(">H", _MCUS_PER_TILE)),
        _segment(0xDA, bytes((3, 1, 0x00, 2, 0x11, 3, 0x11, 0, 63, 0))),
    ]
    for index, tile in enumerate(tiles):
        if index:
            parts.append(bytes((0xFF, 0xD0 + (index - 1) % 8)))
        parts.append(tile.replace(b"\xff", b"\xff\x00"))
    parts.append(b"\xff\xd9")
    return b"".join(parts)
