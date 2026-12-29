"""Mesh containers and vertex layouts shared by the ETQW model formats."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

#: ``idDrawVert`` as serialized by ``.modelb`` and ``.md5b``.
DRAW_VERT = np.dtype(
    [
        ("xyz", "<f4", 3),
        ("st", "<f4", 2),
        ("normal", "<f4", 3),
        ("tangent", "<f4", 3),
        ("sign", "<f4"),
        ("color", "u1", 4),
    ]
)


@dataclass
class Surface:
    """One material's triangles. Indices keep the engine's clockwise order."""

    material: str
    positions: np.ndarray  # (n, 3) float32
    uvs: np.ndarray  # (n, 2) float32, engine convention (t grows downward)
    normals: np.ndarray  # (n, 3) float32
    triangles: np.ndarray  # (m, 3) int
    colors: np.ndarray | None = None  # (n, 4) uint8
    name: str = ""

    def __post_init__(self) -> None:
        if self.triangles.size and int(self.triangles.max()) >= len(self.positions):
            raise ValueError(f"surface {self.name or self.material}: index out of range")


@dataclass
class StaticModel:
    name: str
    surfaces: list[Surface] = field(default_factory=list)
    bounds: tuple[float, ...] = ()


def surface_from_verts(
    material: str, verts: np.ndarray, indices: np.ndarray, name: str = ""
) -> Surface:
    return Surface(
        material=material,
        positions=verts["xyz"],
        uvs=verts["st"],
        normals=verts["normal"],
        triangles=indices.reshape(-1, 3).astype(np.int32),
        colors=verts["color"],
        name=name,
    )
