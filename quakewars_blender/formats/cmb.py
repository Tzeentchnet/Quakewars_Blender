"""Collision models of a map (``maps/*.cmb``): the shapes of triggers and other volumes."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .binreader import BinReader, FormatError

CMB_VERSION = "2.70"


@dataclass
class CollisionModel:
    vertices: np.ndarray  # (n, 3) float32, relative to the entity's origin
    edges: np.ndarray  # (m, 2) vertex indices


def parse_cmb(data: bytes, name: str = "") -> dict[str, CollisionModel]:
    """Outlines by lower-case model name."""
    reader = BinReader(data)
    if reader.string() != "CM":
        raise FormatError(f"{name}: not an ETQW collision file")
    version = reader.string()
    if version != CMB_VERSION:
        raise FormatError(f"{name}: unsupported collision version {version}")
    reader.skip(4)  # checksum of the map source
    models: dict[str, CollisionModel] = {}
    while not reader.at_end():
        model_name = reader.string().lower()
        reader.skip(4)
        vertices = reader.array("<f4", reader.count(12, "vertex count") * 3).reshape(-1, 3)
        edges = reader.array("<u2", reader.count(8, "edge count") * 4).reshape(-1, 4)
        _skip_faces(reader, name)
        # Edge 0 is a placeholder. Internal edges lie inside a flat face.
        outline = edges[1:][edges[1:, 2] == 0, :2]
        if outline.size and int(outline.max()) >= len(vertices):
            raise FormatError(f"{name}: edge index out of range in {model_name}")
        models.setdefault(model_name, CollisionModel(vertices, outline))
    return models


def _skip_faces(reader: BinReader, name: str) -> None:
    nodes = 1
    while nodes:
        nodes += -1 if reader.i32() == -1 else 1  # a leaf, or a split with two children
        reader.skip(4)
    for _ in range(reader.count(4, "material count")):
        reader.string()
    polygons = reader.count(1, "polygon count")
    reader.skip(4)
    for _ in range(polygons):
        reader.skip(2 * reader.i16() + 60)
    if reader.i16() != -1:
        raise FormatError(f"{name}: polygons do not end where expected")
    brushes = reader.count(1, "brush count")
    reader.skip(4)
    for _ in range(brushes):
        reader.skip(16 * reader.count(16, "plane count") + 12)
        reader.string()  # contents
    if reader.i32() != -1:
        raise FormatError(f"{name}: brushes do not end where expected")
