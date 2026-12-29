"""Exercises every import operator inside Blender. Started by ``test_blender.py``.

Usage: blender --background --python blender_smoke.py -- <game folder> <texture folder>
"""

from __future__ import annotations

import importlib
import sys

import bpy

ADDON = "bl_ext.user_default.quakewars_blender"
KINDS = (
    "actions", "armatures", "collections", "images", "lights", "materials",
    "meshes", "node_groups", "objects", "worlds",
)  # fmt: skip


def expect_error(text: str, operator, **options) -> None:
    before = {kind: len(getattr(bpy.data, kind)) for kind in KINDS}
    try:
        operator(**options)
    except RuntimeError as exc:
        assert text in str(exc), exc
    else:
        raise AssertionError(f"{options} should have failed")
    assert {kind: len(getattr(bpy.data, kind)) for kind in KINDS} == before, "not rolled back"


def check_events(ops) -> None:
    """Frame commands of the game become pose markers, also inside nested groups."""
    ops.etqw_skinned(
        name="models/players/gdf/soldier", animations="MATCHING", animation_filter="run_forward"
    )
    action = bpy.data.actions["soldier|run_forward"]
    markers = {(marker.name, marker.frame) for marker in action.pose_markers}
    last = int(action.frame_end)
    assert markers == {
        ("sound_channel snd_player_move snd_movement_run", 1),
        ("fade_channel snd_player_move -60 1", last),
        ("footstep _right", 7),
        ("footstep", 16),
    }, markers
    assert "begin sound_channel" in action["etqw_events"]
    assert any(name.count("/") == 2 for name in bpy.data.actions.keys()), "nested groups"

    file = "models/characters/animations/initial_edf/edf_tools_jog_forward002_forward"
    ops.etqw_animation(name=file)
    again = bpy.context.object.animation_data.action
    assert again != action and len(again.pose_markers) == 4


def check_animation_scale(ops) -> None:
    """An added animation fits its armature, whatever the preferences say now."""
    file = "models/characters/animations/initial_edf/edf_tools_jog_forward002_forward"
    heights = []
    for scale in (0.0254, 0.254):
        ops.etqw_skinned(name="models/players/gdf/soldier", scale=scale)
        ops.etqw_animation(name=file)
        bpy.context.view_layer.update()
        heights.append(bpy.context.object.pose.bones["Head"].head.z)
    assert abs(heights[1] / heights[0] - 10) < 0.01, heights


def check_screens(ops) -> None:
    """The first-person arm display lies on the arm, whatever the pose."""
    ops.etqw_skinned(name="viewmodel_ammopack")
    armature = bpy.context.object
    bpy.context.view_layer.update()
    screen = next(child for child in armature.children if child.parent_type == "BONE")
    assert (screen.parent_bone, len(screen.data.edges)) == ("left_wrist", 4)
    bone = armature.data.bones["left_wrist"]
    # The center is 2.8 inches from the wrist joint: (0.95, 2.72, 0.29).
    distance = (screen.matrix_world.translation - bone.head_local).length
    assert abs(distance / 0.0254 - 2.9) < 0.05, distance / 0.0254


def main() -> None:
    game_dir, cache_dir = sys.argv[sys.argv.index("--") + 1 :]
    bpy.ops.preferences.addon_enable(module=ADDON)
    prefs = bpy.context.preferences.addons[ADDON].preferences
    ops = bpy.ops.import_scene

    expect_error("Set the game folder", ops.etqw_map, name="valley")
    prefs.game_dir, prefs.cache_dir = game_dir, cache_dir
    expect_error("Choose a map", ops.etqw_map, name="")
    expect_error("does not contain a map", ops.etqw_map, name="none")
    expect_error("does not contain", ops.etqw_static, name="models/none.lwo")
    expect_error("does not define a material", ops.etqw_material, name="none")

    ops.etqw_static(name="models/vegetation/trees/ash/ash_01.lwo")
    tree = bpy.context.object
    assert tree.type == "MESH" and len(tree.data.materials) > 1

    crate = "models/mapobjects/gdf_base/crate_01b.lwo"  # 48 inches wide
    for mode, custom, width in (
        ("QUAKEBLEND", 0.0, 1.5),
        ("CUSTOM", 1.0, 48.0),
        ("REAL", 1.0, 1.2192),
    ):
        prefs.scale_mode, prefs.scale = mode, custom or prefs.scale
        ops.etqw_static(name=crate)
        assert abs(bpy.context.object.dimensions.x - width) < width * 0.01, mode
    ops.etqw_static(name=crate, scale=0.5)
    assert abs(bpy.context.object.dimensions.x - 24.0) < 0.24
    bpy.context.view_layer.objects.active = tree

    ops.etqw_material(name="models/vehicles/gdf_platypus/platypus")
    assert tree.active_material.name == "models/vehicles/gdf_platypus/platypus"
    expect_error("poll", ops.etqw_animation, name="any")

    ops.etqw_skinned(name="vehicle_badger", animations="ALL")
    badger = bpy.context.object
    assert badger.type == "ARMATURE" and "front_left_wheel" in badger.data.bones
    mesh = next(child for child in badger.children if not child.hide_render)
    assert mesh.modifiers[0].object == badger
    assert badger.animation_data.action is not None

    scene = importlib.import_module(ADDON + ".blender.scene")
    game = importlib.import_module(ADDON + ".blender.game")
    groups = badger.data.collections
    assert "gun_muzzle" in groups["Sockets"].bones and "exit_left" in groups["Sockets"].bones
    assert "front_left_wheel" in groups["Skeleton"].bones
    assert not badger.data.bones["gun_muzzle"].use_deform

    foreign = "models/characters/animations/initial_edf/edf_twohandedweapons_crouchwalk_back001"
    expect_error("different skeleton", ops.etqw_animation, name=foreign)
    own = scene.animations_for(game.open_game(), badger)
    ops.etqw_animation(name=own[0])
    assert badger.animation_data.action.name.startswith("vehicle_badger|")

    check_events(ops)
    check_animation_scale(ops)
    check_screens(ops)

    ops.etqw_map(name="valley", terrain_size="2048", scatter_density=0.1, markers=True)
    root = bpy.data.collections["valley"]
    names = {child.name.removeprefix("valley ") for child in root.children}
    assert {"Terrain", "Water", "Props", "Vegetation", "Scatter", "Lights", "Markers"} <= names
    assert bpy.context.scene.world is not None
    assert len(root.all_objects) > 500
    ladder = bpy.data.collections["valley Markers"].objects["guard_tower01_ladder"]
    assert len(ladder.data.edges) >= 9 and not ladder.data.polygons
    assert 13 < ladder.dimensions.z < 13.3  # 517 inches

    maps = importlib.import_module(ADDON + ".blender.maps")

    def fail(self, _entities):
        raise ValueError("simulated failure")

    maps.MapImporter.sky = fail
    expect_error("simulated failure", ops.etqw_map, name="ark", terrain_size="2048")

    bpy.ops.preferences.addon_disable(module=ADDON)
    assert not hasattr(bpy.types, "IMPORT_SCENE_OT_etqw_map")
    print("SMOKE TEST PASSED")


main()
