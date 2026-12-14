"""Compiles the program with Nuitka into dist/RCSTestRange, runs its self-check, then makes the Windows installer.

The installer needs Inno Setup 6 (ISCC.exe); without it the step is skipped with a message. `build.py installer` makes only
the installer, from an existing dist/RCSTestRange. `build.py wsl-wheels` downloads only the Linux wheels for the fine
solver's venv inside WSL (requirements-wsl.txt) into build/wsl_wheels, which a run from source then uses offline.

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
VERSION = "0.1.5"
LICENSE_DISTRIBUTIONS = {
    "embreex", "gmsh", "imagecodecs", "lxml", "manifold3d", "networkx", "numpy",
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


WSL_WHEELS = ROOT / "build" / "wsl_wheels"


def wsl_wheels():
    """Linux wheels for the fine solver's venv inside WSL (requirements-wsl.txt), so the program can set it up offline."""
    shutil.rmtree(WSL_WHEELS, ignore_errors=True)
    platforms = [x for p in ("manylinux_2_28_x86_64", "manylinux_2_17_x86_64", "manylinux2014_x86_64") for x in ("--platform", p)]
    subprocess.run([sys.executable, "-m", "pip", "download", "--quiet", "--only-binary=:all:", *platforms, "--python-version", "3.12",
                    "--implementation", "cp", "--abi", "cp312", "--abi", "abi3", "--abi", "none", "--no-deps",
                    "-r", str(ROOT / "requirements-wsl.txt"), "-d", str(WSL_WHEELS)], check=True)
    names = {w.name.split("-")[0].lower().replace("_", "-") for w in WSL_WHEELS.glob("*.whl")}
    want = {l.split("==")[0].strip().lower().replace("_", "-") for l in (ROOT / "requirements-wsl.txt").read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.startswith("#")}
    if want - names:
        raise RuntimeError("No Linux wheel downloaded for: " + ", ".join(sorted(want - names)))
    return WSL_WHEELS


def sdist_licences(name, version):
    """Licence texts from a package's source archive on PyPI, for a wheel that leaves them out (siphash24 1.9 keeps its
    two, Apache-2.0 and LGPL-2.1-or-later, in LICENSES/ of the source only). The archive is checked against PyPI's
    SHA-256. Returns {file name: bytes}."""
    import hashlib
    import io
    import json
    import tarfile
    import urllib.request
    info = json.load(urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=60))
    src = [f for f in info["urls"] if f["packagetype"] == "sdist" and f["filename"].endswith(".tar.gz")]
    if not src:
        return {}
    data = urllib.request.urlopen(src[0]["url"], timeout=120).read()
    if hashlib.sha256(data).hexdigest() != src[0]["digests"]["sha256"]:
        raise RuntimeError(f"The source archive of {name} {version} does not match PyPI's SHA-256")
    out = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        for m in t.getmembers():
            parts = m.name.split("/")
            if m.isfile() and len(parts) >= 2 and (parts[1].casefold() == "licenses" or len(parts) == 2 and
                                                    parts[1].casefold().startswith(("license", "licence", "copying", "notice"))):
                out[parts[-1]] = t.extractfile(m).read()
    return out


def copy_wsl_wheels():
    """The WSL wheels and their licence texts, taken from inside each wheel."""
    import zipfile
    target = OUT / "wsl_wheels"
    shutil.copytree(wsl_wheels(), target)
    shutil.copy2(ROOT / "requirements-wsl.txt", OUT / "requirements-wsl.txt")
    missing = []
    for w in sorted(target.glob("*.whl")):
        with zipfile.ZipFile(w) as z:
            texts = [n for n in z.namelist() if ".dist-info/" in n and Path(n).name.casefold().startswith(("license", "licence", "copying", "notice"))
                     or ".dist-info/licenses/" in n and not n.endswith("/")]
            found = {Path(n).name: z.read(n) for n in texts}
        if not found:
            name, version = w.name.split("-")[:2]
            found = sdist_licences(name, version)
        if not found:
            missing.append(w.name)
        for n, data in found.items():
            dest = OUT / "third-party-licenses" / "wsl" / w.name.split("-")[0] / n
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
    if missing:
        raise RuntimeError("WSL wheels without a licence text: " + ", ".join(missing))


def copy_gmsh():
    """gmsh.py looks for its DLL beside itself, which in the compiled program is the program's own folder."""
    import gmsh
    if not gmsh.libpath or not Path(gmsh.libpath).is_file():
        raise RuntimeError("gmsh's library was not found; install requirements.txt")
    shutil.copy2(gmsh.libpath, OUT / Path(gmsh.libpath).name)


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
           "--include-package=OCP", "--include-module=rcsrange_native", "--include-module=gmsh", "--include-package=pyopencl", "--include-package-data=pyopencl",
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
    copy_gmsh()
    copy_wsl_wheels()
    licenses = OUT / "third-party-licenses"
    if not licenses.is_dir() or not any(path.is_file() for path in licenses.rglob("*")):
        raise RuntimeError("The compiled distribution is missing third-party license texts")
    if quiet.run([OUT / "RCSTestRange.exe", "check"], cwd=OUT.parent):       # hidden, so no window appears
        sys.exit("The self-check failed")
    print("Built", OUT)
    installer()


if __name__ == "__main__":
    if sys.argv[1:] == ["installer"]:
        installer()
    elif sys.argv[1:] == ["wsl-wheels"]:
        print("Linux wheels for WSL in", wsl_wheels())
    else:
        main()
