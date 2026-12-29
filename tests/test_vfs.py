from __future__ import annotations

import pytest
from conftest import write_pak

from quakewars_blender.formats.vfs import GameFS, find_base_folder


def test_later_paks_and_loose_files_override(tmp_path):
    write_pak(tmp_path / "pak000.pk4", {"a.txt": b"0", "b.txt": b"0", "c.txt": b"0"})
    write_pak(tmp_path / "pak001.pk4", {"b.txt": b"1", "c.txt": b"1"})
    (tmp_path / "c.txt").write_bytes(b"loose")
    fs = GameFS(tmp_path)
    assert [fs.read(name) for name in ("a.txt", "b.txt", "c.txt")] == [b"0", b"1", b"loose"]
    assert fs.loose_path("c.txt") == tmp_path / "c.txt"
    assert fs.loose_path("a.txt") is None
    fs.close()


def test_names_ignore_case_and_slash_style(make_game):
    fs = make_game({"Textures/Stone/Wall.DDS": b"x"})
    assert fs.read("textures\\stone//wall.dds") == b"x"
    assert list(fs.names("textures/", ".dds")) == ["textures/stone/wall.dds"]
    with pytest.raises(FileNotFoundError):
        fs.read("textures/none.dds")


def test_find_base_folder(tmp_path):
    base = tmp_path / "game" / "base"
    (base / "maps").mkdir(parents=True)
    assert find_base_folder(base) is None
    write_pak(base / "pak000.pk4", {})
    for start in (base, base.parent, base / "maps", base / "pak000.pk4"):
        assert find_base_folder(start) == base


def test_folder_without_paks_is_rejected(tmp_path):
    with pytest.raises(FileNotFoundError):
        GameFS(tmp_path)
