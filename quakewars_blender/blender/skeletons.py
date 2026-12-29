"""Armatures, skinned meshes and actions."""

from __future__ import annotations

from collections.abc import Sequence

import bpy
import numpy as np
from mathutils import Matrix

from ..formats.animb import Animation
from ..formats.md5b import SkinnedModel, SkinnedSurface
from ..formats.skeleton import animation_deltas, bind_transforms

#: Joints mostly run along their own +X, Blender bones along +Y. This turns a
#: vector in bone axes into joint axes, so bones point down the limbs.
BONE_AXES = np.array([np.sqrt(0.5), 0.0, 0.0, -np.sqrt(0.5)])  # -90 degrees about Z
_BONE_AXES_MATRIX = np.array([[0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
_MODEL_KEY = "etqw_skeleton"
_LINEAR = 1  # Keyframe.interpolation enum value


def build_armature(
    context: bpy.types.Context,
    name: str,
    model: SkinnedModel,
    collection: bpy.types.Collection,
    scale: float,
) -> bpy.types.Object:
    data = bpy.data.armatures.new(name)
    armature = bpy.data.objects.new(name, data)
    armature[_MODEL_KEY] = model.name
    collection.objects.link(armature)
    rotation, translation = bind_transforms(model)
    lengths = _bone_lengths(model, rotation, translation)

    previous = context.view_layer.objects.active
    if previous is not None and previous.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    context.view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        bones = []
        for i, joint in enumerate(model.joints):
            bone = data.edit_bones.new(joint.name)
            bone.head = (0.0, 0.0, 0.0)
            bone.tail = (0.0, lengths[i] * scale, 0.0)
            matrix = Matrix((rotation[i] @ _BONE_AXES_MATRIX).tolist()).to_4x4()
            matrix.translation = (translation[i] * scale).tolist()
            bone.matrix = matrix
            if joint.parent >= 0:
                bone.parent = bones[joint.parent]
            bones.append(bone)
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")
    data.display_type = "STICK"
    armature.show_in_front = True
    return armature


def _bone_lengths(
    model: SkinnedModel, rotation: np.ndarray, translation: np.ndarray
) -> list[float]:
    """Reach to the nearest child in front of the bone; leaves copy their parent."""
    reach: list[float | None] = [None] * len(model.joints)
    for i, joint in enumerate(model.joints):
        if joint.parent < 0:
            continue
        ahead = float(rotation[joint.parent][:, 0] @ (translation[i] - translation[joint.parent]))
        current = reach[joint.parent]
        if ahead > 1.0 and (current is None or ahead < current):
            reach[joint.parent] = ahead
    lengths: list[float] = []
    for i, joint in enumerate(model.joints):
        own = reach[i]
        if own is None:
            own = lengths[joint.parent] * 0.5 if joint.parent >= 0 else 8.0
        lengths.append(min(max(own, 1.0), 64.0))
    return lengths


def bind_mesh(
    obj: bpy.types.Object,
    armature: bpy.types.Object,
    model: SkinnedModel,
    surfaces: Sequence[SkinnedSurface],
) -> None:
    """Add vertex groups for ``surfaces``, in mesh vertex order, and an armature modifier."""
    joints = np.concatenate([s.joints for s in surfaces])
    weights = np.concatenate([s.weights for s in surfaces])
    vertices = np.repeat(np.arange(len(joints)), joints.shape[1])
    joints, weights = joints.ravel(), weights.ravel()
    used = weights > 0
    # One joint can fill several influence slots of a vertex.
    pairs, inverse = np.unique(
        np.stack([joints[used], vertices[used]], axis=1), axis=0, return_inverse=True
    )
    totals = np.bincount(inverse.ravel(), weights=weights[used])
    for index in np.unique(pairs[:, 0]).tolist():
        group = obj.vertex_groups.new(name=model.joints[index].name)
        rows = pairs[:, 0] == index
        members, values = pairs[rows, 1], np.round(totals[rows], 4)
        for value in np.unique(values):
            group.add(members[values == value].tolist(), float(value), "REPLACE")
    modifier = obj.modifiers.new("Armature", "ARMATURE")
    modifier.object = armature
    obj.parent = armature


def build_action(
    armature: bpy.types.Object,
    model: SkinnedModel,
    animation: Animation,
    name: str,
    scale: float,
) -> bpy.types.Action:
    """An action holding ``animation``, one key per game frame starting at frame 1."""
    joints, quats, offsets = animation_deltas(model, animation, BONE_AXES)
    action = bpy.data.actions.new(name)
    action.use_fake_user = True
    slot = action.slots.new(id_type="OBJECT", name=armature.name)
    strip = action.layers.new("Animation").strips.new(type="KEYFRAME")
    curves = strip.channelbag(slot, ensure=True).fcurves
    frames = np.arange(1, animation.num_frames + 1, dtype=np.float32)
    for column, joint in enumerate(joints):
        bone = model.joints[joint].name
        path = f'pose.bones["{bpy.utils.escape_identifier(bone)}"]'
        for channel, values in (
            ("rotation_quaternion", quats[:, column]),
            ("location", offsets[:, column] * scale),
        ):
            for axis in range(values.shape[1]):
                _add_curve(curves, f"{path}.{channel}", axis, bone, frames, values[:, axis])
    action.use_frame_range = True
    action.frame_start, action.frame_end = 1, animation.num_frames
    action["etqw_frame_rate"] = animation.frame_rate
    return action


def _add_curve(curves, path: str, axis: int, group: str, frames, values) -> None:
    if np.ptp(values) < 1e-6:
        frames, values = frames[:1], values[:1]
    curve = curves.new(path, index=axis, group_name=group)
    points = curve.keyframe_points
    points.add(len(frames))
    points.foreach_set("co", np.stack([frames, values], axis=1).astype(np.float32).ravel())
    points.foreach_set("interpolation", np.full(len(frames), _LINEAR, dtype=np.int32))
    curve.update()


def assign_action(armature: bpy.types.Object, action: bpy.types.Action) -> None:
    data = armature.animation_data_create()
    data.action = action
    data.action_slot = action.slots[0]


def model_name_of(obj: bpy.types.Object | None) -> str:
    """The game mesh an armature was built from, or an empty string."""
    return obj.get(_MODEL_KEY, "") if obj is not None and obj.type == "ARMATURE" else ""
