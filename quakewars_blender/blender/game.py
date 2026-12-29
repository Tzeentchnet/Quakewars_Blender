"""The opened game installation, shared by every operator."""

from __future__ import annotations

from collections.abc import Callable
from functools import cached_property
from pathlib import Path

import bpy

from ..formats import animb, md5b, modelb
from ..formats.decl import DeclManager
from ..formats.images import ImageResolver
from ..formats.material import Material, parse_material
from ..formats.modeldecl import load_model_decl
from ..formats.vfs import GameFS, find_base_folder
from . import preferences


class GameDataError(RuntimeError):
    """The game files are missing or unusable; the message is shown to the user."""


class Game:
    def __init__(self, base: Path, cache_dir: str) -> None:
        self.base = base
        self.fs = GameFS(base)
        self.decls = DeclManager(self.fs, Path(cache_dir))
        self.images = ImageResolver(self.fs)
        self._materials: dict[str, Material | None] = {}

    def material(self, name: str) -> Material | None:
        key = name.lower()
        if key not in self._materials:
            tokens = self.decls.tokens("material", name)
            self._materials[key] = (
                parse_material(name, tokens, self.decls) if tokens is not None else None
            )
        return self._materials[key]

    # Names as they appear in decls, without the "generated" storage folder.

    @cached_property
    def static_models(self) -> list[str]:
        return self._stored("generated/modelb/", ".modelb")

    @cached_property
    def skinned_models(self) -> list[str]:
        """Model decls first, then bare meshes that no decl uses."""
        decls = sorted(self.decls.names("model"), key=str.lower)
        used = set()
        for name in decls:
            decl = load_model_decl(self.decls, name)
            if decl and decl.mesh:
                used.add(md5b.md5b_path(decl.mesh))
        meshes = self._stored("generated/md5binary/", ".md5b")
        return decls + [m for m in meshes if md5b.md5b_path(m) not in used]

    @cached_property
    def animations(self) -> list[str]:
        return self._stored("generated/animb/", ".animb")

    @cached_property
    def materials(self) -> list[str]:
        return sorted(self.decls.names("material"), key=str.lower)

    @cached_property
    def skins(self) -> list[str]:
        return sorted(self.decls.names("skin"), key=str.lower)

    @cached_property
    def maps(self) -> list[str]:
        return self._stored("maps/", ".procb")

    def _stored(self, prefix: str, suffix: str) -> list[str]:
        return sorted(n[len(prefix) : -len(suffix)] for n in self.fs.names(prefix, suffix))

    def read_static(self, name: str):
        path = modelb.modelb_path(name)
        return modelb.parse_modelb(self.fs.read(path), name)

    def read_skinned(self, name: str, *, all_lods: bool = False):
        path = md5b.md5b_path(name)
        return md5b.parse_md5b(self.fs.read(path), name, all_lods=all_lods)

    def read_animation(self, name: str):
        path = animb.animb_path(name)
        return animb.parse_animb(self.fs.read(path), name)


_open: dict[str, tuple[str, Game]] = {}


def open_game(folder: str = "") -> Game:
    """Open ``folder``, or the preferences' game folder, reusing earlier work."""
    prefs = preferences.preferences()
    folder = folder or (prefs.game_dir if prefs else "")
    if not folder:
        raise GameDataError("Set the game folder in the add-on preferences first")
    base = find_base_folder(bpy.path.abspath(folder))
    if base is None:
        raise GameDataError(f"No .pk4 files found in {folder}")
    key = str(base).lower()
    stamp = _pak_stamp(base)
    cached = _open.get(key)
    if cached and cached[0] == stamp:
        return cached[1]
    if cached:
        cached[1].fs.close()
    try:
        game = Game(base, preferences.cache_directory())
    except (OSError, ValueError) as exc:
        raise GameDataError(f"Could not open the game files: {exc}") from exc
    _open[key] = (stamp, game)
    return game


def _pak_stamp(base: Path) -> str:
    stats = ((p.name, p.stat()) for p in sorted(base.glob("*.pk4")))
    return "|".join(f"{name}:{s.st_size}:{s.st_mtime_ns}" for name, s in stats)


def close_all() -> None:
    for _stamp, game in _open.values():
        game.fs.close()
    _open.clear()


def names_for_search(getter: Callable[[Game], list[str]], text: str) -> list[str]:
    """Names for a text field's suggestions; empty while no game is configured."""
    try:
        names = getter(open_game())
    except GameDataError:
        return []
    words = text.lower().split()
    return [n for n in names if all(w in n.lower() for w in words)]
