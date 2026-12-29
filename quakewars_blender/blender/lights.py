"""Map lights as Blender lights.

The game's lights are boxes with a falloff texture and no physical units. Energies
are chosen so that a white surface at half the radius is lit about as brightly as
the light's color says.
"""

from __future__ import annotations

import math

import bpy
import numpy as np
from mathutils import Matrix, Vector

from ..formats.entities import Entity, parse_floats
from .materials import linear_color
from .scene import ImportContext

_POINT_POWER = 20.0  # watts per square unit of radius
_MAX_RADIUS = 8192.0  # larger ones are map-wide fog and fill volumes
_UNLIT_FLAGS = {"foglight", "blendlight", "ambientlight"}
_LIGHT_CLASSES = {"light", "light_interior"}


def build_light(ctx: ImportContext, entity: Entity) -> bpy.types.Object | None:
    """The light for an entity, or None if it does not light surfaces directly."""
    if entity.classname not in _LIGHT_CLASSES:
        return None
    texture = entity.args.get("texture", "")
    shader = ctx.game.material(texture) if texture else None
    if texture.startswith("fogs/") or (shader is not None and shader.flags & _UNLIT_FLAGS):
        return None
    origin = np.array(entity.vector("light_origin", entity.vector("origin")))
    rotation = parse_floats(entity.args.get("light_rotation", ""), 9)
    axis = np.array(rotation).reshape(3, 3) if rotation else np.array(entity.axis())
    color = np.array(entity.vector("_color", (1.0, 1.0, 1.0)))
    color = np.clip(color, 0.0, None) * max(entity.number("_overbright", 1.0), 0.0)
    if color.max() <= 0:
        return None

    target = entity.vector("light_target", (0.0, 0.0, 0.0))
    center = np.array(entity.vector("light_center")) @ axis
    if any(target):
        light, matrix = _spot(ctx, entity, np.array(target) @ axis)
        position = origin
    else:
        single = entity.number("light_radius", 300.0)
        radius = np.array(entity.vector("light_radius", (single,) * 3))
        if radius.max() > _MAX_RADIUS:
            return None
        if entity.number("parallel") and np.linalg.norm(center) > 0:
            light, matrix = _area(ctx, radius, center)
            position = origin + center / np.linalg.norm(center) * radius.max()
        else:
            light = bpy.data.lights.new(entity.name or "light", "POINT")
            matrix = Matrix.Identity(3)
            reach = float(np.prod(radius) ** (1 / 3)) * ctx.scale
            light.energy = _POINT_POWER * reach * reach
            light.shadow_soft_size = max(0.02, reach * 0.02)
            light.use_custom_distance = True
            light.cutoff_distance = float(np.linalg.norm(radius)) * ctx.scale
            position = origin + center
    light.name = entity.name or "light"
    peak = float(color.max())
    light.color = linear_color(color / peak)
    light.energy *= linear_color((peak, peak, peak))[0]
    light.use_shadow = not entity.number("noshadows")
    if entity.number("nospecular"):
        light.specular_factor = 0.0
    obj = bpy.data.objects.new(light.name, light)
    obj.matrix_world = Matrix.Translation(Vector(position) * ctx.scale) @ matrix.to_4x4()
    return obj


def _spot(ctx: ImportContext, entity: Entity, target: np.ndarray):
    distance = float(np.linalg.norm(target))
    side = max(
        np.linalg.norm(entity.vector("light_right", (distance * 0.5, 0.0, 0.0))),
        np.linalg.norm(entity.vector("light_up", (distance * 0.5, 0.0, 0.0))),
    )
    light = bpy.data.lights.new(entity.name or "light", "SPOT")
    reach = distance * ctx.scale
    light.energy = _POINT_POWER * reach * reach * 0.5
    light.spot_size = min(2 * math.atan2(float(side), distance), math.radians(170))
    light.spot_blend = 0.5
    light.shadow_soft_size = max(0.02, reach * 0.02)
    return light, Vector(-target).to_track_quat("Z", "Y").to_matrix()


def _area(ctx: ImportContext, radius: np.ndarray, center: np.ndarray):
    """Parallel light fills its box from one side."""
    light = bpy.data.lights.new("light", "AREA")
    light.shape = "RECTANGLE"
    light.size, light.size_y = (float(v) * 2 * ctx.scale for v in radius[:2])
    light.spread = math.radians(20)
    light.energy = light.size * light.size_y
    return light, Vector(center).to_track_quat("Z", "Y").to_matrix()

