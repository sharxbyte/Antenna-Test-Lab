"""The program's window: the tabs, the file menu, undo, units, the theme and the status line."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PySide6.QtCore import QPoint, QSettings, Qt, QTimer
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QMainWindow, QMenu, QMessageBox, QProgressBar, QStackedWidget, QVBoxLayout, QWidget

from .. import __version__, legal
from ..const import data_dir, user_dir
from ..project import SESSION, SUFFIX, Project, _plain, example, fresh
from . import theme
from .common import Formula
from .widgets import Tabs, button, label, projects

NAME = "Antenna Test Lab"


class Window(QMainWindow):
    def __init__(self, project=None, settings=None):
        super().__init__()
        self.settings = settings or QSettings("AntennaTestLab", "AntennaTestLab")
        theme.set_theme(self.settings.value("theme", "dark"))
        self.unit = self.settings.value("unit", "m")
        self.p = project or Project()
        self.results = {}                                  # name of a design -> its latest nec.Result
        self.before, self.after, self.saved, self.quiet = [], [], None, False
        self.work = {}
        self.setStyleSheet(theme.stylesheet())
        self.setWindowIcon(QIcon(str(data_dir() / "icon.ico")))
        from .cad_tab import CadTab
        from .design_tab import DesignTab
        from .lab_tab import LabTab
        from .map_tab import MapTab
        from .station_tab import StationTab
        from .sun_tab import SunTab
        from .wind_tab import WindTab
        self.pages = [c(self) for c in (DesignTab, CadTab, LabTab, MapTab, WindTab, StationTab, SunTab)]
        self.stack = QStackedWidget()
        for t in self.pages:
            self.stack.addWidget(t)
        self.tabs = Tabs([t.title for t in self.pages])
        self.tabs.changed.connect(self.go)
        top = QWidget()
        top.setObjectName("topbar")
        h = QHBoxLayout(top)
        h.setContentsMargins(6, 0, 10, 0)
        self.undo_b, self.redo_b = button("Undo", self.undo, "Ctrl+Z"), button("Redo", self.redo, "Ctrl+Y")
        for w in (button("File", self._file), button("Help", self._help, "Directory of radio sites, the disclaimer, station settings"), self.undo_b, self.redo_b):
            h.addWidget(w)
        h.addWidget(self.tabs, 1)
        self.unit_b = button("", self._units, "Show lengths in metres or in feet")
        self.theme_b = button("", self._theme, "Dark or light window")
        h.addWidget(self.unit_b)
        h.addWidget(self.theme_b)
        bar = QWidget()
        bar.setObjectName("bottombar")
        b = QHBoxLayout(bar)
        b.setContentsMargins(10, 4, 10, 4)
        self.status, self.bar, self.stop_b = label("", "muted", False), QProgressBar(), button("Stop", self._stop, "Stop the work in progress")
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        Formula.complain = lambda t: self.say(t, True)
        self.bar.setFixedWidth(180)
        self.bar.setTextVisible(False)
        b.addWidget(self.status, 1)
        b.addWidget(self.bar)
        b.addWidget(self.stop_b)
        self.bar.hide()
        self.stop_b.hide()
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(top)
        v.addWidget(self.stack, 1)
        v.addWidget(bar)
        self.setCentralWidget(w)
        for k, f in (("Ctrl+Z", self.undo), ("Ctrl+Y", self.redo), ("Ctrl+S", self.save), ("Ctrl+O", self.open), ("Ctrl+N", self.new)):
            QShortcut(QKeySequence(k), self, f)
        self.mark = self._state()
        self.saved = self.mark
        self._words()
        self.resize(1500, 900)

    # ------------------------------------------------------------ tabs
    def go(self, i):
        self.stack.setCurrentIndex(i)
        self.pages[i].shown()

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self.pages[self.stack.currentIndex()].shown)

    def changed(self):
        """The project was changed by the user: remember how it was, and let the other tabs catch up when they are opened."""
        self.p.follow()
        now = self._state()
        if now == self.mark:
            return
        self.before = (self.before + [self.mark])[-100:]
        self.after, self.mark = [], now
        for t in self.pages:
            if t is not self.stack.currentWidget():
                t.stale = True
        self._words()

    def _state(self):
        return json.dumps(self.p.to_dict(), default=_plain)

    def undo(self):
        self._step(self.before, self.after)

    def redo(self):
        self._step(self.after, self.before)

    def _step(self, a, b):
        if not a:
            return
        b.append(self.mark)
        self.mark = a.pop()
        self.p.take(json.loads(self.mark))
        self._reload()

    def _reload(self):
        self.p.follow()
        for t in self.pages:
            t.stale = True
        self.stack.currentWidget().shown()
        self._words()

    def _words(self):
        n = Path(self.p.path).stem if self.p.path else "New project"
        self.setWindowTitle(f"{n}{'*' if self.mark != self.saved else ''} - {NAME} {__version__}")
        self.undo_b.setEnabled(bool(self.before))
        self.redo_b.setEnabled(bool(self.after))
        self.unit_b.setText("Metres" if self.unit == "m" else "Feet")
        self.theme_b.setText("Dark" if theme.name() == "dark" else "Light")

    # ------------------------------------------------------------ files
    def _file(self):
        m = QMenu(self)
        m.addAction("New\tCtrl+N", self.new)
        m.addAction("Open...\tCtrl+O", self.open)
        m.addAction("Open the demo", lambda: self.leave() and self.use(example()))
        m.addSeparator()
        m.addAction("Save\tCtrl+S", self.save)
        m.addAction("Save as...", self.save_as)
        m.addSeparator()
        m.addAction("Report: sizes, match, exposure study, worksheet...", self._report)
        m.exec(self.mapToGlobal(self.rect().topLeft()) + self.sender_pos())

    def _report(self):
        from .report_dialog import ReportDialog
        ReportDialog(self).exec()

    def _help(self):
        from . import help as h
        m = QMenu(self)
        m.addAction("Directory of radio sites...", lambda: h.Directory(self).exec())
        m.addAction("Station settings: callsign, time zone...", lambda: h.Settings(self, self.settings).exec() and self._reload())
        m.addAction("Disclaimer: read this first", lambda: h.disclaimer(self))
        m.addSeparator()
        m.addAction("Just for fun: the chicken calculator (a joke)", lambda: h.Chicken(self, self.unit).exec())
        m.addSeparator()
        m.addAction("About", self._about)
        m.exec(self.mapToGlobal(self.rect().topLeft()) + self.sender_pos() + QPoint(60, 0))

    def sender_pos(self):
        from PySide6.QtCore import QPoint
        return QPoint(8, 34)

    def leave(self):
        """Ask about changes that were not saved. False: stay."""
        if self.mark == self.saved or self.quiet:
            return True
        a = QMessageBox.question(self, NAME, "Save the changes to this project first?", QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)
        return a == QMessageBox.StandardButton.Discard or a == QMessageBox.StandardButton.Save and self.save()

    def use(self, p):
        for t in self.pages:
            t.run.stop()
        self.p, self.before, self.after = p, [], []
        self.mark = self.saved = self._state()
        for t in self.pages:
            t.fit = True
        self._reload()

    def new(self):
        if self.leave():
            p, note = fresh()
            self.use(p)
            if note:
                self.say(note, True)

    def open(self):
        if not self.leave():
            return
        f, _ = QFileDialog.getOpenFileName(self, "Open", projects(), f"Antenna Test Lab projects (*{SUFFIX})")
        if f:
            self.open_path(f)

    def open_path(self, f):
        try:
            self.use(Project.load(f))
        except (ValueError, OSError, TypeError, KeyError) as e:
            self.say(f"{Path(f).name} could not be opened: {e}", True)

    def save(self):
        return self._write(self.p.path) if self.p.path else self.save_as()

    def save_as(self):
        f, _ = QFileDialog.getSaveFileName(self, "Save as", self.p.path or projects(self.p.design.name + SUFFIX), f"Antenna Test Lab projects (*{SUFFIX})")
        return self._write(f if f.endswith(SUFFIX) else f + SUFFIX) if f else False

    def _write(self, f):
        try:
            self.p.save(f)
        except OSError as e:
            self.say(f"The project could not be saved: {e}", True)
            return False
        self.saved = self.mark
        self._words()
        self.say(f"Saved {f}")
        return True

    def remember(self):
        """What the start screen offers as the last session: the project's own file, or for a project never saved under a
        name, a copy of it with its map in the user's folder."""
        if self.quiet:
            return
        if self.p.path:
            self.settings.setValue("last_project", self.p.path)
            return
        f = user_dir() / SESSION
        try:
            self.p.save(f, copy=True)
        except OSError as e:
            QMessageBox.warning(self, NAME, f"The session could not be kept for next time: {e}")
            return
        self.settings.setValue("last_project", str(f))

    def guard(self, fn, said):
        """Do something with a file, and say how it went."""
        try:
            fn()
        except (OSError, ValueError) as e:
            self.say(str(e), True)
        else:
            self.say(said)

    def _about(self):
        QMessageBox.about(self, NAME, f"<b>{NAME} {__version__}</b>, an early test version.<p>Free software under the GNU General Public License 3. It comes with no warranty.<p>"
                          "Wire solver: nec2++ (PyNEC). Sketch solver: planegcs from FreeCAD. Solids: Open CASCADE. Pictures: VTK. Window: Qt.<p>"
                          "Rules shown are US ones read in December 2026. They are advice: check them yourself before you transmit.<p>" + legal.SHORT)

    # ------------------------------------------------------------ settings
    def _units(self):
        self.unit = "ft" if self.unit == "m" else "m"
        self.settings.setValue("unit", self.unit)
        self._reload()

    def _theme(self):
        n = "light" if theme.name() == "dark" else "dark"
        self.settings.setValue("theme", n)
        theme.set_theme(n)
        self.setStyleSheet(theme.stylesheet())
        for t in self.pages:
            for v in (getattr(t, "view", None),):
                if v is not None:
                    v.restyle()
        self._reload()

    # ------------------------------------------------------------ the status line
    def say(self, text, bad=False):
        self.status.setObjectName("warn" if bad else "muted")
        self.status.setStyleSheet(f"color: {theme.c('error' if bad else 'muted')};")
        self.status.setText(text)

    def progress(self, who, x, what):
        if x is None:
            self.work.pop(who, None)
        else:
            if who not in self.work:
                self.say(what + "...")
            self.work[who] = x
        on = bool(self.work)
        self.bar.setVisible(on)
        self.stop_b.setVisible(on)
        if on:
            self.bar.setValue(int(100 * sum(self.work.values()) / len(self.work)))
        elif self.status.text().endswith("..."):
            self.say("Ready")

    def _stop(self):
        for r in list(self.work):
            r.stop()

    def closeEvent(self, e):
        if not self.leave():
            e.ignore()
            return
        self.remember()
        for t in self.pages:
            t.run.wait()
            if getattr(t, "view", None) is not None:
                t.view.Finalize()
        super().closeEvent(e)


def run(path=None):
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("sharxbyte.AntennaTestLab")
    settings = QSettings("AntennaTestLab", "AntennaTestLab")
    theme.set_theme(settings.value("theme", "dark"))
    from .help import accepted
    if not accepted(None, settings):
        return 0
    note = ""
    if path:
        w = Window(None, settings)
        w.open_path(path)
    else:
        from .start import Start
        s = Start(settings)
        if not s.exec() or s.project is None:
            return 0
        w, note = Window(s.project, settings), s.note
    w.showMaximized()
    if note:
        w.say(note, True)
    return app.exec()
