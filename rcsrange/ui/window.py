"""The main window: top bar, work tabs, bottom bar, undo, saving and background work."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QComboBox, QFileDialog, QHBoxLayout, QLineEdit, QMainWindow, QMenu,
                               QMessageBox, QProgressBar, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from .. import gpu, native, pattern, procs
from ..const import data_dir, user_dir
from ..model import save_solid
from ..project import Project, demo, water_problems
from . import keys, theme
from .model_tab import ModelTab
from .range_tab import RangeTab
from .radar_tab import RadarTestTab
from .report_tab import ReportTab
from .wind_tab import WindTab
from .widgets import Job, Switch, Tabs, button, check, documents, free_name, label, projects

DONATE = "https://paypal.me/sharxbyte"

FILTER = "Test range projects (*.rcsproj)"


class Window(QMainWindow):
    def __init__(self, project=None, path=None, settings=None):
        super().__init__()
        self.setWindowIcon(QIcon(str(data_dir() / "icon.ico")))
        self.settings = settings or QSettings("RCSTestRange", "RCSTestRange")
        theme.set_theme(self.settings.value("theme", "dark"))
        native.use(str(self.settings.value("native", "true")).lower() != "false")   # compiled drawing, on unless switched off
        self.p = project or Project()
        self.path = Path(path) if path else None
        keys.load(self.settings)
        self.undo_, self.redo_, self._key, self._key_time = [], [], None, 0.0
        self.dirty = False
        self.job = None

        top = QWidget(objectName="topbar")
        h = QHBoxLayout(top)
        h.setContentsMargins(8, 3, 8, 3)
        h.setSpacing(6)
        h.addWidget(self.menu("File", self.fill_file))
        h.addWidget(self.menu("Edit", self.fill_edit))
        h.addWidget(self.menu("View", self.fill_view))
        h.addWidget(self.menu("Options", self.fill_options))
        h.addStretch(1)
        self.theme_b = Switch(("☀ Light", "☾ Dark"), "Light or dark colours")
        self.theme_b.setChecked(theme.name() == "dark")
        self.theme_b.toggled.connect(lambda *_: self.flip_theme())
        h.addWidget(self.theme_b)
        self.donate_b = button("♥ Donate", self.donate, "Support this program through PayPal (opens " + DONATE + " in your browser)")
        h.addWidget(self.donate_b)

        # the work tabs have a bar of their own under the menus. A tab keeps its number, which projects save, wherever it stands
        self.tabs = Tabs(["Large Test Range", "Model", "Wind Tunnel", "Radar Profile", "Small Scale Range"], order=(1, 2, 4, 3, 0))
        self.tabs.changed.connect(self.show_tab)
        work = QWidget(objectName="topbar")
        wl = QHBoxLayout(work)
        wl.setContentsMargins(4, 0, 4, 0)
        wl.addWidget(self.tabs)

        bottom = QWidget(objectName="bottombar")
        b = QHBoxLayout(bottom)
        b.setContentsMargins(12, 5, 12, 5)
        self.msg = label("", wrap=False)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setFixedWidth(220)
        self.bar.setTextVisible(False)
        self.stop_b = button("Stop", self.stop)
        b.addWidget(self.msg, 1)
        b.addWidget(self.bar)
        b.addWidget(self.stop_b)
        self.msg.setMinimumHeight(self.stop_b.sizeHint().height())     # so that the views above keep their size while a calculation runs
        self.bar.hide()
        self.stop_b.hide()

        self.range_tab, self.model_tab, self.wind_tab, self.report_tab = RangeTab(self), ModelTab(self), WindTab(self), ReportTab(self)
        self.radar_tab = RadarTestTab(self)
        b.insertWidget(1, self.range_tab.terrain_job_panel)    # the terrain download's slim bar, whichever tab is open
        self.pages = [self.range_tab, self.model_tab, self.wind_tab, self.report_tab, self.radar_tab]
        self.stack = QStackedWidget()
        for w in self.pages:
            self.stack.addWidget(w)
        c = QWidget()
        v = QVBoxLayout(c)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(top)
        v.addWidget(work)
        v.addWidget(self.stack, 1)
        v.addWidget(bottom)
        self.setCentralWidget(c)
        self.setAcceptDrops(True)

        self.shortcuts = {}
        self.set_shortcuts()
        QShortcut(QKeySequence("Esc"), self, lambda: self.page().escape())
        self.autosave = QTimer(self, interval=180_000)
        self.autosave.timeout.connect(self.keep_copy)
        self.autosave.start()
        self.setStyleSheet(theme.stylesheet())
        self.resize(1440, 900)
        self.restore_view()

    def typing(self):
        return isinstance(QApplication.focusWidget(), (QLineEdit, QAbstractSpinBox, QComboBox))

    def page(self):
        return self.pages[self.tabs.index()]

    def set_shortcuts(self):
        """Give every action its key (keys.py). A key without Ctrl or Alt, and copy and paste, must not fire while a value is being typed."""
        def on_range(f):
            return lambda: self.page() is self.range_tab and f()
        r = self.range_tab
        do = {"new": self.new, "open": self.open, "save": self.save, "save_as": self.save_as, "undo": self.undo, "redo": self.redo, "redo2": self.redo,
              **{f"tab{k + 1}": lambda i=i: self.show_tab(i) for k, i in enumerate(self.tabs.order)},
              "frame": lambda: self.page().frame(), "home": self.home, "delete": lambda: self.page().delete(),
              "lock": self.model_tab.toggle_lock, "play": r.toggle_play,
              "copy": on_range(r.copy_item), "paste": on_range(r.paste_item), "duplicate": on_range(r.duplicate_item)}
        for s in self.shortcuts.values():
            s.setEnabled(False)
            s.deleteLater()
        self.shortcuts = {}
        for name, f in do.items():
            k = keys.key(name)
            if k:
                free = ("Ctrl" in k or "Alt" in k) and name not in ("copy", "paste", "duplicate")
                self.shortcuts[name] = QShortcut(QKeySequence(k), self, lambda f=f, free=free: f() if free or not self.typing() else None)
        r.play_b.setToolTip("Play or pause" + (f" ({keys.key('play')})" if keys.key("play") else ""))

    def options(self):
        keys.Options(self).exec()

    def apply_options(self, look, compiled):
        """Put the settings of the Options window to use."""
        self.set_shortcuts()
        if native.available() and compiled != native.active():
            self.toggle_native()
        for w in self.findChildren(keys.Hints):
            w.renew()
        if look != theme.name():
            self.flip_theme()
        else:
            self.page().refresh()
        self.message("Options saved")

    def home(self):
        self.page().home()
        self.page().refresh()

    # ------------------------------------------------------------ menus
    @staticmethod
    def donate():
        QDesktopServices.openUrl(QUrl(DONATE))

    def menu(self, name, fill):
        b = QToolButton()
        b.setText(name)
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        b.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        m = QMenu(b)
        m.aboutToShow.connect(lambda: (m.clear(), fill(m)))
        b.setMenu(m)
        return b

    @staticmethod
    def act(m, text, fn, key="", on=True, checked=None):
        a = QAction(text + (f"\t{key}" if key else ""), m)
        a.setEnabled(on)
        if checked is not None:
            a.setCheckable(True)
            a.setChecked(checked)
        a.triggered.connect(lambda *_: fn())
        m.addAction(a)

    def fill_file(self, m):
        self.act(m, "New", self.new, keys.key("new"))
        self.act(m, "Open…", self.open, keys.key("open"))
        r = m.addMenu("Recent")
        rec = self.recent()
        r.setEnabled(bool(rec))
        for f in rec:
            self.act(r, f, lambda f=f: self.open(f))
        self.act(m, "Open example", self.example)
        m.addSeparator()
        self.act(m, "Save", self.save, keys.key("save"))
        self.act(m, "Save as…", self.save_as, keys.key("save_as"))
        m.addSeparator()
        self.act(m, "Import object/craft…", lambda: (self.show_tab(1), self.model_tab.import_file()))
        self.act(m, "Import as another craft…", lambda: (self.show_tab(1), self.model_tab.import_another()))
        self.act(m, "Export model…", self.export_model, on=self.model_tab.m is not None)
        m.addSeparator()
        self.act(m, "Quit", self.close)

    def fill_edit(self, m):
        for word, fn, key, steps, back in (("Undo", self.undo, keys.key("undo"), self.undo_, True), ("Redo", self.redo, keys.key("redo"), self.redo_, False)):
            own = self.page() is self.model_tab and self.model_tab.own_steps(back)
            here = bool(steps) and steps[-1][2] in (None, self.where())
            self.act(m, word + ("" if own or not steps else f": {steps[-1][0]}" + ("" if here else f" (in {steps[-1][2]})")), fn, key, bool(own or here))

    def fill_view(self, m):
        on = self.tabs.index() == 2
        self.act(m, "Airflow lines", lambda: self.wind_tab.set_view_option("lines"), on=on, checked=self.wind_tab.opt["lines"])
        self.act(m, "Force and lift indicators", lambda: self.wind_tab.set_view_option("arrows"), on=on, checked=self.wind_tab.opt["arrows"])
        self.act(m, "Animate wind tunnel", self.wind_tab.toggle_animation, on=on, checked=self.wind_tab.opt["animate"])
        self.act(m, "Animate sensors, defences and weather", self.range_tab.toggle_animation, on=self.tabs.index() == 0,
                 checked=self.range_tab.anim)

    def fill_options(self, m):
        self.act(m, "Keys, mouse and other settings…", self.options)
        m.addSeparator()
        self.act(m, "Mouse controls under the 3D views", self.flip_hints, checked=keys.general["hints"])
        self.act(m, "Compiled drawing (Rust)" if native.available() else "Compiled drawing (Rust): not installed", self.toggle_native,
                 on=native.available(), checked=native.active())

    def flip_hints(self):
        keys.general["hints"] = not keys.general["hints"]
        self.settings.setValue("hints", str(keys.general["hints"]).lower())
        for w in self.findChildren(keys.Hints):
            w.renew()

    def toggle_native(self):
        """Build animated shapes with the compiled module, or with numpy. Both draw the same; the module is faster."""
        native.use(not native.active())
        self.settings.setValue("native", "true" if native.active() else "false")
        self.message("Compiled drawing " + ("on" if native.active() else "off: numpy is used"))

    def flip_calc(self, k):
        self.begin("Change calculation", where=None)
        self.p.calc[k] = not self.p.calc.get(k, True)
        self.touch()
        self.page().refresh()

    def calc_checks(self, *names):
        """Tick boxes for how echoes are calculated, for the tabs that use them. They are the same settings in every tab."""
        card = gpu.device() is not None
        what = dict(edges=("Edge waves", "Adds the echo of sharp edges"), bounces=("Multiple bounces", "Follows the wave from face to face. Slower"),
                    heat=("Heat and growth in fast flight", "Warms the skin, and lets hot layers grow and fail"),
                    gpu=("Use the graphics card", f"Calculates on {gpu.name()}, which is much faster" if card else ""))
        return [check(what[k][0], bool(self.p.calc.get(k, True)), lambda *_, k=k: QTimer.singleShot(0, lambda: self.flip_calc(k)), what[k][1])
                for k in names if k != "gpu" or card]

    # ------------------------------------------------------------ the 3D RCS pattern, one for every tab
    def share(self, e, by=None):
        """Keep a pattern (pattern.entry) with the project and set the other tab to it, so neither works it out again."""
        pattern.keep(self.p, e)
        self.dirty = True
        for t in (self.report_tab, self.radar_tab):
            if t is not by:
                t.follow(e["data"])

    def share_all(self, patterns):
        """Share every pattern a run made (simulate.take_patterns)."""
        for e in patterns:
            self.share(e)

    def export_echo(self, p, e):
        m = p.model(e["data"]["model_id"])
        f, _ = QFileDialog.getSaveFileName(self, "Export the 3D RCS pattern", documents(f"{m.name} {e['data']['freq'] / 1e9:.4g} GHz{pattern.SUFFIX}"
                                           if not e["data"]["sonar"] else f"{m.name} {e['data']['freq'] / 1e3:.4g} kHz{pattern.SUFFIX}"), pattern.FILTER)
        if f:
            f = f if f.lower().endswith(pattern.SUFFIX) else f + pattern.SUFFIX
            try:
                pattern.save(f, p, e)
            except OSError as x:
                self.message(f"Could not write {f}: {x}", "error")
                return
            self.message("Exported " + f)

    def import_echo(self, path=None):
        if self.job:
            self.message("Something is being calculated. Wait for it, or press Stop", "warn")
            return
        f = path or QFileDialog.getOpenFileName(self, "Import a 3D RCS pattern", documents(), pattern.FILTER)[0]
        if not f:
            return
        try:
            q = pattern.load(f)
        except (ValueError, OSError) as x:
            self.message(str(x), "error")
            return
        self.begin("Import 3D RCS pattern", where=None)
        was = dict(self.p.calc)
        e, added = pattern.merge(self.p, q)
        r = e["data"]
        if not r["sonar"]:
            self.radar_tab.mode = "layers"             # the file brings the model with its layers, so that is what is shown
        self.share(e)
        self.touch()
        self.show_tab(3 if r["sonar"] and self.page() is not self.range_tab else self.tabs.index())
        words = [f"Imported the pattern of {self.p.model(r['model_id']).name}" + (", and the model with it" if added else "")]
        words += [f"{n} turned {'on' if self.p.calc[k] else 'off'} to match it" for k, n in (("edges", "Edge waves"), ("bounces", "Multiple bounces"))
                  if bool(was.get(k, True)) != bool(self.p.calc[k])]
        if r["sonar"]:
            words.append("It is a sonar echo, so it shows in Radar Profile only")
        if self.page() is self.range_tab:
            words.append(self.range_tab.pattern_fits(e))
        self.message(". ".join(words))

    # ------------------------------------------------------------ undo
    def where(self):
        """The tab that is open. Undo only takes back what was done there (user, 2026-12-14)."""
        t = self.tabs.buttons[self.tabs.index()].text()
        return f"{t}, {self.model_tab.activity()}" if self.page() is self.model_tab else t

    def begin(self, name, key=None, where=""):
        """Call before changing the project. Quick changes to one control count as one step. where: the tab the change
        belongs to, if not the open one; None: the whole program's, which can be undone anywhere."""
        now = time.monotonic()
        if key and key == self._key and now - self._key_time < 1.5 and self.undo_:
            self._key_time = now
            return
        self._key, self._key_time = key, now
        self.undo_.append((name, self.p.snapshot(), self.where() if where == "" else where))
        del self.undo_[:-100]
        self.redo_.clear()

    def touch(self):
        self.dirty = True
        self.update_title()
        self.check()

    def _swap(self, a, b, word):
        """Take one step from a to b. The name of the step, or None if none was taken."""
        if a and a[-1][2] not in (None, self.where()):
            self.message(f"Nothing to {word} in this tab. The last change was “{a[-1][0]}” in {a[-1][2]}: open that to {word} it")
        elif a and not self.job:
            name, p, where = a.pop()
            b.append((name, self.p.snapshot(), where))
            p.results = self.p.results
            self.p = p
            self._key = None
            self.dirty = True
            self.update_title()
            self.page().refresh()
            self.check()
            return name
        return None

    def undo(self):
        """An open sketch or stack draft in the Model tab takes its own steps back first, before the project's history."""
        if self.page() is self.model_tab and self.model_tab.own_step(True):
            return
        if self._swap(self.undo_, self.redo_, "undo") == self.model_tab.op.CUT:
            self.model_tab.op.reopen()

    def redo(self):
        if self.page() is self.model_tab and self.model_tab.own_step(False):
            return
        self._swap(self.redo_, self.undo_, "redo")

    # ------------------------------------------------------------ bars
    def update_title(self):
        n = self.path.stem if self.path else "New project"
        self.setWindowTitle(f"{n}{' *' if self.dirty else ''} – Open RCS and Aerodynamics SimLab")

    def message(self, text, kind=None):
        self.msg.setText(text)
        self.msg.setToolTip(text)
        self.msg.setStyleSheet("" if kind is None else f"color: {theme.c('error' if kind == 'error' else 'weak')};")

    def check(self):
        """Problems that stay in the bottom bar until they are fixed."""
        w = water_problems(self.p)
        if w:
            self.message(w[0], "warn")
            self._standing = True
        elif getattr(self, "_standing", False):
            self._standing = False
            self.message("")

    def start(self, fn, done, name):
        """Run fn(progress, should_stop) in the background, then done(result)."""
        if self.job:
            self.message("Something is already being calculated. Wait for it, or press Stop", "warn")
            return
        j = self.job = Job(fn)
        self.message(name + "…")
        self.bar.setValue(0)
        self.bar.show()
        self.stop_b.show()
        j.progressed.connect(lambda x: self.bar.setValue(int(1000 * x)))
        j.staged.connect(lambda t: self.message(f"{name}: {t}…"))

        def end():
            self.bar.hide()
            self.stop_b.hide()
            j.wait()
            self.job = None
        j.finished_ok.connect(lambda r: (end(), done(r), self.update_title()))
        j.failed.connect(lambda e: (end(), self.message(e or "Stopped", "error" if e else None)))
        j.start()

    def stop(self):
        if self.job:
            self.job.stopped = True
            self.message("Stopping…")

    def flip_theme(self):
        n = "light" if theme.name() == "dark" else "dark"
        theme.set_theme(n)
        self.settings.setValue("theme", n)
        self.setStyleSheet(theme.stylesheet())
        self.show_tab(self.tabs.index())

    # ------------------------------------------------------------ tabs
    def show_tab(self, i):
        if self.range_tab.playing and i != 0:
            self.range_tab.toggle_play()
        self.tabs.buttons[i].setChecked(True)
        self.stack.setCurrentIndex(i)
        self.theme_b.blockSignals(True)
        self.theme_b.setChecked(theme.name() == "dark")
        self.theme_b.blockSignals(False)
        self.theme_b.update()
        self.pages[i].refresh()

    def edit_model(self, mid):
        self.model_tab.open(mid)
        self.model_tab.mid = mid
        self.show_tab(1)

    def collect_view(self):
        self.p.view = dict(tab=self.tabs.index(), range=self.range_tab.get_state(), model=self.model_tab.get_state(),
                           wind=self.wind_tab.get_state(), report=self.report_tab.get_state(), radar=self.radar_tab.get_state(),
                           tabs=len(self.pages))

    def restore_view(self):
        v = self.p.view
        self.range_tab.set_state(v.get("range", {}))
        self.model_tab.set_state(v.get("model", {}))
        self.report_tab.set_state(v.get("report", dict(model=None, seen=None)))
        self.wind_tab.set_state(v.get("wind", {}))
        self.radar_tab.set_state(v.get("radar", {}))
        tab = v.get("tab", 0 if self.p.items else 1)      # an empty project begins with its model
        self.show_tab(tab + 1 if tab == 2 and "tabs" not in v else tab)       # saved before the Wind Tunnel tab existed
        self.update_title()
        self.check()

    # ------------------------------------------------------------ files
    def replace_project(self, p, path=None):
        self.p, self.path = p, path
        self.undo_.clear()
        self.redo_.clear()
        self.dirty = False
        self.restore_view()

    def may_leave(self):
        if self.job:
            self.stop()
            self.job.wait(10_000)
        pending = self.model_tab.has_pending_tile_sculpt()
        leave = True
        if self.dirty or pending:
            b = QMessageBox.StandardButton
            a = QMessageBox.question(self, "Unsaved changes", "Save the changes to this project?", b.Save | b.Discard | b.Cancel)
            if a == b.Discard:
                self.model_tab.discard_tile_sculpt(all_stacks=True, refresh=False)
            else:
                leave = a == b.Save and self.save()
        if leave and not self.range_tab.stop_terrain_before_leaving():
            self.message("Wait for the terrain download to stop before leaving", "warn")
            return False
        return leave

    def new(self):
        if self.may_leave():
            self.replace_project(Project())

    def example(self):
        if self.may_leave():
            self.replace_project(demo())
            self.message("This example is made up. Open Simulate and press Run")

    def open(self, path=None):
        if not self.may_leave():
            return
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open project", projects(), FILTER)
        if path:
            try:
                p = Project.load(path)
            except (ValueError, OSError) as e:
                self.message(str(e), "error")
                return
            self.replace_project(p, Path(path))
            self.remember(path)
            self.message("Opened " + str(path))

    def save(self):
        """Save to the project's file; a project never saved goes straight into Documents\\RCS Projects under a name
        no other project there has. Save as is the way to put it anywhere else."""
        return self.write(self.path or free_name(projects(), "Test range", ".rcsproj"))

    def save_as(self):
        f, _ = QFileDialog.getSaveFileName(self, "Save project", str(self.path or free_name(projects(), "Test range", ".rcsproj")),
                                           FILTER)
        return self.write(Path(f)) if f else False

    def write(self, path):
        if not self.model_tab.apply_tile_sculpt(all_stacks=True):
            return False
        self.collect_view()
        try:
            self.p.save(path)
        except OSError as e:
            self.message(f"The project could not be saved: {e}", "error")
            return False
        self.path, self.dirty = path, False
        self.remember(path)
        self.drop_copy()
        self.update_title()
        self.message("Saved " + str(path))
        return True

    def export_model(self):
        m = self.model_tab.m
        mesh = "Meshes (*.stl *.obj *.ply *.glb)"
        f, _ = QFileDialog.getSaveFileName(self, "Export model", documents(m.name + (".step" if m.cad else ".stl")),
                                           "CAD solid (*.step *.stp);;" + mesh if m.cad else mesh)
        if f:
            try:
                if m.cad and f.lower().endswith((".step", ".stp")):
                    save_solid(m, f)
                    self.message("Saved " + f + " as a solid")
                    return
                m.mesh().export(f)
                self.message("Saved " + f + ". Lengths are in metres")
            except (OSError, ValueError) as e:
                self.message(f"The model could not be saved: {e}", "error")

    def recent(self):
        r = self.settings.value("recent", []) or []
        return [x for x in ([r] if isinstance(r, str) else r) if Path(x).exists()][:8]

    def remember(self, path):
        s = str(path)
        self.settings.setValue("recent", [s] + [x for x in self.recent() if x != s][:7])

    # ------------------------------------------------------------ spare copy, for crashes
    @staticmethod
    def copy_path():
        return user_dir() / "unsaved copy.rcsproj"

    def keep_copy(self):
        if self.dirty and not self.job:
            self.collect_view()
            try:
                self.p.save(self.copy_path())
            except OSError:
                pass                                  # a missing spare copy must not interrupt work

    def drop_copy(self):
        self.copy_path().unlink(missing_ok=True)

    def offer_copy(self):
        if not self.copy_path().exists():
            return
        b = QMessageBox.StandardButton
        if QMessageBox.question(self, "Unsaved work", "The program closed with unsaved work last time. Open it?", b.Yes | b.No) == b.Yes:
            try:
                self.replace_project(Project.load(self.copy_path()))
                self.dirty = True
                self.update_title()
                return
            except (ValueError, OSError) as e:
                self.message(str(e), "error")
        self.drop_copy()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        f = e.mimeData().urls()[0].toLocalFile()
        if f.lower().endswith(".rcsproj"):
            self.open(f)
        else:
            self.show_tab(1)
            self.model_tab.import_file(f)

    def closeEvent(self, e):
        if self.may_leave():
            self.drop_copy()
            procs.end_all()                  # helpers and solvers still running, before anything waits for them
            self.model_tab.tools.wait()
            for w in (self.range_tab.view, self.model_tab.view, self.model_tab.sandwich, self.wind_tab.view, self.report_tab.view, self.radar_tab.view):
                w.Finalize()
            e.accept()
        else:
            e.ignore()


def run(path=None):
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    w = Window()
    w.showMaximized()                    # the whole screen it opens on, up to the taskbar wherever it sits (ROADMAP 0.5);
    if path:                             # Windows keeps a maximised window to the work area as the taskbar moves or hides
        w.open(path)
    else:
        w.offer_copy()
    try:
        return app.exec()
    finally:
        procs.end_all(final=True)        # also what a calculation started after the window had closed
