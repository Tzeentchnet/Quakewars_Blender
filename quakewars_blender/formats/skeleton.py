"""Skeleton math shared by the armature and animation importers.

Quaternions are ``(w, x, y, z)`` arrays; matrices act on column vectors.
"""

from __future__ import annotations

import numpy as np

from .animb import Animation
from .geometry import Surface
from .md5b import SkinnedModel, SkinnedSurface


def quat_multiply(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    aw, ax, ay, az = np.moveaxis(a, -1, 0)
    bw, bx, by, bz = np.moveaxis(b, -1, 0)
    return np.stack(
        [
            aw * bw - ax * bx - ay * by - az * bz,
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
        ],
        axis=-1,
    )


def quat_conjugate(q: np.ndarray) -> np.ndarray:
    return q * np.array([1.0, -1.0, -1.0, -1.0])


def quat_rotate(q: np.ndarray, v: np.ndarray) -> np.ndarray:
    u, w = q[..., 1:], q[..., :1]
    t = 2.0 * np.cross(u, v)
    return v + w * t + np.cross(u, t)


def quat_to_matrix(q: np.ndarray) -> np.ndarray:
    basis = [quat_rotate(q, np.broadcast_to(axis, (*q.shape[:-1], 3))) for axis in np.eye(3)]
    return np.stack(basis, axis=-1)


def bind_transforms(model: SkinnedModel) -> tuple[np.ndarray, np.ndarray]:
    """Joint to model space rotations (n, 3, 3) and translations (n, 3)."""
    inverse = np.stack([joint.inverse_bind for joint in model.joints])
    rotation = np.transpose(inverse[:, :, :3], (0, 2, 1))
    translation = -np.einsum("nij,nj->ni", rotation, inverse[:, :, 3])
    return rotation, translation


def socket_joints(model: SkinnedModel) -> list[int]:
    """Joints that move no vertices, neither directly nor through their children.

    The game attaches weapons, players, cameras and effects to them.
    """
    moves = np.zeros(len(model.joints), dtype=bool)
    for surfaces in model.lods:
        for item in surfaces:
            moves[item.joints[item.weights > 0]] = True
    for index in range(len(model.joints) - 1, -1, -1):  # children come after parents
        parent = model.joints[index].parent
        if moves[index] and parent >= 0:
            moves[parent] = True
    return np.flatnonzero(~moves).tolist()


def animation_deltas(
    model: SkinnedModel, animation: Animation, axes: np.ndarray
) -> tuple[list[int], np.ndarray, np.ndarray]:
    """Per-frame motion of each animated joint relative to its bind pose.

    ``axes`` is the constant rotation from bone axes to joint axes. Returns the
    model joint indices, quaternions (frames, joints, 4) and offsets
    (frames, joints, 3), both expressed in bone axes.
    """
    index = {joint.name.lower(): i for i, joint in enumerate(model.joints)}
    pairs = [
        (index[name.lower()], source)
        for source, name in enumerate(animation.joint_names)
        if name.lower() in index
    ]
    joints = [target for target, _ in pairs]
    sources = [source for _, source in pairs]
    rest_rotation = np.array([model.joints[j].rotation for j in joints], dtype=np.float64)
    rest_translation = np.array([model.joints[j].translation for j in joints], dtype=np.float64)
    if not joints:
        return [], np.empty((animation.num_frames, 0, 4)), np.empty((animation.num_frames, 0, 3))
    # delta = axes^-1 * rest^-1 * animated * axes
    lead = quat_multiply(quat_conjugate(axes), quat_conjugate(rest_rotation))
    rotation = animation.rotations[:, sources].astype(np.float64)
    quats = quat_multiply(quat_multiply(lead[None], rotation), axes)
    quats /= np.linalg.norm(quats, axis=-1, keepdims=True)
    moved = animation.translations[:, sources] - rest_translation[None]
    offsets = quat_rotate(np.broadcast_to(lead[None], quats.shape), moved)
    # Neighboring keys must not take the long way round.
    flips = np.sum(quats[1:] * quats[:-1], axis=-1) < 0
    signs = np.where(np.cumsum(flips, axis=0) % 2, -1.0, 1.0)
    quats[1:] *= signs[..., None]
    return joints, quats, offsets


def pose_surfaces(
    model: SkinnedModel, surfaces: list[SkinnedSurface], animation: Animation | None, frame: int = 0
) -> list[Surface]:
    """Surfaces deformed by one animation frame, or in the bind pose."""
    if animation is None:
        return [s.surface for s in surfaces]
    frame = min(max(frame, 0), animation.num_frames - 1)
    index = {name.lower(): i for i, name in enumerate(animation.joint_names)}
    count = len(model.joints)
    rotation = np.empty((count, 3, 3))
    translation = np.empty((count, 3))
    for i, joint in enumerate(model.joints):
        source = index.get(joint.name.lower())
        if source is None:
            q, t = np.array(joint.rotation), np.array(joint.translation)
        else:
            q, t = animation.rotations[frame, source], animation.translations[frame, source]
        local = quat_to_matrix(np.asarray(q, dtype=np.float64))
        if joint.parent < 0:
            rotation[i], translation[i] = local, t
        else:
            rotation[i] = rotation[joint.parent] @ local
            translation[i] = rotation[joint.parent] @ t + translation[joint.parent]
    inverse = np.stack([joint.inverse_bind for joint in model.joints])
    skin_rotation = rotation @ inverse[:, :, :3]
    skin_translation = np.einsum("nij,nj->ni", rotation, inverse[:, :, 3]) + translation

    posed = []
    for item in surfaces:
        source = item.surface
        r = np.einsum("vk,vkij->vij", item.weights, skin_rotation[item.joints])
        t = np.einsum("vk,vki->vi", item.weights, skin_translation[item.joints])
        normals = np.einsum("vij,vj->vi", r, source.normals)
        length = np.linalg.norm(normals, axis=1, keepdims=True)
        posed.append(
            Surface(
                material=source.material,
                positions=(np.einsum("vij,vj->vi", r, source.positions) + t).astype(np.float32),
                uvs=source.uvs,
                normals=(normals / np.where(length > 0, length, 1)).astype(np.float32),
                triangles=source.triangles,
                colors=source.colors,
                name=source.name,
            )
        )
    return posed
