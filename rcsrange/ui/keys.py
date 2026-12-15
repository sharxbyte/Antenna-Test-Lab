"""Keys and mouse buttons the user can change, and the Options window where they do. Kept in the program's settings, not in a project."""
from __future__ import annotations

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QKeySequenceEdit, QScrollArea, QTabWidget, QVBoxLayout,
                               QWidget)

from . import theme
from .widgets import Choice, Number, button, check, label

# name: (what it does, the key it starts with)
KEYS = {
    "new": ("New project", "Ctrl+N"), "open": ("Open a project", "Ctrl+O"), "save": ("Save", "Ctrl+S"), "save_as": ("Save as", "Ctrl+Shift+S"),
    "undo": ("Undo", "Ctrl+Z"), "redo": ("Redo", "Ctrl+Y"), "redo2": ("Redo, second key", "Ctrl+Shift+Z"),
    "tab1": ("First tab", "Ctrl+1"), "tab2": ("Second tab", "Ctrl+2"), "tab3": ("Third tab", "Ctrl+3"), "tab4": ("Fourth tab", "Ctrl+4"),
    "tab5": ("Fifth tab", "Ctrl+5"),
    "frame": ("Zoom to the selection", "F"), "home": ("Show everything", "Home"), "delete": ("Delete what is selected", "Del"),
    "lock": ("Lock or unlock nodes (Model)", "L"), "play": ("Play or pause (Large Test Range)", "Space"),
    "copy": ("Copy an object (Large Test Range)", "Ctrl+C"), "paste": ("Paste an object (Large Test Range)", "Ctrl+V"),
    "duplicate": ("Duplicate an object (Large Test Range)", "Ctrl+D"),
}
MOUSE = {"turn": "right", "flip_wheel": False, "turn_speed": 1.0, "zoom_speed": 1.0}
FIXED = ("Esc", "Return", "Enter")                     # always cancel and confirm

_keys = {k: v[1] for k, v in KEYS.items()}
mouse = dict(MOUSE)
general = dict(hints=True)


def load(settings):
    """Read what was saved. Anything missing is as the program came."""
    def yes(name, first):
        return str(settings.value(name, first)).lower() == "true"
    for k, (_, first) in KEYS.items():
        _keys[k] = str(settings.value(f"keys/{k}", first) or "")
    mouse.update(turn="middle" if settings.value("mouse/turn", "right") == "middle" else "right", flip_wheel=yes("mouse/flip_wheel", False),
                 turn_speed=float(settings.value("mouse/turn_speed", 1.0)), zoom_speed=float(settings.value("mouse/zoom_speed", 1.0)))
    general["hints"] = yes("hints", True)


def key(name):
    """The key of an action, as text for a menu or a tip. Empty if it has none."""
    return _keys[name]


def clashes(new):
    """Words for the first key that two actions share, or that has a fixed use. None if all are fine."""
    seen = {}
    for k, v in new.items():
        if not v:
            continue
        if v in FIXED:
            return f"{v} always confirms or cancels. Choose another key for “{KEYS[k][0]}”"
        if v in seen:
            return f"{v} is used for both “{KEYS[seen[v]][0]}” and “{KEYS[k][0]}”"
        seen[v] = k
    return None


def save(settings, keys, mouse_, general_):
    for k, v in keys.items():
        settings.setValue(f"keys/{k}", v)
    for k, v in mouse_.items():
        settings.setValue(f"mouse/{k}", str(v).lower() if isinstance(v, bool) else v)
    settings.setValue("hints", str(general_["hints"]).lower())
    load(settings)


def hint(*more, left="turn"):
    """The line of mouse controls under a 3D view. left: what a left drag does there. more: what else the view can do."""
    turn, pan = ("right", "middle") if mouse["turn"] == "right" else ("middle", "right")
    return "   ·   ".join([f"Revolve: {turn}{' or left' if left == 'turn' else ''} drag", f"Pan: {pan} drag" + (" or Shift+left drag" if left == "turn" else ""),
                           f"Zoom: wheel ({'down' if mouse['flip_wheel'] else 'up'} comes closer)", *more])


class Hints(QWidget):
    """The mouse controls of a view, in one line under it. words: a function that gives the line."""

    def __init__(self, words):
        super().__init__(objectName="panel")
        self.words, self.line = words, label("", "muted")
        h = QHBoxLayout(self)
        h.setContentsMargins(10, 3, 10, 3)
        h.addWidget(self.line)
        self.renew()

    def renew(self):
        self.line.setText(self.words())
        self.setHidden(not general["hints"])


class Options(QDialog):
    """Keys, mouse and other settings. After OK they are saved, and the window puts them to use (Window.apply_options)."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Options")
        self.resize(560, 640)
        lay = QVBoxLayout(self)
        pages = self.pages = QTabWidget()
        lay.addWidget(pages, 1)

        w = QWidget(objectName="panel")
        f = QFormLayout(w)
        f.addRow(label("Click a box and press the new key. Clear it to have no key. Esc always cancels and Enter always confirms.", "muted"))
        self.edits = {}
        for k, (what, first) in KEYS.items():
            e = self.edits[k] = QKeySequenceEdit(QKeySequence(_keys[k]))
            e.setMaximumSequenceLength(1)
            e.setClearButtonEnabled(True)
            e.setToolTip(f"Starts as {first}")
            f.addRow(what, e)
        s = QScrollArea()
        s.setWidgetResizable(True)
        s.setWidget(w)
        pages.addTab(s, "Keys")

        w = QWidget(objectName="panel")
        f = QFormLayout(w)
        self.turn = Choice([("Right button (middle pans)", "right"), ("Middle button (right pans)", "middle")], mouse["turn"])
        self.flip = check("Reverse the wheel", mouse["flip_wheel"], None, "Wheel down comes closer, instead of wheel up")
        self.turn_speed = Number(mouse["turn_speed"], "%", 100, 10, 500, 0)
        self.zoom_speed = Number(mouse["zoom_speed"], "%", 100, 10, 500, 0)
        f.addRow("Revolve the view with", self.turn)
        f.addRow("Revolving speed", self.turn_speed)
        f.addRow("Zoom speed", self.zoom_speed)
        f.addRow(self.flip)
        f.addRow(label("The left button always selects, and a right click without a drag always opens the menu.", "muted"))
        pages.addTab(w, "Mouse")

        from .. import native
        w = QWidget(objectName="panel")
        f = QFormLayout(w)
        self.look = Choice([("Dark", "dark"), ("Light", "light")], theme.name())
        self.hints = check("Show the mouse controls under the 3D views", general["hints"], None)
        self.native = check("Compiled drawing (Rust)", native.active(), None, "Draws the same as without it, but faster")
        self.native.setEnabled(native.available())
        f.addRow("Colours", self.look)
        f.addRow(self.hints)
        f.addRow(self.native)
        pages.addTab(w, "General")

        self.wrong = label("", "warn")
        lay.addWidget(self.wrong)
        b = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        b.addButton(button("Original settings", self.original, "Puts every key and mouse setting back as the program came"), QDialogButtonBox.ButtonRole.ResetRole)
        b.accepted.connect(self.accept)
        b.rejected.connect(self.reject)
        lay.addWidget(b)

    def original(self):
        for k, e in self.edits.items():
            e.setKeySequence(QKeySequence(KEYS[k][1]))
        self.turn.setCurrentIndex(0)
        self.flip.setChecked(MOUSE["flip_wheel"])
        self.turn_speed.set(1.0)
        self.zoom_speed.set(1.0)
        self.hints.setChecked(True)

    def keys(self):
        return {k: e.keySequence().toString(QKeySequence.SequenceFormat.PortableText) for k, e in self.edits.items()}

    def accept(self):
        bad = clashes(self.keys())
        self.wrong.setText(bad or "")
        if bad:
            self.pages.setCurrentIndex(0)
            return
        save(self.win.settings, self.keys(), dict(turn=self.turn.value(), flip_wheel=self.flip.isChecked(), turn_speed=self.turn_speed.value() / 100,
                                                  zoom_speed=self.zoom_speed.value() / 100), dict(hints=self.hints.isChecked()))
        self.win.apply_options(self.look.value(), self.native.isChecked())
        super().accept()
