"""The start screen: nothing is loaded until the user chooses the demo, a new project, a project file or the last session."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import __version__, bands
from ..antennas import TEMPLATES, Design
from ..const import user_dir
from ..project import HOME_MAP, SESSION, SUFFIX, Project, example, fresh
from . import theme
from .widgets import Choice, Number, label, projects

STYLES = [("Wires", ["dipole", "inverted_v", "ocf", "efhw", "folded", "delta"]), ("Verticals", ["vertical", "ground_plane", "jpole", "phased"]),
          ("Beams", ["yagi3", "yagi5", "moxon", "quad", "lpda", "phased_yagi", "flattop"]), ("Loops and coils", ["loop", "helix"])]


def last_session(settings):
    """(path, title) of what was open when the program last closed, or None."""
    f = settings.value("last_project", "") or ""
    if not f or not Path(f).exists():
        return None
    if Path(f).name == SESSION and Path(f).parent == user_dir():
        return f, "Last session (a project not saved under a name)"
    return f, f"Last session: {Path(f).stem}"


class Start(QDialog):
    """exec() and then .project: the Project to open, or None if the window was closed."""

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings, self.project, self.note = settings, None, ""
        self.setWindowTitle(f"Antenna Test Lab {__version__}")
        self.setStyleSheet(theme.stylesheet())
        self.setMinimumWidth(560)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 20)
        v.setSpacing(10)
        v.addWidget(label("Antenna Test Lab", "head"))
        v.addWidget(label("Design an antenna, try it in the lab, see its range on a map and check it in the wind. Nothing is loaded until you choose.", "muted"))
        last = last_session(settings)
        if last:
            v.addWidget(self._choice(last[1], "Everything as it was when the program closed, with its map", lambda: self._open(last[0], last[0].endswith(SESSION))))
        v.addWidget(self._choice("New project", "Choose the first antenna and its band below", self._new))
        self.new_box = QWidget()
        h = QVBoxLayout(self.new_box)
        h.setContentsMargins(18, 0, 0, 0)
        self.style = Choice([(f"{g}: {TEMPLATES[k].title}", k) for g, ks in STYLES for k in ks] + [("Own wires, starting from nothing", "own")], "dipole")
        rows = [(bands.title(b), (b["low"] + b["high"]) / 2) for b in bands.table() if b["service"] == "Amateur"]
        self.band = Choice([("Frequency below", None)] + rows, None, lambda v: v and self.freq.set(v / 1e6))
        self.freq = Number(14.175, "MHz", 1, .003, 300_000, 6, .05)
        for name, w in (("Antenna", self.style), ("Band", self.band), ("Frequency", self.freq)):
            r = QHBoxLayout()
            r.addWidget(QLabel(name), 0)
            r.addWidget(w, 1)
            h.addLayout(r)
        go = QPushButton("Start it")
        go.clicked.connect(self._make)
        h.addWidget(go)
        if (user_dir() / HOME_MAP).exists():
            h.addWidget(label("It starts on the map you kept for new projects (Coverage Map)", "muted"))
        self.new_box.hide()
        v.addWidget(self.new_box)
        v.addWidget(self._choice("Open existing project", f"A {SUFFIX} file", self._pick))
        v.addWidget(self._choice("Demo", "The 10 m Yagi with two driven elements, a 2 m ground plane, a wall in the lab: every tab ready to try", self._demo))
        self.why = label("", "warn")
        v.addWidget(self.why)

    def _choice(self, title, about, fn):
        w = QWidget()
        h = QVBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(2)
        b = QPushButton(title)
        b.setMinimumHeight(34)
        b.clicked.connect(fn)
        h.addWidget(b)
        h.addWidget(label(about, "muted"))
        return w

    def _new(self):
        self.new_box.setVisible(not self.new_box.isVisible())
        self.adjustSize()

    def _make(self):
        f = self.freq.value() * 1e6
        k = self.style.value()
        d = Design("Own wires", "own", f) if k == "own" else Design.new(k, f)
        self.project, self.note = fresh(d)
        self.accept()

    def _pick(self):
        f, _ = QFileDialog.getOpenFileName(self, "Open", projects(), f"Antenna Test Lab projects (*{SUFFIX})")
        if f:
            self._open(f)

    def _open(self, f, session=False):
        try:
            p = Project.load(f)
        except (ValueError, OSError, TypeError, KeyError) as e:
            self.why.setText(f"{Path(f).name} could not be opened: {e}")
            return
        if session:
            p.path = None                                  # the session copy is not a file of the user's: Save asks where
        self.project = p
        self.accept()

    def _demo(self):
        self.project = example()
        self.accept()
