"""3D diagrams: the model says what is where, the app draws it (desktop/web/js/scene3d.js). Checked here, so that a mistake
comes back to the model in words."""
from __future__ import annotations

import json
import re

SHAPES = ("box", "sphere", "cylinder", "cone", "torus", "plane", "capsule", "text")
MOVES = ("none", "spin", "pulse", "bob", "orbit")
COLORS = {"blue": "#5aa9ff", "lightblue": "#7cc4ff", "cyan": "#4fd8e0", "teal": "#3cc6a8", "green": "#5fd39a", "yellow": "#f5d76e", "orange": "#f2a65a",
          "red": "#ff6b6b", "pink": "#ff8fc7", "purple": "#a58bff", "violet": "#c08bff", "white": "#e6e9ef", "grey": "#8a93a6", "gray": "#8a93a6",
          "black": "#1a1f29", "gold": "#e8c26e", "silver": "#c0c7d2", "brown": "#a87a52"}
TURNS = list(COLORS.values())[:10]
MATH = {"sin", "cos", "tan", "exp", "log", "sqrt", "abs", "pow", "atan", "atan2", "sinh", "cosh", "tanh", "floor", "ceil", "min", "max", "pi", "e", "x", "y", "t"}


def _color(value, otherwise: str) -> str:
    c = str(value or "").strip().lower()
    if c and c not in COLORS and not re.fullmatch(r"#[0-9a-f]{6}", c):
        raise ValueError(f"unknown color {c!r}: use {', '.join(COLORS)} or #rrggbb")
    return COLORS.get(c, c) or otherwise


def _three(value, otherwise: list, what: str) -> list[float]:
    if value is None:
        return otherwise
    value = value if isinstance(value, list) else [value] * 3
    try:
        numbers = [max(-200.0, min(200.0, float(v))) for v in value[:3]]
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a list of 3 numbers") from None
    return numbers + otherwise[len(numbers):]


def checked(objects, links=None, surface=None) -> str:
    """The scene as the app draws it, in JSON. A ValueError says everything that is wrong."""
    things, lines, wrong = {}, [], []
    for i, o in enumerate((objects or [])[:300]):
        try:
            if not isinstance(o, dict):
                raise ValueError("must be an object")
            name, shape, copies = str(o.get("id") or f"o{i}"), str(o.get("shape") or "box").lower(), int(o.get("repeat") or 1)
            if name in things:
                raise ValueError("this id is there twice")
            if shape not in SHAPES:
                raise ValueError(f"shape must be one of {', '.join(SHAPES)}")
            if not 1 <= copies <= 64:
                raise ValueError("repeat must be 1 to 64")
            things[name] = {"id": name, "shape": shape, "position": _three(o.get("position"), [0, 0, 0], "position"), "size": _three(o.get("size"), [1, 1, 1], "size"),
                            "color": _color(o.get("color"), TURNS[len(things) % len(TURNS)]), "label": str(o.get("label") or "")[:80], "repeat": copies,
                            "spacing": _three(o.get("spacing"), [1.2, 0, 0], "spacing"), "opacity": max(0.1, min(1.0, float(o.get("opacity") or 1))),
                            "animate": o["animate"] if o.get("animate") in MOVES else "none"}
        except (TypeError, ValueError) as exc:
            wrong.append(f"object {o.get('id', i) if isinstance(o, dict) else i}: {exc}")
    for i, k in enumerate((links or [])[:400]):
        try:
            a, b = str(k["from"]), str(k["to"])
            if gone := [n for n in (a, b) if n not in things]:
                raise ValueError(f"no object has the id {gone[0]!r}")
            lines.append({"from": a, "to": b, "label": str(k.get("label") or "")[:60], "color": _color(k.get("color"), "#8a93a6"), "flow": k.get("flow") is True, "all_copies": k.get("all_copies") is True})
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            wrong.append(f"link {i}: {exc if isinstance(exc, ValueError) else 'needs from and to'}")
    if surface:
        try:
            z = str(surface["z"]).lower().replace("**", "^")
            if not re.fullmatch(r"[\sa-z0-9.+\-*/()^,]{1,300}", z) or not set(re.findall(r"[a-z]\w*", z)) <= MATH:
                raise ValueError("z may only be math with x, y, t and " + ", ".join(sorted(MATH - {"x", "y", "t"})))
            surface = {"z": z, "range": max(0.5, min(50.0, float(surface.get("range") or 5))), "color": _color(surface.get("color"), "#7cc4ff")}
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            wrong.append(f"surface: {exc if isinstance(exc, ValueError) else 'needs z, a formula'}")
    if wrong:
        raise ValueError("Not shown. Fix this: " + "; ".join(wrong[:12]))
    if not things and not surface:
        raise ValueError("There is nothing to show: give objects or a surface.")
    return json.dumps({"objects": list(things.values()), "links": lines, "surface": surface or None}, ensure_ascii=False)
