"""File → Report: the user's own measurements and the self-audit worksheet, then the report as a page to print or keep."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from .. import report, safety
from .widgets import Choice, Number, free_name, label, projects


class ReportDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win, p = win, win.p
        self.setWindowTitle(f"Report: {p.design.name}")
        self.resize(720, 760)
        v = QVBoxLayout(self)
        v.addWidget(label("What you type here is kept in the project and printed as you typed it. The program does not check it.", "muted"))
        inner = QWidget()
        f = QFormLayout(inner)
        self.boxes = {}
        s = p.checks.get("setup", {})
        self.duty = Choice(list(safety.DUTY), s.get("duty", safety.Setup.duty))
        self.duty.setToolTip("Share of the time at full power while sending. The factors were entered from memory: see ROADMAP.md")
        self.share = Number(s.get("sending", 1.0) * 100, "%", 1, 1, 100, 0, 5)
        self.share.setToolTip("Share of the averaging time (6 minutes for workers, 30 for the public) spent sending")
        self.metal = Number(s.get("metal", safety.Setup.metal), "times", 1, 1, 1000, 1, 1)
        self.device = Number(s.get("device", safety.Setup.device), "times", 1, 1, 1000, 1, 1)
        for t, w in (("Kind of signal", self.duty), ("Time spent sending", self.share), ("Margin for metal in the body (power)", self.metal),
                     ("Margin for powered implants (power)", self.device)):
            f.addRow(t, w)
        f.addRow(label(safety.WARNING, "warn"))
        for head, rows in (("Measured on the real antenna", report.MEASURED), ("Self-audit worksheet (not a certificate)", report.AUDIT)):
            f.addRow(label(head, "head"))
            if rows is report.AUDIT:
                f.addRow(label(report.NOT_CERT, "muted"))
            for k, n, hint in rows:
                b = QLineEdit(p.checks.get(k, ""))
                b.setPlaceholderText(hint)
                self.boxes[k] = b
                f.addRow(n, b)
        a = QScrollArea()
        a.setWidgetResizable(True)
        a.setWidget(inner)
        v.addWidget(a, 1)
        b = QDialogButtonBox()
        b.addButton("Make the report", QDialogButtonBox.ButtonRole.AcceptRole)
        b.addButton(QDialogButtonBox.StandardButton.Cancel)
        b.accepted.connect(self._make)
        b.rejected.connect(self.reject)
        v.addWidget(b)

    def _keep(self):
        c = self.win.p.checks
        new = {k: b.text().strip() for k, b in self.boxes.items()}
        new["setup"] = dict(duty=self.duty.value(), sending=self.share.value() / 100, metal=self.metal.value(), device=self.device.value())
        if any(c.get(k) != v for k, v in new.items()):
            c.update(new)
            self.win.changed()
        return safety.Setup(**new["setup"])

    def _make(self):
        setup = self._keep()
        from copy import deepcopy
        d, checks, unit = deepcopy(self.win.p.design), dict(self.win.p.checks), self.win.unit
        call = self.win.settings.value("callsign", "") or ""
        tab = self.win.pages[self.win.stack.currentIndex()]

        def done(page):
            folder = Path(projects("Reports"))
            folder.mkdir(parents=True, exist_ok=True)
            path = free_name(folder, re.sub(r'[<>:"/\\|?*]+', "-", d.name).strip(" .") or "Antenna", ".html")
            path.write_text(page, encoding="utf-8")
            if not getattr(self.win, "quiet", False):           # tests and main.py check run quiet: no browser
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
            self.win.say(f"Report saved as {path}. Print it from the browser")
        tab.run.start(lambda pr, st: report.build(d, checks, unit, call, setup, pr, st), done, "Writing the report")
        self.accept()
