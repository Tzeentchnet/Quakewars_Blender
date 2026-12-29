from __future__ import annotations

import pytest

from quakewars_blender.formats.decl import TokenCursor, tokenize
from quakewars_blender.formats.images import (
    ImageResolver,
    builtin_color,
    compressed_name,
    parse_image_program,
    plain_image,
)
from quakewars_blender.formats.material import Expressions, parse_material
from quakewars_blender.formats.modeldecl import Skin


def material(text: str):
    return parse_material("test", tokenize(text))


def program(text: str):
    return parse_image_program(TokenCursor(tokenize(text)))


def evaluate(text: str) -> float:
    return Expressions(None).value(TokenCursor(tokenize(text)))


def test_image_programs_are_canonical():
    image = program("addnormals( Models/Foo_local.tga, heightmap( models/foo_h.tga, 5))")
    assert image.text == "addnormals( models/foo_local, heightmap( models/foo_h, 5))"
    assert image.primary == "models/foo_local"


def test_compressed_name_has_folders_checksum_and_length():
    name = compressed_name("textures/stone/wall_d")
    folder, file = name.rsplit("/", 1)
    assert folder == "generated/dds/textures/stone"
    assert file.endswith("b21.dds")
    assert compressed_name("textures/stone/wall_e") != name


def test_resolver_prefers_baked_images_then_the_main_source(make_game):
    fs = make_game({compressed_name("textures/a"): b"", "textures/b.tga": b""})
    resolver = ImageResolver(fs)
    assert resolver.find(plain_image("textures/a.tga")) == compressed_name("textures/a")
    assert resolver.find(plain_image("textures/b")) == "textures/b.tga"
    assert resolver.find(program("scale( textures/b, 1, 1, 1, 1)")) == "textures/b.tga"
    assert resolver.find(plain_image("textures/c")) is None


def test_builtin_images():
    assert builtin_color(plain_image("_white")) == (1, 1, 1, 1)
    assert builtin_color(plain_image("textures/a")) is None


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1 + 2 * 3", 7),
        ("( 1 + 2 ) * 3", 9),
        ("-2 + 5", 3),
        ("8 / 4", 2),
        ("3 > 2 && 1 == 1", 1),
        ("parm0 + parm4", 1),
        ("time * 100", 0),
        ("cvar r_fast", 0),
        ("cvar ! r_fast", 1),
        ("cvar ( r_mode == 0 )", 1),
    ],
)
def test_expressions(text, value):
    assert evaluate(text) == value


def test_shorthand_and_explicit_stages():
    result = material(
        """{
            surfaceType "metal"
            twoSided
            diffusemap picmip -1 textures/a_d.tga
            bumpmap textures/a_local.tga
            {
                blend add
                map clamp textures/glow.tga
                rgb 0.5
                scroll 0.25, 0
            }
        }"""
    )
    assert result.surface_type == "metal"
    assert result.two_sided
    lit = result.lit_stage()
    assert lit.images["diffuse"].program.text == "textures/a_d"
    assert lit.images["bump"].program.text == "textures/a_local"
    glow = result.stages[1]
    assert glow.blend == ("gl_one", "gl_one")
    assert glow.color == [0.5, 0.5, 0.5, 1.0]
    assert glow.images["map"].clamp_x and glow.images["map"].clamp_y
    assert glow.matrices[""] == pytest.approx((1, 0, 0.25, 0, 1, 0))


def test_conditional_stages():
    result = material("{ { if parm4 map a.tga } { if ( parm0 == 1 ) map b.tga } }")
    assert [stage.active for stage in result.stages] == [False, True]
    assert not result.is_tool_surface()


def test_depth_only_materials_are_invisible():
    mask = material("{ translucent\n { writeDepth\n maskColor\n map _white } }")
    assert mask.is_tool_surface()
    window = material("{ { maskColor\n map _white } { blend blend\n map glass.tga } }")
    assert not window.is_tool_surface()
    assert [stage.active for stage in window.stages] == [False, True]
    assert material("{ noshadows }").is_tool_surface()


def test_skins():
    skin = Skin("s", {"a": "b", "*": "rest"})
    assert (skin.remap("A"), skin.remap("c")) == ("b", "rest")
    assert Skin("s", {"a": "b"}).remap("C") == "C"
