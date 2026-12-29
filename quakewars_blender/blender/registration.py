"""Registers every class and menu entry of the add-on."""

from __future__ import annotations

import bpy

from . import game, operators, ui
from .preferences import ETQW_AP_preferences

_CLASSES = (ETQW_AP_preferences, *operators.CLASSES, *ui.CLASSES)


def register() -> None:
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_import.append(ui.draw_import_menu)


def unregister() -> None:
    bpy.types.TOPBAR_MT_file_import.remove(ui.draw_import_menu)
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
    game.close_all()
