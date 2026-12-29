"""Image programs and the names of ETQW's precompressed textures.

Materials refer to source images such as ``foo_local.tga`` or to programs such as
``addnormals( foo_local, heightmap( foo_h, 5))``. The shipped game only contains
the baked results, stored as DDS files named after a checksum of the program text.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

from .decl import TT_NUMBER, Token, TokenCursor
from .vfs import GameFS, normalize

_IMAGE_EXTENSIONS = (".tga", ".dds", ".jpg", ".png")

#: Program name -> argument kinds: ``i`` image, ``n`` number.
IMAGE_PROGRAMS = {
    "heightmap": "in",
    "addnormals": "ii",
    "smoothnormals": "i",
    "add": "ii",
    "scale": "innnn",
    "invertalpha": "i",
    "invertcolor": "i",
    "makeintensity": "i",
    "makealpha": "i",
    "mulalpha": "ii",
    "mergealpha": "ii",
    "premultiplyalpha": "i",
    "downsize": "in",
    "dilate": "i",
    "normalize": "i",
}


@dataclass(frozen=True)
class ImageProgram:
    """A parsed image reference: a plain file or a nested program."""

    op: str  # "" for a plain image
    args: tuple["ImageProgram | str", ...]

    @property
    def text(self) -> str:
        """The canonical text the engine hashes."""
        if not self.op:
            return str(self.args[0])
        parts = [a.text if isinstance(a, ImageProgram) else a for a in self.args]
        return f"{self.op}( " + ", ".join(parts) + ")"

    @property
    def primary(self) -> str:
        """The first plain image, used for display names and fallbacks."""
        first = self.args[0]
        return first.primary if isinstance(first, ImageProgram) else first


def plain_image(name: str) -> ImageProgram:
    name = normalize(name)
    for extension in _IMAGE_EXTENSIONS:
        if name.endswith(extension):
            name = name[: -len(extension)]
            break
    return ImageProgram("", (name,))


def parse_image_program(cursor: TokenCursor) -> ImageProgram | None:
    token = cursor.next()
    if token is None or token.text in ("{", "}"):
        return None
    word = token.text.lower()
    signature = IMAGE_PROGRAMS.get(word)
    follow = cursor.peek()
    if signature is None or follow is None or follow.text != "(":
        return plain_image(token.text)
    cursor.next()
    args: list[ImageProgram | str] = []
    for index, kind in enumerate(signature):
        if index and not cursor.accept(","):
            break
        if word == "add" and index == 1 and _at_number(cursor):
            # add( image, r, g, b, a) offsets by a constant instead.
            args.append(_number_text(cursor))
            while cursor.accept(","):
                args.append(_number_text(cursor))
            break
        if kind == "i":
            image = parse_image_program(cursor)
            if image is None:
                return None
            args.append(image)
        else:
            args.append(_number_text(cursor))
    while (token := cursor.next()) is not None and token.text != ")":
        pass
    return ImageProgram(word, tuple(args)) if args else None


def _at_number(cursor: TokenCursor) -> bool:
    token = cursor.peek()
    return token is not None and (token.type == TT_NUMBER or token.text == "-")


def _number_text(cursor: TokenCursor) -> str:
    sign = "-" if cursor.accept("-") else ""
    token: Token | None = cursor.peek()
    if token is None or token.type != TT_NUMBER:
        return sign
    cursor.next()
    return sign + token.text


#: Images the engine generates itself, as constant colors.
BUILTIN_IMAGES = {
    "_white": (1.0, 1.0, 1.0, 1.0),
    "_black": (0.0, 0.0, 0.0, 1.0),
    "_blackalphaone": (0.0, 0.0, 0.0, 1.0),
    "_flat": (0.5, 0.5, 1.0, 1.0),
    "_default": (0.5, 0.5, 0.5, 1.0),
    "_gray": (0.5, 0.5, 0.5, 1.0),
    "_quadratic": (0.5, 0.5, 0.5, 1.0),
}


def builtin_color(program: ImageProgram) -> tuple[float, float, float, float] | None:
    """The constant color of an engine image such as ``_white``, else None."""
    return None if program.op else BUILTIN_IMAGES.get(program.args[0])  # type: ignore[arg-type]


def compressed_name(program: str) -> str:
    """Path of the baked DDS for a canonical image program string."""
    folders: list[str] = []
    start = 0
    for index, char in enumerate(program[:128]):
        if char in "/\\(" and len(folders) < 4:
            part = program[start:index].lstrip(" ").replace(")", "").replace(",", "")
            folders.append(part)
            start = index + 1
    raw = program.encode("latin-1", "replace")
    a, b, c, d = struct.unpack("<4I", hashlib.md5(raw).digest())
    return "generated/dds/" + "".join(f + "/" for f in folders) + f"{a ^ b ^ c ^ d}b{len(raw)}.dds"


class ImageResolver:
    """Finds the shipped file for an image program."""

    def __init__(self, fs: GameFS) -> None:
        self.fs = fs
        self._by_hash: dict[str, str] = {}
        for name in fs.names("generated/dds/", ".dds"):
            self._by_hash[name.rsplit("/", 1)[1]] = name

    def find(self, image: ImageProgram) -> str | None:
        """Path of the image, or of its main source when the bake is missing."""
        return self._find_exact(image) or (
            self._find_exact(plain_image(image.primary)) if image.op else None
        )

    def cube_faces(self, image: ImageProgram) -> dict[str, str] | None:
        """Paths of a native cube map's faces, keyed ``px``, ``nx``, ..."""
        faces = {
            face: f"{image.primary}_{face}.tga" for face in ("px", "nx", "py", "ny", "pz", "nz")
        }
        return faces if all(name in self.fs for name in faces.values()) else None

    def _find_exact(self, image: ImageProgram) -> str | None:
        text = image.text
        for candidate in (text, *_spellings(text)):
            name = self._by_hash.get(compressed_name(candidate).rsplit("/", 1)[1])
            if name:
                return name
        if not image.op:
            for extension in (".dds", ".tga", ".jpg", ".png"):
                if text + extension in self.fs:
                    return text + extension
        return None


def _spellings(text: str):
    """Extensions are normally removed before hashing, but not in every caller."""
    if "(" not in text:
        yield text + ".tga"
        # A few decls repeat the extension.
        yield plain_image(text).text
