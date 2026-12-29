"""Runs the add-on inside Blender with a throwaway profile.

Needs BLENDER_EXE (Blender 5.2 or later) and ETQW_DIR (the installed game).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_every_operator(installed_base, tmp_path):
    blender = os.environ.get("BLENDER_EXE")
    if not blender:
        pytest.skip("set BLENDER_EXE to blender.exe")
    profile = tmp_path / "profile"
    installed = profile / "extensions" / "user_default" / "quakewars_blender"
    shutil.copytree(
        ROOT / "quakewars_blender", installed, ignore=shutil.ignore_patterns("__pycache__")
    )
    shutil.copy(ROOT / "blender_manifest.toml", installed)
    script = ROOT / "tests" / "blender_smoke.py"
    result = subprocess.run(
        [blender, "--background", "--python-exit-code", "1", "--python", str(script)]
        + ["--", str(installed_base), str(tmp_path / "textures")],
        env={**os.environ, "BLENDER_USER_RESOURCES": str(profile)},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    assert "SMOKE TEST PASSED" in result.stdout, result.stdout[-4000:] + result.stderr[-4000:]
    assert result.returncode == 0
