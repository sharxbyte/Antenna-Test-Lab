"""How long a mesh takes to get ready after it is read, from its face count, measured on this computer.

A load is simplified on the way in only when this estimate passes LIMIT, and then only down to the face count that
brings it under (user, 2026-12-14). The rate starts from SEED and is refreshed from every large load, stored per computer.
"""
import json

from .const import user_dir

LIMIT = 35.0                 # seconds a load may take before the mesh is thinned on the way in
SEED = 5e-6                  # seconds per face, measured 2026-12-14 on the development PC: Cessna 4.0, F-16 4.7, Eclipse 4.3
                             # per million faces read, repaired and drawn; the Enyaq 20.1, slowed by its 3,935 slivers
LEAST = 200_000              # loads smaller than this are too short to measure the rate from
FILE = "load_time.json"


def per_face():
    try:
        return float(json.loads((user_dir() / FILE).read_text(encoding="utf-8"))["per_face"])
    except FileNotFoundError:
        return SEED


def estimate(faces):
    """Seconds to repair, turn and draw a mesh of this many faces."""
    return faces * per_face()


def most_faces():
    """The most faces a load keeps within LIMIT."""
    return int(LIMIT / per_face())


def record(faces, seconds):
    """A finished load: blend its rate into the stored one."""
    if faces < LEAST or seconds <= 0:
        return
    rate = .5 * per_face() + .5 * seconds / faces
    (user_dir() / FILE).write_text(json.dumps({"per_face": rate}), encoding="utf-8")
