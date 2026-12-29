"""Objects for single models: static props, skinned models and their animations."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import bpy

from ..formats.animb import animb_path
from ..formats.geometry import Surface
from ..formats.modeldecl import ModelDecl, Skin, load_model_decl
from . import skeletons
from .game import Game
from .materials import MaterialLibrary
from .meshes import build_mesh
from .preferences import DEFAULT_SCALE

_SOURCE_KEY = "etqw_model"


@dataclass
class ImportContext:
    """What every importer needs: the game, shared materials and settings."""

    game: Game
    materials: MaterialLibrary
    scale: float = DEFAULT_SCALE
    #: Keep clip, trigger and shadow surfaces that the game never draws.
    tool_surfaces: bool = False
    warnings: list[str] = field(default_factory=list)

    def visible(self, surfaces: list[Surface], skin: Skin | None = None) -> list[Surface]:
        """Surfaces the game draws. Skins can hide parts, but never reveal helpers."""
        if self.tool_surfaces:
            return surfaces
        hidden = self.materials.is_tool
        return [
            s
            for s in surfaces
            if not hidden(s.material) and not (skin and hidden(skin.remap(s.material)))
        ]

    def mesh(
        self, name: str, surfaces: list[Surface], skin: Skin | None = None
    ) -> bpy.types.Mesh:
        remap: Callable[[str], str] = skin.remap if skin else lambda material: material
        return build_mesh(
            name,
            surfaces,
            lambda material: self.materials.get(remap(material)),
            scale=self.scale,
            lifted=self._is_decal,
        )

    def _is_decal(self, name: str) -> bool:
        source = self.game.material(name)
        return source is not None and "polygonoffset" in source.flags


def short_name(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]


def import_static(
    ctx: ImportContext, name: str, collection: bpy.types.Collection, skin: Skin | None = None
) -> bpy.types.Object:
    model = ctx.game.read_static(name)
    mesh = ctx.mesh(short_name(name), ctx.visible(model.surfaces, skin), skin)
    mesh[_SOURCE_KEY] = name
    obj = bpy.data.objects.new(short_name(name), mesh)
    collection.objects.link(obj)
    return obj


def import_skinned(
    context: bpy.types.Context,
    ctx: ImportContext,
    name: str,
    collection: bpy.types.Collection,
    *,
    skin: Skin | None = None,
    animations: Callable[[str], bool] = lambda _name: False,
    all_lods: bool = False,
    on_progress: Callable[[float], None] = lambda _fraction: None,
) -> tuple[bpy.types.Object, list[bpy.types.Action]]:
    """An armature with its meshes. ``name`` is a model decl or an md5mesh path."""
    decl = load_model_decl(ctx.game.decls, name) or ModelDecl(name, mesh=name)
    if not decl.mesh:
        raise ValueError(f"Model {name} does not define a mesh")
    model = ctx.game.read_skinned(decl.mesh, all_lods=all_lods)
    model.name = decl.mesh
    label = short_name(name)
    armature = skeletons.build_armature(context, label, model, collection, ctx.scale)
    armature[_SOURCE_KEY] = name
    for level, surfaces in enumerate(model.lods):
        kept = [s for s in surfaces if ctx.visible([s.surface], skin)]
        if not kept:
            continue
        suffix = f"_lod{level}" if level else "_mesh"
        mesh = ctx.mesh(label + suffix, [s.surface for s in kept], skin)
        obj = bpy.data.objects.new(label + suffix, mesh)
        collection.objects.link(obj)
        skeletons.bind_mesh(obj, armature, model, kept)
        obj.hide_render = level > 0
        obj.hide_set(level > 0)

    skeletons.add_screens(armature, model, collection, ctx.scale)

    chosen = [(name, anim) for name, anim in decl.anims.items() if animations(name)]
    actions = []
    for index, (anim, source) in enumerate(chosen):
        on_progress(index / len(chosen))
        for variant, path in enumerate(source.files):
            title = f"{label}|{anim}" + (f".{variant + 1}" if variant else "")
            try:
                animation = ctx.game.read_animation(path)
            except (OSError, ValueError) as exc:
                ctx.warnings.append(f"Animation {anim}: {exc}")
                continue
            actions.append(
                skeletons.build_action(
                    armature, model, animation, title, ctx.scale, source.events
                )
            )
    if actions:
        skeletons.assign_action(armature, actions[0])
    return armature, actions


def animations_for(game: Game, armature: bpy.types.Object | None) -> list[str]:
    """Animation names that the model decl behind an imported armature lists."""
    source = armature.get(_SOURCE_KEY, "") if armature is not None else ""
    decl = load_model_decl(game.decls, source) if source else None
    if decl is None:
        return []
    stored = {animb_path(name): name for name in game.animations}
    paths = (animb_path(file) for anim in decl.anims.values() for file in anim.files)
    return [stored[path] for path in dict.fromkeys(paths) if path in stored]


def import_animation(
    ctx: ImportContext, name: str, armature: bpy.types.Object
) -> bpy.types.Action:
    """Add a stored animation to an armature created by :func:`import_skinned`."""
    mesh = skeletons.model_name_of(armature)
    if not mesh:
        raise ValueError("Select an armature imported by this add-on")
    model = ctx.game.read_skinned(mesh)
    animation = ctx.game.read_animation(name)
    known = {joint.name.lower() for joint in model.joints}
    shared = sum(joint.lower() in known for joint in animation.joint_names)
    # Unrelated skeletons often have a joint or two in common, such as "origin".
    if shared * 2 < len(animation.joint_names):
        raise ValueError(f"{name} was made for a different skeleton")
    if shared < len(animation.joint_names):
        ctx.warnings.append(
            f"{len(animation.joint_names) - shared} joints of {short_name(name)} "
            f"do not exist in {armature.name}"
        )
    decl = load_model_decl(ctx.game.decls, armature.get(_SOURCE_KEY, ""))
    action = skeletons.build_action(
        armature,
        model,
        animation,
        f"{armature.name}|{short_name(name)}",
        skeletons.scale_of(armature, model, ctx.scale),
        decl.events_for(animb_path(name)) if decl else (),
    )
    skeletons.assign_action(armature, action)
    return action
