"""Rules the code base has to keep: layering, packaging and versions."""

from __future__ import annotations

import ast
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "quakewars_blender"
BLENDER_MODULES = {"bmesh", "bpy", "bpy_extras", "gpu", "mathutils"}


def imports(path: Path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield 0, alias.name
        elif isinstance(node, ast.ImportFrom):
            yield node.level, node.module or ""


def test_formats_do_not_need_blender():
    for path in (PACKAGE / "formats").glob("*.py"):
        for level, name in imports(path):
            assert name.split(".")[0] not in BLENDER_MODULES, path
            assert level < 2, f"{path} imports from outside formats"


def test_package_only_uses_relative_imports_of_itself():
    for path in PACKAGE.rglob("*.py"):
        assert not any(
            level == 0 and name.split(".")[0] == PACKAGE.name for level, name in imports(path)
        ), path


def test_package_imports_without_blender():
    code = "import quakewars_blender, sys; assert 'bpy' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)


def test_versions_agree():
    manifest = tomllib.loads((ROOT / "blender_manifest.toml").read_text(encoding="utf-8"))
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert manifest["version"] == project["project"]["version"]
    assert manifest["id"] == PACKAGE.name
    assert manifest["blender_version_min"] == "5.2.0"
