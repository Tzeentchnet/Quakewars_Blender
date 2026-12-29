"""Extracts game textures to disk and loads them as Blender images."""

from __future__ import annotations

import os
import re
import tempfile
import zlib
from collections.abc import Callable
from pathlib import Path

import bpy
import numpy as np

from ..formats.images import ImageProgram
from ..formats.mega import MegaTextureFile
from .game import Game

_SOURCE_KEY = "etqw_source"
_CACHE_VERSION = 2  # bump when derived images change


class TextureStore:
    def __init__(self, game: Game, cache_dir: str, *, pack: bool = False) -> None:
        self.game = game
        self.root = Path(cache_dir)
        self.pack = pack
        self.missing: set[str] = set()
        self._images = {
            image[_SOURCE_KEY]: image for image in bpy.data.images if _SOURCE_KEY in image
        }

    def load(self, program: ImageProgram, *, data: bool = False) -> bpy.types.Image | None:
        """The image for ``program``, or None when the game does not ship it.

        ``data`` marks textures that hold values instead of colors.
        """
        source = self.game.images.find(program)
        if source is None:
            self.missing.add(program.text)
            return None
        target = self.root / "textures" / _readable_name(program, source)
        self._extract(source, target)
        return self._open(target, source, program.primary.rsplit("/", 1)[-1], data)

    def mega_texture(
        self, name: str, size: int, on_progress: Callable[[float], None] | None = None
    ) -> bpy.types.Image | None:
        """A megatexture at the given resolution, decoded once and then cached."""
        source = f"megatextures/{name}"
        path = self.game.fs.loose_path(source)
        if path is None:
            self.missing.add(source)
            return None
        with MegaTextureFile(str(path)) as mega:
            level = mega.best_level(size)
            stamp = f"{os.path.getsize(path):x}-{_CACHE_VERSION}"
            stem = Path(name).stem
            target = self.root / "megatextures" / f"{stem}_{level.size}_{stamp}.png"
            if not target.is_file():
                with tempfile.TemporaryDirectory() as folder:
                    strip = os.path.join(folder, "strip.jpg")
                    pixels = mega.decode(level, lambda raw: _decode_jpeg(raw, strip), on_progress)
                write_png(target, pixels)
        return self._open(target, f"{source}@{level.size}", f"{stem}_{level.size}", False)

    def _extract(self, source: str, target: Path) -> None:
        # A different size means another game version or a mod changed the texture.
        if _same_size(target, self.game.fs.size(source)):
            return
        write_atomic(target, self.game.fs.read(source))

    def _open(self, path: Path, source: str, name: str, data: bool) -> bpy.types.Image:
        key = f"{source}|{'data' if data else 'color'}"
        image = self._images.get(key)
        if image is None:
            image = bpy.data.images.load(str(path), check_existing=False)
            image.name = name
            image.colorspace_settings.name = "Non-Color" if data else "sRGB"
            # Alpha often holds an unrelated mask, so color must not be scaled by it.
            image.alpha_mode = "CHANNEL_PACKED"
            image[_SOURCE_KEY] = key
            if self.pack:
                image.pack()
            self._images[key] = image
        return image


def _readable_name(program: ImageProgram, source: str) -> str:
    extension = source.rsplit(".", 1)[-1]
    stem = re.sub(r'[<>:"|?*]', "_", program.primary)
    if program.op:
        stem += f"_{program.op}_{zlib.crc32(program.text.encode()):08x}"
    return f"{stem}.{extension}"


def write_atomic(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=target.parent)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
        os.replace(temporary, target)
    except BaseException as exc:
        os.unlink(temporary)
        # Windows refuses to replace a file that another Blender has just opened.
        if isinstance(exc, PermissionError) and _same_size(target, len(data)):
            return
        raise


def _same_size(path: Path, size: int) -> bool:
    return path.is_file() and path.stat().st_size == size


def _decode_jpeg(data: bytes, path: str) -> np.ndarray:
    # OpenImageIO's Python module can only read from files.
    with open(path, "wb") as file:
        file.write(data)
    return read_pixels(path)


def read_pixels(path: str) -> np.ndarray:
    """RGB pixels of an image file as stored, top row first."""
    import OpenImageIO as oiio

    # Alpha is an unrelated mask in many game textures; keep it from darkening the color.
    config = oiio.ImageSpec()
    config.attribute("oiio:UnassociatedAlpha", 1)
    reader = oiio.ImageInput.open(path, config)
    if reader is None:
        raise OSError(f"Could not read {path}: {oiio.geterror()}")
    try:
        pixels = reader.read_image(0, 0, 0, 3, oiio.UINT8)
        if pixels is None:
            raise OSError(f"Could not decode {path}: {reader.geterror()}")
        return pixels
    finally:
        reader.close()


def write_png(path: Path, pixels: np.ndarray) -> None:
    import OpenImageIO as oiio

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.stem}.{os.getpid()}.tmp.png")
    height, width, channels = pixels.shape
    spec = oiio.ImageSpec(width, height, channels, oiio.UINT8)
    spec.attribute("png:compressionLevel", 1)
    writer = oiio.ImageOutput.create(str(temporary))
    if writer is None or not writer.open(str(temporary), spec):
        raise OSError(f"Could not write {path}: {oiio.geterror()}")
    written = writer.write_image(pixels)
    error = writer.geterror()
    writer.close()
    if not written:
        temporary.unlink(missing_ok=True)
        raise OSError(f"Could not write {path}: {error}")
    try:
        os.replace(temporary, path)
    except PermissionError:
        temporary.unlink(missing_ok=True)
        if not path.is_file():  # otherwise another Blender finished it first
            raise
