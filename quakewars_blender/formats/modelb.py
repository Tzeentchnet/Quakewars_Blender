"""Static models (``generated/modelb/*.modelb``), baked from LWO/ASE sources."""

from __future__ import annotations

from .binreader import BinReader, FormatError
from .geometry import DRAW_VERT, StaticModel, surface_from_verts

MODELB_VERSION = 1


def modelb_path(name: str) -> str:
    """Baked file for a source model path such as ``models/foo.lwo``."""
    name = name.replace("\\", "/").lower().strip("/")
    stem = name.rsplit(".", 1)[0] if "." in name.rsplit("/", 1)[-1] else name
    return f"generated/modelb/{stem}.modelb"


def parse_modelb(data: bytes, name: str = "") -> StaticModel:
    reader = BinReader(data)
    version = reader.i32()
    if version != MODELB_VERSION:
        raise FormatError(f"{name}: unsupported modelb version {version}")
    model = StaticModel(name, bounds=reader.floats(6))
    for _ in range(reader.count(36, "surface count")):
        reader.skip(24)  # surface bounds
        num_verts, num_indices = reader.i32(), reader.i32()
        material = reader.string()
        verts = reader.array(DRAW_VERT, num_verts)
        indices = reader.array("<u2", num_indices)
        model.surfaces.append(surface_from_verts(material, verts, indices))
    if not reader.at_end():
        raise FormatError(f"{name}: {reader.end - reader.pos} unread bytes in modelb")
    return model
