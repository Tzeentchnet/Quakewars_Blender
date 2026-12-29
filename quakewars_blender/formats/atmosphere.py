"""Atmosphere decls: sun, fog and sky of a map."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .decl import DeclManager, TokenCursor

Vector = tuple[float, float, float]


@dataclass
class Atmosphere:
    name: str
    sun_direction: Vector = (0.0, 0.0, 1.0)  # towards the sun
    sun_color: Vector = (1.0, 1.0, 1.0)
    fog_color: Vector = (0.5, 0.5, 0.5)
    fog_half_distance: float = 0.0
    sky_gradient: str = ""
    ambient: str = ""  # an ambientCubeMap decl
    cloud_materials: list[str] = field(default_factory=list)


def load_atmosphere(decls: DeclManager, name: str) -> Atmosphere | None:
    tokens = decls.tokens("atmosphere", name) if name else None
    if tokens is None:
        return None
    result = Atmosphere(name)
    cursor = TokenCursor(tokens)
    while (token := cursor.next()) is not None:
        word = token.text.lower()
        if word == "sundir":
            result.sun_direction = _vector(cursor, result.sun_direction)
        elif word == "suncolor":
            result.sun_color = _vector(cursor, result.sun_color)
        elif word == "fogcolor":
            result.fog_color = _vector(cursor, result.fog_color)
        elif word == "fogdisthalf":
            result.fog_half_distance = _number(cursor)
        elif word == "skygradientimage":
            result.sky_gradient = cursor.next_text()
        elif word == "ambientcubemap":
            result.ambient = cursor.next_text()
        elif word == "cloudlayer":
            result.cloud_materials.append(cursor.next_text())
    return result


@dataclass
class AmbientLight:
    """Fill light that depends only on the direction a surface faces."""

    directions: np.ndarray  # N x 3, towards each light
    colors: np.ndarray  # N x 3 display values
    brightness: float = 1.0

    def color(self, normals: np.ndarray) -> np.ndarray:
        """Display color of a white surface with each unit normal."""
        facing = np.clip(normals @ self.directions.T, 0.0, None)
        return np.minimum(facing @ self.colors, 1.0) * self.brightness


def load_ambient(decls: DeclManager, name: str) -> AmbientLight | None:
    tokens = decls.tokens("ambientcubemap", name) if name else None
    if tokens is None:
        return None
    lights: list[tuple[Vector, Vector]] = []
    brightness = 1.0
    cursor = TokenCursor(tokens)
    while (token := cursor.next()) is not None:
        word = token.text.lower()
        if word == "brightness":
            brightness = _number(cursor)
        elif word == "ambientlight" and cursor.accept("{"):
            direction, color, used = (0.0, 0.0, 1.0), (0.0, 0.0, 0.0), True
            while (token := cursor.next()) is not None and token.text != "}":
                word = token.text.lower()
                if word == "color":
                    color = (_number(cursor), _number(cursor), _number(cursor))
                elif word == "direction":
                    direction = (_number(cursor), _number(cursor), _number(cursor))
                elif word == "ambient":
                    used = _number(cursor) != 0
            if used:
                lights.append((direction, color))
    if not lights:
        return None
    directions, colors = (np.array(column, dtype=np.float64) for column in zip(*lights))
    return AmbientLight(directions, colors, brightness)


def _number(cursor: TokenCursor) -> float:
    sign = -1.0 if cursor.accept("-") else 1.0
    try:
        return sign * float(cursor.next_text())
    except ValueError:
        return 0.0


def _vector(cursor: TokenCursor, default: Vector) -> Vector:
    if not cursor.accept("("):
        return default
    x, y, z = _number(cursor), _number(cursor), _number(cursor)
    cursor.accept(")")
    return x, y, z
