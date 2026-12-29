"""World background and sun from a map's atmosphere decl."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import bpy
import numpy as np
from mathutils import Vector

from ..formats.atmosphere import AmbientLight, Atmosphere, load_ambient
from ..formats.material import Stage
from .materials import linear_color
from .nodes import NodeBuilder
from .scene import ImportContext
from .textures import read_pixels, write_atomic, write_png

_BAKE_VERSION = 2  # bump when the baked images change
_PANORAMA_WIDTH = 2048
_AMBIENT_WIDTH = 128
# The engine doubles light intensities and works on display values, so in linear
# light the factor is 2 ** 2.2. A sun of strength pi shows a white surface as white.
_SUN_STRENGTH = math.pi * 2**2.2
_SKY_PROGRAM = "skies/skybox"


def bake_panorama(side: np.ndarray, top: np.ndarray, sun_yaw: float) -> np.ndarray:
    """Equirectangular view of the game's sky box: four half walls and a lid.

    The box turns with the sun so that a painted sun matches the light.
    """
    width, height = _PANORAMA_WIDTH, _PANORAMA_WIDTH // 2
    x, y, z = _panorama_directions(width, height, sun_yaw, horizon=True)
    ax, ay = np.abs(x), np.abs(y)
    wall = np.maximum(ax, ay)

    # Each wall spans a quarter of the strip, which starts at the +Y wall's left edge.
    along = np.where(ax >= ay, y * np.sign(x), -x * np.sign(y)) / np.maximum(wall, 1e-9)
    center = np.where(ax >= ay, np.where(x > 0, 0.375, 0.875), np.where(y > 0, 0.125, 0.625))
    u = center - along * 0.125 + 0.75
    v = 1.0 - z / np.maximum(wall, 1e-9)
    lid_u = 0.5 + 0.5 * x / np.maximum(z, 1e-9)
    lid_v = 0.5 + 0.5 * y / np.maximum(z, 1e-9)
    is_lid = z > wall
    return np.where(
        is_lid[..., None],
        _lookup(top, lid_u, lid_v, wrap=False),
        _lookup(side, u, v, wrap=True),
    ).astype(np.uint8)


def _panorama_directions(
    width: int, height: int, turn: float = 0.0, *, horizon: bool = False
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Unit vectors for the pixels of an equirectangular image, top row first."""
    # Blender's panorama starts at +X and turns clockwise.
    yaw = -(np.arange(width) + 0.5) / width * 2 * math.pi - turn
    pitch = math.pi / 2 - (np.arange(height) + 0.5) / height * math.pi
    if horizon:
        pitch = np.maximum(pitch, 0.0)  # repeat the horizon below it
    flat = np.cos(pitch)[:, None]
    x, y = flat * np.cos(yaw), flat * np.sin(yaw)
    return x, y, np.broadcast_to(np.sin(pitch)[:, None], x.shape)


def bake_ambient(ambient: AmbientLight) -> np.ndarray:
    """Equirectangular view of the light that reaches surfaces in shadow."""
    directions = _panorama_directions(_AMBIENT_WIDTH, _AMBIENT_WIDTH // 2)
    colors = ambient.color(np.stack(directions, axis=-1))
    return (np.clip(colors, 0.0, 1.0) * 255 + 0.5).astype(np.uint8)


def _lookup(image: np.ndarray, u: np.ndarray, v: np.ndarray, *, wrap: bool) -> np.ndarray:
    """Bilinear sample with v pointing down."""
    height, width = image.shape[:2]
    px, py = u * width - 0.5, np.clip(v * height - 0.5, 0, height - 1)
    if not wrap:
        px = np.clip(px, 0, width - 1)
    x0, y0 = np.floor(px).astype(np.int64), np.floor(py).astype(np.int64)
    fx, fy = (px - x0)[..., None], (py - y0)[..., None]
    x1, y1 = x0 + 1, np.minimum(y0 + 1, height - 1)
    x0, x1 = (x0 % width, x1 % width) if wrap else (x0, np.minimum(x1, width - 1))
    source = image.astype(np.float32)
    upper = source[y0, x0] * (1 - fx) + source[y0, x1] * fx
    lower = source[y1, x0] * (1 - fx) + source[y1, x1] * fx
    return upper * (1 - fy) + lower * fy + 0.5


def _sky_stage(ctx: ImportContext, atmosphere: Atmosphere) -> Stage | None:
    for name in reversed(atmosphere.cloud_materials):
        material = ctx.game.material(name)
        for stage in material.stages if material else ():
            if stage.program == _SKY_PROGRAM and {"map", "mask"} <= stage.images.keys():
                return stage
    return None


def build_world(ctx: ImportContext, atmosphere: Atmosphere) -> bpy.types.World:
    """The painted sky for the camera and reflections, the ambient light for the rest."""
    world = bpy.data.worlds.new(f"Sky {atmosphere.name}")
    nodes = NodeBuilder(world.node_tree)
    world.node_tree.nodes.clear()
    background = nodes.add("ShaderNodeBackground", 2)
    output = nodes.add("ShaderNodeOutputWorld", 3)
    nodes.feed(output.inputs[0], background.outputs[0])

    color: Any = linear_color(atmosphere.fog_color)
    stage = _sky_stage(ctx, atmosphere)
    path = _panorama_file(ctx, atmosphere, stage) if stage is not None else None
    if path is not None:
        color = _environment(ctx, nodes, path)
    ambient = load_ambient(ctx.game.decls, atmosphere.ambient)
    if ambient is not None:
        path = ctx.materials.textures.root / "skies" / f"{atmosphere.name}_ambient_{_BAKE_VERSION}.png"
        if not path.is_file():
            write_png(path, bake_ambient(ambient))
        rays = nodes.add("ShaderNodeLightPath", 0)
        color = nodes.mix_color(
            "MIX", 1, rays.outputs["Is Diffuse Ray"], color, _environment(ctx, nodes, path)
        )
    nodes.feed(background.inputs["Color"], color)
    return world


def _environment(ctx: ImportContext, nodes: NodeBuilder, path: Path):
    image = bpy.data.images.load(str(path), check_existing=True)
    if ctx.materials.textures.pack:
        image.pack()
    return nodes.add("ShaderNodeTexEnvironment", 0, image=image).outputs[0]


def _panorama_file(ctx: ImportContext, atmosphere: Atmosphere, stage: Stage) -> Path | None:
    textures = ctx.materials.textures
    target = textures.root / "skies" / f"{atmosphere.name}_{_BAKE_VERSION}.png"
    if target.is_file():
        return target
    pixels = []
    for slot in ("map", "mask"):
        source = ctx.game.images.find(stage.images[slot].program)
        if source is None:
            textures.missing.add(stage.images[slot].program.text)
            return None
        extracted = textures.root / "textures" / source
        write_atomic(extracted, ctx.game.fs.read(source))
        pixels.append(read_pixels(str(extracted)))
    x, y, _z = atmosphere.sun_direction
    write_png(target, bake_panorama(pixels[0], pixels[1], math.atan2(y, x)))
    return target


def build_sun(atmosphere: Atmosphere) -> bpy.types.Object | None:
    color = linear_color(atmosphere.sun_color)
    peak = max(color)
    if peak < 0.001:
        return None
    light = bpy.data.lights.new(f"Sun {atmosphere.name}", "SUN")
    light.color = tuple(c / peak for c in color)
    light.energy = _SUN_STRENGTH * peak
    light.angle = math.radians(1.0)
    obj = bpy.data.objects.new(light.name, light)
    direction = Vector(atmosphere.sun_direction)
    obj.rotation_euler = direction.to_track_quat("Z", "Y").to_euler()
    obj.location = direction.normalized() * 256
    return obj
