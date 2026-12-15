"""What the faces of a model are, groups of faces, and joining faces into one flat face.

Every face has a pair of tags: the group it belongs to and the mark it carries, both as places in a list of the model, or -1.
Groups can lie inside other groups. They only help to choose faces, and mean nothing to a calculation.

What a face is comes from its stack for a window, an intake and an exhaust, which have a surface of their own. A control surface
and an intake cover are marks over whatever stack the faces have, so they follow the body's material until they are given another
stack. Faces that are none of these are the body.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from .materials import PEC
from .model import Model, _adjacency, _compact, _twin, both_faces, delete_faces, face_geometry
from .openings import ENGINE_DB, MINE, body_of, build, painted
from .stack import LEFT_OUT, MARKED, Layer, Stack


def faces_of(m: Model, faces):
    """The faces an action takes: both sides while symmetry is on, and none that belong to a cut opening."""
    faces = np.unique(np.asarray(faces, int))
    if not len(faces):
        raise ValueError("Choose the faces first")
    faces = both_faces(m, faces)
    faces = faces[m.opens[faces] < 0]
    if not len(faces):
        raise ValueError(MINE)
    return faces


def named(word, names):
    """The word, with a number where it is taken."""
    names, i = set(names), 1
    while (name := word if i == 1 else f"{word} {i}") in names:
        i += 1
    return name


# ---------------------------------------------------------------- what faces are

def part_of(m: Model):
    """What each face is, one of stack.PARTS or of stack.LEFT_OUT."""
    by_stack = np.array([s.part for s in m.stacks], object)[m.face_stack]
    if not m.marks:
        return by_stack
    return np.where(m.tags[:, 1] >= 0, np.array([k["part"] for k in m.marks], object)[m.tags[:, 1]], by_stack)


def body_stack(m: Model, faces):
    """The body stack that fits best around some faces: the one beside them, or else the one that covers most of the body."""
    part, plain = part_of(m), np.array([s.part == "Body" and not s.special() for s in m.stacks])
    rest = (part == "Body") & plain[m.face_stack] & (m.opens < 0)
    rest[faces] = False
    near = rest & np.isin(m.F, np.unique(m.F[faces])).any(1)
    a = face_geometry(m.V, m.F)[2]
    for on in (near, rest):
        if a[on].sum() > 0:
            return int(np.bincount(m.face_stack[on], a[on]).argmax())
    return int(plain.argmax()) if plain.any() else None


def mark(m: Model, faces, part):
    """Say what chosen faces are. The rest of the model is left as it is."""
    faces = faces_of(m, faces)
    stacks, marks, fs, tags = list(m.stacks), list(m.marks), m.face_stack.copy(), m.tags.copy()
    now = part_of(m)[faces]
    other = np.array([s.part != "Body" or s.special() for s in stacks])
    tags[faces, 1] = -1
    # whatever had a surface of its own, and all that becomes body again, takes the body's
    back = faces[other[fs[faces]] | ((part == "Body") & (now != "Body"))] if part == "Body" or part in MARKED else faces[:0]
    if len(back):
        j = body_stack(m, faces)
        if j is None:
            stacks.append(Stack(named("Bare metal", (s.name for s in stacks))))
            j = len(stacks) - 1
        fs[back] = j
    if part in MARKED:
        have = m.tags[faces, 1]
        same = [int(i) for i in np.unique(have[have >= 0]) if marks[i]["part"] == part]
        if not same:
            marks.append(dict(name=named(part, (k["name"] for k in marks)), part=part))
        tags[faces, 1] = same[0] if same else len(marks) - 1                 # chosen together with one that is there: one thing
    elif part != "Body":
        same = [int(i) for i in np.unique(fs[faces[m.tags[faces, 1] < 0]]) if stacks[i].part == part]
        if not same:
            name = named(part, (s.name for s in stacks))
            stacks.append(Stack(name, PEC, [Layer("Window glass (annealed, 2.22 mm)", 5e-3)], part=part) if part == "Window" else
                          Stack(name, fixed_db=ENGINE_DB, part=part) if part == "Intake" else Stack(name, part=part))
        fs[faces] = same[0] if same else len(stacks) - 1
    return tidy(m, fs, tags, stacks, m.groups, marks)


# ---------------------------------------------------------------- faces left out of the wind, the radar or both

def leave_out(m: Model, faces, what):
    """Leave chosen faces out of the "wind", the "radar" or "both", or bring them back with None. They keep their stack."""
    faces = faces_of(m, faces)
    marks, tags = list(m.marks), m.tags.copy()
    ours = np.array([k["part"] in LEFT_OUT.values() for k in marks] + [False])[tags[:, 1]]
    if what is None:
        faces = faces[ours[faces]]
        if not len(faces):
            raise ValueError("None of these faces is left out")
        tags[faces, 1] = -1
    else:
        word = LEFT_OUT[what]
        same = [int(i) for i in np.unique(tags[faces, 1][tags[faces, 1] >= 0]) if marks[i]["part"] == word]
        if not same:
            marks.append(dict(name=named(word, (k["name"] for k in marks)), part=word))
        tags[faces, 1] = same[0] if same else len(marks) - 1
    new = tidy(m, m.face_stack.copy(), tags, list(m.stacks), m.groups, marks)
    for k in ("wind", "radar"):                        # say now what would fail later
        without(new, k)
    return new


def left_note(m: Model, what):
    """Words for a tab that calculates with the model, or None if nothing is left out there."""
    n = int(left_out(m, what).sum()) if m is not None else 0
    return f"{n:,} faces are left out of the {'airflow' if what == 'wind' else 'radar'}. Change that in the Model tab, under Manipulate" if n else None


def left_out(m: Model, what):
    """Which faces are left out of the "wind" or the "radar" (sonar too)."""
    words = LEFT_OUT[what], LEFT_OUT["both"]
    return np.array([k["part"] in words for k in m.marks] + [False])[m.tags[:, 1]]


_without = []                                          # (model, what, the model without those faces), the last few used


def without(m: Model, what):
    """The model as the "wind" or the "radar" meets it: without the faces left out of it, and closed where they were."""
    if not left_out(m, what).any():
        return m
    for i, (a, w, b) in enumerate(_without):
        if a is m and w == what:
            _without.append(_without.pop(i))
            return b
    b = body_of(m) if m.features else m
    new = _shut(b, np.nonzero(left_out(b, what))[0])
    tags = new.tags.copy()
    tags[left_out(new, what), 1] = -1                  # what closes a hole is there
    new = replace(new, tags=tags)
    if m.features:
        new = build(new, painted(m))
    _without.append((m, what, new))
    del _without[:-6]
    return new


def _shut(m, faces):
    """The model without some faces, each hole closed flat, or by triangles to its middle where its rim does not lie flat."""
    if len(faces) == len(m.F):
        raise ValueError("That would leave out the whole model. Leave some faces in")
    one = replace(m, mirror=None)                      # the marks are on both sides already
    try:
        new = delete_faces(one, faces)
    except ValueError:
        one = one.edited() if one.cad else one
        off = np.zeros(len(m.F), bool)
        off[faces] = True
        n = len(m.V)
        e = np.concatenate([m.F[:, [0, 1]], m.F[:, [1, 2]], m.F[:, [2, 0]]])
        of, gone = np.tile(np.arange(len(m.F)), 3), np.tile(off, 3)
        key, back = e[:, 0] * n + e[:, 1], e[:, 1] * n + e[:, 0]
        rim = np.nonzero(gone & np.isin(back, key[~gone]))[0]
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        a, b = e[rim].T
        lab = connected_components(coo_matrix((np.ones(len(a)), (a, b)), (n, n)), directed=False)[1]
        ids, hole = np.unique(lab[a], return_inverse=True)
        mid = np.stack([np.bincount(hole, m.V[a, k]) for k in range(3)], 1) / np.bincount(hole)[:, None]
        F = np.vstack([m.F[~off], np.c_[a, b, n + hole]])
        new = _compact(one, np.vstack([m.V, mid]), F, np.r_[np.nonzero(~off)[0], of[rim]], np.r_[m.locked, np.zeros(len(ids), bool)])
    return replace(new, mirror=m.mirror)


def body_faces(m: Model):
    """The body, with the control surfaces and covers that still follow it."""
    part = part_of(m)
    body = (part == "Body") & (m.opens < 0)
    return np.nonzero(body | np.isin(part, [*MARKED, *LEFT_OUT.values()]) & (m.opens < 0) & np.isin(m.face_stack, np.unique(m.face_stack[body])))[0]


def lay(m: Model, faces, i):
    """Give faces a stack. Faces under a stack for windows, intakes or exhausts lose their mark, because they are that now."""
    fs, tags = m.face_stack.copy(), m.tags.copy()
    fs[faces] = i
    if m.stacks[i].part != "Body":
        tags[faces, 1] = -1
    return replace(m, face_stack=fs, tags=tags)


def tidy(m: Model, fs, tags, stacks, groups, marks):
    """The model with new lists, less the marks, the marked stacks and the groups that no face uses."""
    keep = [i for i, s in enumerate(stacks) if s.part == "Body" or (fs == i).any()]
    to = np.zeros(len(stacks), int)
    to[keep] = np.arange(len(keep))
    feats = [{**f, "stacks": {k: int(to[v]) for k, v in f["stacks"].items()}} for f in painted(m)]
    used = np.unique(tags[:, 1][tags[:, 1] >= 0])
    tm = np.full(len(marks) + 1, -1)
    tm[used] = np.arange(len(used))
    live = {int(g) for g in np.unique(tags[:, 0]) if g >= 0}
    for g in list(live):
        while (g := groups[g]["parent"]) >= 0 and g not in live:
            live.add(g)
    live = sorted(live)
    tg = np.full(len(groups) + 1, -1)                                        # the last place stays -1, so that -1 maps to itself
    tg[live] = np.arange(len(live))
    return replace(m, face_stack=to[fs], stacks=[stacks[i] for i in keep], features=feats, tags=np.c_[tg[tags[:, 0]], tm[tags[:, 1]]],
                   groups=[{**groups[g], "parent": int(tg[groups[g]["parent"]])} for g in live], marks=[marks[i] for i in used])


def kinds(m: Model):
    """[(part, name, faces)] for everything that was said to be something, then the body as all that is left."""
    part, out = part_of(m), []
    for i, s in enumerate(m.stacks):
        on = (m.face_stack == i) & (part == s.part) & (m.opens < 0)
        if s.part != "Body" and on.any():
            out.append((s.part, s.name, np.nonzero(on)[0], ("stack", i)))
    for i, k in enumerate(m.marks):
        on = m.tags[:, 1] == i
        if on.any():
            out.append((k["part"], k["name"], np.nonzero(on)[0], ("mark", i)))
    return out + [("Body", "Body, everything else", np.nonzero((part == "Body") & (m.opens < 0))[0], ("body", 0))]


# ---------------------------------------------------------------- groups

def children(m: Model, g):
    return [i for i, x in enumerate(m.groups) if x["parent"] == g]


def chain(m: Model, g):
    """A group and every group it lies in, from the inside out."""
    out = []
    while g >= 0:
        out.append(int(g))
        g = m.groups[g]["parent"]
    return out


def members(m: Model, g):
    """Which faces belong to a group, or to any group inside it."""
    inside, todo = [], [g]
    while todo:
        inside.append(todo.pop())
        todo += children(m, inside[-1])
    return np.isin(m.tags[:, 0], inside)


def group(m: Model, faces, name=None):
    """Make chosen faces a group. Groups that are chosen whole go inside it as they are; single faces leave the group they were in."""
    faces = faces_of(m, faces)
    on = np.zeros(len(m.F), bool)
    on[faces] = True
    has = [members(m, g) for g in range(len(m.groups))]
    whole = [g for g, x in enumerate(has) if x.any() and on[x].all()]
    top = [g for g in whole if m.groups[g]["parent"] not in whole]
    loose = on.copy()
    for g in top:
        loose &= ~has[g]
    if len(top) == 1 and not loose.any():
        raise ValueError(f"These faces are already the group “{m.groups[top[0]]['name']}”")
    around = [g for g, x in enumerate(has) if g not in whole and x[on].all()]
    n, groups, tags = len(m.groups), [dict(g) for g in m.groups], m.tags.copy()
    groups.append(dict(name=name or named("Group", (g["name"] for g in groups)), parent=max(around, key=lambda g: len(chain(m, g)), default=-1)))
    for g in top:
        groups[g]["parent"] = n
    tags[loose, 0] = n
    return tidy(m, m.face_stack, tags, m.stacks, groups, m.marks)


def ungroup(m: Model, g):
    """Take one group apart. The groups and faces in it move up one level, and keep what they are."""
    up, tags = m.groups[g]["parent"], m.tags.copy()
    tags[tags[:, 0] == g, 0] = up
    return tidy(m, m.face_stack, tags, m.stacks, [{**x, "parent": up} if x["parent"] == g else x for x in m.groups], m.marks)


def rename(m: Model, what, i, name):
    """what: group, mark or stack."""
    if what == "stack":
        return replace(m, stacks=[replace(s, name=name) if k == i else s for k, s in enumerate(m.stacks)])
    rows = [{**x, "name": name} if k == i else x for k, x in enumerate(m.groups if what == "group" else m.marks)]
    return replace(m, **{what + "s": rows})


# ---------------------------------------------------------------- one flat face from many

def patches_of(m: Model, faces):
    """Which of the chosen faces hang together by their edges: a number per chosen face."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    at = np.full(len(m.F), -1)
    at[faces] = np.arange(len(faces))
    p = at[_adjacency(m)[0]]
    p = p[(p >= 0).all(1)]
    return connected_components(coo_matrix((np.ones(len(p)), (p[:, 0], p[:, 1])), (len(faces),) * 2), directed=False)[1]


def merge(m: Model, faces):
    """(model, corners of the new faces (n, 3, 3), how far a node moved): every patch of chosen faces becomes one flat face.

    It lies on the average plane of the patch, weighed by area. The nodes round it move onto that plane and the faces beside it
    follow, so the surface stays closed. A small neighbour that would turn over is taken in as well.
    """
    faces = faces_of(m, faces)
    at, plane, got = m.V[m.F[faces]], m.mirror, []
    x = m.edited() if m.cad else m

    def work(x):
        new, tri, moved = _merge(x, faces, plane)
        got.append((tri, moved))
        return new
    out = work(x) if plane is None else _twin(x, work, at)
    if m.mesh().is_watertight and not out.mesh().is_watertight:
        raise ValueError("The edges round these faces could not be closed again. Choose other faces")
    return out, *got[0]


def seam_edges(m: Model, faces, projected, line, tolerance, visible=None):
    """Shared mesh edges within a screen-space tolerance of a drawn seam."""
    faces = faces_of(m, faces)
    projected, line = np.asarray(projected, float), np.asarray(line, float)
    if projected.shape != (len(m.V), 2) or line.ndim != 2 or line.shape[1] != 2 or len(line) < 2:
        raise ValueError("Draw a seam across the selected faces")
    if tolerance <= 0:
        raise ValueError("The seam tolerance must be greater than zero")
    if len(line) > 257:
        line = line[np.linspace(0, len(line) - 1, 257).round().astype(int)]
    pair, edge, _, _ = _adjacency(m)
    selected = np.zeros(len(m.F), bool)
    selected[faces] = True
    on = selected[pair].all(1)
    pair, edge = pair[on], edge[on]
    if visible is not None:
        on = np.asarray(visible, bool)
        if on.shape != (len(edge),):
            raise ValueError("Visibility must be given for every selected edge")
        pair, edge = pair[on], edge[on]
    if not len(edge):
        raise ValueError("The selected faces have no shared edges to divide")

    A, B = projected[edge[:, 0]], projected[edge[:, 1]]
    C, D = line[:-1], line[1:]
    close = np.zeros(len(edge), bool)
    for start in range(0, len(edge), 2048):
        a, b = A[start:start + 2048, None], B[start:start + 2048, None]
        r, s = b - a, D[None] - C[None]
        den = r[..., 0] * s[..., 1] - r[..., 1] * s[..., 0]
        ca = C[None] - a
        t = np.divide(ca[..., 0] * s[..., 1] - ca[..., 1] * s[..., 0], den,
                      out=np.full_like(den, -1.0), where=np.abs(den) > 1e-12)
        u = np.divide(ca[..., 0] * r[..., 1] - ca[..., 1] * r[..., 0], den,
                      out=np.full_like(den, -1.0), where=np.abs(den) > 1e-12)
        crossing = (t >= 0) & (t <= 1) & (u >= 0) & (u <= 1)
        d2 = np.minimum.reduce([
            _point_segment_distance2(a, C[None], D[None]),
            _point_segment_distance2(b, C[None], D[None]),
            _point_segment_distance2(C[None], a, b),
            _point_segment_distance2(D[None], a, b),
        ])
        d2[crossing] = 0
        close[start:start + len(a)] = (d2 <= tolerance ** 2).any(1)
    return edge[close]


def divide_and_flatten(m: Model, faces, seam, blend=None):
    """Cut the selected face graph along seam edges and flatten its two resulting sections.

    blend: None for a sharp crease, each section filled again with the fewest triangles. Or a width in metres: the triangles
    are kept, and nodes nearer the seam than that follow a round fillet tangent to both planes (see _blended)."""
    if m.mirror is not None:
        raise ValueError("Turn symmetry off before drawing a dividing seam")
    faces = faces_of(m, faces)
    sections = _seam_sections(m, faces, seam)
    x = m.edited() if m.cad else m
    out, tri, moved = _merge(x, faces, None, sections) if blend is None else _blended(x, faces, sections, float(blend))
    if m.mesh().is_watertight and not out.mesh().is_watertight:
        raise ValueError("The seam could not be closed again. Choose another seam")
    return out, tri, moved


def _blended(m, faces, sections, width):
    """(model, triangles of the two sections, largest node move): both sections flattened onto their area-weighted planes,
    with a circular fillet across the seam instead of a crease.

    The planes meet on a line L, with a turn of theta between their normals. A fillet of radius r = width / tan(theta / 2) touches
    each plane at distance width from L. A node of section k at distance s < width from L, measured in its plane, moves onto
    the arc between its tangent point (s = width) and the middle of the arc (s = 0), at the same position along L. Nodes on the
    seam itself go to the middle, so both sides meet. The faces are not changed, so the curve is only as fine as the mesh there."""
    if not width > 0:
        raise ValueError("The blend width must be greater than zero")
    t, n, a = face_geometry(m.V, m.F)
    size = m.size()
    P, N, of = np.zeros((2, 3)), np.zeros((2, 3)), []
    for k in (0, 1):
        on = faces[sections == k]
        w = (n[on] * a[on, None]).sum(0)
        if np.linalg.norm(w) < .2 * a[on].sum():
            raise ValueError("One side of the seam points too many ways to become flat. Choose fewer faces")
        N[k], P[k] = w / np.linalg.norm(w), np.average(t[on].mean(1), axis=0, weights=np.maximum(a[on], 1e-300))
        of.append(np.unique(m.F[on]))
    V = m.V.copy()
    for _ in range(200):                               # a node on the seam ends where the two planes meet
        far = 0.0
        for k in (0, 1):
            h = (V[of[k]] - P[k]) @ N[k]
            far = max(far, np.abs(h).max())
            V[of[k]] -= h[:, None] * N[k]
        if far < 1e-12 * size:
            break
    D = np.cross(N[0], N[1])
    if np.linalg.norm(D) > 1e-6:                       # planes that are nearly one plane need no fillet
        D /= np.linalg.norm(D)
        O = np.linalg.lstsq(np.stack([N[0], N[1], D]), np.array([N[0] @ P[0], N[1] @ P[1], D @ P[0]]), rcond=None)[0]
        theta = float(np.arccos(np.clip(N[0] @ N[1], -1, 1)))
        r = width / np.tan(theta / 2)
        u = [np.cross(D, N[k]) for k in (0, 1)]
        u = [x if ((V[of[k]] - O) @ x).mean() >= 0 else -x for k, x in enumerate(u)]     # pointing into its own section
        T = [O + width * u[k] for k in (0, 1)]
        # the centre is r from both planes, on the same side of each: inside for an outward crease, outside for an inward one
        C = min((T[0] - s * r * N[0] for s in (1, -1)), key=lambda c: np.linalg.norm(c - (T[1] + (c - T[0]) @ N[0] * N[1])))
        R = [(T[k] - C) / r for k in (0, 1)]
        mid = (R[0] + R[1]) / np.linalg.norm(R[0] + R[1])
        done = np.zeros(len(V), bool)
        for k in (0, 1):
            i = of[k][~done[of[k]]]
            d = V[i] - O
            s, along = d @ u[k], d @ D
            near = s < width
            i, s, along = i[near], s[near], along[near]
            f = np.clip((width - s) / width, 0, 1)
            om = float(np.arccos(np.clip(R[k] @ mid, -1, 1)))
            if om < 1e-12:
                continue
            arc = (np.sin((1 - f) * om)[:, None] * R[k] + np.sin(f * om)[:, None] * mid) / np.sin(om)
            V[i] = C + along[:, None] * D + r * arc
            done[i] = True
    _, n1, a1 = face_geometry(V, m.F)
    if ((a > 1e-12 * size ** 2) & (((n * n1).sum(1) < 0) | (a1 < 1e-9 * a))).any():
        raise ValueError("That blend would turn faces over. Choose a smaller blend width")
    if m.locked.any() and (np.linalg.norm(V - m.V, axis=1)[m.locked] > 1e-9 * size).any():
        raise ValueError("That would move a locked node. Unlock it first")
    return (_compact(m, V, m.F, np.arange(len(m.F)), m.locked), V[m.F[faces]],
            float(np.linalg.norm(V - m.V, axis=1).max()))


def _point_segment_distance2(point, a, b):
    v = b - a
    t = np.clip(np.sum((point - a) * v, axis=-1) / np.maximum(np.sum(v * v, axis=-1), 1e-18), 0, 1)
    d = point - (a + t[..., None] * v)
    return np.sum(d * d, axis=-1)


def _seam_sections(m, faces, seam):
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    pair, edge, _, _ = _adjacency(m)
    selected = np.zeros(len(m.F), bool)
    selected[faces] = True
    on = selected[pair].all(1)
    cut = {tuple(sorted(map(int, e))) for e in np.asarray(seam, int).reshape(-1, 2)}
    keep = on & np.array([tuple(e) not in cut for e in edge])
    index = np.full(len(m.F), -1)
    index[faces] = np.arange(len(faces))
    linked = index[pair[keep]]
    graph = coo_matrix((np.ones(len(linked) * 2), (np.r_[linked[:, 0], linked[:, 1]], np.r_[linked[:, 1], linked[:, 0]])),
                       (len(faces), len(faces)))
    count, sections = connected_components(graph, directed=False)
    if count != 2:
        raise ValueError(f"The seam must divide the selected faces into two sections; it made {count}")
    return sections


def _merge(m, faces, plane, sections=None):
    t, n, a = face_geometry(m.V, m.F)
    lab = np.full(len(m.F), -1)
    lab[faces] = patches_of(m, faces) if sections is None else sections
    count, size = lab.max() + 1, m.size()
    whole = float(np.bincount(lab[faces], a[faces]).max())
    first, P, N = lab.copy(), np.zeros((count, 3)), np.zeros((count, 3))
    for turn in range(30):
        for k in range(count if not turn else 0):      # faces taken in later do not tilt the plane
            on = first == k
            w = (n[on] * a[on, None]).sum(0)
            P[k] = np.average(t[on].mean(1), axis=0, weights=np.maximum(a[on], 1e-300))
            if plane is not None:                      # a patch across the middle is its own mirror image, and so is its plane
                q = np.asarray(plane[:3])
                h = m.V[m.F[on]] @ q - plane[3]
                if h.min() < -1e-6 * size and h.max() > 1e-6 * size:
                    w = w - (w @ q) * q
            if np.linalg.norm(w) < .2 * a[on].sum():
                raise ValueError("These faces point too many ways to become one flat face. Choose fewer")
            N[k] = w / np.linalg.norm(w)
        V = m.V.copy()
        of = [np.unique(m.F[lab == k]) for k in range(count)]
        for _ in range(200):                           # a node between two patches ends where their planes meet
            far = 0.0
            for k, i in enumerate(of):
                h = (V[i] - P[k]) @ N[k]
                far = max(far, np.abs(h).max())
                V[i] -= h[:, None] * N[k]
            if far < 1e-12 * size:
                break
        _, n1, a1 = face_geometry(V, m.F)
        held = np.isin(m.F, np.concatenate(of))
        bad = (lab < 0) & (a > 0) & (held.any(1) & ((n * n1).sum(1) < 0) | held.all(1) & (a1 < 1e-9 * a))
        flats = []
        if bad.any():
            flats = _refilled(m, V, bad, lab, n, a)
            for on, _ in flats:
                bad[on] = False
        if not bad.any():
            break
        if a[bad].max() > .25 * whole:
            raise ValueError("A large face beside these would turn over. Choose fewer faces, or that one too")
        near = np.full(len(V), -1)
        for k, i in enumerate(of):
            near[i] = k
        lab[bad] = near[m.F[bad]].max(1)
    else:
        raise ValueError("The faces beside these would turn over. Choose fewer faces")
    if m.locked.any() and (np.linalg.norm(V - m.V, axis=1)[m.locked] > 1e-9 * size).any():
        raise ValueError("That would move a locked node. Unlock it first")
    for j, (on, _) in enumerate(flats):
        lab[on] = count + j
    kind = m.kinds()
    F, src = [m.F[lab < 0], *(T for _, T in flats)], [np.nonzero(lab < 0)[0], *(np.full(len(T), on[0]) for on, T in flats)]
    for k in range(count):
        on = np.nonzero(lab == k)[0]
        T = _filled(V, m.F[on], N[k])
        most = on[kind[on] == np.bincount(kind[on], a[on]).argmax()]
        F.append(T)
        src.append(np.full(len(T), most[a[most].argmax()]))
    tri = V[np.vstack(F[1 + len(flats):])]
    return _compact(m, V, np.vstack(F), np.concatenate(src), m.locked), tri, float(np.linalg.norm(V - m.V, axis=1).max())


def _refilled(m, V, bad, lab, n, a):
    """[(faces, triangles)]: flat areas beside a merged face whose rim moved within their own plane, such as the end of a cylinder.
    Their triangles would overlap, so each is filled again inside its new rim."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    p, kind = _adjacency(m)[0], m.kinds()
    p = p[(lab[p] < 0).all(1) & (kind[p[:, 0]] == kind[p[:, 1]]) & ((n[p[:, 0]] * n[p[:, 1]]).sum(1) > 1 - 1e-9)]
    area = connected_components(coo_matrix((np.ones(len(p)), (p[:, 0], p[:, 1])), (len(m.F),) * 2), directed=False)[1]
    out = []
    for k in np.unique(area[bad]):
        on = np.nonzero((area == k) & (lab < 0))[0]
        on = on[np.argsort(-a[on])]
        i = np.unique(m.F[on])
        if np.abs((V[i] - m.V[m.F[on[0], 0]]) @ n[on[0]]).max() > 1e-9 * m.size():
            continue
        try:
            out.append((on, _filled(V, m.F[on], n[on[0]])))
        except ValueError:                             # its new rim crosses itself
            pass
    return out


def _filled(V, F, n):
    """The fewest triangles that cover a flat patch and keep its rim, or the patch's own where the rim touches itself."""
    from manifold3d import triangulate
    e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    have = set(map(tuple, e.tolist()))
    rim = [x for x in have if (x[1], x[0]) not in have]
    nxt = dict(rim)
    _, n1, a = face_geometry(V, F)
    good = not (n1 @ n < -1e-9)[a > 1e-12 * a.sum()].any()
    if len(nxt) == len(rim):
        loops = []
        while nxt:
            s, q = nxt.popitem()
            loop = [s]
            while q != s:
                loop.append(q)
                q = nxt.pop(q)
            loops.append(np.array(loop))
        x = np.cross(n, np.eye(3)[np.argmin(np.abs(n))])
        x /= np.linalg.norm(x)
        ids = np.concatenate(loops)
        big, mid = max(np.ptp(V[ids], axis=0).max(), 1e-300), V[ids].mean(0)
        Q = [np.stack([(V[q] - mid) @ x, (V[q] - mid) @ np.cross(n, x)], 1) / big for q in loops]
        area = sum(float((p[:, 0] * np.roll(p[:, 1], -1) - p[:, 1] * np.roll(p[:, 0], -1)).sum()) / 2 for p in Q) * big ** 2
        try:
            T = ids[np.asarray(triangulate(Q), int).reshape(-1, 3)]
        except Exception:                              # a rim that crosses itself
            T = ids[:0].reshape(0, 3)
        if len(T):
            _, n2, a2 = face_geometry(V, T)
            e2 = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]).tolist()
            s2 = set(map(tuple, e2))
            edge = {q for q in s2 if (q[1], q[0]) not in s2}
            if edge == set(rim) and len(s2) == len(e2) and not (n2 @ n < -1e-9)[a2 > 1e-12 * area].any() and abs(a2.sum() - area) < 1e-6 * area:
                return T
    if not good:
        raise ValueError("The outline of these faces would cross itself once it is flat. Choose fewer faces")
    return F


def found(m: Model, tri):
    """The faces of a model that cover given triangles."""
    from scipy.spatial import cKDTree
    tri = np.asarray(tri, float)
    if not len(tri):
        return np.zeros(0, int)
    t, n, a = face_geometry(m.V, m.F)
    c = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ok = np.linalg.norm(c, axis=1) > 0
    tri, n2 = tri[ok], c[ok] / np.linalg.norm(c[ok], axis=1)[:, None]
    import trimesh
    mid, size = t.mean(1), m.size()
    k = min(8, len(tri))
    near = cKDTree(tri.mean(1)).query(mid, k=k)[1].reshape(len(mid), k)
    out = np.zeros(len(mid), bool)
    for j in range(k):
        i = near[:, j]
        todo = ~out & ((n * n2[i]).sum(1) > .999)
        w = np.nonzero(todo)[0]
        if len(w):
            d = np.linalg.norm(trimesh.triangles.closest_point(tri[i[w]], mid[w]) - mid[w], axis=1)
            out[w[d < 1e-6 * size]] = True
    return np.nonzero(out & (a > 0))[0]
