"""File > Import menu and the sidebar panel."""

from __future__ import annotations

import bpy

from .. import __package__ as ADDON_ID
from .operators import (
    IMPORT_SCENE_OT_etqw_animation,
    IMPORT_SCENE_OT_etqw_map,
    IMPORT_SCENE_OT_etqw_material,
    IMPORT_SCENE_OT_etqw_skinned,
    IMPORT_SCENE_OT_etqw_static,
)
from .preferences import preferences

_ENTRIES = (
    (IMPORT_SCENE_OT_etqw_map, "Map", "WORLD"),
    (IMPORT_SCENE_OT_etqw_static, "Static Model or Prop", "MESH_CUBE"),
    (IMPORT_SCENE_OT_etqw_skinned, "Animated Model", "ARMATURE_DATA"),
    (IMPORT_SCENE_OT_etqw_animation, "Animation", "ACTION"),
    (IMPORT_SCENE_OT_etqw_material, "Material", "MATERIAL"),
)


def _draw_entries(layout) -> None:
    # Without this, buttons in menus and panels would skip the options dialog.
    layout.operator_context = "INVOKE_DEFAULT"
    for operator, label, icon in _ENTRIES:
        layout.operator(operator.bl_idname, text=label, icon=icon)


class TOPBAR_MT_etqw_import(bpy.types.Menu):
    bl_idname = "TOPBAR_MT_etqw_import"
    bl_label = "Enemy Territory: QUAKE Wars"

    def draw(self, _context) -> None:
        _draw_entries(self.layout)


class VIEW3D_PT_etqw(bpy.types.Panel):
    bl_idname = "VIEW3D_PT_etqw"
    bl_label = "Quake Wars Import"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Quake Wars"

    def draw(self, _context) -> None:
        layout = self.layout
        prefs = preferences()
        if prefs is not None:
            column = layout.column()
            column.label(text="Game Folder")
            column.prop(prefs, "game_dir", text="")
            operator = column.operator("preferences.addon_show", text="Add-on Preferences")
            operator.module = ADDON_ID
        column = layout.column(align=True)
        column.scale_y = 1.2
        _draw_entries(column)


def draw_import_menu(self, _context) -> None:
    self.layout.menu(TOPBAR_MT_etqw_import.bl_idname)


CLASSES = (TOPBAR_MT_etqw_import, VIEW3D_PT_etqw)
