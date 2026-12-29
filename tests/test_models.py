from __future__ import annotations

import builders
import numpy as np
import pytest

from quakewars_blender.formats.animb import animb_path, parse_animb
from quakewars_blender.formats.binreader import FormatError
from quakewars_blender.formats.cmb import parse_cmb
from quakewars_blender.formats.decl import DeclManager
from quakewars_blender.formats.md5b import md5b_path, parse_md5b
from quakewars_blender.formats.modelb import modelb_path, parse_modelb
from quakewars_blender.formats.modeldecl import FrameEvent, load_model_decl
from quakewars_blender.formats.skeleton import (
    animation_deltas,
    bind_transforms,
    pose_surfaces,
    socket_joints,
)

TRIANGLE = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
SKELETON = [
    builders.joint("origin", -1, (0, 0, 0), (0, 0, 0)),
    builders.joint("wheel", 0, (10, 0, 0), (-10, 0, 0)),
]


def test_paths_of_baked_files():
    assert modelb_path("models\\Foo.v2/Bar.LWO") == "generated/modelb/models/foo.v2/bar.modelb"
    assert md5b_path("models/a.md5mesh") == "generated/md5binary/models/a.md5b"
    assert animb_path("models/a.md5anim") == "generated/animb/models/a.animb"


def test_static_model():
    model = parse_modelb(builders.modelb([("stone", TRIANGLE, [0, 1, 2])]))
    (surface,) = model.surfaces
    assert surface.material == "stone"
    assert surface.positions.tolist() == [list(map(float, p)) for p in TRIANGLE]
    assert surface.triangles.tolist() == [[0, 1, 2]]


@pytest.mark.parametrize("change", ["short", "long", "version", "index"])
def test_damaged_static_models_are_rejected(change):
    data = builders.modelb([("stone", TRIANGLE, [0, 1, 7 if change == "index" else 2])])
    if change == "short":
        data = data[:-1]
    elif change == "long":
        data += b"\0"
    elif change == "version":
        data = builders.i32(9) + data[4:]
    with pytest.raises(ValueError):
        parse_modelb(data)


def test_meshes_share_the_vertices_of_their_material_and_kind():
    """The car body and its wheel use one material but separate vertex buffers."""
    body = TRIANGLE + [(5, 0, 0), (6, 0, 0), (5, 1, 0)]
    wheel = [(x + 10, y, z) for x, y, z in TRIANGLE]
    meshes = [
        builders.md5_mesh("body", "Car", [0, 1, 2], body, [0] * 6, [0], 6, no_animate=True),
        builders.md5_mesh("wheel", "car", [0, 1, 2], wheel, [0] * 3, [1], 3),
        builders.md5_mesh("door", "car", [3, 4, 5], no_animate=True),
    ]
    model = parse_md5b(builders.md5b(SKELETON, meshes))
    parts = {part.surface.name: part for part in model.lods[0]}
    assert parts["body"].surface.positions.tolist() == [list(map(float, p)) for p in body[:3]]
    assert parts["door"].surface.positions[:, 0].tolist() == [5, 6, 5]
    assert parts["door"].joints[:, 0].tolist() == [0, 0, 0]
    assert parts["wheel"].surface.positions[:, 0].tolist() == [10, 11, 10]
    assert parts["wheel"].joints[:, 0].tolist() == [1, 1, 1]


def test_vertex_buffer_totals_are_checked():
    mesh = builders.md5_mesh("a", "m", [0, 1, 2], TRIANGLE, [0] * 3, [0], total_indices=6)
    with pytest.raises(FormatError, match="vertex buffers"):
        parse_md5b(builders.md5b(SKELETON, [mesh]))
    orphan = builders.md5_mesh("a", "m", [0, 1, 2])
    with pytest.raises(FormatError, match="no vertices"):
        parse_md5b(builders.md5b(SKELETON, [orphan]))


def wheel_model():
    wheel = [(x + 10, y, z) for x, y, z in TRIANGLE]
    mesh = builders.md5_mesh("wheel", "car", [0, 1, 2], wheel, [0] * 3, [1], 3)
    return parse_md5b(builders.md5b(SKELETON, [mesh]))


def test_sockets_are_joints_that_carry_no_vertices():
    skeleton = [
        *SKELETON,
        builders.joint("muzzle", 1, (5, 0, 0), (-15, 0, 0)),
        builders.joint("flash", 2, (1, 0, 0), (-16, 0, 0)),
    ]
    mesh = builders.md5_mesh("wheel", "car", [0, 1, 2], TRIANGLE, [0] * 3, [1], 3)
    model = parse_md5b(builders.md5b(skeleton, [mesh]))
    # "origin" moves nothing itself, but its child "wheel" does.
    assert [model.joints[i].name for i in socket_joints(model)] == ["muzzle", "flash"]


def test_screens():
    mesh = builders.md5_mesh("wheel", "car", [0, 1, 2], TRIANGLE, [0] * 3, [1], 3)
    display = builders.screen(1, 1, (1, 2, 3), (4, 0, 0, 0, 0, -2, 0, -1, 0))
    (screen,) = parse_md5b(builders.md5b(SKELETON, [mesh], [display])).screens
    assert (screen.number, screen.joint, screen.origin.tolist()) == (1, 1, [1, 2, 3])
    assert screen.axes.tolist() == [[4, 0, 0], [0, 0, -2], [0, -1, 0]]
    lost = builders.screen(0, 7, (0, 0, 0), [0] * 9)
    with pytest.raises(FormatError, match="invalid joint"):
        parse_md5b(builders.md5b(SKELETON, [mesh], [lost]))


SOLDIER = """{
    mesh soldier.md5mesh
    anim idle idle.md5anim
    animGroup "rifle" "shotgun" {
        anim run run.md5anim {
            ai_fixed_forward
            frame begin sound_channel snd_move snd_run
            frame end fade_channel snd_move "-60" 1
            frame 7 footstep _right
            frame 16 footstep
        }
        animGroup "crouch", "crouch_hold" {
            anim fire a.md5anim, b.md5anim { }
        }
        anim walk run.md5anim { frame 3 footstep }
    }
    anim swim swim.md5anim { }
}"""


def test_animations_in_nested_groups_and_their_events(make_game):
    decls = DeclManager(
        make_game({"generated/declb/t.declb": builders.declb({("model", "gdf"): SOLDIER})})
    )
    model = load_model_decl(decls, "gdf")
    assert list(model.anims) == ["idle", "rifle/run", "rifle/crouch/fire", "rifle/walk", "swim"]
    assert model.anims["rifle/crouch/fire"].files == ["a.md5anim", "b.md5anim"]
    events = model.anims["rifle/run"].events
    assert events == [
        FrameEvent("begin", "sound_channel snd_move snd_run"),
        FrameEvent("end", "fade_channel snd_move -60 1"),
        FrameEvent("7", "footstep _right"),
        FrameEvent("16", "footstep"),
    ]
    assert [event.frame(20) for event in events] == [1, 20, 7, 16]
    assert model.events_for(animb_path("run.md5anim")) == events
    assert model.events_for(animb_path("idle.md5anim")) == []


def test_collision_outlines():
    square = [(0, 0, 0), (8, 0, 0), (8, 8, 0), (0, 8, 0)]
    edges = [(0, 1, 0), (1, 2, 0), (2, 0, 1), (2, 3, 0), (3, 0, 0)]
    data = builders.cmb([("worldMap0", square, []), ("Ladder_1", square, edges)])
    ladder = parse_cmb(data)["ladder_1"]
    assert ladder.vertices.tolist() == [list(map(float, p)) for p in square]
    assert ladder.edges.tolist() == [[0, 1], [1, 2], [2, 3], [3, 0]]  # without the diagonal
    for damaged in (data[:-1], b"x" + data[1:], data[:-4] + bytes(4)):
        with pytest.raises(FormatError):
            parse_cmb(damaged)


def wheel_animation():
    """The wheel turns a quarter about z and moves 32 units up over two frames."""
    half, up = round(32767 * np.sqrt(0.5)), round(32767 * 32 / 256)
    # id Tech stores quaternions for row vectors, hence the negative turn.
    still, moved = round(32767 * 10 / 256), [-half, up]
    joints = [("origin", -1, 0, 0), ("wheel", 0, 0b100100, 0)]
    base = [[0] * 6, [0, 0, 0, still, 0, 0]]
    # Bits run translation xyz, then rotation xyz: here translation z, then rotation z.
    return parse_animb(builders.animb(joints, base, [[0, 0], moved[::-1]]))


def test_animation_components():
    animation = wheel_animation()
    assert (animation.num_frames, animation.frame_rate) == (2, 30)
    assert animation.rotations[0, 1] == pytest.approx([1, 0, 0, 0])
    assert animation.rotations[1, 1] == pytest.approx([np.sqrt(0.5), 0, 0, np.sqrt(0.5)], abs=1e-3)
    assert animation.translations[1, 1] == pytest.approx([10, 0, 32], abs=0.01)


def test_posing_moves_vertices_with_their_joint():
    model, animation = wheel_model(), wheel_animation()
    (rest,) = pose_surfaces(model, model.lods[0], animation, 0)
    assert rest.positions == pytest.approx(model.lods[0][0].surface.positions, abs=0.01)
    (posed,) = pose_surfaces(model, model.lods[0], animation, 1)
    expected = [(10, 0, 32), (10, 1, 32), (9, 0, 32)]
    assert posed.positions == pytest.approx(np.array(expected, float), abs=0.01)


def test_deltas_are_relative_to_the_bind_pose():
    model, animation = wheel_model(), wheel_animation()
    joints, quats, offsets = animation_deltas(model, animation, np.array([1.0, 0, 0, 0]))
    assert joints == [0, 1]
    assert quats[0, 1] == pytest.approx([1, 0, 0, 0], abs=1e-3)
    assert offsets[:, 1] == pytest.approx(np.array([[0, 0, 0], [0, 0, 32.0]]), abs=0.01)


def test_bind_transforms_invert_the_stored_matrices():
    rotation, translation = bind_transforms(wheel_model())
    assert rotation[1] == pytest.approx(np.eye(3))
    assert translation[1] == pytest.approx([10, 0, 0])


def test_damaged_animation_is_rejected():
    joints = [("origin", -1, 1, 0)]
    data = builders.animb(joints, [[0] * 6], [[0], [1]])
    with pytest.raises(FormatError):
        parse_animb(data[:-20])
    with pytest.raises(FormatError):
        parse_animb(b"xxxx" + data[4:])
