from __future__ import annotations

import struct

import numpy as np
import pytest

from quakewars_blender.formats.binreader import FormatError
from quakewars_blender.formats.mega import MegaTextureFile, ycocg_to_rgb


def test_gray_stays_gray():
    pixels = np.zeros((1, 3, 3), np.uint8)
    pixels[0, :, 0] = (0, 100, 255)
    pixels[0, :, 1:] = 128
    rgb = ycocg_to_rgb(pixels)
    assert np.ptp(rgb, axis=2).max() <= 1
    assert rgb[0, :, 0].tolist() == pytest.approx([0, 100, 255], abs=1)


def test_quantization_tables_are_rounded_down(tmp_path):
    tiles = (2048 // 128) ** 2
    tile = bytes((75, 75, 40)) + b"\0"
    header = b"MEGA" + struct.pack("<5i", 9, 2048, 1, 1, len(tile))
    index = struct.pack("<2I", len(header) + 8 * tiles, 1) * tiles
    path = tmp_path / "x.mega"
    path.write_bytes(header + index + tile)
    with MegaTextureFile(str(path)) as mega:
        jpeg = next(mega.runs(mega.levels[0])).jpeg
    luma, chroma = (jpeg.index(b"\xff\xdb\0\x43" + bytes([slot])) + 5 for slot in (0, 1))
    # The standard tables start 16, 11, 12, 14, 12 and 17, 18, 18, 24, 21.
    assert list(jpeg[luma : luma + 5]) == [8, 5, 6, 7, 6]
    assert list(jpeg[chroma : chroma + 5]) == [8, 9, 9, 12, 10]


@pytest.mark.parametrize(
    "data",
    [
        b"nope" + bytes(64),
        b"MEGA" + struct.pack("<3i", 7, 32768, 0) + bytes(64),
        b"MEGA" + struct.pack("<3i", 9, 1000, 0) + bytes(64),
        b"MEGA" + struct.pack("<3i", 9, 32768, 0) + bytes(64),
    ],
)
def test_other_files_are_rejected(tmp_path, data):
    path = tmp_path / "x.mega"
    path.write_bytes(data)
    with pytest.raises(FormatError):
        MegaTextureFile(str(path))
    path.unlink()  # the failed open must not keep the file locked
