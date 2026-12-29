"""Shader node helpers and the node groups shared by imported materials."""

from __future__ import annotations

from typing import Any

import bpy

_GROUP_VERSION = 1
_COLUMN_WIDTH, _ROW_HEIGHT = 300, 300


class NodeBuilder:
    """Adds nodes in a readable column layout and wires values or sockets."""

    def __init__(self, tree: bpy.types.NodeTree) -> None:
        self.tree = tree
        self._rows: dict[int, int] = {}

    def add(self, kind: str, column: int, **properties: Any) -> bpy.types.Node:
        node = self.tree.nodes.new(kind)
        row = self._rows.get(column, 0)
        self._rows[column] = row + 1
        node.location = (column * _COLUMN_WIDTH, -row * _ROW_HEIGHT)
        for name, value in properties.items():
            setattr(node, name, value)
        return node

    def feed(self, socket: bpy.types.NodeSocket, value: Any) -> None:
        """Connect a socket, or set a constant that fits the input."""
        if isinstance(value, bpy.types.NodeSocket):
            self.tree.links.new(value, socket)
            return
        size = {"RGBA": 4, "VECTOR": 3}.get(socket.type, 1)
        if size == 1:
            # A color constant feeding a plain value counts by its brightness.
            scalar = max(value[:3]) if isinstance(value, (tuple, list)) else value
            socket.default_value = scalar  # type: ignore[attr-defined]
        else:
            color = value if isinstance(value, (tuple, list)) else (value,) * 3
            socket.default_value = (*color, 1.0)[:size]  # type: ignore[attr-defined]

    def math(self, operation: str, column: int, *values: Any, clamp: bool = False):
        node = self.add("ShaderNodeMath", column, operation=operation, use_clamp=clamp)
        for socket, value in zip(node.inputs, values):
            self.feed(socket, value)
        return node.outputs[0]

    def mix_color(self, blend: str, column: int, factor: Any, a: Any, b: Any):
        node = self.add("ShaderNodeMix", column, data_type="RGBA", blend_type=blend)
        self.feed(node.inputs[0], factor)
        self.feed(node.inputs[6], a)
        self.feed(node.inputs[7], b)
        return node.outputs[2]

    def group(self, tree: bpy.types.NodeTree, column: int, **values: Any) -> bpy.types.Node:
        node = self.add("ShaderNodeGroup", column, node_tree=tree)
        for name, value in values.items():
            self.feed(node.inputs[name.replace("_", " ")], value)
        return node


def _group(name: str, inputs: list[tuple[str, str, Any]], output: tuple[str, str]):
    """An existing group of this name, or a new one and its interface nodes."""
    full = f"ETQW {name}"
    tree = bpy.data.node_groups.get(full)
    if tree is not None and tree.get("etqw_version") == _GROUP_VERSION:
        return tree, None, None, None
    tree = bpy.data.node_groups.new(full, "ShaderNodeTree")
    tree["etqw_version"] = _GROUP_VERSION
    for label, kind, default in inputs:
        socket = tree.interface.new_socket(label, in_out="INPUT", socket_type=kind)
        socket.default_value = default
    tree.interface.new_socket(output[0], in_out="OUTPUT", socket_type=output[1])
    build = NodeBuilder(tree)
    return tree, build, build.add("NodeGroupInput", 0), build


def normal_group() -> bpy.types.NodeTree:
    """Game normal maps to a shading normal.

    The baked maps keep X in green and a downward Y in red. A detail map is
    added to X and Y the way the engine does it.
    """
    flat = (0.5, 0.5, 1.0, 1.0)
    tree, build, source, _ = _group(
        "Normal Map",
        [
            ("Normal", "NodeSocketColor", flat),
            ("Detail", "NodeSocketColor", flat),
            ("Detail Weight", "NodeSocketFloat", 1.0),
            ("Strength", "NodeSocketFloat", 1.0),
        ],
        ("Normal", "NodeSocketVector"),
    )
    if build is None:
        return tree
    base = build.add("ShaderNodeSeparateColor", 1)
    detail = build.add("ShaderNodeSeparateColor", 1)
    build.feed(base.inputs[0], source.outputs["Normal"])
    build.feed(detail.inputs[0], source.outputs["Detail"])

    def axis(channel: str, flip: bool):
        offset = build.math("SUBTRACT", 2, detail.outputs[channel], 0.5)
        weighted = build.math("MULTIPLY", 3, offset, source.outputs["Detail Weight"])
        value = build.math("ADD", 4, base.outputs[channel], weighted, clamp=True)
        return build.math("SUBTRACT", 5, 1.0, value) if flip else value

    combined = build.add("ShaderNodeCombineColor", 6)
    build.feed(combined.inputs[0], axis("Green", False))
    build.feed(combined.inputs[1], axis("Red", True))
    build.feed(combined.inputs[2], base.outputs["Blue"])
    normal = build.add("ShaderNodeNormalMap", 7)
    build.feed(normal.inputs["Color"], combined.outputs[0])
    build.feed(normal.inputs["Strength"], source.outputs["Strength"])
    sink = build.add("NodeGroupOutput", 8)
    build.feed(sink.inputs[0], normal.outputs[0])
    return tree


def detail_group() -> bpy.types.NodeTree:
    """``base + weight * (detail - 0.5)``, computed on display values as in the game."""
    tree, build, source, _ = _group(
        "Detail",
        [
            ("Color", "NodeSocketColor", (0.5, 0.5, 0.5, 1.0)),
            ("Detail", "NodeSocketColor", (0.5, 0.5, 0.5, 1.0)),
            ("Weight", "NodeSocketFloat", 1.0),
        ],
        ("Color", "NodeSocketColor"),
    )
    if build is None:
        return tree
    encoded = build.add("ShaderNodeGamma", 1)
    build.feed(encoded.inputs["Color"], source.outputs["Color"])
    build.feed(encoded.inputs["Gamma"], 1 / 2.2)
    centered = build.mix_color("SUBTRACT", 1, 1.0, source.outputs["Detail"], (0.5, 0.5, 0.5))
    added = build.mix_color("ADD", 2, source.outputs["Weight"], encoded.outputs[0], centered)
    added.node.clamp_result = True
    decoded = build.add("ShaderNodeGamma", 3)
    build.feed(decoded.inputs["Color"], added)
    build.feed(decoded.inputs["Gamma"], 2.2)
    sink = build.add("NodeGroupOutput", 4)
    build.feed(sink.inputs[0], decoded.outputs[0])
    return tree
