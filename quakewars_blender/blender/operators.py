"""Import operators. Each opens a dialog where names are typed or picked from a list."""

from __future__ import annotations

import zipfile

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, StringProperty

from ..formats.modeldecl import ClimateSkins, Skin, load_model_decl, load_skin
from .game import Game, GameDataError, names_for_search, open_game
from .maps import MapImporter, MapOptions
from .materials import MaterialLibrary
from .preferences import DEFAULT_SCALE, cache_directory, import_scale, preferences
from .scene import (
    ImportContext,
    animations_for,
    import_animation,
    import_skinned,
    import_static,
    short_name,
)
from .skeletons import model_name_of
from .textures import TextureStore
from .transaction import ImportTransaction

_GAME_ERRORS = (GameDataError, OSError, ValueError, zipfile.BadZipFile)
_SHOWN_WARNINGS = 3
_VIEW_DISTANCE = 192000.0  # game units; reaches past the farthest scenery


def _search(getter):
    def suggestions(_self, _context, text: str) -> list[str]:
        return names_for_search(getter, text)

    return suggestions


class _GameImport:
    """Shared dialog, settings and error handling."""

    #: Label of the name field; what the user is asked to choose.
    noun = "name"

    scale: FloatProperty(
        name="Scale",
        description="Blender units per game unit",
        default=DEFAULT_SCALE,
        min=0.0001,
        soft_max=1.0,
        precision=5,
        options={"SKIP_SAVE"},
    )
    detail: BoolProperty(
        name="Detail Textures",
        description="Blend in the fine close-up textures the game uses",
        default=True,
    )
    tool_surfaces: BoolProperty(
        name="Invisible Surfaces",
        description="Keep clip, trigger and shadow-only surfaces that the game never draws",
        default=False,
    )
    pack: BoolProperty(
        name="Pack Textures",
        description="Store textures inside the .blend file instead of linking to the texture folder",
        default=False,
    )

    def invoke(self, context, _event):
        self.scale = import_scale()
        return context.window_manager.invoke_props_dialog(self, width=440)

    def draw(self, context) -> None:
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        prefs = preferences()
        if prefs and not prefs.game_dir:
            box = layout.box()
            box.label(text="Choose the folder where the game is installed", icon="INFO")
            box.prop(prefs, "game_dir")
        layout.prop(self, "name")
        self.draw_options(context, layout)

    def draw_options(self, _context, layout) -> None:
        layout.prop(self, "scale")
        self.draw_surface_options(layout)

    def draw_surface_options(self, layout) -> None:
        column = layout.column(heading="Surfaces")
        column.prop(self, "detail")
        column.prop(self, "tool_surfaces")
        column.prop(self, "pack")

    def execute(self, context):
        if not self.properties.is_property_set("scale"):  # called from a script
            self.scale = import_scale()
        if not self.name.strip():
            self.report({"ERROR"}, f"Choose a {self.noun} to import")
            return {"CANCELLED"}
        manager = context.window_manager
        manager.progress_begin(0, 100)
        if context.window:
            context.window.cursor_set("WAIT")
        try:
            game = open_game()
            textures = TextureStore(game, cache_directory(), pack=self.pack)
            ctx = ImportContext(
                game,
                MaterialLibrary(
                    game,
                    textures,
                    mega_size=int(getattr(self, "terrain_size", 4096)),
                    detail=self.detail,
                ),
                scale=self.scale,
                tool_surfaces=self.tool_surfaces,
            )
            with ImportTransaction():
                message = self.run(
                    context, ctx, lambda fraction: manager.progress_update(int(fraction * 100))
                )
        except _GAME_ERRORS as exc:
            self.report({"ERROR"}, _explain(exc))
            return {"CANCELLED"}
        finally:
            manager.progress_end()
            if context.window:
                context.window.cursor_set("DEFAULT")
        self.report_problems(ctx)
        self.report({"INFO"}, message)
        return {"FINISHED"}

    def run(self, context, ctx: ImportContext, on_progress) -> str:
        """Import and return a one-line summary."""
        raise NotImplementedError

    def report_problems(self, ctx: ImportContext) -> None:
        problems = list(ctx.warnings)
        problems += [f"Undefined material {name}" for name in sorted(ctx.materials.undefined)]
        problems += [f"Missing texture {name}" for name in sorted(ctx.materials.textures.missing)]
        for problem in problems[:_SHOWN_WARNINGS]:
            self.report({"WARNING"}, problem)
        if len(problems) > _SHOWN_WARNINGS:
            print("Enemy Territory: QUAKE Wars import:", *problems, sep="\n  ")
            hidden = len(problems) - _SHOWN_WARNINGS
            self.report({"WARNING"}, f"{hidden} more problems are listed in the system console")


def _explain(exc: Exception) -> str:
    if isinstance(exc, FileNotFoundError):
        return f"The game does not contain {exc.args[-1] if exc.args else 'this file'}"
    return str(exc) or type(exc).__name__


def _select(context, objects: list[bpy.types.Object]) -> None:
    for obj in context.selected_objects:
        obj.select_set(False)
    for obj in objects:
        if obj.visible_get():
            obj.select_set(True)
    context.view_layer.objects.active = objects[0]


def _play(context, action: bpy.types.Action) -> None:
    """Match the scene's frame range and speed to an animation."""
    scene = context.scene
    scene.frame_start, scene.frame_end = (round(v) for v in action.frame_range)
    scene.render.fps = max(1, round(action["etqw_frame_rate"]))
    scene.render.fps_base = 1.0
    scene.frame_set(scene.frame_start)


class IMPORT_SCENE_OT_etqw_map(_GameImport, bpy.types.Operator):
    """Import a map with its terrain, props, plants, lights and sky"""

    bl_idname = "import_scene.etqw_map"
    bl_label = "Import Quake Wars Map"
    bl_options = {"UNDO"}
    noun = "map"

    name: StringProperty(
        name="Map",
        description="Map to import",
        search=_search(lambda game: game.maps),
    )
    terrain_size: EnumProperty(
        name="Terrain Texture",
        description="Resolution of the texture that covers the whole landscape",
        items=[
            ("2048", "2048", "Fast preview, 16 MB of video memory"),
            ("4096", "4096", "64 MB of video memory"),
            ("8192", "8192", "256 MB of video memory"),
            ("16384", "16384", "1 GB of video memory. Takes about a minute the first time"),
        ],
        default="4096",
    )
    props: BoolProperty(
        name="Props and Plants", description="Import entity models, trees and shrubs", default=True
    )
    scatter: BoolProperty(
        name="Grass and Rocks",
        description="Import the small scattered models as Geometry Nodes instances",
        default=True,
    )
    scatter_density: FloatProperty(
        name="Density",
        description="Share of the grass and rocks to import",
        default=1.0,
        min=0.0,
        max=1.0,
        subtype="FACTOR",
    )
    lights: BoolProperty(name="Lights", description="Import interior lights", default=True)
    sky: BoolProperty(
        name="Sky and Sun",
        description="Use the map's sky as the scene's world and add its sun",
        default=True,
    )
    markers: BoolProperty(
        name="Gameplay Markers",
        description=(
            "Add an empty for every spawn point, objective and sound, and an outline for every "
            "trigger and other invisible volume"
        ),
        default=False,
    )
    setup_scene: BoolProperty(
        name="Set Up Scene",
        description=(
            "Use the Standard view transform so that colors match the game, give Eevee more "
            "shadow memory and extend the viewport's view distance"
        ),
        default=True,
    )

    def draw_options(self, _context, layout) -> None:
        layout.prop(self, "scale")
        layout.prop(self, "terrain_size")
        column = layout.column(heading="Include")
        column.prop(self, "props")
        column.prop(self, "scatter")
        row = column.row()
        row.enabled = self.scatter
        row.prop(self, "scatter_density", slider=True)
        column.prop(self, "lights")
        column.prop(self, "sky")
        column.prop(self, "markers")
        self.draw_surface_options(layout)
        layout.column(heading="Scene").prop(self, "setup_scene")

    def run(self, context, ctx: ImportContext, on_progress) -> str:
        options = MapOptions(
            props=self.props,
            scatter=self.scatter and self.scatter_density > 0,
            scatter_density=self.scatter_density,
            lights=self.lights,
            sky=self.sky,
            markers=self.markers,
        )
        name = _exact_name(ctx.game.maps, self.name)
        importer = MapImporter(context, ctx, options, on_progress)
        importer.run(name)
        report = importer.report
        ctx.warnings += [f"Missing model {model}" for model in sorted(report.missing_models)]
        if self.setup_scene:
            _set_up_scene(context, self.scale)
        return (
            f"Imported {name}: {report.objects} objects, {report.scattered} scattered models, "
            f"{report.lights} lights"
        )


def _set_up_scene(context, scale: float) -> None:
    scene = context.scene
    scene.view_settings.view_transform = "Standard"
    scene.eevee.shadow_pool_size = "1024"
    distance = _VIEW_DISTANCE * scale
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                space = area.spaces.active
                space.clip_end = max(space.clip_end, distance)
                # A tiny near distance makes far surfaces flicker.
                space.clip_start = max(space.clip_start, distance / 60000)


class IMPORT_SCENE_OT_etqw_static(_GameImport, bpy.types.Operator):
    """Import a prop, building part or other model without a skeleton"""

    bl_idname = "import_scene.etqw_static"
    bl_label = "Import Quake Wars Static Model"
    bl_options = {"REGISTER", "UNDO"}
    noun = "model"

    name: StringProperty(
        name="Model",
        description="Model to import",
        search=_search(lambda game: game.static_models),
    )
    skin: StringProperty(
        name="Skin",
        description="Skin that replaces the model's materials",
        search=_search(lambda game: game.skins),
    )

    def draw_options(self, context, layout) -> None:
        layout.prop(self, "skin")
        super().draw_options(context, layout)

    def run(self, context, ctx: ImportContext, _on_progress) -> str:
        obj = import_static(ctx, self.name, context.collection, _skin(ctx.game, self.skin))
        _select(context, [obj])
        return f"Imported {obj.name}: {len(obj.data.polygons)} triangles"


class IMPORT_SCENE_OT_etqw_skinned(_GameImport, bpy.types.Operator):
    """Import a character, vehicle, weapon or other model with its skeleton and animations"""

    bl_idname = "import_scene.etqw_skinned"
    bl_label = "Import Quake Wars Animated Model"
    bl_options = {"REGISTER", "UNDO"}
    noun = "model"

    name: StringProperty(
        name="Model",
        description="Model to import",
        search=_search(lambda game: game.skinned_models),
    )
    climate: EnumProperty(
        name="Climate",
        description="Vehicles, soldiers and turrets are painted to suit the map they appear on",
        items=[
            ("temperate", "Temperate", "Paint used on most maps"),
            ("arctic", "Arctic", "Winter paint, where the game has one"),
        ],
    )
    skin: StringProperty(
        name="Skin",
        description="Skin to use instead of the climate's",
        search=_search(lambda game: game.skins),
    )
    animations: EnumProperty(
        name="Animations",
        items=[
            ("NONE", "None", "Import the model in its bind pose"),
            ("MATCHING", "Matching", "Import animations whose name contains the filter"),
            ("ALL", "All", "Import every animation. A soldier has up to 1,800, about 1 GB"),
        ],
    )
    animation_filter: StringProperty(
        name="Name Contains",
        description="Words that an animation's name must contain",
        default="idle",
    )
    all_lods: BoolProperty(
        name="All Detail Levels",
        description="Also import the simplified meshes for distant viewing, hidden",
        default=False,
    )

    def draw_options(self, context, layout) -> None:
        layout.prop(self, "climate")
        layout.prop(self, "skin")
        layout.prop(self, "animations")
        if self.animations == "MATCHING":
            layout.prop(self, "animation_filter")
        super().draw_options(context, layout)
        layout.column(heading="Mesh").prop(self, "all_lods")

    def run(self, context, ctx: ImportContext, on_progress) -> str:
        decls = ctx.game.decls
        skin = _skin(ctx.game, self.skin) or ClimateSkins(decls, self.climate).by_model(self.name)
        if skin is None:
            decl = load_model_decl(decls, self.name)
            skin = load_skin(decls, decl.skin) if decl else None
        words = self.animation_filter.lower().split()

        def wanted(animation: str) -> bool:
            if self.animations == "MATCHING":
                return all(word in animation.lower() for word in words)
            return self.animations == "ALL"

        armature, actions = import_skinned(
            context,
            ctx,
            self.name,
            context.collection,
            skin=skin,
            animations=wanted,
            all_lods=self.all_lods,
            on_progress=on_progress,
        )
        if actions:
            _play(context, actions[0])
        elif self.animations == "MATCHING":
            ctx.warnings.append(f"No animation matches “{self.animation_filter}”")
        _select(context, [armature])
        bones = len(armature.data.bones)
        events = sum(len(action.pose_markers) for action in actions)
        return (
            f"Imported {armature.name}: {bones} bones, {len(actions)} animations, {events} events"
        )


class IMPORT_SCENE_OT_etqw_animation(_GameImport, bpy.types.Operator):
    """Add a game animation to the selected armature"""

    bl_idname = "import_scene.etqw_animation"
    bl_label = "Import Quake Wars Animation"
    bl_options = {"REGISTER", "UNDO"}
    noun = "animation"

    def _suggest(self, context, text: str) -> list[str]:
        """Animations of the selected model first, then everything else."""
        everything = names_for_search(lambda game: game.animations, text)
        try:
            own = animations_for(open_game(), context.object)
        except GameDataError:
            return everything
        words = text.lower().split()
        first = [name for name in own if all(word in name.lower() for word in words)]
        known = set(first)
        return first + [name for name in everything if name not in known]

    name: StringProperty(
        name="Animation",
        description="Animation file to import. The selected model's own animations come first",
        search=_suggest,
        search_options=set(),
    )
    play: BoolProperty(
        name="Set Frame Range",
        description="Match the scene's frame range and frame rate to the animation",
        default=True,
    )

    @classmethod
    def poll(cls, context) -> bool:
        if model_name_of(context.object):
            return True
        cls.poll_message_set("Select an armature imported by this add-on")
        return False

    def draw_options(self, _context, layout) -> None:
        layout.prop(self, "play")

    def run(self, context, ctx: ImportContext, _on_progress) -> str:
        action = import_animation(ctx, self.name, context.object)
        if self.play:
            _play(context, action)
        return (
            f"Imported {action.name}: {round(action.frame_range[1])} frames, "
            f"{len(action.pose_markers)} events"
        )


class IMPORT_SCENE_OT_etqw_material(_GameImport, bpy.types.Operator):
    """Import a single material with its textures"""

    bl_idname = "import_scene.etqw_material"
    bl_label = "Import Quake Wars Material"
    bl_options = {"REGISTER", "UNDO"}
    noun = "material"

    name: StringProperty(
        name="Material",
        description="Material to import",
        search=_search(lambda game: game.materials),
    )
    assign: BoolProperty(
        name="Assign to Active Object",
        description="Put the material in the active object's current material slot",
        default=True,
    )

    def draw_options(self, _context, layout) -> None:
        layout.prop(self, "assign")
        column = layout.column(heading="Surfaces")
        column.prop(self, "detail")
        column.prop(self, "pack")

    def run(self, context, ctx: ImportContext, _on_progress) -> str:
        if ctx.game.material(self.name) is None:
            raise ValueError(f"The game does not define a material named {self.name}")
        material = ctx.materials.get(self.name)
        material.use_fake_user = True
        obj = context.object
        if self.assign and obj is not None and obj.type == "MESH":
            obj.active_material = material
            return f"Assigned {material.name} to {obj.name}"
        return f"Imported {material.name}"


def _skin(game: Game, name: str) -> Skin | None:
    if not name.strip():
        return None
    skin = load_skin(game.decls, name)
    if skin is None:
        raise ValueError(f"The game does not define a skin named {name}")
    return skin


def _exact_name(names: list[str], typed: str) -> str:
    """Accept any letter case, a path or an extension."""
    wanted = short_name(typed.strip()).lower()
    for name in names:
        if name.lower() == wanted:
            return name
    raise ValueError(f"The game does not contain a map named {typed}")


CLASSES = (
    IMPORT_SCENE_OT_etqw_map,
    IMPORT_SCENE_OT_etqw_static,
    IMPORT_SCENE_OT_etqw_skinned,
    IMPORT_SCENE_OT_etqw_animation,
    IMPORT_SCENE_OT_etqw_material,
)
