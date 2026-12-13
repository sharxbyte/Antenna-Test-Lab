"""Compiles the program with Nuitka into dist/RCSTestRange, runs its self-check, then makes the Windows installer.

The installer needs Inno Setup 6 (ISCC.exe); without it the step is skipped with a message. `build.py installer` makes only
the installer, from an existing dist/RCSTestRange.

Needs requirements-dev.txt, a C compiler (Visual Studio Build Tools) and Rust (rustup, stable), for the compiled
drawing module in native/, which is built and installed first so the program carries it.
"""
import json
import shutil
import subprocess
import sys
from importlib.metadata import distributions
from pathlib import Path

import os

import quiet

ROOT = Path(__file__).parent
OUT = ROOT / "dist" / "RCSTestRange"
VERSION = "0.1.4"
LICENSE_DISTRIBUTIONS = {
    "embreex", "imagecodecs", "lxml", "manifold3d", "networkx", "numpy",
    "platformdirs", "pyopencl", "pytools", "pyside6essentials", "scipy",
    "shiboken6", "tifffile", "trimesh", "typingextensions", "vtk",
}
# only the parts of imagecodecs that elevation maps use
CODECS = ["_imcd", "_shared", "_shared_cython", "_zlib", "_deflate", "_lzma", "_zstd", "_lerc", "_jpeg", "_numpy"]
SKIP = ["matplotlib", "pyvista", "pyvistaqt", "qtpy", "tkinter", "pytest", "IPython", "pymupdf", "onnxruntime", "PIL", "pooch",
        "requests", "rich", "tmm", "pytools.test", "mako", "vtkmodules.web", "vtkmodules.tk", "vtkmodules.wx", "vtkmodules.test"]


def copy_third_party_licenses():
    root = OUT / "third-party-licenses"
    copied = set()
    for dist in distributions():
        name = dist.metadata.get("Name", "")
        key = name.casefold().replace("-", "").replace("_", "").replace(".", "")
        if key not in LICENSE_DISTRIBUTIONS:
            continue
        for entry in dist.files or ():
            parts = list(entry.parts)
            filename = entry.name.casefold()
            if not any(part.casefold() == "licenses" for part in parts) and not filename.startswith(
                ("license", "licence", "copying", "notice")
            ):
                continue
            source = Path(dist.locate_file(entry))
            if not source.is_file():
                continue
            info = next((i for i, part in enumerate(parts) if part.casefold().endswith(".dist-info")), None)
            if info is not None:
                parts = parts[info + 1:]
            if parts and parts[0].casefold() == "licenses":
                parts = parts[1:]
            target = root / name / Path(*(parts or [entry.name]))
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            copied.add(key)
    missing = sorted(LICENSE_DISTRIBUTIONS - copied)
    if missing:
        raise RuntimeError("Missing third-party license texts for: " + ", ".join(missing))


def native_module():
    """Build native/ (Rust, with maturin) into a wheel and install it, so the compiled program includes it."""
    wheels = ROOT / "build" / "wheels"
    shutil.rmtree(wheels, ignore_errors=True)
    subprocess.run([sys.executable, "-m", "maturin", "build", "--release", "--locked", "-m", "native/Cargo.toml", "--out", str(wheels)],
                   cwd=ROOT, check=True)
    wheel = next(wheels.glob("rcsrange_native-*.whl"))
    subprocess.run([sys.executable, "-m", "pip", "install", "--force-reinstall", "--no-deps", str(wheel)], cwd=ROOT, check=True)


def copy_rust_licenses():
    """License texts of every Rust crate in native/Cargo.lock, into third-party-licenses/rust/<crate>-<version>."""
    meta = json.loads(subprocess.run(["cargo", "metadata", "--format-version", "1", "--locked", "--manifest-path", "native/Cargo.toml"],
                                     cwd=ROOT, check=True, capture_output=True, text=True).stdout)
    missing = []
    for pkg in meta["packages"]:
        if pkg["name"] == "rcsrange_native":
            continue
        src = Path(pkg["manifest_path"]).parent
        found = [f for f in src.iterdir() if f.is_file() and f.name.casefold().startswith(("license", "licence", "copying", "notice"))]
        if not found:
            missing.append(f"{pkg['name']} {pkg['version']} ({pkg.get('license')})")
            continue
        target = OUT / "third-party-licenses" / "rust" / f"{pkg['name']}-{pkg['version']}"
        target.mkdir(parents=True, exist_ok=True)
        for f in found:
            shutil.copy2(f, target / f.name)
    if missing:
        raise RuntimeError("Rust crates without a license file: " + ", ".join(missing))


def iscc():
    """Path of Inno Setup's compiler, or None."""
    found = shutil.which("ISCC")
    if found:
        return Path(found)
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", "")):
        p = Path(base) / ("Programs" if base == os.environ.get("LOCALAPPDATA") else "") / "Inno Setup 6" / "ISCC.exe"
        if base and p.is_file():
            return p
    return None


def installer():
    """dist/RCSTestRange-<version>-setup.exe from dist/RCSTestRange, or None when Inno Setup is not installed."""
    if not (OUT / "RCSTestRange.exe").is_file():
        sys.exit("Build the program first: dist/RCSTestRange/RCSTestRange.exe is missing")
    exe = iscc()
    if exe is None:
        print("Inno Setup 6 is not installed, so no installer was made")
        return None
    subprocess.run([str(exe), "/Q", f"/DAppVersion={VERSION}", "installer.iss"], cwd=ROOT, check=True)
    out = ROOT / "dist" / f"RCSTestRange-{VERSION}-setup.exe"
    print("Installer", out)
    return out


def main():
    native_module()
    cmd = [sys.executable, "-m", "nuitka", "--standalone", "--assume-yes-for-downloads", "--enable-plugin=pyside6",
           "--msvc=latest", "--windows-console-mode=attach", "--output-dir=build", "--output-filename=RCSTestRange.exe", "--windows-icon-from-ico=data/icon.ico",
           "--include-data-dir=data=data", "--include-package=rcsrange", "--include-package=embreex",
           "--include-package=OCP", "--include-module=rcsrange_native", "--include-package=pyopencl", "--include-package-data=pyopencl",
           "--include-module=vtkmodules.vtkRenderingOpenGL2", "--include-module=vtkmodules.vtkRenderingFreeType",
           "--include-module=vtkmodules.util.numpy_support", "--include-data-files=LICENSE=LICENSE",
           "--product-name=Radar Cross Section Test Program", "--file-description=Radar Cross Section Test Program",
           f"--product-version={VERSION}", f"--file-version={VERSION}"]
    cmd += [f"--include-module=imagecodecs.{m}" for m in CODECS] + [f"--nofollow-import-to={m}" for m in SKIP] + ["main.py"]
    subprocess.run(cmd, cwd=ROOT, check=True)
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.parent.mkdir(exist_ok=True)
    shutil.move(ROOT / "build" / "main.dist", OUT)
    copy_third_party_licenses()
    copy_rust_licenses()
    licenses = OUT / "third-party-licenses"
    if not licenses.is_dir() or not any(path.is_file() for path in licenses.rglob("*")):
        raise RuntimeError("The compiled distribution is missing third-party license texts")
    if quiet.run([OUT / "RCSTestRange.exe", "check"], cwd=OUT.parent):       # hidden, so no window appears
        sys.exit("The self-check failed")
    print("Built", OUT)
    installer()


if __name__ == "__main__":
    installer() if sys.argv[1:] == ["installer"] else main()
