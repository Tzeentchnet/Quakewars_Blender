"""Virtual file system over an ETQW ``base`` folder: loose files plus ``.pk4``.

Later paks override earlier ones and loose files override every pak, matching
the engine's search order. Lookups are case-insensitive with forward slashes.
"""

from __future__ import annotations

import os
import re
import threading
import zipfile
from collections.abc import Iterator
from pathlib import Path

_IGNORED_LOOSE = (".pk4", ".dll", ".so", ".exe", ".log")


def normalize(path: str) -> str:
    path = path.replace("\\", "/").lower()
    path = re.sub(r"/{2,}", "/", path)
    return path.strip("/")


class GameFS:
    """Case-insensitive view of one or more game directories."""

    def __init__(self, *roots: str | os.PathLike[str]) -> None:
        self.roots = [Path(root) for root in roots]
        self._paks: list[zipfile.ZipFile] = []
        self._index: dict[str, tuple[int, object]] = {}
        # ZipFile shares one file handle between readers.
        self._lock = threading.Lock()
        for root in self.roots:
            self._add_root(root)
        if not self._paks and not self._index:
            raise FileNotFoundError(
                "No .pk4 files found in " + ", ".join(str(r) for r in self.roots)
            )

    def _add_root(self, root: Path) -> None:
        if not root.is_dir():
            raise FileNotFoundError(f"Game folder does not exist: {root}")
        loose: list[tuple[str, Path]] = []
        paks: list[Path] = []
        for folder, _dirs, names in os.walk(root):
            for name in names:
                path = Path(folder, name)
                if name.lower().endswith(".pk4"):
                    if path.parent == root:
                        paks.append(path)
                elif not name.lower().endswith(_IGNORED_LOOSE):
                    loose.append((normalize(str(path.relative_to(root))), path))
        for pak in sorted(paks, key=lambda p: p.name.lower()):
            archive = zipfile.ZipFile(pak)
            self._paks.append(archive)
            slot = len(self._paks) - 1
            for info in archive.infolist():
                if not info.is_dir():
                    self._index[normalize(info.filename)] = (slot, info)
        for name, path in loose:
            self._index[name] = (-1, path)

    def close(self) -> None:
        for archive in self._paks:
            archive.close()
        self._paks.clear()
        self._index.clear()

    def __contains__(self, name: str) -> bool:
        return normalize(name) in self._index

    def read(self, name: str) -> bytes:
        key = normalize(name)
        try:
            slot, entry = self._index[key]
        except KeyError:
            raise FileNotFoundError(name) from None
        if slot < 0:
            return Path(entry).read_bytes()  # type: ignore[arg-type]
        with self._lock:
            return self._paks[slot].read(entry)  # type: ignore[arg-type]

    def size(self, name: str) -> int:
        """Size in bytes once unpacked."""
        slot, entry = self._index[normalize(name)]
        return os.path.getsize(entry) if slot < 0 else entry.file_size  # type: ignore

    def loose_path(self, name: str) -> Path | None:
        """The on-disk path when ``name`` is a loose file, else None."""
        slot, entry = self._index.get(normalize(name), (0, None))
        return entry if slot < 0 else None  # type: ignore[return-value]

    def names(self, prefix: str = "", suffix: str = "") -> Iterator[str]:
        prefix, suffix = prefix.lower(), suffix.lower()
        for name in self._index:
            if name.startswith(prefix) and name.endswith(suffix):
                yield name

    def fingerprint(self) -> str:
        """Identify this set of paks cheaply, for keying derived caches."""
        parts = []
        for archive in self._paks:
            stat = os.stat(archive.filename)  # type: ignore[arg-type]
            parts.append(f"{Path(archive.filename).name}:{stat.st_size}:{int(stat.st_mtime)}")
        return "|".join(parts)


def find_base_folder(path: str | os.PathLike[str]) -> Path | None:
    """Return the folder holding ``.pk4`` files at or near ``path``.

    Accepts the install folder, its ``base`` folder, or anything inside them.
    """
    current = Path(path)
    if current.is_file():
        current = current.parent
    for folder in (current, *current.parents):
        for candidate in (folder, folder / "base"):
            if candidate.is_dir() and any(candidate.glob("*.pk4")):
                return candidate
    return None
