"""One 3D RCS pattern (sphere.all_directions) for every tab: what it was worked out for, and its file.

The project keeps the last one in results["study_all"] = dict(key, data, scan), and the ones before it, for other models or
frequencies, in results["patterns"]. The Small Scale Range and Radar Profile both read and fill them, and the Large Test Range
takes its echoes from them, so none repeats the others' work (user, 2026-12-15)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import numpy as np

NAME, OLDER, SUFFIX = "study_all", "patterns", ".rcsecho"
POINTS = 2500                                  # directions a pattern is worked out in when a tab has to make one itself
KEPT = 8                                       # patterns kept beside the last one
FILTER = "3D RCS patterns (*.rcsecho)"
_shapes = []                                   # (model, hash) of the last few shapes: one of millions of faces takes a while


def _shape(m):
    for q, h in _shapes:
        if q is m:
            return h
    size = max(float(np.ptp(m.V, axis=0).max()), 1e-12) if len(m.V) else 1.0
    h = hashlib.sha1()
    for a in (np.round((m.V - m.V.min(0)) / size * 1e6).astype(np.int64) if len(m.V) else m.V, m.F, m.face_stack,
              np.round(np.asarray(m.face_dir) * 1e6).astype(np.int64)):
        h.update(np.ascontiguousarray(a).tobytes())
    h.update(f"{size:.6g}".encode())
    _shapes.insert(0, (m, h.hexdigest()))
    del _shapes[4:]
    return _shapes[0][1]


def _words(o):
    """Every text inside nested plain values."""
    if isinstance(o, dict):
        return set().union(*map(_words, o.values())) if o else set()
    if isinstance(o, (list, tuple)):
        return set().union(*map(_words, o)) if o else set()
    return {o} if isinstance(o, str) else set()


def _made_of(p, m):
    """(stacks as plain values, openings as plain values, {name: material} of the materials in them)."""
    from .project import _pack_stack
    arrays = {}

    def put(n, j, a):
        k = hashlib.sha1(np.ascontiguousarray(a).tobytes()).hexdigest()
        arrays[k] = a
        return k
    stacks = [{k: v for k, v in _pack_stack(s, put, True).items() if k != "name"} for s in m.stacks]
    cuts = [{a: b for a, b in f.items() if a not in ("jet", "recovery", "name")} for f in m.features]
    lib = p.mats()
    return stacks, cuts, {k: lib[k] for k in sorted((_words(stacks) | _words(cuts)) & set(lib))}


def key(p, model_id, f, sonar=False, pol="V"):
    """Changes whenever anything the pattern depends on changes, and only then."""
    m = p.flown(model_id)
    if m is None:
        return None
    stacks, cuts, mats = _made_of(p, m)
    water = p.sound_speed() if sonar else None
    words = json.dumps([_shape(m), stacks, cuts, [q.to_dict() for q in mats.values()], f"{f:.9g}", bool(sonar), None if sonar else pol,
                        water, bool(p.calc["edges"]), bool(p.calc["bounces"])], sort_keys=True, default=str)
    return hashlib.sha1(words.encode()).hexdigest()


def entry(p, model_id, r, asked, scan=None):
    """The pattern r as the project keeps it. asked: how many directions it was worked out for."""
    e = dict(key=key(p, model_id, r["freq"], r["sonar"], r["pol"]), data=dict(r, model_id=model_id, asked=int(asked)))
    if scan is not None:
        e["scan"] = scan
    return e


def keep(p, e):
    """Make e the project's present pattern. The one before it stays, unless e is the same one worked out again."""
    had = [x for x in (p.results.get(NAME), *p.results.get(OLDER, [])) if x and x is not e and x["key"] != e["key"]]
    p.results[NAME] = e
    p.results[OLDER] = had[:KEPT]


def find(p, model_id, f, sonar=False, pol="V"):
    """The kept pattern for exactly this model as it is now, its layers, this frequency and the project's settings, or None."""
    k = None
    for e in (p.results.get(NAME), *p.results.get(OLDER, [])):
        r = e and e["data"]
        if r and r.get("model_id") == model_id and bool(r["sonar"]) == bool(sonar) and (sonar or r["pol"] == pol) and np.isclose(r["freq"], f, rtol=1e-8, atol=0):
            k = k or key(p, model_id, f, sonar, pol)
            if e["key"] == k:
                return e
    return None


def toward(r, d):
    """Echo area (m2) of the pattern r toward unit directions d (n, 3), from the model to the sensor in its own axes: the corners of
    the triangle of directions that d falls in, weighted in dB."""
    P, T, s = np.asarray(r["dirs"], float), np.asarray(r["tris"]), np.log(np.maximum(np.asarray(r["sigma"], float), 1e-30))
    a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    n = np.cross(b - a, c - a)
    n = n / np.einsum("ij,ij->i", n, a)[:, None]               # n . x = 1 on the triangle's plane
    d, out = np.atleast_2d(np.asarray(d, float)), []
    for q in np.array_split(d, max(1, int(np.ceil(len(d) * len(T) / 2e7)))):
        i = (q @ n.T).argmax(1)                                # the web is convex: the plane the ray meets first is the one it leaves by
        w = np.linalg.solve(np.stack([a[i], b[i], c[i]], 2), q[..., None])[..., 0]
        w = np.clip(w, 0, None)
        out.append(np.exp((w * s[T[i]]).sum(1) / w.sum(1)))
    return np.concatenate(out)


def turntable(r):
    """The echo round the turntable, −180° to 180°, from the pattern's level ring."""
    az = (np.asarray(r["ring"]) + 180) % 360 - 180
    o = np.argsort(az)
    s = np.asarray(r["top"], float)[o]
    s = np.append(s, s[0])
    return dict(angles=np.append(az[o], 180.0), sigma=s, full=s)


def save(path, p, e):
    """The pattern with the model it belongs to, its layers and own materials: enough to open it in any project."""
    from .project import Project
    m = p.model(e["data"]["model_id"])
    used = _made_of(p, m)[2]
    site = replace(p.site, map=None, cover_grid=None) if e["data"]["sonar"] else Project().site
    Project(site=site, models=[m], materials={k: v for k, v in p.materials.items() if k in used},
            calc=dict(p.calc), results={NAME: e}, next_id=m.id + 1).save(Path(path))


def load(path):
    """The small project that save wrote."""
    from .project import Project
    q = Project.load(path)
    e = q.results.get(NAME)
    if not e or not q.models or q.model(e["data"].get("model_id")) is None:
        raise ValueError(f"{Path(path).name} holds no 3D RCS pattern")
    return q


def merge(p, q):
    """Put q's pattern (load) into p. The model in p it belongs to is used; without one, the file's is added.
    Returns (entry, whether the model was added). p's edge and bounce settings become the pattern's."""
    e = q.results[NAME]
    r, m = e["data"], q.model(e["data"]["model_id"])
    look = (r["freq"], r["sonar"], r["pol"])
    p.calc = dict(p.calc, edges=q.calc["edges"], bounces=q.calc["bounces"])
    e["key"] = key(q, m.id, *look)                     # worked out anew: an older version may have made it otherwise
    at = next((o.id for o in p.models if key(p, o.id, *look) == e["key"]), None)
    added = at is None
    if added:
        own = dict(q.materials)
        for k in list(own):                            # a material of the same name here may be another one
            if k in p.mats() and p.mats()[k].to_dict() != own[k].to_dict():
                new = f"{k} ({m.name})"
                own[new] = replace(own.pop(k), name=new)
                m = replace(m, stacks=[replace(s, base=new if s.base == k else s.base,
                                               layers=[replace(l, material=new) if l.material == k else l for l in s.layers]) for s in m.stacks])
        at = p.new_id()
        p.materials = {**p.materials, **own}
        p.models.append(replace(m, id=at))
        if not r["sonar"]:
            e["key"] = key(p, at, *look)
    e["data"] = dict(r, model_id=at)
    keep(p, e)
    return e, added
