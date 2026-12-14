"""Import clean-up: exact copies go, faces lying back to back stay, and faces with no area are merged into their
neighbours rather than deleted, so a closed surface stays closed (user, 2026-12-14: the Enyaq lost 1,558 slivers and
opened up)."""
import numpy as np
import trimesh

from rcsrange import model as M


def _box_with_a_sliver():
    """A closed box where one face is split at the middle of an edge and a zero-area sliver fills the gap."""
    b = trimesh.creation.box((1, 1, 1))
    V, F = np.asarray(b.vertices, float), [list(f) for f in b.faces]
    e = {}
    for i, f in enumerate(F):
        for k in range(3):
            e[(f[k], f[(k + 1) % 3])] = (i, k)
    (p, q), (i, k) = next(((u, w), x) for (u, w), x in e.items() if (w, u) in e)
    j, kj = e[(q, p)]
    mid = len(V)
    V = np.r_[V, [(V[p] + V[q]) / 2]]
    r = F[i][(k + 2) % 3]
    F[i] = [p, mid, r]
    F.append([mid, q, r])
    F.append([q, mid, p])                                        # the sliver: no area, but its edges close the gap
    return V, np.array(F)


def test_a_sliver_is_merged_and_the_surface_stays_closed():
    V, F = _box_with_a_sliver()
    assert trimesh.Trimesh(V, F, process=False).is_watertight
    V2, F2, merged, left = M.mend_slivers(V, F)
    t = trimesh.Trimesh(V2, F2, process=False)
    assert merged == 1 and left == 0
    assert t.is_watertight and t.is_winding_consistent
    assert t.area_faces.min() > 0
    assert abs(t.volume - 1.0) < 1e-12


def test_exact_copies_go_but_back_to_back_faces_stay():
    F = np.array([[0, 1, 2], [1, 2, 0], [2, 1, 0], [3, 4, 5]])     # a copy (same turning order) and a back-to-back face
    assert M.copies(F).tolist() == [False, True, False, False]


def test_import_keeps_a_closed_file_closed(tmp_path):
    V, F = _box_with_a_sliver()
    path = tmp_path / "sliver.stl"
    trimesh.Trimesh(V, F, process=False).export(path)
    m, warn = M.import_model(1, path, "m")
    t = trimesh.Trimesh(m.V, m.F, process=False)
    assert t.is_watertight
    assert any("Merged 1 " in w for w in warn)
    assert not any("holes" in w for w in warn)
