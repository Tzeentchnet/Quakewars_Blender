from __future__ import annotations

import builders
import pytest

from quakewars_blender.formats.binreader import FormatError
from quakewars_blender.formats.decl import (
    TT_NUMBER,
    TT_STRING,
    DeclManager,
    TokenCursor,
    parse_key_values,
    read_declb_index,
    tokenize,
)
from quakewars_blender.formats.entities import parse_entities
from quakewars_blender.formats.huffman import decompress


def decls(make_game, entries: dict[tuple[str, str], str]) -> DeclManager:
    return DeclManager(make_game({"generated/declb/test.declb": builders.declb(entries)}))


def test_huffman_adapts_to_repeated_bytes():
    # A new byte is an escape code plus eight bits; "a" is the one-bit code 1 after that.
    bits = "01100001" + "1" + "0" + "01100010"
    packed = int(bits[::-1], 2).to_bytes(3, "little")
    assert decompress(packed, 3) == b"aab"
    assert decompress(packed, 99)[:3] == b"aab"  # stops at the end of the data


def test_tokenizer_keeps_paths_whole():
    tokens = tokenize('map picmip -1 textures/a-b/c.tga // note\n"quoted path" .5')
    assert [t.text for t in tokens] == [
        "map",
        "picmip",
        "-",
        "1",
        "textures/a",
        "-",
        "b/c.tga",
        "quoted path",
        ".5",
    ]
    assert tokens[7].type == TT_STRING
    assert tokens[7].lines_crossed == 1
    assert tokens[8].type == TT_NUMBER


def test_rest_of_line_and_block():
    cursor = TokenCursor(tokenize("one two\nthree { a { b } } four"))
    cursor.next()
    assert [t.text for t in cursor.rest_of_line()] == ["two"]
    assert cursor.next_text() == "three"
    assert [t.text for t in cursor.block()] == ["a", "{", "b", "}"]
    assert cursor.next_text() == "four"


def test_index_rejects_other_files():
    with pytest.raises(FormatError):
        read_declb_index(b"nope" + bytes(32), "x")


def test_lookup_ignores_case(make_game):
    manager = decls(make_game, {("material", "Textures/Wall"): "{ twoSided }"})
    assert manager.has("Material", "textures\\wall")
    assert manager.text("material", "TEXTURES/WALL") == "{ twoSided }"
    assert manager.tokens("material", "other") is None


def test_templates_fill_in_arguments(make_game):
    manager = decls(
        make_game,
        {
            ("template", "wall"): "{ parameters < _name, _mode = clamp >\n"
            "text { map _mode textures/_name.tga } }",
            ("material", "a"): '{ useTemplate wall < "brick" > }',
            ("material", "b"): '{ useTemplate wall < "brick", "mirror" > }',
            ("material", "c"): "{ useTemplate missing < > noshadows }",
        },
    )
    assert manager.text("material", "a") == "{ map clamp textures/brick.tga }"
    assert manager.text("material", "b") == "{ map mirror textures/brick.tga }"
    assert manager.text("material", "c") == "{ noshadows }"
    assert any("missing" in warning for warning in manager.warnings)


def test_key_values_skip_nested_blocks():
    values = parse_key_values(tokenize('{ "Key" "1" nested { "key" "2" } "other" "x y" }'))
    assert values == {"key": "1", "other": "x y"}


def test_entities_inherit_defaults(make_game):
    manager = decls(
        make_game,
        {
            ("entitydef", "base"): '{ "model" "base.lwo" "health" "10" }',
            ("entitydef", "crate"): '{ "inherit" "base" "health" "20" }',
        },
    )
    text = """
        { "classname" "crate" "name" "c1" "origin" "1 2 3" "angles" "0 90 0" }
        { "classname" "unknown" "angle" "180" }
    """
    crate, other = parse_entities(text, manager)
    assert (crate.args["model"], crate.args["health"]) == ("base.lwo", "20")
    assert "model" not in crate.spawn_args
    assert crate.vector("origin") == (1.0, 2.0, 3.0)
    assert crate.axis()[0] == pytest.approx((0, 1, 0), abs=1e-9)  # forward turned to +Y
    assert other.axis()[0] == pytest.approx((-1, 0, 0), abs=1e-9)
