"""Licence texts the compiled program must carry: checked here so a missing one fails the tests, not a GitHub build."""
import csv
import hashlib
from pathlib import Path

import pytest

import build


def test_every_library_the_program_carries_has_its_licence_text(tmp_path):
    dest = tmp_path / "third-party-licenses"
    build.collect_licences(dest)          # raises naming any package, vendored library, crate or WSL wheel without one
    for rel in ("Python/LICENSE.txt", "cadquery-ocp-novtk/OCCT-LICENSE_LGPL_21.txt", "PySide6_Essentials/LGPL-3.0-only.txt",
                "embreex/embree-LICENSE.txt", "siphash24/Apache-2.0.txt", "wsl/siphash24/Apache-2.0.txt", "SOURCES.csv"):
        assert (dest / rel).is_file(), rel
    assert any((dest / "rust").iterdir())
    assert not (tmp_path / "share").exists()          # gmsh lists its text as ../../share/doc/gmsh/LICENSE.txt
    assert list((dest / "gmsh").rglob("LICENSE.txt"))


def test_a_file_in_the_program_nobody_accounts_for_stops_the_build(tmp_path):
    dest = tmp_path / "texts"
    (dest / "numpy").mkdir(parents=True)
    out = tmp_path / "RCSTestRange"
    (out / "numpy").mkdir(parents=True)
    for name in ("RCSTestRange.exe", "python312.dll", "vcruntime140.dll", "_ssl.pyd"):
        (out / name).write_bytes(b"")
    build.audit_bundle(out, dest)
    (out / "mystery.dll").write_bytes(b"")
    with pytest.raises(RuntimeError, match="mystery.dll"):
        build.audit_bundle(out, dest)


def test_every_kept_text_says_where_it_came_from():
    root = build.EXTRA
    with open(root / "SOURCES.csv", encoding="utf-8", newline="") as f:
        rows = {r["file"]: r for r in csv.DictReader(f)}
    kept = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and p.name != "SOURCES.csv"}
    assert kept == set(rows)
    for rel, row in rows.items():
        assert row["source"]
        assert hashlib.sha256((root / rel).read_bytes()).hexdigest() == row["sha256"], rel
