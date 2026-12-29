"""Builds Blender materials from ETQW material decls.

The game's interaction shader maps onto a Principled BSDF. Stages that only add,
blend or multiply over the framebuffer become emission and transparency.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import bpy

from ..formats.images import builtin_color
from ..formats.material import ImageRef, Material, Stage
from .game import Game
from .nodes import NodeBuilder, detail_group, normal_group
from .textures import TextureStore

COLOR_ATTRIBUTE = "Color"
TINT_ATTRIBUTE = "etqw_tint"

_NAME_KEY, _OPTIONS_KEY = "etqw_material", "etqw_options"
_ROUGHNESS = 0.5
_GLASS_PROGRAMS = ("sfx/windowglass", "sfx/visor", "trivialdetailmap", "sfx/cubemap")
_WATER_PROGRAMS = ("water/", "sfx/foggywatersurface")
_CUTOUT_PROGRAMS = ("alphatest", "foliage")
_LEAF_PROGRAMS = ("foliage", "stuff/")
_ADDITIVE = {("gl_one", "gl_one"), ("gl_src_alpha", "gl_one")}
_MULTIPLY = {("gl_dst_color", "gl_zero"), ("gl_zero", "gl_src_color")}


@dataclass
class Sample:
    """A texture lookup: sockets, or constants for the engine's builtin images."""

    color: Any
    alpha: Any = 1.0


class MaterialLibrary:
    def __init__(
        self,
        game: Game,
        textures: TextureStore,
        *,
        mega_size: int = 4096,
        detail: bool = True,
    ) -> None:
        self.game = game
        self.textures = textures
        self.mega_size = mega_size
        self.detail = detail
        self.undefined: set[str] = set()
        self._options = f"2:{int(detail)}:{mega_size}"
        self._built = {
            material[_NAME_KEY].lower(): material
            for material in bpy.data.materials
            if material.get(_NAME_KEY) and material.get(_OPTIONS_KEY) == self._options
        }

    def is_tool(self, name: str) -> bool:
        """True for clip, caulk, trigger and similar surfaces the game never draws."""
        source = self.game.material(name)
        return source is not None and source.is_tool_surface()

    def get(self, name: str) -> bpy.types.Material:
        key = name.lower()
        material = self._built.get(key)
        if material is None:
            material = self._built[key] = self._build(name)
        return material

    def _build(self, name: str) -> bpy.types.Material:
        source = self.game.material(name)
        if source is None:
            self.undefined.add(name)
            source = Material(name)
        material = bpy.data.materials.new(name)
        material[_NAME_KEY] = name
        material[_OPTIONS_KEY] = self._options
        if source.surface_type:
            material["surface_type"] = source.surface_type
        material.use_backface_culling = not source.two_sided
        tree = material.node_tree
        tree.nodes.clear()
        _MaterialBuilder(self, material, source, NodeBuilder(tree)).build()
        return material


class _MaterialBuilder:
    def __init__(
        self,
        library: MaterialLibrary,
        material: bpy.types.Material,
        source: Material,
        nodes: NodeBuilder,
    ) -> None:
        self.library = library
        self.material = material
        self.source = source
        self.nodes = nodes

    def build(self) -> None:
        source = self.source
        stages = [stage for stage in source.stages if stage.active]
        lit = source.lit_stage()
        if source.mega_texture():
            shader = self.mega_surface()
        elif source.is_tool_surface():
            shader = self.tool_surface()
        elif any(s.program.startswith(_WATER_PROGRAMS) for s in stages):
            shader = self.water(stages)
        elif lit is not None:
            shader = self.lit(lit, stages)
        elif any(s.program.startswith(_GLASS_PROGRAMS) for s in stages):
            shader = self.glass(stages)
        else:
            shader = self.layers(stages)
        output = self.nodes.add("ShaderNodeOutputMaterial", 3)
        self.nodes.feed(output.inputs["Surface"], shader)

    # ------------------------------------------------------------- surfaces

    def lit(self, stage: Stage, stages: list[Stage]):
        shader = self.principled(1)
        base: Any = (0.0, 0.0, 0.0)
        alpha: Any = 1.0
        diffuse = self.sample(stage, "diffuse")
        weight = self.detail_weight(stage)
        if diffuse is not None:
            base, alpha = diffuse.color, diffuse.alpha
            detail = self.sample(stage, "diffuse_detail", data=True)
            if detail is not None:
                group = self.nodes.group(
                    detail_group(), -1, Color=base, Detail=detail.color, Weight=weight
                )
                base = group.outputs[0]
            base = self.vertex_tint(stage, base)
            if stage.color[:3] != [1.0, 1.0, 1.0]:
                base = self.nodes.mix_color("MULTIPLY", 0, 1.0, base, linear_color(stage.color))
        self.nodes.feed(shader.inputs["Base Color"], base)

        specular = self.sample(stage, "specular", data=True)
        self.nodes.feed(
            shader.inputs["Specular IOR Level"], 0.0 if specular is None else specular.color
        )
        normal = self.normal(stage, weight)
        if normal is not None:
            self.nodes.feed(shader.inputs["Normal"], normal)
        self.emission(shader, stage, stages)

        threshold = stage.alpha_test
        if threshold is None and any(word in stage.program for word in _CUTOUT_PROGRAMS):
            threshold = 0.5
        coverage: Any = 1.0
        if threshold is not None and diffuse is not None:
            coverage = self.nodes.math("GREATER_THAN", 0, alpha, max(threshold, 0.0))
        if any(word in stage.program for word in _LEAF_PROGRAMS):
            return self.leaf(shader, base, coverage)
        self.nodes.feed(shader.inputs["Alpha"], coverage)
        return shader.outputs[0]

    def leaf(self, front: bpy.types.Node, color: Any, coverage: Any):
        """The game lights leaves and grass from both sides, whichever way they face."""
        nodes = self.nodes
        through = nodes.add("ShaderNodeBsdfTranslucent", 1)
        nodes.feed(through.inputs["Color"], color)
        both = nodes.add("ShaderNodeAddShader", 2)
        nodes.feed(both.inputs[0], front.outputs[0])
        nodes.feed(both.inputs[1], through.outputs[0])
        cut = nodes.add("ShaderNodeMixShader", 2)
        nodes.feed(cut.inputs[0], coverage)
        nodes.feed(cut.inputs[1], nodes.add("ShaderNodeBsdfTransparent", 1).outputs[0])
        nodes.feed(cut.inputs[2], both.outputs[0])
        return cut.outputs[0]

    def mega_surface(self):
        name = self.source.mega_texture()
        image = self.library.textures.mega_texture(name, self.library.mega_size)
        shader = self.principled(1, roughness=0.8)
        stage = next(s for s in self.source.stages if s.mega_texture)
        if image is not None:
            node = self.nodes.add("ShaderNodeTexImage", -1, image=image, extension="EXTEND")
            self.nodes.feed(shader.inputs["Base Color"], node.outputs[0])
        mask = self.sample(stage, "mask", data=True)
        self.nodes.feed(
            shader.inputs["Specular IOR Level"], 0.0 if mask is None else mask.color
        )
        return shader.outputs[0]

    def water(self, stages: list[Stage]):
        stage = next(s for s in stages if s.program.startswith(_WATER_PROGRAMS))
        underside = self.library.game.material(self.source.name + "_underside")
        murk: tuple[float, ...] = (0.02, 0.05, 0.06)
        for candidate in (stage, *(underside.stages if underside else ())):
            if candidate.program.startswith("sfx/foggy") and "parameters2" in candidate.vectors:
                murk = candidate.vectors["parameters2"][:3]
        shader = self.principled(1, roughness=0.06)
        self.nodes.feed(shader.inputs["Base Color"], linear_color(murk))
        self.nodes.feed(shader.inputs["IOR"], 1.33)
        self.nodes.feed(shader.inputs["Alpha"], 0.9)
        normal = self.normal(stage, 1.0, strength=0.3)
        if normal is not None:
            self.nodes.feed(shader.inputs["Normal"], normal)
        self.set_blended()
        return shader.outputs[0]

    def glass(self, stages: list[Stage]):
        stage = next(s for s in stages if s.program.startswith(_GLASS_PROGRAMS))
        shader = self.principled(1, roughness=0.05)
        self.nodes.feed(shader.inputs["Base Color"], (0.02, 0.025, 0.03))
        mask = self.sample(stage, "mask") or self.sample(stage, "diffuse")
        coverage = 1.0 if mask is None else mask.color if "mask" in stage.images else mask.alpha
        self.nodes.feed(
            shader.inputs["Alpha"], self.nodes.math("MULTIPLY", 0, coverage, 0.35)
        )
        normal = self.normal(stage, 1.0)
        if normal is not None:
            self.nodes.feed(shader.inputs["Normal"], normal)
        self.set_blended()
        return shader.outputs[0]

    def layers(self, stages: list[Stage]):
        """Unlit stages composited in order over whatever is behind the surface."""
        nodes = self.nodes
        glow: Any = None  # light added on top
        filter_color: Any = (1.0, 1.0, 1.0)  # what is seen through the surface
        solid: Any = None  # opaque coverage
        blended = False
        for stage in stages:
            sample = self.sample(stage, "map") or self.sample(stage, "diffuse")
            if sample is None:
                continue
            color = self.vertex_tint(stage, sample.color, stage.blend in _MULTIPLY)
            if stage.color[:3] != [1.0, 1.0, 1.0] and stage.blend not in _MULTIPLY:
                color = nodes.mix_color("MULTIPLY", -1, 1.0, color, linear_color(stage.color))
            if stage.blend in _MULTIPLY:
                blended = True
                filter_color = color if filter_color == (1.0, 1.0, 1.0) else nodes.mix_color(
                    "MULTIPLY", 0, 1.0, filter_color, color
                )
                continue
            if stage.blend in _ADDITIVE:
                blended = True
                if stage.blend[0] == "gl_src_alpha":
                    color = nodes.mix_color("MULTIPLY", -1, 1.0, color, sample.alpha)
            elif stage.blend is None:
                solid = 1.0
                if stage.alpha_test is not None:
                    solid = nodes.math("GREATER_THAN", 0, sample.alpha, stage.alpha_test)
            elif stage.blend[0] == "gl_src_alpha":
                blended = True
                solid = sample.alpha
                color = nodes.mix_color("MULTIPLY", -1, 1.0, color, sample.alpha)
            else:
                continue  # unusual modes such as gl_zero, gl_one leave no visible color
            glow = color if glow is None else nodes.mix_color("ADD", 0, 1.0, glow, color)

        through = nodes.add("ShaderNodeBsdfTransparent", 1)
        nodes.feed(through.inputs[0], filter_color)
        shader = through.outputs[0]
        if solid is not None:
            mix = nodes.add("ShaderNodeMixShader", 1)
            nodes.feed(mix.inputs[0], solid)
            nodes.feed(mix.inputs[1], shader)
            black = nodes.add("ShaderNodeEmission", 0)
            nodes.feed(black.inputs["Strength"], 0.0)
            nodes.feed(mix.inputs[2], black.outputs[0])
            shader = mix.outputs[0]
        if glow is not None:
            emission = nodes.add("ShaderNodeEmission", 1)
            nodes.feed(emission.inputs["Color"], glow)
            add = nodes.add("ShaderNodeAddShader", 2)
            nodes.feed(add.inputs[0], shader)
            nodes.feed(add.inputs[1], emission.outputs[0])
            shader = add.outputs[0]
        if blended:
            self.set_blended()
        return shader

    def tool_surface(self):
        """Helper surfaces are only imported on request; make them easy to spot."""
        shader = self.principled(1)
        self.nodes.feed(shader.inputs["Base Color"], (0.6, 0.1, 0.8))
        self.nodes.feed(shader.inputs["Alpha"], 0.25)
        self.material.diffuse_color = (0.6, 0.1, 0.8, 0.25)
        self.set_blended()
        return shader.outputs[0]

    # ------------------------------------------------------------- pieces

    def principled(self, column: int, roughness: float = _ROUGHNESS) -> bpy.types.Node:
        shader = self.nodes.add("ShaderNodeBsdfPrincipled", column)
        shader.inputs["Roughness"].default_value = roughness
        return shader

    def set_blended(self) -> None:
        self.material.surface_render_method = "BLENDED"
        self.material.use_transparency_overlap = False

    def emission(self, shader: bpy.types.Node, stage: Stage, stages: list[Stage]) -> None:
        glow: Any = None
        illumination = self.sample(stage, "selfillum")
        if illumination is not None:
            glow = illumination.color
        for overlay in stages:
            if overlay.blend not in _ADDITIVE:
                continue
            sample = self.sample(overlay, "map")
            if sample is None:
                continue
            color = self.vertex_tint(overlay, sample.color)
            glow = color if glow is None else self.nodes.mix_color("ADD", 0, 1.0, glow, color)
        if glow is not None:
            self.nodes.feed(shader.inputs["Emission Color"], glow)
            self.nodes.feed(shader.inputs["Emission Strength"], 1.0)

    def normal(self, stage: Stage, weight: Any, strength: float = 1.0):
        base = self.sample(stage, "bump", data=True)
        detail = self.sample(stage, "bump_detail", data=True)
        if base is None and detail is None:
            return None
        values: dict[str, Any] = {"Strength": strength, "Detail_Weight": weight}
        if base is not None:
            values["Normal"] = base.color
        if detail is not None:
            values["Detail"] = detail.color
        return self.nodes.group(normal_group(), 0, **values).outputs[0]

    def detail_weight(self, stage: Stage):
        sample = self.sample(stage, "detail_weight", data=True)
        return 1.0 if sample is None else sample.color

    def vertex_tint(self, stage: Stage, color: Any, coverage: bool = False):
        """``color`` scaled by the vertex color, if the stage asks for it."""
        if not stage.vertex_color:
            return color
        nodes = self.nodes
        if self.source.name.lower().startswith("stuff/") or stage.program.startswith("stuff/"):
            # Scattered models use their vertex color for wind; the engine tints each
            # instance instead. Alpha is zero when the mesh is used on its own.
            instance = nodes.add(
                "ShaderNodeAttribute",
                -2,
                attribute_name=TINT_ATTRIBUTE,
                attribute_type="INSTANCER",
            )
            return nodes.mix_color(
                "MULTIPLY", 0, instance.outputs["Alpha"], color, instance.outputs["Color"]
            )
        attribute = nodes.add("ShaderNodeVertexColor", -2, layer_name=COLOR_ATTRIBUTE)
        tint: Any = attribute.outputs[0]
        if stage.vertex_color == "inverse":
            tint = nodes.mix_color("SUBTRACT", -1, 1.0, (1.0, 1.0, 1.0), tint)
        if coverage:
            # Decals fade towards "no change" instead of towards black.
            return nodes.mix_color("MIX", -1, tint, (1.0, 1.0, 1.0), color)
        return nodes.mix_color("MULTIPLY", 0, 1.0, color, tint)

    def sample(self, stage: Stage, slot: str, *, data: bool = False) -> Sample | None:
        if slot.endswith(("_detail", "_weight")) and not self.library.detail:
            return None
        reference = stage.images.get(slot)
        if reference is None or reference.cube:
            return None
        constant = builtin_color(reference.program)
        if constant is not None:
            if slot.startswith("bump"):
                return None
            return Sample(constant[:3], constant[3])
        image = self.library.textures.load(reference.program, data=data)
        if image is None:
            return None
        node = self.nodes.add("ShaderNodeTexImage", -2, image=image)
        if reference.clamp_x and reference.clamp_y:
            node.extension = "EXTEND"
        self.texture_coordinates(node, stage, slot, reference)
        return Sample(node.outputs["Color"], node.outputs["Alpha"])

    def texture_coordinates(
        self, node: bpy.types.Node, stage: Stage, slot: str, _reference: ImageRef
    ) -> None:
        matrix = stage.matrices.get(_MATRIX_NAMES.get(slot, ""), stage.matrices.get(""))
        if slot.endswith("_detail"):
            matrix = _detail_matrix(stage)
        if matrix is None or matrix == (1.0, 0.0, 0.0, 0.0, 1.0, 0.0):
            return
        a, b, c, d, e, f = matrix
        uv = self.nodes.add("ShaderNodeUVMap", -4)
        # The game's t axis points down, Blender's v axis points up.
        if not b and not d:
            mapping = self.nodes.add("ShaderNodeMapping", -3)
            self.nodes.feed(mapping.inputs["Vector"], uv.outputs[0])
            mapping.inputs["Location"].default_value = (c, 1.0 - e - f, 0.0)
            mapping.inputs["Scale"].default_value = (a, e, 1.0)
            self.nodes.feed(node.inputs[0], mapping.outputs[0])
            return
        joined = self.nodes.add("ShaderNodeCombineXYZ", -3)
        for index, (row, offset) in enumerate((((a, -b, 0.0), b + c), ((-d, e, 0.0), 1 - e - f))):
            dot = self.nodes.add("ShaderNodeVectorMath", -4, operation="DOT_PRODUCT")
            self.nodes.feed(dot.inputs[0], uv.outputs[0])
            self.nodes.feed(dot.inputs[1], row)
            self.nodes.feed(
                joined.inputs[index], self.nodes.math("ADD", -4, dot.outputs["Value"], offset)
            )
        self.nodes.feed(node.inputs[0], joined.outputs[0])


_MATRIX_NAMES = {
    "diffuse": "diffusematrix",
    "bump": "bumpmatrix",
    "specular": "specularmatrix",
    "selfillum": "selfillummatrix",
}


def _detail_matrix(stage: Stage) -> tuple[float, ...] | None:
    values = stage.vectors.get("detailmult")
    if not values:
        return None
    x = values[0]
    y = values[1] if len(values) > 1 else x
    z, w = (*values[2:4], 0.0, 0.0)[:2]
    return (x, 0.0, z, 0.0, y, w)


def linear_color(color: Any) -> tuple[float, float, float]:
    """Display values to Blender's scene linear."""
    r, g, b = (max(c, 0.0) for c in tuple(color)[:3])
    return _srgb(r), _srgb(g), _srgb(b)


def _srgb(value: float) -> float:
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
