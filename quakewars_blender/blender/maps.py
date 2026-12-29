"""Assembles a whole map: world, terrain, props, scatter, lights and sky."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import bpy
import numpy as np
from mathutils import Matrix, Vector

from ..formats.atmosphere import load_atmosphere
from ..formats.clustb import parse_clustb
from ..formats.cmb import CollisionModel, parse_cmb
from ..formats.entities import Entity, Matrix3, angles_to_axis, parse_entities, parse_floats
from ..formats.geometry import StaticModel, Surface
from ..formats.modeldecl import ClimateSkins, ModelDecl, Skin, load_model_decl, load_skin
from ..formats.procb import ProcMap, parse_procb
from ..formats.skeleton import pose_surfaces
from .lights import build_light
from .meshes import build_outline
from .scatter import import_scatter
from .scene import ImportContext, short_name
from .sky import build_sun, build_world

_WORLD_PREFIXES = ("_area", "_lodentity_")
_TERRAIN_PREFIX = "megatextures/"
_VISTA_PREFIX, _WATER_PREFIX = "models/terrain/", "models/water/"
_STATIC_EXTENSIONS = (".lwo", ".ase", ".ma", ".obj")
#: Alternative build stages that share one place; they start out unbuilt.
_BUILDABLE_PREFIXES = ("constructible", "gameplay_valley_bridge")
#: Alternatives and sources that would clutter or overlap the visible map.
_HIDDEN_COLLECTIONS = ("Scatter Sources", "Buildable", "Overlapping Vista")
_SPAWNER_CLASS = "misc_instance_spawner"
_MAX_PROPERTY_NAME = 63


@dataclass
class MapOptions:
    props: bool = True
    scatter: bool = True
    scatter_density: float = 1.0
    lights: bool = True
    sky: bool = True
    markers: bool = False


@dataclass
class MapReport:
    objects: int = 0
    scattered: int = 0
    lights: int = 0
    missing_models: set[str] = field(default_factory=set)


class MapImporter:
    def __init__(
        self,
        context: bpy.types.Context,
        ctx: ImportContext,
        options: MapOptions,
        on_progress: Callable[[float], None] = lambda _fraction: None,
    ) -> None:
        self.context = context
        self.ctx = ctx
        self.options = options
        self.on_progress = on_progress
        self.report = MapReport()
        #: Terrain material -> center of the playable ground that uses it.
        self._grounds: dict[str, Vector] = {}
        self._meshes: dict[tuple[str, str, str, int], bpy.types.Mesh | None] = {}
        #: Models from files of their own that turned out to show nothing.
        self._invisible: set[str] = set()
        self._collections: dict[str, bpy.types.Collection] = {}

    def run(self, name: str) -> bpy.types.Collection:
        fs, decls = self.ctx.game.fs, self.ctx.game.decls
        proc = parse_procb(fs.read(f"maps/{name}.procb"), name)
        self.on_progress(0.05)
        entity_file = f"maps/{name}.entities"
        entities: list[Entity] = []
        if entity_file in fs:
            entities = parse_entities(fs.read(entity_file).decode("latin-1"), decls)
        else:
            self.ctx.warnings.append(f"{name} has no entity file")
        self.submodels = {m.name.lower(): m for m in proc.models}
        self.root = bpy.data.collections.new(name)
        self.root["etqw_map"] = name
        self.context.scene.collection.children.link(self.root)
        self.on_progress(0.1)

        self.world(proc)
        self.on_progress(0.4)
        if self.options.props:
            self.props(name, entities)
        self.on_progress(0.75)
        if self.options.scatter:
            self.scatter(name)
        self.on_progress(0.9)
        if self.options.lights:
            self.lights(entities)
        if self.options.sky:
            self.sky(entities)
        if self.options.markers:
            self.markers(name, entities)
        self.hide_collections()
        return self.root

    def collection(self, label: str) -> bpy.types.Collection:
        if label not in self._collections:
            collection = bpy.data.collections.new(f"{self.root.name} {label}")
            self.root.children.link(collection)
            self._collections[label] = collection
        return self._collections[label]

    # -------------------------------------------------------------- world

    def world(self, proc: ProcMap) -> None:
        models = [m for m in proc.models if m.name.startswith(_WORLD_PREFIXES)]
        for model in models:
            surfaces = self.ctx.visible(model.surfaces)
            terrain = [s for s in surfaces if s.material.lower().startswith(_TERRAIN_PREFIX)]
            rest = [s for s in surfaces if not s.material.lower().startswith(_TERRAIN_PREFIX)]
            label = model.name.strip("_")
            for surface in terrain:
                self._grounds.setdefault(
                    surface.material.lower(), _center(terrain) * self.ctx.scale
                )
            self._world_object(f"terrain_{label}", terrain, "Terrain")
            self._world_object(label, rest, "World")

    def _world_object(self, name: str, surfaces: list[Surface], label: str) -> None:
        if surfaces:
            mesh = self.ctx.mesh(name, surfaces)
            self.collection(label).objects.link(bpy.data.objects.new(name, mesh))
            self.report.objects += 1

    # -------------------------------------------------------------- props

    def props(self, name: str, entities: list[Entity]) -> None:
        self.climate = ClimateSkins(self.ctx.game.decls, name)
        for index, entity in enumerate(entities):
            if index % 64 == 0:
                self.on_progress(0.4 + 0.35 * index / len(entities))
            if entity.classname == _SPAWNER_CLASS:
                self._spawner(entity)
                continue
            model = entity.args.get("model", "")
            # The map compiler already merged static models into the world.
            if not model or entity.spawnclass == "sdModelStatic":
                continue
            mesh = self._mesh(entity, model)
            if mesh is None:
                continue
            obj = self._place(
                entity.name or short_name(model),
                mesh,
                entity.vector("origin"),
                entity.axis(),
                self._label(entity, model, mesh),
            )
            hidden = bool(entity.number("hide"))
            obj.hide_viewport = obj.hide_render = hidden
            _describe(obj, entity)

    def _label(self, entity: Entity, model: str, mesh: bpy.types.Mesh) -> str:
        """The collection an entity belongs in."""
        if entity.classname.startswith(_BUILDABLE_PREFIXES):
            return "Buildable"
        if model.lower().startswith(_WATER_PREFIX):
            return "Water"
        if not model.lower().startswith(_VISTA_PREFIX):
            return "Props"
        # A map with two separate grounds has scenery around each of them. The game shows
        # only the scenery of the side the player is on, so the two sets overlap.
        material = str(mesh.materials[0].name).lower().removesuffix("_noshadows")
        if len(self._grounds) > 1 and material in self._grounds:
            corners = [Vector(corner) for corner in _bounds(mesh)]
            middle = sum(corners, Vector()) / 2 + Vector(entity.vector("origin")) * self.ctx.scale
            nearest = min(
                self._grounds, key=lambda name: (self._grounds[name] - middle).xy.length
            )
            if nearest != material:
                return "Overlapping Vista"
        return "Vista"

    def _spawner(self, entity: Entity) -> None:
        """One entity that places a model many times through numbered keys."""
        model = entity.args.get("model_instance", "")
        mesh = self._mesh(entity, model) if model else None
        if mesh is None:
            return
        index = 0
        while (origin := parse_floats(entity.args.get(f"{index} origin", ""), 3)) is not None:
            rotation = parse_floats(entity.args.get(f"{index} rotation", ""), 9)
            axis: Matrix3 = angles_to_axis(0.0, 0.0, 0.0)
            if rotation:
                axis = (rotation[0:3], rotation[3:6], rotation[6:9])  # type: ignore
            self._place(f"{short_name(model)}.{index:03d}", mesh, origin, axis, "Vegetation")
            index += 1

    def _place(
        self, name: str, mesh: bpy.types.Mesh, origin: tuple, axis: Matrix3, label: str
    ) -> bpy.types.Object:
        obj = bpy.data.objects.new(name, mesh)
        obj.matrix_world = entity_matrix(origin, axis, self.ctx.scale)
        self.collection(label).objects.link(obj)
        self.report.objects += 1
        return obj

    def _mesh(self, entity: Entity, model: str) -> bpy.types.Mesh | None:
        """The shared mesh for a model reference; None when nothing is drawn."""
        skin = self._skin(entity)
        anim, frame = entity.args.get("anim", ""), int(entity.number("frame"))
        key = (model.lower(), skin.name if skin else "", anim, frame)
        if key not in self._meshes:
            self._meshes[key] = self._build(model, skin, anim, frame)
        return self._meshes[key]

    def _skin(self, entity: Entity) -> Skin | None:
        key = entity.args.get("climate_skin_key", "")
        return load_skin(self.ctx.game.decls, entity.args.get("skin", "")) or (
            self.climate.by_key(key) if key else None
        )

    def _build(
        self, model: str, skin: Skin | None, anim: str, frame: int
    ) -> bpy.types.Mesh | None:
        submodel: StaticModel | None = self.submodels.get(model.lower())
        if submodel is None:
            try:
                if model.lower().endswith(_STATIC_EXTENSIONS):
                    submodel = self.ctx.game.read_static(model)
                else:
                    submodel = self._posed(model, anim, frame)
            except FileNotFoundError:
                submodel = None
            except ValueError as exc:
                self.ctx.warnings.append(f"{model}: {exc}")
        if submodel is None:
            self.report.missing_models.add(model)
            return None
        surfaces = self.ctx.visible(submodel.surfaces, skin)
        if not surfaces:
            self._invisible.add(model.lower())
            return None
        return self.ctx.mesh(short_name(model), surfaces, skin)

    def _posed(self, name: str, anim: str, frame: int) -> StaticModel | None:
        """A skinned model frozen in the pose the map gives it."""
        game = self.ctx.game
        decl = load_model_decl(game.decls, name)
        if decl is None:
            if not name.lower().endswith(".md5mesh"):
                return None
            decl = ModelDecl(name, mesh=name)
        model = game.read_skinned(decl.mesh)
        files = next(
            (decl.anims[a].files for a in (anim, "idle", "base", "initial") if a in decl.anims),
            None,
        )
        animation = game.read_animation(files[0]) if files else None
        surfaces = pose_surfaces(model, model.lods[0], animation, max(frame - 1, 0))
        for surface in surfaces:
            surface.positions = surface.positions + decl.offset
        return StaticModel(name, surfaces)

    # -------------------------------------------------------------- the rest

    def scatter(self, name: str) -> None:
        path = f"stuff/{name}/stuff.clustb"
        if path in self.ctx.game.fs:
            surfaces = parse_clustb(self.ctx.game.fs.read(path), path)
            self.report.scattered = import_scatter(
                self.ctx,
                surfaces,
                self.collection("Scatter"),
                self.collection("Scatter Sources"),
                self.options.scatter_density,
            )

    def lights(self, entities: list[Entity]) -> None:
        for entity in entities:
            obj = build_light(self.ctx, entity)
            if obj is not None:
                self.collection("Lights").objects.link(obj)
                self.report.lights += 1

    def sky(self, entities: list[Entity]) -> None:
        """The first atmosphere is shown; others are kept for the user to switch to."""
        names = [e.args["atmospheredecl"] for e in entities if e.args.get("atmospheredecl")]
        shown = False
        for name in dict.fromkeys(names):
            atmosphere = load_atmosphere(self.ctx.game.decls, name)
            if atmosphere is None:
                continue
            world = build_world(self.ctx, atmosphere)
            world.use_fake_user = True
            sun = build_sun(atmosphere)
            if sun is not None:
                self.collection("Lights").objects.link(sun)
                sun.hide_viewport = sun.hide_render = shown
            if not shown:
                self.context.scene.world = world
                shown = True

    def markers(self, name: str, entities: list[Entity]) -> None:
        """Entities without a visible model: spawns, objectives, sounds and triggers."""
        volumes = self._volumes(name)
        for entity in entities:
            if entity.classname in ("worldspawn", _SPAWNER_CLASS) or "origin" not in entity.args:
                continue
            model = entity.args.get("model", "").lower()
            if entity.classname.startswith("light") or (model and self._is_drawn(model)):
                continue
            label = entity.name or entity.classname
            shape = volumes.get(entity.args.get("cm_model", model).lower()) if model else None
            if shape is not None:
                mesh = build_outline(label, shape.vertices, shape.edges, self.ctx.scale)
                marker = bpy.data.objects.new(label, mesh)
            else:
                marker = bpy.data.objects.new(label, None)
                marker.empty_display_type = "ARROWS"
                marker.empty_display_size = 16 * self.ctx.scale
            marker.matrix_world = entity_matrix(
                entity.vector("origin"), entity.axis(), self.ctx.scale
            )
            _describe(marker, entity)
            self.collection("Markers").objects.link(marker)

    def _is_drawn(self, model: str) -> bool:
        """Whether a model shows anything. Triggers name one that has no surfaces."""
        submodel = self.submodels.get(model)
        if submodel is None:
            return model not in self._invisible
        return bool(self.ctx.visible(submodel.surfaces))

    def _volumes(self, name: str) -> dict[str, CollisionModel]:
        path = f"maps/{name}.cmb"
        if path not in self.ctx.game.fs:
            return {}
        try:
            return parse_cmb(self.ctx.game.fs.read(path), path)
        except ValueError as exc:
            self.ctx.warnings.append(str(exc))
            return {}

    def hide_collections(self) -> None:
        layer = _find_layer(self.context.view_layer.layer_collection, self.root)
        for child in layer.children if layer else ():
            for label in _HIDDEN_COLLECTIONS:
                if child.collection == self._collections.get(label):
                    child.exclude = True


def entity_matrix(origin: tuple, axis: Matrix3, scale: float) -> Matrix:
    matrix = Matrix(axis).transposed().to_4x4()
    matrix.translation = Vector(origin) * scale
    return matrix


def _center(surfaces: list[Surface]) -> Vector:
    points = np.concatenate([surface.positions for surface in surfaces])
    return Vector((points.min(axis=0) + points.max(axis=0)) / 2)


def _bounds(mesh: bpy.types.Mesh) -> tuple[np.ndarray, np.ndarray]:
    points = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", points)
    points = points.reshape(-1, 3)
    return points.min(axis=0), points.max(axis=0)


def _describe(obj: bpy.types.Object, entity: Entity) -> None:
    obj["classname"] = entity.classname
    obj["entity"] = {
        k: v for k, v in entity.spawn_args.items() if len(k.encode()) <= _MAX_PROPERTY_NAME
    }


def _find_layer(
    layer: bpy.types.LayerCollection, collection: bpy.types.Collection
) -> bpy.types.LayerCollection | None:
    if layer.collection == collection:
        return layer
    for child in layer.children:
        found = _find_layer(child, collection)
        if found:
            return found
    return None
