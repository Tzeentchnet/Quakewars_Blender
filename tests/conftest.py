"""Fixtures for a miniature game folder built from plain bytes."""

from __future__ import annotations

import os
import zipfile
from pathlib import Path

import pytest

from quakewars_blender.formats.vfs import GameFS, find_base_folder


def write_pak(path: Path, files: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)


@pytest.fixture
def make_game(tmp_path):
    """Create a ``base`` folder holding one pak and open it."""
    opened = []

    def make(files: dict[str, bytes]) -> GameFS:
        base = tmp_path / f"game{len(opened)}" / "base"
        base.mkdir(parents=True)
        write_pak(base / "pak000.pk4", files)
        opened.append(GameFS(base))
        return opened[-1]

    yield make
    for fs in opened:
        fs.close()


@pytest.fixture(scope="session")
def installed_base() -> Path:
    """The real game's ``base`` folder, named by the ETQW_DIR environment variable."""
    folder = os.environ.get("ETQW_DIR")
    if not folder:
        pytest.skip("set ETQW_DIR to the installed game folder")
    base = find_base_folder(folder)
    assert base is not None, f"no .pk4 files at {folder}"
    return base
