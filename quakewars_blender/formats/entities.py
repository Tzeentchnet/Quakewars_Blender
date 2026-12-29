"""Map entities (``maps/*.entities``) and entityDef inheritance."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .decl import TT_PUNCTUATION, DeclManager, Token, TokenCursor, parse_key_values, tokenize

Matrix3 = tuple[tuple[float, float, float], ...]
IDENTITY: Matrix3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


@dataclass
class Entity:
    #: Keys written in the map file, lower case.
    spawn_args: dict[str, str]
    #: ``spawn_args`` layered over the entityDef's inherited defaults.
    args: dict[str, str]

    @property
    def name(self) -> str:
        return self.args.get("name", "")

    @property
    def classname(self) -> str:
        return self.args.get("classname", "")

    @property
    def spawnclass(self) -> str:
        return self.args.get("spawnclass", "")

    def vector(self, key: str, default: tuple[float, ...] = (0.0, 0.0, 0.0)) -> tuple[float, ...]:
        return parse_floats(self.args.get(key, ""), len(default)) or default

    def number(self, key: str, default: float = 0.0) -> float:
        values = parse_floats(self.args.get(key, ""), 1)
        return values[0] if values else default

    def axis(self) -> Matrix3:
        """Entity axes as rows: forward, left, up (``idMat3``)."""
        rotation = parse_floats(self.args.get("rotation", ""), 9)
        if rotation:
            return (rotation[0:3], rotation[3:6], rotation[6:9])  # type: ignore[return-value]
        angles = parse_floats(self.args.get("angles", ""), 3)
        if angles:
            return angles_to_axis(*angles)
        return angles_to_axis(0.0, self.number("angle"), 0.0)


def parse_floats(text: str, count: int) -> tuple[float, ...] | None:
    parts = text.split()
    if len(parts) < count:
        return None
    try:
        return tuple(float(p) for p in parts[:count])
    except ValueError:
        return None


def angles_to_axis(pitch: float, yaw: float, roll: float) -> Matrix3:
    """``idAngles::ToMat3``: rows are forward, left and up."""
    sp, cp = math.sin(math.radians(pitch)), math.cos(math.radians(pitch))
    sy, cy = math.sin(math.radians(yaw)), math.cos(math.radians(yaw))
    sr, cr = math.sin(math.radians(roll)), math.cos(math.radians(roll))
    return (
        (cp * cy, cp * sy, -sp),
        (sr * sp * cy - cr * sy, sr * sp * sy + cr * cy, sr * cp),
        (cr * sp * cy + sr * sy, cr * sp * sy - sr * cy, cr * cp),
    )


def parse_entities(text: str, decls: DeclManager | None = None) -> list[Entity]:
    cursor = TokenCursor(tokenize(text))
    entities = []
    while (token := cursor.peek()) is not None:
        if token.text != "{" or token.type != TT_PUNCTUATION:
            cursor.next()
            continue
        spawn_args = parse_key_values([Token("{", TT_PUNCTUATION), *cursor.block()])
        defaults = entity_def(decls, spawn_args.get("classname", "")) if decls else {}
        entities.append(Entity(spawn_args, {**defaults, **spawn_args}))
    return entities


def entity_def(decls: DeclManager, name: str, _depth: int = 0) -> dict[str, str]:
    """Key/value pairs of an entityDef including everything it inherits."""
    tokens = decls.tokens("entitydef", name) if name and _depth < 32 else None
    if tokens is None:
        return {}
    start = next((i for i, t in enumerate(tokens) if t.text == "{"), len(tokens))
    own = parse_key_values(tokens[start:])
    merged: dict[str, str] = {}
    # "inherit", "inherit2", ... apply in order, then the def's own keys win.
    for key in sorted(k for k in own if k.startswith("inherit")):
        merged.update(entity_def(decls, own[key], _depth + 1))
    merged.update((k, v) for k, v in own.items() if not k.startswith("inherit"))
    return merged
