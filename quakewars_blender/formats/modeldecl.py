"""Model, skin and stuffType decls: which files make up a game object."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import NamedTuple

from .animb import animb_path
from .decl import DeclManager, TokenCursor, parse_key_values
from .entities import entity_def


class FrameEvent(NamedTuple):
    """Something the game does while an animation plays, such as a footstep."""

    #: A frame counted from 1, or ``begin``, ``start``, ``finish`` or ``end``.
    when: str
    command: str

    def frame(self, num_frames: int) -> int:
        if self.when.isdigit():
            return int(self.when)
        return num_frames if self.when in ("end", "finish") else 1


@dataclass
class ModelAnim:
    #: ``.md5anim`` files; several files are random variants.
    files: list[str]
    events: list[FrameEvent] = field(default_factory=list)


@dataclass
class ModelDecl:
    """A skinned mesh and its named animations."""

    name: str
    mesh: str = ""
    skin: str = ""
    offset: tuple[float, float, float] = (0.0, 0.0, 0.0)
    #: Animations by name. Names inside groups start with the groups' names.
    anims: dict[str, ModelAnim] = field(default_factory=dict)

    def events_for(self, path: str) -> list[FrameEvent]:
        """Events of the first animation that plays the file at ``path`` and has any."""
        for anim in self.anims.values():
            if anim.events and any(animb_path(file) == path for file in anim.files):
                return anim.events
        return []


def _body(decls: DeclManager, kind: str, name: str) -> TokenCursor | None:
    tokens = decls.tokens(kind, name) if name else None
    if tokens is None:
        return None
    cursor = TokenCursor(tokens)
    while (token := cursor.peek()) is not None and token.text != "{":
        cursor.next()
    cursor.accept("{")
    return cursor


def load_model_decl(decls: DeclManager, name: str, _depth: int = 0) -> ModelDecl | None:
    cursor = _body(decls, "model", name)
    if cursor is None:
        return None
    model = ModelDecl(name)
    while (token := cursor.next()) is not None and token.text != "}":
        word = token.text.lower()
        if word == "inherit":
            parent = cursor.next_text()
            base = load_model_decl(decls, parent, _depth + 1) if _depth < 16 else None
            if base is not None:
                model = ModelDecl(name, base.mesh, base.skin, base.offset, base.anims)
        elif word == "mesh":
            model.mesh = cursor.next_text()
        elif word == "skin":
            model.skin = cursor.next_text()
        elif word == "offset":
            model.offset = _vector(cursor)
        elif word == "anim":
            _read_anim(cursor, model, "")
        elif word == "animgroup":
            _read_group(cursor, model, "")
        elif token.text == "{":
            cursor.pos -= 1
            cursor.block()
    return model


def _vector(cursor: TokenCursor) -> tuple[float, float, float]:
    values = []
    sign = 1.0
    cursor.accept("(")
    while (token := cursor.next()) is not None and token.text != ")":
        if token.text == "-":
            sign = -1.0
            continue
        values.append(sign * float(token.text))
        sign = 1.0
    x, y, z = (values + [0.0, 0.0, 0.0])[:3]
    return x, y, z


def _read_anim(cursor: TokenCursor, model: ModelDecl, prefix: str) -> None:
    name = cursor.next_text()
    anim = ModelAnim([cursor.next_text()])
    while cursor.accept(","):
        anim.files.append(cursor.next_text())
    model.anims[prefix + name] = anim
    token = cursor.peek()
    if token is not None and token.text == "{":
        body = TokenCursor(cursor.block())
        while (token := body.next()) is not None:
            if token.text.lower() == "frame":  # other words are hints for bots
                when = body.next_text().lower()
                command = " ".join(t.text for t in body.rest_of_line())
                anim.events.append(FrameEvent(when, command))


def _read_group(cursor: TokenCursor, model: ModelDecl, prefix: str) -> None:
    prefix += cursor.next_text() + "/"
    while (token := cursor.next()) is not None and token.text != "{":
        pass  # aliases of the same group
    while (token := cursor.next()) is not None and token.text != "}":
        word = token.text.lower()
        if word == "anim":
            _read_anim(cursor, model, prefix)
        elif word == "animgroup":
            _read_group(cursor, model, prefix)


class Skin:
    """Material replacements; ``*`` replaces everything not named explicitly."""

    def __init__(self, name: str, mapping: dict[str, str]) -> None:
        self.name = name
        self.mapping = mapping

    def remap(self, material: str) -> str:
        key = material.lower()
        return self.mapping.get(key) or self.mapping.get("*") or material


def load_skin(decls: DeclManager, name: str) -> Skin | None:
    cursor = _body(decls, "skin", name)
    if cursor is None:
        return None
    mapping: dict[str, str] = {}
    while (token := cursor.next()) is not None and token.text != "}":
        if token.text.lower() == "model":
            cursor.next()  # models the editor offers this skin for
            continue
        mapping[token.text.lower()] = cursor.next_text()
    return Skin(name, mapping)


def stuff_models(decls: DeclManager, name: str) -> list[str]:
    """Models that instances of a stuffType choose from."""
    cursor = _body(decls, "stufftype", name)
    models: list[str] = []
    if cursor is not None:
        while (token := cursor.next()) is not None and token.text != "}":
            if token.text.lower() == "model":
                models.append(cursor.next_text())
    return models


class ClimateSkins:
    """The skins that dress vehicles, soldiers and turrets for a map's climate.

    Their models only name placeholder materials such as ``dummy/metal/shader1``.
    """

    def __init__(self, decls: DeclManager, climate: str) -> None:
        """``climate`` is a map name, ``arctic`` or ``temperate``."""
        self._decls = decls
        # Tables of single maps leave out vehicles that the map does not use, and
        # some arctic skins were never shipped.
        self._tables = []
        for table in (climate.lower(), "temperate"):
            tokens = decls.tokens("stringmap", f"climate_skins_{table}") or []
            start = next((i for i, t in enumerate(tokens) if t.text == "{"), 0)
            self._tables.append(parse_key_values(tokens[start:]))
        self._keys: dict[str, str] | None = None

    def by_key(self, key: str) -> Skin | None:
        """The skin for an entity's ``climate_skin_key``."""
        for table in self._tables:
            skin = load_skin(self._decls, table.get(f"skin_{key.lower()}", ""))
            if skin is not None:
                return skin
        return None

    def by_model(self, model: str) -> Skin | None:
        """The skin that the entities using a model decl would wear."""
        if self._keys is None:
            self._keys = {}
            for name in self._decls.names("entitydef"):
                args = entity_def(self._decls, name)
                key = args.get("climate_skin_key")
                if key and args.get("model"):
                    self._keys.setdefault(args["model"].lower(), key)
        lowered = model.lower()
        key = self._keys.get(lowered)
        if key is None and lowered.startswith("models/players/gdf"):
            key = "gdf"
        elif key is None and lowered.startswith(("viewmodel_", "gdf_parachute_cockpit")):
            key = "weapon_gdf"  # the soldier's arms
        return self.by_key(key) if key else None
