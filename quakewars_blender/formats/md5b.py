"""Skinned models (``generated/md5binary/*.md5b``), baked from MD5Mesh v11."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .binreader import BinReader, FormatError
from .geometry import DRAW_VERT, Surface, surface_from_verts

MD5B_VERSION = 1

_JOINT_INDEX_STRIDE = 3  # joint slots are stored as vec4 palette offsets


@dataclass
class Joint:
    name: str
    parent: int
    #: Parent-relative rotation (w, x, y, z) and translation. id Tech stores
    #: quaternions for row vectors; this is the usual column-vector form.
    rotation: tuple[float, float, float, float]
    translation: tuple[float, float, float]
    #: Model space to joint space at bind time, rows of ``[R | t]``.
    inverse_bind: np.ndarray


@dataclass
class SkinnedSurface:
    surface: Surface
    joints: np.ndarray  # (n, 4) int joint indices
    weights: np.ndarray  # (n, 4) float32, rows sum to 1


@dataclass
class Screen:
    """A rectangle on the model where the game draws an interactive display."""

    number: int
    joint: int
    #: Top left corner, relative to the joint.
    origin: np.ndarray
    #: Rows: along the whole top edge, down the whole left edge, and out of the screen.
    axes: np.ndarray


@dataclass
class SkinnedModel:
    name: str
    joints: list[Joint]
    lods: list[list[SkinnedSurface]] = field(default_factory=list)
    bounds: tuple[float, ...] = ()
    screens: list[Screen] = field(default_factory=list)


def md5b_path(name: str) -> str:
    name = name.replace("\\", "/").lower().strip("/")
    stem = name.rsplit(".", 1)[0] if "." in name.rsplit("/", 1)[-1] else name
    return f"generated/md5binary/{stem}.md5b"


def parse_md5b(data: bytes, name: str = "", *, all_lods: bool = False) -> SkinnedModel:
    reader = BinReader(data)
    version = reader.i32()
    if version != MD5B_VERSION:
        raise FormatError(f"{name}: unsupported md5b version {version}")
    num_lods = reader.i32()
    if not 1 <= num_lods <= 32:
        raise FormatError(f"{name}: invalid LOD count {num_lods}")
    model = SkinnedModel(name, _read_joints(reader, name))
    lods = [_read_lod(reader, len(model.joints), name) for _ in range(num_lods)]
    model.lods = lods if all_lods else lods[:1]
    model.bounds = reader.floats(6)
    for _ in range(reader.count(100, "GUI count")):
        model.screens.append(_read_screen(reader, name, model))
    return model


def _read_screen(reader: BinReader, name: str, model: SkinnedModel) -> Screen:
    number = reader.i32()
    reader.skip(24)
    origin, axes = np.array(reader.floats(3)), np.array(reader.floats(9)).reshape(3, 3)
    joint = reader.i32()
    if not 0 <= joint < len(model.joints):
        raise FormatError(f"{name}: screen {number} has invalid joint {joint}")
    reader.skip(16)
    reader.skip(32 * reader.count(32, "GUI triangle count"))
    return Screen(number, joint, origin, axes)


def _read_joints(reader: BinReader, name: str) -> list[Joint]:
    joints: list[Joint] = []
    for index in range(reader.count(88, "joint count")):
        joint_name = reader.string()
        parent = reader.i32()
        if not -1 <= parent < index:
            raise FormatError(f"{name}: joint {joint_name!r} has invalid parent {parent}")
        x, y, z, w = reader.floats(4)
        translation = reader.floats(3)
        reader.skip(4)
        matrix = np.array(reader.floats(12), dtype=np.float64).reshape(3, 4)
        joints.append(Joint(joint_name, parent, (w, -x, -y, -z), translation, matrix))
    return joints


@dataclass
class _VertexBuffer:
    verts: np.ndarray
    joints: np.ndarray
    weights: np.ndarray
    indices_left: int  # how many indices of later meshes still belong to this buffer


def _read_lod(reader: BinReader, num_joints: int, name: str) -> list[SkinnedSurface]:
    surfaces = []
    # Meshes with the same material share the vertices stored with the first of them.
    # Meshes that animations move and meshes that never move have separate buffers.
    buffers: dict[tuple[str, bool], _VertexBuffer] = {}
    for _ in range(reader.count(1, "mesh count")):
        mesh_name = reader.string()
        reader.skip(16)
        no_animate = reader.bool()
        shares_vertices = reader.bool()
        rigid = reader.bool()
        material = reader.string()
        num_sil_indices = reader.i32()
        reader.skip(4)
        indices = reader.array("<u2", reader.count(2, "index count"))
        reader.skip(8 * reader.count(8, "silhouette edge count"))
        if not shares_vertices:
            reader.skip(2 * num_sil_indices)
        reader.skip(4)  # numSourceVerts
        num_verts = reader.i32()
        reader.skip(4 * reader.count(4, "mirrored vertex count"))
        total_indices = reader.i32()
        reader.skip(4)
        table = reader.array("u1", reader.count(1, "joint table size"))
        verts = reader.array(DRAW_VERT, num_verts)
        joints, weights = _read_influences(reader, num_verts, rigid, table, mesh_name)
        reader.skip(5)

        key = (material.lower(), no_animate)
        if num_verts:
            if int(joints.max()) >= num_joints:
                raise FormatError(f"{name}: joint index out of range in {mesh_name}")
            buffers[key] = _VertexBuffer(verts, joints, weights, total_indices)
        if not len(indices):
            continue
        buffer = buffers.get(key)
        if buffer is None or int(indices.max()) >= len(buffer.verts):
            raise FormatError(f"{name}: no vertices for {mesh_name}")
        buffer.indices_left -= len(indices)
        # Meshes that share a buffer each use only a part of it.
        used, compact = np.unique(indices, return_inverse=True)
        surface = surface_from_verts(material, buffer.verts[used], compact, mesh_name)
        surfaces.append(SkinnedSurface(surface, buffer.joints[used], buffer.weights[used]))
    if any(buffer.indices_left for buffer in buffers.values()):
        raise FormatError(f"{name}: meshes do not match their vertex buffers")
    return surfaces


def _read_influences(
    reader: BinReader, num_verts: int, rigid: bool, table: np.ndarray, mesh_name: str
) -> tuple[np.ndarray, np.ndarray]:
    """Joint indices and weights, four per vertex."""
    weights = np.zeros((num_verts, 4), dtype=np.float32)
    slots = np.zeros((num_verts, 4), dtype=np.int32)
    if rigid:
        slots[:, 0] = reader.array("u1", num_verts) // _JOINT_INDEX_STRIDE
        weights[:, 0] = 1.0
    else:
        raw = reader.array("u1", num_verts * 8).reshape(num_verts, 4, 2)
        weights[:] = raw[:, :, 1]
        slots[:] = np.where(raw[:, :, 1] > 0, raw[:, :, 0] // _JOINT_INDEX_STRIDE, 0)
        total = weights.sum(axis=1, keepdims=True)
        if num_verts and float(total.min()) <= 0:
            raise FormatError(f"Vertex without joint weights in {mesh_name}")
        weights /= np.where(total > 0, total, 1)
    if num_verts and int(slots.max()) >= len(table):
        raise FormatError(f"Joint slot out of range in {mesh_name}")
    joints = table[slots].astype(np.int32) if num_verts else slots
    return joints, weights
