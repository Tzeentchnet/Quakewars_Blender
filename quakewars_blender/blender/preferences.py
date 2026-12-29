"""Add-on preferences: where the game lives and where textures are extracted."""

from __future__ import annotations

import os

import bpy
from bpy.props import FloatProperty, StringProperty

from .. import __package__ as ADDON_ID
from ..formats.vfs import find_base_folder

DEFAULT_SCALE = 1 / 32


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
    scale: FloatProperty(
        name="Default Scale",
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
        layout.prop(self, "scale")


def preferences() -> ETQW_AP_preferences | None:
    addon = bpy.context.preferences.addons.get(ADDON_ID)
    return addon.preferences if addon else None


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
