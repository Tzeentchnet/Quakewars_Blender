"""Compiled map geometry (``maps/*.procb``)."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .binreader import BinReader, FormatError
from .geometry import StaticModel, Surface

PROC_FILE_ID = "mapProcFile010"

_PLAIN_VERT = np.dtype([("count", "<i4"), ("f", "<f4", 12)])
_COLOR_VERT = np.dtype(
    [("count", "<i4"), ("f", "<f4", 12), ("color_count", "<i4"), ("color", "u1", 4)]
)


@dataclass
class MegaTextureInfo:
    bounds_min: tuple[float, float, float]
    bounds_max: tuple[float, float, float]
    width: int
    height: int


@dataclass
class ProcMap:
    name: str
    materials: list[str]
    models: list[StaticModel] = field(default_factory=list)
    mega_texture: MegaTextureInfo | None = None
    skipped_chunks: dict[str, int] = field(default_factory=dict)


def parse_procb(data: bytes, name: str = "") -> ProcMap:
    reader = BinReader(data)
    file_id = reader.string()
    if file_id.lower() != PROC_FILE_ID.lower():
        raise FormatError(f"{name}: unsupported map id {file_id!r}")
    reader.string()  # "materials"
    materials = [reader.string() for _ in range(reader.count(4, "material count"))]
    result = ProcMap(name, materials)
    while not reader.at_end():
        kind = reader.string()
        length = reader.count(1, "chunk length")
        end = reader.pos + length
        if kind.lower() == "model":
            result.models.append(_read_model(reader, materials))
            if reader.pos != end:
                raise FormatError(f"{name}: model chunk ended at {reader.pos}, expected {end}")
        elif kind.lower() == "megatextureinfo":
            low, high = reader.counted_floats(), reader.counted_floats()
            width, height = reader.i32(), reader.i32()
            result.mega_texture = MegaTextureInfo(
                low[:3], high[:3], width, height  # type: ignore[arg-type]
            )
        else:
            # Portals, shadow volumes, BSP nodes and lighting tables: engine-only data.
            result.skipped_chunks[kind] = result.skipped_chunks.get(kind, 0) + 1
        reader.pos = end
    return result


def _read_model(reader: BinReader, materials: list[str]) -> StaticModel:
    model = StaticModel(reader.string())
    num_surfaces = reader.count(4, "surface count")
    reader.skip(4 * reader.count(4, "area count"))
    for _ in range(num_surfaces):
        index = reader.i32()
        colored = reader.bool()
        reader.skip(24)
        num_verts, num_indices, num_private = reader.i32(), reader.i32(), reader.i32()
        verts = reader.array(_COLOR_VERT if colored else _PLAIN_VERT, num_verts)
        if num_verts and (
            np.any(verts["count"] != 12) or (colored and np.any(verts["color_count"] != 4))
        ):
            raise FormatError(f"{model.name}: unexpected vertex layout")
        indices = reader.array("<i4", num_indices)
        reader.skip(40 * num_private)
        values = verts["f"]
        model.surfaces.append(
            Surface(
                material=materials[index] if 0 <= index < len(materials) else "_default",
                positions=values[:, 0:3],
                uvs=values[:, 3:5],
                normals=values[:, 5:8],
                triangles=indices.reshape(-1, 3),
                colors=verts["color"] if colored else None,
            )
        )
    return model
