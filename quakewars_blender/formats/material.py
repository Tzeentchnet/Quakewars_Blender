"""Parser for ETQW material decls.

Expressions are folded to the value they have at time zero with default entity
parms, which is what a static import can show.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .decl import TT_NUMBER, TT_STRING, DeclManager, Token, TokenCursor
from .images import ImageProgram, parse_image_program, plain_image

_TEXTURE_FLAGS = {
    "nearest", "linear", "clamp", "clamp_x", "clamp_y", "noclamp", "mirror", "mirror_x",
    "mirror_y", "zeroclamp", "alphazeroclamp", "uncompressed", "highquality", "highres",
    "forcehighquality", "nopicmip", "nomips", "cubemap", "cameracubemap", "invertedcubemap",
    "guis", "almostnearest", "partialload",
}
_TEXTURE_FLAGS_WITH_VALUE = {"picmip", "picmipmin", "maxlod", "minlod", "anisotropy", "lodbias"}

#: Keywords that assign an image to a named slot, in a stage or globally.
_IMAGE_SLOTS = {
    "map": "map",
    "diffusemap": "diffuse",
    "specularmap": "specular",
    "bumpmap": "bump",
    "bumpmap2": "bump2",
    "mask": "mask",
    "selfillummap": "selfillum",
    "bumpdetailmap": "bump_detail",
    "diffusedetailmap": "diffuse_detail",
    "specdetailmap": "specular_detail",
    "detailweightmap": "detail_weight",
    "environmentcubemap": "environment",
    "lightprojectionmap": "light_projection",
    "lightfalloffmap": "light_falloff",
    "lightfalloffimage": "light_falloff",
    "heightmap": "height",
    "cubemap": "map",
    "cameracubemap": "map",
}
_BLEND_NAMES = {
    "blend": ("gl_src_alpha", "gl_one_minus_src_alpha"),
    "add": ("gl_one", "gl_one"),
    "filter": ("gl_dst_color", "gl_zero"),
    "modulate": ("gl_dst_color", "gl_zero"),
    "none": ("gl_zero", "gl_one"),
}
_LIGHTING_BLENDS = {"bumpmap": "bump", "diffusemap": "diffuse", "specularmap": "specular"}
_VECTOR_PARMS = {
    "parameters", "parameters2", "detailmult", "water_tint", "water_distortion",
    "water_fresnel", "water_glare", "water_lerp", "water_offset", "water_desat",
    "specularcolor", "specularpower", "deformmagnitude", "deformscroll",
}


@dataclass
class ImageRef:
    program: ImageProgram
    clamp_x: bool = False
    clamp_y: bool = False
    cube: str = ""  # "", "native" or "camera"


@dataclass
class Stage:
    images: dict[str, ImageRef] = field(default_factory=dict)
    blend: tuple[str, str] | None = None
    program: str = ""
    active: bool = True
    alpha_test: float | None = None
    alpha_to_coverage: bool = False
    vertex_color: str = ""  # "", "modulate" or "inverse"
    color: list[float] = field(default_factory=lambda: [1.0, 1.0, 1.0, 1.0])
    vectors: dict[str, tuple[float, ...]] = field(default_factory=dict)
    #: 2x3 texture matrix ``(s, t) -> (a s + b t + c, d s + e t + f)`` per matrix name.
    matrices: dict[str, tuple[float, ...]] = field(default_factory=dict)
    flags: set[str] = field(default_factory=set)
    mega_texture: str = ""

    @property
    def is_lit(self) -> bool:
        return self.blend is None and bool(
            self.images.keys() & {"diffuse", "specular", "bump", "selfillum"}
        )


@dataclass
class Material:
    name: str
    stages: list[Stage] = field(default_factory=list)
    flags: set[str] = field(default_factory=set)
    editor_image: ImageProgram | None = None
    surface_type: str = ""
    sort: str = ""
    back_side: str = ""
    sky_cloud_color: tuple[float, ...] = ()

    @property
    def two_sided(self) -> bool:
        return bool(self.flags & {"twosided", "backsided", "translucent"})

    def lit_stage(self) -> Stage | None:
        """The active interaction stage that defines the surface, if any."""
        for stage in self.stages:
            if stage.active and stage.is_lit:
                return stage
        return None

    def mega_texture(self) -> str:
        return next((s.mega_texture for s in self.stages if s.mega_texture), "")

    def is_tool_surface(self) -> bool:
        """Invisible helper surfaces: clip, caulk, triggers, portals, depth masks."""
        return all("maskcolor" in stage.flags for stage in self.stages)


class Expressions:
    """Evaluates material expressions with constant registers."""

    _PRIORITY = [
        {"*", "/", "%"},
        {"+", "-"},
        {">", "<", ">=", "<=", "==", "!="},
        {"&&", "||"},
    ]

    def __init__(self, decls: DeclManager | None, time: float = 0.0) -> None:
        self.decls = decls
        self.time = time
        self._tables: dict[str, tuple[list[float], bool, bool] | None] = {}

    def value(self, cursor: TokenCursor) -> float:
        return self._binary(cursor, len(self._PRIORITY) - 1)

    def vector(self, cursor: TokenCursor) -> tuple[float, ...]:
        values = [self.value(cursor)]
        while cursor.accept(","):
            values.append(self.value(cursor))
        return tuple(values)

    def _binary(self, cursor: TokenCursor, level: int) -> float:
        if level < 0:
            return self._term(cursor)
        left = self._binary(cursor, level - 1)
        while (token := cursor.peek()) is not None and (
            # Compiled decls mark "/" as a name because it can start a path.
            token.type != TT_STRING and token.text in self._PRIORITY[level]
        ):
            cursor.next()
            left = self._apply(token.text, left, self._binary(cursor, level - 1))
        return left

    @staticmethod
    def _apply(op: str, a: float, b: float) -> float:
        match op:
            case "*":
                return a * b
            case "/":
                return a / b if b else 0.0
            case "%":
                divisor = int(b) or 1
                return float(math.fmod(int(a), divisor))
            case "+":
                return a + b
            case "-":
                return a - b
            case ">":
                return float(a > b)
            case "<":
                return float(a < b)
            case ">=":
                return float(a >= b)
            case "<=":
                return float(a <= b)
            case "==":
                return float(a == b)
            case "!=":
                return float(a != b)
            case "&&":
                return float(bool(a) and bool(b))
            case _:
                return float(bool(a) or bool(b))

    def _term(self, cursor: TokenCursor) -> float:
        token = cursor.next()
        if token is None:
            return 0.0
        text = token.text.lower()
        if text == "(":
            value = self.value(cursor)
            cursor.accept(")")
            return value
        if text == "-":
            return -self._term(cursor)
        if text == "!":
            return float(not self._term(cursor))
        if text == "cvar":
            return self._cvar(cursor)
        if token.type == TT_NUMBER:
            try:
                return float(token.text)
            except ValueError:
                return 0.0
        if text == "time":
            return self.time
        if text in ("parm0", "parm1", "parm2", "parm3"):
            return 1.0
        if cursor.accept("["):
            index = self.value(cursor)
            cursor.accept("]")
            return self._table(token.text, index)
        # Remaining registers (parm4+, global*, sound, distance, ...) default to zero.
        return 0.0

    def _cvar(self, cursor: TokenCursor) -> float:
        """Cvars read as zero, so ``cvar !r_foo`` picks the plain code path."""
        grouped = cursor.accept("(")
        negate = cursor.accept("!")
        cursor.next()
        value = 1.0 if negate else 0.0
        if grouped:
            token = cursor.peek()
            if token is not None and token.text != ")":
                cursor.next()
                value = self._apply(token.text, value, self.value(cursor))
            cursor.accept(")")
        return value

    def _table(self, name: str, index: float) -> float:
        key = name.lower()
        if key not in self._tables:
            self._tables[key] = self._load_table(name)
        table = self._tables[key]
        if table is None or not table[0]:
            return 0.0
        values, snap, clamp = table
        count = len(values)
        if clamp:
            index = min(max(index * count, 0.0), count - 1.0)
        else:
            index = (index % 1.0) * count
        low = int(index)
        if snap:
            return values[low % count]
        high = min(low + 1, count - 1) if clamp else (low + 1) % count
        fraction = index - low
        return values[low % count] * (1 - fraction) + values[high] * fraction

    def _load_table(self, name: str) -> tuple[list[float], bool, bool] | None:
        tokens = self.decls.tokens("table", name) if self.decls else None
        if tokens is None:
            return None
        values: list[float] = []
        flags = set()
        sign = 1.0
        body = False
        for token in tokens:
            if token.text == "{":
                body = True
            elif not body:
                continue
            elif token.text == "-":
                sign = -1.0
            elif token.type == TT_NUMBER:
                values.append(sign * float(token.text))
                sign = 1.0
            elif token.text.lower() in ("snap", "clamp"):
                flags.add(token.text.lower())
        return values, "snap" in flags, "clamp" in flags


def parse_material(
    name: str, tokens: list[Token], decls: DeclManager | None = None, time: float = 0.0
) -> Material:
    cursor = TokenCursor(tokens)
    while (token := cursor.peek()) is not None and token.text != "{":
        cursor.next()
    cursor.accept("{")
    parser = _MaterialParser(Material(name), Expressions(decls, time))
    parser.body(cursor)
    return parser.material


class _MaterialParser:
    def __init__(self, material: Material, expressions: Expressions) -> None:
        self.material = material
        self.expressions = expressions
        self.implicit: Stage | None = None

    def body(self, cursor: TokenCursor) -> None:
        material = self.material
        while (token := cursor.next()) is not None and token.text != "}":
            word = token.text.lower()
            if token.text == "{":
                material.stages.append(self.stage(cursor))
            elif word in _IMAGE_SLOTS and word not in ("map", "mask", "cubemap"):
                # Shorthand outside a stage builds one implicit interaction stage.
                reference = self.image(cursor, word)
                if reference and _IMAGE_SLOTS[word] != "light_falloff":
                    if self.implicit is None:
                        self.implicit = Stage()
                        material.stages.append(self.implicit)
                    self.implicit.images[_IMAGE_SLOTS[word]] = reference
            elif word == "detailmult" and self.implicit is not None:
                self.implicit.vectors[word] = self.expressions.vector(cursor)
            elif word == "qer_editorimage":
                path = cursor.next()
                if path is not None:
                    material.editor_image = plain_image(path.text)
                cursor.rest_of_line()
            elif word == "surfacetype":
                material.surface_type = cursor.next_text()
            elif word == "sort":
                material.sort = cursor.next_text().lower()
            elif word == "backside":
                material.back_side = cursor.next_text()
            elif word == "skies_cloudcolor":
                material.sky_cloud_color = self.expressions.vector(cursor)
            else:
                material.flags.add(word)
                cursor.rest_of_line()

    def image(self, cursor: TokenCursor, word: str = "") -> ImageRef | None:
        flags: set[str] = set()
        while (token := cursor.peek()) is not None:
            text = token.text.lower()
            if text in _TEXTURE_FLAGS:
                flags.add(text)
                cursor.next()
            elif text in _TEXTURE_FLAGS_WITH_VALUE:
                cursor.next()
                cursor.accept("-")
                cursor.next()
            else:
                break
        program = parse_image_program(cursor)
        if program is None:
            return None
        both = bool(flags & {"clamp", "zeroclamp", "alphazeroclamp"})
        cube = ""
        if "cubemap" in flags or word == "cubemap":
            cube = "native"
        elif "cameracubemap" in flags or word == "cameracubemap":
            cube = "camera"
        return ImageRef(program, both or "clamp_x" in flags, both or "clamp_y" in flags, cube)

    def stage(self, cursor: TokenCursor) -> Stage:
        stage = Stage()
        value, vector = self.expressions.value, self.expressions.vector
        matrix = _Matrix()
        while (token := cursor.next()) is not None and token.text != "}":
            word = token.text.lower()
            if word == "if":
                stage.active = bool(value(cursor)) and stage.active
            elif word == "blend":
                self._blend(cursor, stage)
            elif word in _IMAGE_SLOTS:
                reference = self.image(cursor, word)
                if reference:
                    stage.images[_IMAGE_SLOTS[word]] = reference
            elif word in _LIGHTING_BLENDS.values():
                pass
            elif word == "program":
                stage.program = cursor.next_text().lower()
            elif word == "megatexture":
                stage.mega_texture = cursor.next_text().lower()
            elif word == "alphatest":
                stage.alpha_test = value(cursor)
            elif word == "alphatocoverage":
                stage.alpha_to_coverage = True
            elif word in ("vertexcolor", "vertexalpha"):
                stage.vertex_color = stage.vertex_color or "modulate"
                stage.flags.add(word)
            elif word == "inversevertexcolor":
                stage.vertex_color = "inverse"
            elif word == "colored":
                stage.flags.add(word)
            elif word in ("red", "green", "blue", "alpha"):
                stage.color[("red", "green", "blue", "alpha").index(word)] = value(cursor)
            elif word == "rgb":
                stage.color[:3] = [value(cursor)] * 3
            elif word == "rgba":
                stage.color[:] = [value(cursor)] * 4
            elif word == "color":
                values = vector(cursor)
                stage.color[: len(values)] = values[:4]
            elif word in _VECTOR_PARMS:
                stage.vectors[word] = vector(cursor)
            elif word in _MATRIX_OPS:
                matrix.apply(word, vector(cursor))
            elif word == "matrix":
                vector(cursor)  # sky rotation; the sky is built from its images
            elif word == "texturematrix":
                name = cursor.next_text().lower()
                stage.matrices[name] = self._matrix_block(cursor)
            elif token.text == "{":
                cursor.pos -= 1
                cursor.block()
            else:
                stage.flags.add(word)
                cursor.rest_of_line()
        if not matrix.identity:
            stage.matrices.setdefault("", matrix.values)
        if "maskcolor" in stage.flags:
            stage.active = False  # writes depth only, e.g. to keep water out of a boat
        return stage

    def _matrix_block(self, cursor: TokenCursor) -> tuple[float, ...]:
        matrix = _Matrix()
        if cursor.accept("{"):
            while (token := cursor.next()) is not None and token.text != "}":
                word = token.text.lower()
                if word in _MATRIX_OPS:
                    matrix.apply(word, self.expressions.vector(cursor))
        return matrix.values

    def _blend(self, cursor: TokenCursor, stage: Stage) -> None:
        source = cursor.next_text().lower()
        if source in _LIGHTING_BLENDS:
            # Doom 3 style "blend diffusemap" followed by "map ...".
            stage.flags.add("legacy_" + _LIGHTING_BLENDS[source])
            return
        if source in _BLEND_NAMES:
            stage.blend = _BLEND_NAMES[source]
            return
        destination = cursor.next_text().lower() if cursor.accept(",") else "gl_zero"
        stage.blend = (source, destination)


_MATRIX_OPS = {"translate", "scroll", "scale", "centerscale", "shear", "rotate"}


class _Matrix:
    """Accumulates texture coordinate operations in material order."""

    def __init__(self) -> None:
        self.values: tuple[float, ...] = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)

    @property
    def identity(self) -> bool:
        return self.values == (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)

    def apply(self, op: str, args: tuple[float, ...]) -> None:
        x = args[0] if args else 0.0
        y = args[1] if len(args) > 1 else x
        if op in ("translate", "scroll"):
            step = (1.0, 0.0, x, 0.0, 1.0, y)
        elif op == "scale":
            step = (x, 0.0, 0.0, 0.0, y, 0.0)
        elif op == "centerscale":
            step = (x, 0.0, 0.5 - 0.5 * x, 0.0, y, 0.5 - 0.5 * y)
        elif op == "shear":
            step = (1.0, x, -0.5 * x, y, 1.0, -0.5 * y)
        else:
            angle = x * math.tau
            s, c = math.sin(angle), math.cos(angle)
            step = (c, -s, 0.5 * s - 0.5 * c + 0.5, s, c, -0.5 * s - 0.5 * c + 0.5)
        a, b, tx, d, e, ty = self.values
        a2, b2, tx2, d2, e2, ty2 = step
        # The new operation runs after the accumulated ones.
        self.values = (
            a2 * a + b2 * d, a2 * b + b2 * e, a2 * tx + b2 * ty + tx2,
            d2 * a + e2 * d, d2 * b + e2 * e, d2 * tx + e2 * ty + ty2,
        )
