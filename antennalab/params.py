"""Lengths and numbers written as formulas, such as "0.48 * wavelength" or "5.5 in + gap". Parsed, never run as code.

Results are in metres and plain numbers. Names always known: f (MHz) and wavelength (m).
"""
from __future__ import annotations

import ast
import math
import re

UNITS = {"mm": 1e-3, "cm": 1e-2, "m": 1.0, "km": 1e3, "in": .0254, '"': .0254, "ft": .3048, "'": .3048, "mil": 2.54e-5, "deg": 1.0}
# the ways people write them, in any case; each maps to a key of UNITS
SPELLED = {"millimetre": "mm", "millimetres": "mm", "millimeter": "mm", "millimeters": "mm", "centimetre": "cm", "centimetres": "cm",
           "centimeter": "cm", "centimeters": "cm", "metre": "m", "metres": "m", "meter": "m", "meters": "m", "kilometre": "km",
           "kilometres": "km", "kilometer": "km", "kilometers": "km", "inch": "in", "inches": "in", "foot": "ft", "feet": "ft",
           "mils": "mil", "degree": "deg", "degrees": "deg", "°": "deg", **{k: k for k in UNITS}}
FUNCS = {"sqrt": math.sqrt, "sin": lambda x: math.sin(math.radians(x)), "cos": lambda x: math.cos(math.radians(x)),
         "tan": lambda x: math.tan(math.radians(x)), "log": math.log, "log10": math.log10, "abs": abs, "min": min, "max": max, "round": round}
_OPS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b,
        ast.Pow: lambda a, b: a ** b, ast.Mod: lambda a, b: a % b}
_NUM = r"((?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)"
_WORDS = "|".join(re.escape(k) for k in sorted(SPELLED, key=len, reverse=True))
_UNIT = re.compile(rf"(?<![\w.]){_NUM}\s*({_WORDS})(?![\w])", re.IGNORECASE)
_FEET_INCHES = re.compile(rf"(?<![\w.]){_NUM}\s*(?:'|ft|foot|feet)\s*{_NUM}\s*(?:\"|in|inch|inches)(?![\w])", re.IGNORECASE)   # 8' 9" or 8 ft 9 in
CONST = {"pi": math.pi}


def _tree(text):
    s = _FEET_INCHES.sub(lambda m: f"({m[1]}*{UNITS['ft']!r}+{m[2]}*{UNITS['in']!r})", str(text).strip())
    s = _UNIT.sub(lambda m: f"({m[1]}*{UNITS[SPELLED[m[2].lower()]]!r})", s).replace("^", "**").replace("λ", "wavelength")
    if not s:
        raise ValueError("A value is missing")
    try:
        return ast.parse(s, mode="eval").body
    except SyntaxError:
        raise ValueError(f'"{text}" is not a number or a formula') from None


def names_in(text):
    return {n.id for n in ast.walk(_tree(text)) if isinstance(n, ast.Name)} - set(FUNCS)


def _eval(n, look, text):
    if isinstance(n, ast.Constant) and type(n.value) in (int, float):
        return n.value
    if isinstance(n, ast.Name):
        return CONST[n.id] if n.id in CONST else look(n.id)
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
        v = _eval(n.operand, look, text)
        return -v if isinstance(n.op, ast.USub) else v
    if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
        a, b = _eval(n.left, look, text), _eval(n.right, look, text)
        if isinstance(n.op, ast.Pow) and abs(b) > 20:
            raise ValueError(f'"{text}": the power is too large')
        return _OPS[type(n.op)](a, b)
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCS and not n.keywords:
        return FUNCS[n.func.id](*[_eval(a, look, text) for a in n.args])
    raise ValueError(f'"{text}" holds something that is not allowed in a formula')


def _number(tree, look, text):
    try:
        v = float(_eval(tree, look, text))
    except ZeroDivisionError:
        raise ValueError(f'"{text}" divides by zero') from None
    except (OverflowError, TypeError):
        raise ValueError(f'"{text}" has no usable value') from None
    if not math.isfinite(v):
        raise ValueError(f'"{text}" has no usable value')
    return v


def evaluate(text, known=None):
    """The value of one formula. known: {name: number}."""
    known = known or {}

    def look(name):
        if name not in known:
            raise ValueError(f'"{name}" is not a known name')
        return known[name]
    return _number(_tree(text), look, text)


def resolve(table, freq):
    """{name: number} for {name: formula}, at a frequency in Hz. Formulas may use each other in any order."""
    out = {"f": freq / 1e6, "wavelength": 299_792_458.0 / freq}
    busy = []

    def get(name):
        if name in out:
            return out[name]
        if name not in table:
            raise ValueError(f'"{name}" is not a known name')
        if name in busy:
            raise ValueError("These values depend on each other in a circle: " + ", ".join(busy[busy.index(name):]))
        busy.append(name)
        v = _number(_tree(table[name]), get, table[name])
        busy.pop()
        out[name] = v
        return v
    for k in table:
        get(k)
    return out


def fixed_length(text):
    """The unit of a fixed length such as "205 in", "8' 9\"" or "1.2 m + 3 cm", or None: a formula with names (wavelength,
    other sizes), a bare number, or an angle."""
    t = str(text)
    if not t.strip() or names_in(t):
        return None
    words = [SPELLED[m[2].lower()] for m in _UNIT.finditer(t)] + (["in"] if _FEET_INCHES.search(t) else [])
    words = [{"'": "ft", '"': "in"}.get(w, w) for w in words if w != "deg"]
    if not words or "deg" in [SPELLED[m[2].lower()] for m in _UNIT.finditer(t)]:
        return None
    return words[0]


def scaled(text, k):
    """A fixed length times k, written in its own first unit ("205 in" * 0.5 is "102.5 in"); anything else unchanged."""
    u = fixed_length(text)
    if u is None:
        return str(text)
    v = evaluate(text) * k / UNITS[u]
    return f"{v:.6g} {u}"


_WAVES = re.compile(rf"\s*{_NUM}\s*\*\s*(?:wavelength|λ)\s*")


def times(text, k):
    """A formula k times as large, written as simply as it allows: "205 in" * 2 is "410 in", "0.239 * wavelength" * 2 is
    "0.478 * wavelength", anything else is wrapped: "2 * (len1 - gap)"."""
    t = str(text).strip()
    if fixed_length(t):
        return scaled(t, k)
    if m := _WAVES.fullmatch(t):
        return f"{float(m[1]) * k:.6g} * wavelength"
    if re.fullmatch(_NUM, t):
        return f"{float(t) * k:.6g}"
    return f"{k:g} * ({t})"


def show(metres, unit="m"):
    """A length in the unit people would use for it."""
    if unit == "ft":
        inches = metres / .0254
        return f"{inches:.4g} in" if abs(inches) < 36 else f"{inches / 12:.4g} ft"
    a = abs(metres)
    return f"{metres * 1000:.4g} mm" if a < .1 else f"{metres * 100:.4g} cm" if a < 1 else f"{metres:.5g} m"
