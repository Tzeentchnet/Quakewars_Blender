"""Skeletal animations (``generated/animb/*.animb``), baked from MD5Anim."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .binreader import BinReader, FormatError

ANIMB_VERSION = 1
MAX_BONE_LENGTH = 256.0

_JOINT_COMPONENTS = 6  # bits 0-2 translation xyz, bits 3-5 quaternion xyz


@dataclass
class Animation:
    name: str
    frame_rate: int
    joint_names: list[str]
    parents: np.ndarray  # (joints,)
    #: Parent-relative transforms for every frame; quaternions are w, x, y, z in
    #: the usual column-vector form (see ``md5b.Joint``).
    rotations: np.ndarray  # (frames, joints, 4) float32
    translations: np.ndarray  # (frames, joints, 3) float32
    total_delta: tuple[float, float, float]
    #: Joints with any keyed component; the rest hold their base pose.
    animated: np.ndarray  # (joints,) uint8 bit mask

    @property
    def num_frames(self) -> int:
        return len(self.rotations)


def animb_path(name: str) -> str:
    name = name.replace("\\", "/").lower().strip("/")
    stem = name.rsplit(".", 1)[0] if "." in name.rsplit("/", 1)[-1] else name
    return f"generated/animb/{stem}.animb"


def parse_animb(data: bytes, name: str = "") -> Animation:
    reader = BinReader(data)
    if reader.bytes(4) != b"BMNA":
        raise FormatError(f"{name}: not an ETQW animb file")
    version = reader.i32()
    if version != ANIMB_VERSION:
        raise FormatError(f"{name}: unsupported animb version {version}")
    num_frames, frame_rate, _length, num_joints, num_components = (
        reader.i32() for _ in range(5)
    )
    if num_frames < 1 or num_joints < 1 or num_components < 0:
        raise FormatError(f"{name}: invalid animation header")
    reader.skip(12 * reader.count(12, "bounds count"))

    names, info = [], []
    if reader.count(10, "joint count") != num_joints:
        raise FormatError(f"{name}: joint count mismatch")
    for _ in range(num_joints):
        names.append(reader.string())
        info.append((reader.i16(), reader.i16(), reader.i16()))
    parents, bits, first = np.array(info, dtype=np.int32).T

    if reader.count(12, "base frame count") != num_joints:
        raise FormatError(f"{name}: base frame size mismatch")
    base = reader.array("<i2", num_joints * 6).reshape(num_joints, 6)
    count = reader.count(2, "component count")
    if count < num_frames * num_components:
        raise FormatError(f"{name}: missing frame components")
    frames = reader.array("<i2", count)[: num_frames * num_components]
    frames = frames.reshape(num_frames, num_components)
    reader.string()
    total_delta = reader.floats(3)

    # base columns are quaternion xyz then translation xyz.
    packed = np.repeat(base[None].astype(np.float32), num_frames, axis=0)
    if num_components:
        for joint in np.nonzero(bits)[0]:
            source = int(first[joint])
            for bit in range(_JOINT_COMPONENTS):
                if bits[joint] & (1 << bit):
                    if source >= num_components:
                        raise FormatError(f"{name}: component index out of range")
                    packed[:, joint, (bit + 3) % 6] = frames[:, source]
                    source += 1
        # The engine shows the base pose at frame 0 whatever the stream holds.
        packed[0] = base
    xyz = packed[:, :, :3] / 32767.0
    w = np.sqrt(np.abs(1.0 - (xyz * xyz).sum(axis=2, keepdims=True)))
    return Animation(
        name=name,
        frame_rate=frame_rate or 24,
        joint_names=names,
        parents=parents,
        rotations=np.concatenate([w, -xyz], axis=2),
        translations=packed[:, :, 3:] * (MAX_BONE_LENGTH / 32767.0),
        total_delta=total_delta,  # type: ignore[arg-type]
        animated=(bits if num_components else bits * 0).astype(np.uint8),
    )
