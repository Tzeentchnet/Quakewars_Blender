"""Parses real game files. Runs only when ETQW_DIR names an installed game."""

from __future__ import annotations

import numpy as np
import pytest

from quakewars_blender.formats.animb import animb_path, parse_animb
from quakewars_blender.formats.clustb import parse_clustb
from quakewars_blender.formats.cmb import parse_cmb
from quakewars_blender.formats.decl import DeclManager
from quakewars_blender.formats.entities import parse_entities
from quakewars_blender.formats.images import ImageResolver, builtin_color
from quakewars_blender.formats.material import parse_material
from quakewars_blender.formats.md5b import parse_md5b
from quakewars_blender.formats.mega import MegaTextureFile
from quakewars_blender.formats.modelb import parse_modelb
from quakewars_blender.formats.modeldecl import load_model_decl
from quakewars_blender.formats.procb import parse_procb
from quakewars_blender.formats.vfs import GameFS

#: Referenced by menus but not part of the game.
_UNSHIPPED_IMAGES = {
    "guis/assets/mainmenu/community_site.tga",
    "guis/assets/mainmenu/stats_site.tga",
}


@pytest.fixture(scope="module")
def fs(installed_base):
    game = GameFS(installed_base)
    yield game
    game.close()


@pytest.fixture(scope="module")
def decls(fs, tmp_path_factory):
    return DeclManager(fs, tmp_path_factory.mktemp("cache"))


def names(fs: GameFS, suffix: str) -> list[str]:
    found = sorted(fs.names("", suffix))
    assert found, f"the game has no {suffix} files"
    return found


def test_static_models(fs):
    for name in names(fs, ".modelb"):
        parse_modelb(fs.read(name), name)


def test_skinned_models(fs):
    for name in names(fs, ".md5b"):
        model = parse_md5b(fs.read(name), name, all_lods=True)
        assert model.lods[0], name
        for part in model.lods[0]:
            assert part.weights.sum(axis=1) == pytest.approx(1.0, abs=1e-5), name


def test_animations(fs):
    # Every tenth file keeps this short; the game has thousands.
    for name in names(fs, ".animb")[::10]:
        animation = parse_animb(fs.read(name), name)
        lengths = np.linalg.norm(animation.rotations, axis=2)
        assert lengths == pytest.approx(1.0, abs=1e-3), name


def test_animation_events(fs, decls):
    events = 0
    for name in decls.names("model"):
        for title, anim in load_model_decl(decls, name).anims.items():
            for event in anim.events:
                events += 1
                assert len(event.command.encode()) < 64, title  # Blender cuts longer names
                if event.when.isdigit():
                    path = animb_path(anim.files[0])
                    assert 1 <= int(event.when) <= frame_count(fs.read(path)), (name, title)
                else:
                    assert event.when in {"begin", "start", "finish", "end"}, (name, title)
    assert events > 1700


def frame_count(data: bytes) -> int:
    return int.from_bytes(data[8:12], "little")


def test_volumes(fs, decls):
    for name in names(fs, ".cmb"):
        if not name.startswith("maps/"):
            continue
        volumes = parse_cmb(fs.read(name), name)
        entities = parse_entities(fs.read(name[:-4] + ".entities").decode("latin-1"), decls)
        shapes = [
            volumes[entity.args["cm_model"].lower()]
            for entity in entities
            if entity.classname.startswith(("trigger_", "func_ladder"))
            and not entity.args["model"].endswith(".lwo")
        ]
        assert shapes and all(len(shape.edges) >= 4 for shape in shapes), name


def test_maps(fs, decls):
    maps = [name for name in names(fs, ".procb") if not name.endswith("_lod.procb")]
    for name in maps:
        parse_procb(fs.read(name), name)
    for name in names(fs, ".entities"):
        entities = parse_entities(fs.read(name).decode("latin-1"), decls)
        assert entities[0].classname == "worldspawn", name


def test_scatter(fs):
    for name in names(fs, ".clustb"):
        parse_clustb(fs.read(name), name)


def test_materials(fs, decls):
    resolver = ImageResolver(fs)
    missing = set()
    for name in decls.names("material"):
        for stage in parse_material(name, decls.tokens("material", name), decls).stages:
            for image in stage.images.values():
                if image.cube or builtin_color(image.program):
                    continue
                if resolver.find(image.program) is None:
                    missing.add(image.program.text)
    # A leading underscore marks images that the engine draws while it runs.
    assert {name for name in missing if name[0] != "_"} <= _UNSHIPPED_IMAGES


def test_megatextures(installed_base):
    paths = sorted(installed_base.rglob("*.mega"))
    assert paths
    for path in paths:
        with MegaTextureFile(str(path)) as mega:
            assert mega.sizes[0] >= 2048
            level = mega.best_level(2048)
            assert level.size == 2048
            runs = list(mega.runs(level))
        assert sum(run.count for run in runs) == (2048 // 128) ** 2
        assert all(run.jpeg[:2] == b"\xff\xd8" for run in runs)
