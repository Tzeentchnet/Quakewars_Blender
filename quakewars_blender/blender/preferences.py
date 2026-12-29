"""Add-on preferences: where the game lives, where textures are extracted and the scale."""

from __future__ import annotations

import os

import bpy
from bpy.props import EnumProperty, FloatProperty, StringProperty

from .. import __package__ as ADDON_ID
from ..formats.vfs import find_base_folder

#: One game unit is an inch: the game's scripts turn units into metres with this factor.
DEFAULT_SCALE = 0.0254
_QUAKEBLEND_SCALE = 1 / 32


class ETQW_AP_preferences(bpy.types.AddonPreferences):
    bl_idname = ADDON_ID

    game_dir: StringProperty(
        name="Game Folder",
        description="Installed game folder, or any folder holding its .pk4 files",
        subtype="DIR_PATH",
    )
    cache_dir: StringProperty(
        name="Texture Folder",
        description=(
            "Where extracted textures are written. Imported materials link to these files. "
            "Leave empty to use the extension's own data folder"
        ),
        subtype="DIR_PATH",
    )
    scale_mode: EnumProperty(
        name="Scale",
        description="Size of imported maps and models. Each import dialog can still change it",
        items=[
            ("REAL", "Real World", "One Blender unit is a metre, so a soldier is 2.1 m tall"),
            ("QUAKEBLEND", "QuakeBlend", "1/32, the scale of maps imported with QuakeBlend"),
            ("CUSTOM", "Custom", "Choose any scale"),
        ],
    )
    scale: FloatProperty(
        name="Custom Scale",
        description="Blender units per game unit",
        default=DEFAULT_SCALE,
        min=0.0001,
        soft_max=1.0,
        precision=5,
    )

    def draw(self, _context) -> None:
        layout = self.layout
        layout.prop(self, "game_dir")
        if self.game_dir:
            base = find_base_folder(bpy.path.abspath(self.game_dir))
            if base is None:
                layout.label(text="No .pk4 files found here", icon="ERROR")
            else:
                layout.label(text=f"Using {base}", icon="CHECKMARK")
        else:
            layout.label(text="Choose the folder where the game is installed", icon="INFO")
        layout.prop(self, "cache_dir")
        layout.prop(self, "scale_mode")
        if self.scale_mode == "CUSTOM":
            layout.prop(self, "scale")


def preferences() -> ETQW_AP_preferences | None:
    addon = bpy.context.preferences.addons.get(ADDON_ID)
    return addon.preferences if addon else None


def import_scale() -> float:
    """Blender units per game unit, as chosen in the preferences."""
    prefs = preferences()
    if prefs is None or prefs.scale_mode == "REAL":
        return DEFAULT_SCALE
    return prefs.scale if prefs.scale_mode == "CUSTOM" else _QUAKEBLEND_SCALE


def cache_directory() -> str:
    """The folder for extracted textures and derived data, created on demand."""
    prefs = preferences()
    if prefs and prefs.cache_dir:
        path = bpy.path.abspath(prefs.cache_dir)
        os.makedirs(path, exist_ok=True)
        return path
    try:
        return bpy.utils.extension_path_user(ADDON_ID, path="cache", create=True)
    except ValueError:  # running from source instead of as an installed extension
        return bpy.utils.user_resource("DATAFILES", path="quakewars_blender", create=True)
