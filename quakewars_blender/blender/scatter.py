"""Scattered detail models: up to 140,000 grass tufts and rocks per map.

Each model becomes one point cloud mesh with a Geometry Nodes instancer, which
Blender handles far better than that many objects.
"""

from __future__ import annotations

import bpy
import numpy as np

from ..formats.clustb import StuffSurface
from ..formats.modeldecl import stuff_models
from .materials import TINT_ATTRIBUTE
from .scene import ImportContext, import_static, short_name

_GROUP_NAME = "ETQW Scatter"
_ROTATION_ATTRIBUTE = "rotation"


def import_scatter(
    ctx: ImportContext,
    surfaces: list[StuffSurface],
    collection: bpy.types.Collection,
    sources: bpy.types.Collection,
    density: float,
) -> int:
    """Create the instancers and return how many instances they place."""
    random = np.random.default_rng(0)  # the game also picks variants at random
    batches: dict[str, list[np.ndarray]] = {}
    for surface in surfaces:
        models = stuff_models(ctx.game.decls, surface.stuff_type)
        if not models:
            ctx.warnings.append(f"Unknown scatter type {surface.stuff_type}")
            continue
        instances = surface.instances
        if density < 1.0:
            instances = instances[random.random(len(instances)) < density]
        choice = random.integers(len(models), size=len(instances))
        for index, model in enumerate(models):
            chosen = instances[choice == index]
            if len(chosen):
                batches.setdefault(model, []).append(chosen)

    total = 0
    for model, parts in batches.items():
        try:
            source = import_static(ctx, model, sources)
        except (OSError, ValueError) as exc:
            ctx.warnings.append(f"Scatter model {model}: {exc}")
            continue
        instances = np.concatenate(parts)
        obj = _instancer(f"scatter_{short_name(model)}", instances, source, ctx.scale)
        collection.objects.link(obj)
        total += len(instances)
    return total


def _instancer(
    name: str, instances: np.ndarray, source: bpy.types.Object, scale: float
) -> bpy.types.Object:
    count = len(instances)
    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(count)
    mesh.vertices.foreach_set("co", (instances["origin"] * scale).ravel())
    # Pitch, yaw and roll turn about Y, Z and X.
    euler = np.radians(instances["angles"][:, [2, 0, 1]]).astype(np.float32)
    rotation = mesh.attributes.new(_ROTATION_ATTRIBUTE, "FLOAT_VECTOR", "POINT")
    rotation.data.foreach_set("vector", euler.ravel())
    tint = np.ones((count, 4), dtype=np.float32)
    tint[:, :3] = instances["color"]
    color = mesh.attributes.new(TINT_ATTRIBUTE, "BYTE_COLOR", "POINT")
    color.data.foreach_set("color_srgb", tint.ravel())
    mesh.update()

    obj = bpy.data.objects.new(name, mesh)
    tree = _scatter_group()
    modifier = obj.modifiers.new("Scatter", "NODES")
    modifier.node_group = tree
    socket = next(s for s in tree.interface.items_tree if s.name == "Instance")
    getattr(modifier.properties.inputs, socket.identifier).value = source
    return obj


def _scatter_group() -> bpy.types.NodeTree:
    tree = bpy.data.node_groups.get(_GROUP_NAME)
    if tree is not None:
        return tree
    tree = bpy.data.node_groups.new(_GROUP_NAME, "GeometryNodeTree")
    tree.is_modifier = True
    interface = tree.interface
    interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    interface.new_socket("Instance", in_out="INPUT", socket_type="NodeSocketObject")
    interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    nodes, links = tree.nodes, tree.links
    start = nodes.new("NodeGroupInput")
    info = nodes.new("GeometryNodeObjectInfo")
    info.inputs["As Instance"].default_value = True
    attribute = nodes.new("GeometryNodeInputNamedAttribute")
    attribute.data_type = "FLOAT_VECTOR"
    attribute.inputs["Name"].default_value = _ROTATION_ATTRIBUTE
    place = nodes.new("GeometryNodeInstanceOnPoints")
    end = nodes.new("NodeGroupOutput")
    for column, node in enumerate((start, info, attribute, place, end)):
        node.location = (column * 220, -160 if node in (info, attribute) else 0)
    links.new(start.outputs["Instance"], info.inputs["Object"])
    links.new(start.outputs["Geometry"], place.inputs["Points"])
    links.new(info.outputs["Geometry"], place.inputs["Instance"])
    links.new(attribute.outputs["Attribute"], place.inputs["Rotation"])
    links.new(place.outputs["Instances"], end.inputs[0])
    return tree
