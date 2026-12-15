"""Import clean-up: exact copies go, faces lying back to back stay, and faces with no area are merged into their
neighbours rather than deleted, so a closed surface stays closed (user, 2026-12-14: the Enyaq lost 1,558 slivers and
opened up)."""
import numpy as np
import trimesh

from rcsrange import model as M
from tests.test_ui import app, win  # noqa: F401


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


def test_a_mesh_is_thinned_only_when_it_would_load_slowly_and_no_further_than_needed(tmp_path, monkeypatch):
    """User, 2026-12-14: simplify on import only when loading would pass 35 s, and then only down to the face count that
    brings it under; every stage of the load is named on the bar."""
    from rcsrange import loadtime, simplify
    monkeypatch.setenv("RCSRANGE_USER", str(tmp_path))
    ball = trimesh.creation.icosphere(6)                                 # 81,920 faces
    path = tmp_path / "ball.stl"
    ball.export(path)
    stages = []
    m, warn = M.import_model(1, path, "m", lambda x, stage=None: stage and stages.append(stage))
    assert len(m.F) == len(ball.faces) and not any("reduced" in w for w in warn)
    assert stages == ["Reading", "Joining", "Repairing", "Checking the surface", "Finding the front"]
    monkeypatch.setattr(loadtime, "per_face", lambda: loadtime.LIMIT / 20_000)     # as if this computer were slow
    stages.clear()
    m, warn = M.import_model(1, path, "m", lambda x, stage=None: stage and stages.append(stage))
    assert 14_000 <= len(m.F) <= 20_000, len(m.F)                      # close under the count allowed, not far below
    assert stages[1].startswith("Simplifying") and any("reduced" in w for w in warn)
    assert m.mesh().is_watertight
    V, F, _ = simplify.thin(np.asarray(ball.vertices, float), np.asarray(ball.faces, np.int64), 20_000)
    assert len(F) >= 14_000


def test_the_load_rate_is_measured_and_kept(tmp_path, monkeypatch):
    from rcsrange import loadtime
    monkeypatch.setenv("RCSRANGE_USER", str(tmp_path))
    assert loadtime.per_face() == loadtime.SEED
    loadtime.record(1_000, 50.0)                                         # too small to tell
    assert loadtime.per_face() == loadtime.SEED
    loadtime.record(1_000_000, 4 * loadtime.SEED * 1_000_000)
    assert loadtime.per_face() == 2.5 * loadtime.SEED
    assert loadtime.most_faces() == int(loadtime.LIMIT / (2.5 * loadtime.SEED))


def test_the_status_line_names_each_stage_of_a_load(win, monkeypatch):     # noqa: F811
    from tests.test_ui import wait
    said = []
    real = win.message
    monkeypatch.setattr(win, "message", lambda text, *a: (said.append(text), real(text, *a)))

    def work(progress, stop):
        progress(.1, "Reading")
        progress(.4)
        progress(.6, "Repairing")
        return 1
    win.start(work, lambda r: None, "Reading ball.stl")
    wait(win)
    assert [x for x in said if x.startswith("Reading ball.stl")] == ["Reading ball.stl…", "Reading ball.stl: Reading…",
                                                                   "Reading ball.stl: Repairing…"]
