"""Scattered detail models (``.clustb``): grass, rocks and shrubs."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .binreader import BinReader, FormatError

CLUSTB_VERSION = "Version 2"

INSTANCE = np.dtype([("origin", "<f4", 3), ("angles", "<f4", 3), ("color", "<f4", 3)])


@dataclass
class StuffSurface:
    stuff_type: str
    #: Stored as ``instanceScale``, but the engine does not apply it to the models.
    scale: float
    instances: np.ndarray  # INSTANCE records


def parse_clustb(data: bytes, name: str = "") -> list[StuffSurface]:
    reader = BinReader(data)
    version = reader.string()
    if version.lower() != CLUSTB_VERSION.lower():
        raise FormatError(f"{name}: unsupported clust version {version!r}")
    surfaces = []
    while not reader.at_end():
        reader.skip(4)
        stuff_type = reader.string()
        scale = reader.f32()
        count = reader.count(INSTANCE.itemsize, "instance count")
        surfaces.append(StuffSurface(stuff_type, scale, reader.array(INSTANCE, count)))
    return surfaces
