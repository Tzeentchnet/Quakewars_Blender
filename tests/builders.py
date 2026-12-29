"""Writers for the small binary files that the parser tests read back."""

from __future__ import annotations

import struct

import numpy as np

from quakewars_blender.formats.geometry import DRAW_VERT


def i32(*values: int) -> bytes:
    return struct.pack(f"<{len(values)}i", *values)


def f32(*values: float) -> bytes:
    return struct.pack(f"<{len(values)}f", *values)


def string(text: str) -> bytes:
    return i32(len(text)) + text.encode("latin-1")


def draw_verts(positions) -> bytes:
    verts = np.zeros(len(positions), dtype=DRAW_VERT)
    verts["xyz"] = np.reshape(positions, (-1, 3))
    verts["normal"] = (0, 0, 1)
    verts["color"] = 255
    return verts.tobytes()


def declb(decls: dict[tuple[str, str], str]) -> bytes:
    """A compiled decl file whose entries are stored as plain text."""
    header = 16 + sum(13 + len(kind) + len(name) for kind, name in decls)
    index, bodies = b"", b""
    for (kind, name), text in decls.items():
        data = text.encode("latin-1") + b"\0"
        index += string(kind) + string(name) + b"\0" + i32(header + len(bodies))
        bodies += i32(len(data), len(data)) + data
    return b"DCLB" + i32(3, 0, len(decls)) + index + bodies


def modelb(surfaces: list[tuple[str, list, list[int]]]) -> bytes:
    data = i32(1) + f32(*[0.0] * 6) + i32(len(surfaces))
    for material, positions, indices in surfaces:
        data += f32(*[0.0] * 6) + i32(len(positions), len(indices)) + string(material)
        data += draw_verts(positions) + np.array(indices, "<u2").tobytes()
    return data


def joint(name: str, parent: int, translation, inverse_translation) -> bytes:
    """A joint without rotation."""
    x, y, z = inverse_translation
    matrix = (1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z)
    return string(name) + i32(parent) + f32(0, 0, 0, 1, *translation, 0) + f32(*matrix)


def md5_mesh(
    name: str,
    material: str,
    indices: list[int],
    positions=(),
    slots=(),
    table=(),
    total_indices: int = 0,
    no_animate: bool = False,
) -> bytes:
    """A rigid mesh: each vertex follows the joint ``table[slot]``."""
    shares_vertices = not len(positions)
    data = string(name) + bytes(16) + bytes([no_animate, shares_vertices, True])
    data += string(material) + i32(0, 0)
    data += i32(len(indices)) + np.array(indices, "<u2").tobytes()
    data += i32(0)  # silhouette edges
    data += i32(0, len(positions), 0)  # source vertices, vertices, mirrored vertices
    data += i32(total_indices, 0)
    data += i32(len(table)) + bytes(table)
    data += draw_verts(positions) + bytes(slot * 3 for slot in slots)
    return data + bytes(5)


def md5b(joints: list[bytes], meshes: list[bytes]) -> bytes:
    data = i32(1, 1, len(joints)) + b"".join(joints)
    return data + i32(len(meshes)) + b"".join(meshes) + f32(*[0.0] * 6)


def animb(joints, base, frames, rate: int = 30) -> bytes:
    """``joints`` holds (name, parent, bits, first component)."""
    components = len(frames[0]) if frames else 0
    data = b"BMNA" + i32(1, len(frames), rate, 0, len(joints), components)
    data += i32(0)  # bounds
    data += i32(len(joints))
    for name, *info in joints:
        data += string(name) + struct.pack("<3h", *info)
    data += i32(len(base)) + np.array(base, "<i2").tobytes()
    values = np.array(frames, "<i2")
    return data + i32(values.size) + values.tobytes() + string("") + f32(0, 0, 0)
