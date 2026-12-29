"""Turns parsed surfaces into Blender meshes."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import bpy
import numpy as np

from ..formats.geometry import Surface
from .materials import COLOR_ATTRIBUTE

#: Decals share their wall's plane; the game separates them with a depth offset.
_DECAL_LIFT = 0.125


def build_mesh(
    name: str,
    surfaces: Sequence[Surface],
    material: Callable[[str], bpy.types.Material],
    *,
    scale: float,
    lifted: Callable[[str], bool] = lambda _name: False,
) -> bpy.types.Mesh:
    """One mesh with a material slot per distinct material name.

    Vertices are kept in surface order, so per-vertex data such as weights can be
    concatenated the same way.
    """
    slots: dict[str, int] = {}
    positions, normals, uvs, colors, triangles, slot_of = [], [], [], [], [], []
    start = 0
    for surface in surfaces:
        slot = slots.setdefault(surface.material.lower(), len(slots))
        points = surface.positions
        if lifted(surface.material):
            points = points + surface.normals * _DECAL_LIFT
        positions.append(points)
        normals.append(surface.normals)
        uvs.append(surface.uvs)
        count = len(points)
        colors.append(
            surface.colors if surface.colors is not None else np.full((count, 4), 255, np.uint8)
        )
        triangles.append(surface.triangles + start)
        slot_of.append(np.full(len(surface.triangles), slot, dtype=np.int32))
        start += count

    mesh = bpy.data.meshes.new(name)
    if not start:
        return mesh
    # The game winds triangles clockwise, Blender counter-clockwise.
    tris = np.concatenate(triangles)[:, [0, 2, 1]].astype(np.int32)
    keep = (tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 0] != tris[:, 2])
    tris = tris[keep]
    corners = tris.ravel()

    mesh.vertices.add(start)
    mesh.vertices.foreach_set("co", (np.concatenate(positions) * scale).astype(np.float32).ravel())
    mesh.loops.add(len(corners))
    mesh.loops.foreach_set("vertex_index", corners)
    mesh.polygons.add(len(tris))
    mesh.polygons.foreach_set("loop_start", np.arange(0, len(corners), 3, dtype=np.int32))
    for original in slots:
        mesh.materials.append(material(_first_spelling(surfaces, original)))
    mesh.polygons.foreach_set("material_index", np.concatenate(slot_of)[keep])

    uv = np.concatenate(uvs)[corners].astype(np.float32)
    uv[:, 1] = 1.0 - uv[:, 1]
    mesh.uv_layers.new(name="UVMap").uv.foreach_set("vector", uv.ravel())
    attribute = mesh.color_attributes.new(COLOR_ATTRIBUTE, "BYTE_COLOR", "POINT")
    attribute.data.foreach_set(
        "color_srgb", (np.concatenate(colors).astype(np.float32) / 255.0).ravel()
    )
    mesh.update(calc_edges=True)
    mesh.validate()
    if len(mesh.polygons):
        mesh.normals_split_custom_set_from_vertices(np.concatenate(normals).astype(np.float32))
    return mesh


def build_outline(name: str, points: np.ndarray, edges: np.ndarray, scale: float) -> bpy.types.Mesh:
    """Lines without faces, which show in the viewport but never in renders."""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata((np.asarray(points) * scale).tolist(), np.asarray(edges).tolist(), [])
    return mesh


def _first_spelling(surfaces: Sequence[Surface], lowered: str) -> str:
    return next(s.material for s in surfaces if s.material.lower() == lowered)
