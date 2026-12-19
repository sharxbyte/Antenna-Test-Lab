"""Help menu: the directory of radio sites, the disclaimer, station settings (callsign, time zone) and a novelty calculator."""
from __future__ import annotations

import csv

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHeaderView, QLabel, QLineEdit, QTableWidget, QTableWidgetItem,
                               QTextBrowser, QVBoxLayout)

from .. import clock, legal, novelty, qrz
from ..const import data_dir
from .common import Runner
from .widgets import Choice, Number, button, label, row


def directory():
    """Rows of data/help/directory.csv: name, link, archive, description, credits, checked."""
    with open(data_dir() / "help" / "directory.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


class Directory(QDialog):
    """Classic and useful radio sites. Each link opens in the browser; a site that is gone links to its archive.org copy."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Directory of radio sites")
        self.resize(1100, 640)
        v = QVBoxLayout(self)
        v.addWidget(label("Sites other people made and keep. The program does not control them: what they say is theirs. "
                          "Where a site is gone, the link goes to its copy at the Internet Archive (archive.org).", "muted"))
        self.find = QLineEdit()
        self.find.setPlaceholderText("Find a site by any word")
        self.find.textChanged.connect(self._filter)
        v.addWidget(self.find)
        rows = directory()
        t = self.table = QTableWidget(len(rows), 4)
        t.setHorizontalHeaderLabels(["Name", "Link", "Description", "Credits"])
        t.verticalHeader().hide()
        t.setWordWrap(True)
        for i, r in enumerate(rows):
            url = r["archive"] or r["link"]
            link = QLabel(f'<a href="{url}">{url}</a>' + (" (archived copy)" if r["archive"] else ""))
            link.setOpenExternalLinks(True)
            link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
            t.setItem(i, 0, QTableWidgetItem(r["name"]))
            t.setCellWidget(i, 1, link)
            t.setItem(i, 2, QTableWidgetItem(r["description"]))
            t.setItem(i, 3, QTableWidgetItem(r["credits"]))
        h = t.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        t.resizeRowsToContents()
        v.addWidget(t, 1)
        b = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        b.rejected.connect(self.reject)
        v.addWidget(b)
        self.rows = rows

    def _filter(self, s):
        s = s.lower().strip()
        for i, r in enumerate(self.rows):
            self.table.setRowHidden(i, bool(s) and s not in " ".join(r.values()).lower())


def disclaimer(parent, ask=False):
    """Show the disclaimer. With ask, the user must accept it; returns whether they did."""
    d = QDialog(parent)
    d.setWindowTitle("Before you use the results")
    d.resize(640, 560)
    v = QVBoxLayout(d)
    t = QTextBrowser()
    t.setHtml(legal.html())
    v.addWidget(t, 1)
    if ask:
        b = QDialogButtonBox()
        b.addButton("I understand and accept", QDialogButtonBox.ButtonRole.AcceptRole)
        b.addButton("Quit", QDialogButtonBox.ButtonRole.RejectRole)
    else:
        b = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    b.accepted.connect(d.accept)
    b.rejected.connect(d.reject)
    v.addWidget(b)
    return d.exec() == QDialog.DialogCode.Accepted


def accepted(parent, settings):
    """At the first start, and whenever the text changes, the user accepts the disclaimer once."""
    if int(settings.value("legal_version", 0) or 0) >= legal.VERSION:
        return True
    if not disclaimer(parent, True):
        return False
    settings.setValue("legal_version", legal.VERSION)
    return True


_qrz = {"client": None, "typed": {}}           # this run only: the signed-in client, and passwords typed but not kept


def qrz_client(settings):
    """The QRZ client for the username in the settings, signed in on first use. Raises qrz.LoginFailed if no login is set."""
    user = (settings.value("qrz_user", "") or "").strip()
    c = _qrz["client"]
    if c is not None and c.username == user:
        return c
    pw = _qrz["typed"].get(user) or qrz.password(user)
    c = _qrz["client"] = qrz.Client(user, pw)
    return c


class Settings(QDialog):
    """Station settings kept between sessions: callsign, time zone and the QRZ.com login."""

    def __init__(self, parent, settings):
        super().__init__(parent)
        self.s = settings
        self.setWindowTitle("Station settings")
        f = QFormLayout(self)
        self.call = QLineEdit(settings.value("callsign", "") or "")
        self.call.setPlaceholderText("Your callsign, if you have one")
        self.call.setMaxLength(12)
        f.addRow("Callsign", self.call)
        self.zone = Choice(clock.choices(), settings.value("timezone", clock.OWN) or clock.OWN)
        f.addRow("Time zone", self.zone)
        f.addRow(label("Times in Band conditions are shown in this zone. The callsign goes on reports and on the Coverage Map.", "muted"))
        f.addRow(label("QRZ.com callsign lookup", "head"))
        user = settings.value("qrz_user", "") or ""
        self.user = QLineEdit(user)
        self.user.setPlaceholderText("Your QRZ.com username, usually your callsign")
        f.addRow("QRZ username", self.user)
        self.pw = QLineEdit(_qrz["typed"].get(user) or "")
        self.pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.problem = ""
        kept = bool(user) and self._kept(user)
        self.pw.setPlaceholderText("Kept in Windows' credential store" if kept else "QRZ.com password")
        f.addRow("QRZ password", self.pw)
        self.keep = QCheckBox("Keep the password in Windows' credential store")
        self.keep.setChecked(kept or not user)
        self.keep.setToolTip("Windows keeps it for your user account (Credential Manager). Untick to type it again each time the program starts")
        f.addRow("", self.keep)
        self.state = label("", "muted", False)
        f.addRow(row(button("Test the login", self._test, "Signs in to QRZ.com once and shows what QRZ says about the account"), self.state, stretch=True))
        f.addRow(label("Looking up a callsign needs a QRZ XML subscription for the full record (place and grid). "
                       "The password goes only to QRZ.com, over HTTPS, and never into a project file.", "muted"))
        b = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        b.accepted.connect(self._ok)
        b.rejected.connect(self.reject)
        f.addRow(b)
        self.run = Runner(parent) if parent is not None and hasattr(parent, "progress") else None

        if self.problem:
            self.state.setText(self.problem)

    def _kept(self, user):
        from keyring.errors import KeyringError
        self.problem = ""
        try:
            return qrz.password(user) is not None
        except KeyringError as e:
            self.problem = f"Windows' credential store could not be read: {e}"
            return False

    def _save_login(self):
        """Store the username, and the password as asked. A blank password keeps the one already kept."""
        user, pw = self.user.text().strip(), self.pw.text()
        old = self.s.value("qrz_user", "") or ""
        self.s.setValue("qrz_user", user)
        if old and old != user:
            _qrz["typed"].pop(old, None)
        _qrz["client"] = None
        if not user:
            return
        if self.keep.isChecked():
            if pw:
                qrz.keep_password(user, pw)
            _qrz["typed"].pop(user, None)
        else:
            qrz.forget_password(user)
            if pw:
                _qrz["typed"][user] = pw

    def _test(self):
        from keyring.errors import KeyringError
        try:
            self._save_login()
            c = qrz_client(self.s)
        except (qrz.QrzError, KeyringError) as e:
            self.state.setText(str(e))
            return
        self.state.setText("Signing in...")

        def done(s):
            bits = ["Signed in"]
            if s.get("SubExp"):
                bits.append(f"subscription: {s['SubExp']}")
            if s.get("Message"):
                bits.append(s["Message"])
            self.state.setText(". ".join(bits))
        if self.run is None:
            try:
                done(c.login())
            except qrz.QrzError as e:
                self.state.setText(str(e))
            return
        self.run.start(lambda p, st: c.login(), done, "Signing in to QRZ.com", lambda t: self.state.setText(t or "Stopped"))

    def _ok(self):
        self.s.setValue("callsign", self.call.text().strip().upper())
        self.s.setValue("timezone", self.zone.value())
        from keyring.errors import KeyringError
        try:
            self._save_login()
        except KeyringError as e:
            self.state.setText(f"Windows' credential store refused the password: {e}")
            return
        self.accept()


class Chicken(QDialog):
    """The novelty: how long a radio wave takes to cook a chicken, in an oven and in the open."""

    def __init__(self, parent, unit="m"):
        super().__init__(parent)
        self.setWindowTitle("Just for fun: the chicken calculator")
        v = QVBoxLayout(self)
        v.addWidget(label("NOVELTY. " + novelty.NOTE, "warn"))
        f = QFormLayout()
        self.lb = unit == "ft"
        self.mass = Number(3.0 if self.lb else 1.4, "lb" if self.lb else "kg", 1.0, .1, 30, 2, .1)
        self.band = Choice([(n, x) for n, x in novelty.BANDS], 2.45e9, self._go)
        self.oven = Number(1000, "W", 1.0, 100, 3000, 0, 50)
        self.tx = Number(100, "W", 1.0, .1, 1e6, 1)
        self.gain = Number(2.15, "dBi", 1.0, -10, 50, 2, .5)
        self.far = Number(10, "m", 1.0, .1, 1e5, 1)
        f.addRow("Chicken", self.mass)
        f.addRow("Band", self.band)
        f.addRow("Microwave oven, rated output", self.oven)
        f.addRow("Or in the open: transmitter", self.tx)
        f.addRow("Antenna gain", self.gain)
        f.addRow("Distance in the main beam", self.far)
        v.addLayout(f)
        self.out = label("", wrap=True)
        v.addWidget(self.out)
        for w in (self.mass, self.oven, self.tx, self.gain, self.far):
            w.valueChanged.connect(self._go)
        b = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        b.rejected.connect(self.reject)
        v.addWidget(b)
        self._go()

    def _go(self, *_):
        kg = self.mass.value() * (novelty.LB if self.lb else 1.0)
        a = novelty.oven_seconds(kg, self.oven.value())
        t, s = novelty.open_air_seconds(kg, self.tx.value(), self.gain.value(), self.far.value())
        self.out.setText(f"In the oven ({self.band.currentText()}): about {novelty.words(a)}, if every part heated evenly, which it never does.\n\n"
                         f"In the open, {self.far.value():g} m away: {s:.3g} W/m² reaches it, and it would take {novelty.words(t)} "
                         "even if it never lost heat. It loses heat much faster than that, so it never cooks. "
                         "Exposure limits care about far smaller warming than cooking: see the exposure study, not this.")
