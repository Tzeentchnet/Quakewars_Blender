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
    assert max(tree.dimensions) > 1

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
    foreign = "models/characters/animations/initial_edf/edf_twohandedweapons_crouchwalk_back001"
    expect_error("different skeleton", ops.etqw_animation, name=foreign)
    own = scene.animations_for(game.open_game(), badger)
    ops.etqw_animation(name=own[0])
    assert badger.animation_data.action.name.startswith("vehicle_badger|")

    ops.etqw_map(name="valley", terrain_size="2048", scatter_density=0.1, markers=True)
    root = bpy.data.collections["valley"]
    names = {child.name.removeprefix("valley ") for child in root.children}
    assert {"Terrain", "Water", "Props", "Vegetation", "Scatter", "Lights", "Markers"} <= names
    assert bpy.context.scene.world is not None
    assert len(root.all_objects) > 500

    maps = importlib.import_module(ADDON + ".blender.maps")

    def fail(self, _entities):
        raise ValueError("simulated failure")

    maps.MapImporter.sky = fail
    expect_error("simulated failure", ops.etqw_map, name="ark", terrain_size="2048")

    bpy.ops.preferences.addon_disable(module=ADDON)
    assert not hasattr(bpy.types, "IMPORT_SCENE_OT_etqw_map")
    print("SMOKE TEST PASSED")


main()
