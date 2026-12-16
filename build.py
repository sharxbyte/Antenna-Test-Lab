"""Compiles the program with Nuitka into dist/RCSTestRange, runs its self-check, then makes the Windows installer.

The installer needs Inno Setup 6 (ISCC.exe); without it the step is skipped with a message. `build.py installer` makes only
the installer, from an existing dist/RCSTestRange. `build.py wsl-wheels` downloads only the Linux wheels for the fine
solver's venv inside WSL (requirements-wsl.txt) into build/wsl_wheels, which a run from source then uses offline.

`build.py --no-install` builds without installing the result over the installed program (the default is to install it); a GitHub build never does.

Needs requirements-dev.txt, a C compiler (Visual Studio Build Tools) and Rust (rustup, stable), for the compiled
drawing module in native/, which is built and installed first so the program carries it.
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import os

import quiet

ROOT = Path(__file__).parent
OUT = ROOT / "dist" / "RCSTestRange"
VERSION = "0.1.8.1"
# only the parts of imagecodecs that elevation maps use
CODECS = ["_imcd", "_shared", "_shared_cython", "_zlib", "_deflate", "_lzma", "_zstd", "_lerc", "_jpeg", "_numpy"]
# Left out of the compile, so a build here carries what the GitHub build does: rtree (requirements-wsl.txt), yaml
# (from pymupdf) and charset_normalizer (from requests) are installed in a development venv and trimesh imports
# rtree only when present; the program does not need them (v0.1.5 passed its self-check without them).
SKIP = ["rtree", "yaml", "charset_normalizer", "matplotlib", "pyvista", "pyvistaqt", "qtpy", "tkinter", "pytest", "IPython", "pymupdf", "onnxruntime", "PIL", "pooch",
        "requests", "rich", "tmm", "pytools.test", "mako", "vtkmodules.web", "vtkmodules.tk", "vtkmodules.wx", "vtkmodules.test"]


# --- licence texts -------------------------------------------------------------------------------------------------
# Every library the program carries needs its licence text beside it (MIT, BSD, Apache, zlib, LGPL and PSF all ask for
# it). The texts come from each package's wheel; the ones a wheel leaves out are kept in third-party-licenses/ of this
# repository, with where each came from in its SOURCES.csv. collect_licences() runs first, before the long compile, so
# a missing text stops the build in its first minute; audit_bundle() then checks every file the compile produced.
EXTRA = ROOT / "third-party-licenses"
TEXT = ("license", "licence", "copying", "notice", "copyright")
# Bundled files that need no licence text: Microsoft's C++ runtime, which its Visual Studio terms let programs carry
# ("Distributable Code"); SQLite, which is in the public domain.
NO_TEXT = re.compile(r"(vcruntime140(_1)?|msvcp140(_\d)?|vcomp140|concrt140)(-[0-9a-f]+)?\.dll|sqlite3\.dll", re.I)
# Python's own files in the compiled program, covered by Python's LICENSE.txt (which lists OpenSSL, libffi, expat,
# bzip2 and xz too).
PYTHON = re.compile(r"python3\d*\.dll|lib(crypto|ssl)-3(-x64)?\.dll|libffi-\d+\.dll|_[a-z0-9]+\.pyd|(select|pyexpat|unicodedata|winsound)\.pyd", re.I)
# The program's own files, and what other steps of this build add.
OWN = {"RCSTestRange.exe", "LICENSE", "data", "rcsrange_native", "third-party-licenses", "wsl_wheels", "requirements-wsl.txt",
       "lib"}       # lib/ holds gmsh's library, where the compile puts it
# Qt's libraries, which come with PySide6.
QT = re.compile(r"(qt6\w+|pyside6\.abi3|shiboken6\.abi3)\.dll", re.I)
# Libraries that wheels carry in <package>.libs, and the text in the build's third-party-licenses that covers each.
VENDORED = {
    "cadquery_ocp_novtk.libs": [
        (r"TK\w+", "cadquery-ocp-novtk/OCCT-LICENSE_LGPL_21.txt"), (r"FreeImage", "cadquery-ocp-novtk/FreeImage-license-fi.txt"),
        (r"freetype", "cadquery-ocp-novtk/freetype-FTL.TXT"), (r"(Iex|IlmThread|OpenEXR|OpenEXRCore)", "cadquery-ocp-novtk/openexr-LICENSE"),
        (r"Imath", "cadquery-ocp-novtk/Imath-LICENSE.md"), (r"jpeg8", "cadquery-ocp-novtk/libjpeg-turbo-LICENSE"),
        (r"lcms2", "cadquery-ocp-novtk/lcms2-LICENSE"), (r"Lerc", "cadquery-ocp-novtk/lerc-LICENSE"),
        (r"liblzma", "cadquery-ocp-novtk/liblzma-LICENSE"), (r"libpng16", "cadquery-ocp-novtk/libpng-LICENSE"),
        (r"(libsharpyuv|libwebp|libwebpmux)", "cadquery-ocp-novtk/libwebp-LICENSE"), (r"openjp2", "cadquery-ocp-novtk/openjpeg-LICENSE"),
        (r"openjph", "cadquery-ocp-novtk/openjph-LICENSE"), (r"raw", "cadquery-ocp-novtk/LibRaw-COPYRIGHT"),
        (r"tiff", "cadquery-ocp-novtk/libtiff-LICENSE"), (r"zlib", "cadquery-ocp-novtk/zlib-LICENSE"),
        (r"zstd", "cadquery-ocp-novtk/zstd-LICENSE"), (r"deflate", "cadquery-ocp-novtk/libdeflate-LICENSE")],
    "embreex.libs": [(r"embree4", "embreex/embree-LICENSE.txt"), (r"tbb12", "embreex/oneTBB-LICENSE.txt")],
    "numpy.libs": [(r"libscipy_openblas64_", "numpy/LICENSE.txt")],
    "scipy.libs": [(r"libscipy_openblas", "scipy/LICENSE.txt")],
    "pyopencl.libs": [(r"opencl", "pyopencl/LICENSE")],
    "vtk.libs": [(r"viskores", "vtk/ThirdParty/viskores/vtkviskores/viskores/LICENSE.txt"),
                 (r"openxr_loader", "vtk/openxr_loader-LICENSE"), (r"vtk", "vtk/Copyright.txt")],
}


def _key(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def distributions_carried():
    """The installed distributions requirements.txt pulls in (with their own requirements), less those whose modules
    the compile leaves out (SKIP). {key: Distribution}."""
    from importlib.metadata import distribution
    from packaging.requirements import Requirement
    todo = [Requirement(l.strip()).name for l in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.startswith("#")]
    seen = {}
    while todo:
        name = todo.pop()
        if _key(name) in seen:
            continue
        dist = seen[_key(name)] = distribution(name)
        todo += [r.name for r in map(Requirement, dist.requires or ()) if r.marker is None or r.marker.evaluate({"extra": ""})]
    skip = {s.split(".")[0] for s in SKIP if "." not in s}
    out = {}
    for key, dist in seen.items():
        tops = (dist.read_text("top_level.txt") or "").split() or [p.parts[0].split(".")[0] for p in dist.files or () if len(p.parts) > 1
                                                                    and not p.parts[0].endswith((".dist-info", ".data"))]
        if tops and all(t in skip for t in tops):
            continue
        out[key] = dist
    return out


def python_texts(dist):
    """{relative path: source file} of a distribution's licence texts, from its wheel, else from EXTRA."""
    found = {}
    for entry in dist.files or ():
        parts = list(entry.parts)
        if not any(p.casefold() == "licenses" for p in parts) and not entry.name.casefold().startswith(TEXT):
            continue
        source = Path(dist.locate_file(entry))
        if not source.is_file():
            continue
        info = next((i for i, p in enumerate(parts) if p.casefold().endswith(".dist-info")), None)
        parts = parts[info + 1:] if info is not None else parts
        if parts and parts[0].casefold() == "licenses":
            parts = parts[1:]
        parts = [p for p in parts if p != ".."]
        found[Path(*(parts or [entry.name]))] = source
    return found


def extra_texts(name):
    """{relative path: file} kept in this repository for a package whose wheel has none, or carries libraries more."""
    folder = next((p for p in EXTRA.iterdir() if p.is_dir() and _key(p.name) == _key(name)), None) if EXTRA.is_dir() else None
    return {p.relative_to(folder): p for p in folder.rglob("*") if p.is_file()} if folder else {}


def copy_third_party_licenses(dest):
    """Licence texts of every carried distribution, and Python's, into dest/<name>/. Raises naming any without one."""
    missing = []
    for key, dist in sorted(distributions_carried().items()):
        name = dist.metadata["Name"]
        texts = {**python_texts(dist), **extra_texts(name)}
        if not texts:
            missing.append(f"{name} {dist.version}")
        for rel, src in texts.items():
            (dest / name / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest / name / rel)
    shutil.copy2(EXTRA / "SOURCES.csv", dest / "SOURCES.csv")
    python = Path(sys.base_prefix) / "LICENSE.txt"
    if not python.is_file():
        missing.append(f"Python ({python})")
    else:
        (dest / "Python").mkdir(parents=True, exist_ok=True)
        shutil.copy2(python, dest / "Python" / "LICENSE.txt")
    if missing:
        raise RuntimeError("No licence text for: " + ", ".join(missing) + ". Add it to third-party-licenses/ with its source in SOURCES.csv")


def check_vendored(dest):
    """Every library in an installed <package>.libs folder has a rule in VENDORED, and the text it names is in dest."""
    import site
    carried = distributions_carried()
    bad = []
    for base in map(Path, site.getsitepackages()):
        for libs in base.glob("*.libs"):
            if _key(libs.name[:-5]) not in carried:
                continue
            rules = VENDORED.get(libs.name)
            for dll in libs.glob("*.dll"):
                if NO_TEXT.fullmatch(dll.name):
                    continue
                stem = dll.name[:-4]
                text = next((t for pat, t in rules or () if re.match(pat, stem, re.I)), None)
                if text is None:
                    bad.append(f"{libs.name}/{dll.name} (no rule in build.VENDORED)")
                elif not (dest / text).is_file():
                    bad.append(f"{libs.name}/{dll.name} ({text} missing)")
    if bad:
        raise RuntimeError("Bundled libraries without a licence text: " + ", ".join(bad))


def audit_bundle(out, dest):
    """Every top-level file and folder of the compiled program is ours, Python's, Qt's, needs no text, or belongs to a
    carried distribution whose texts are in dest."""
    from importlib.metadata import packages_distributions
    owners = {m: [_key(d) for d in ds] for m, ds in packages_distributions().items()}
    carried = distributions_carried()
    have = {_key(p.name) for p in dest.iterdir() if p.is_dir()}
    bad = []
    for item in sorted(out.iterdir()):
        name = item.name
        if name in OWN or NO_TEXT.fullmatch(name) or PYTHON.fullmatch(name):
            continue
        if QT.fullmatch(name):
            if "pyside6-essentials" not in have:
                bad.append(name)
            continue
        module = name[:-5] if name.endswith(".libs") else re.split(r"[.-]", name)[0]
        keys = owners.get(module) or [_key(module)]
        if not any(k in carried and k in have for k in keys):
            bad.append(name)
    if bad:
        raise RuntimeError("Files in the compiled program with no licence text accounted for: " + ", ".join(bad) +
                           ". Add the package to requirements.txt, or a rule to build.py (OWN, NO_TEXT, PYTHON, QT)")


def collect_licences(dest):
    """All licence texts the program needs, into dest; raises if any is missing."""
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    copy_third_party_licenses(dest)
    check_vendored(dest)
    copy_rust_licenses(dest / "rust")
    copy_wsl_licences(dest / "wsl")


def native_module():
    """Build native/ (Rust, with maturin) into a wheel and install it, so the compiled program includes it."""
    wheels = ROOT / "build" / "wheels"
    shutil.rmtree(wheels, ignore_errors=True)
    subprocess.run([sys.executable, "-m", "maturin", "build", "--release", "--locked", "-m", "native/Cargo.toml", "--out", str(wheels)],
                   cwd=ROOT, check=True)
    wheel = next(wheels.glob("rcsrange_native-*.whl"))
    subprocess.run([sys.executable, "-m", "pip", "install", "--force-reinstall", "--no-deps", str(wheel)], cwd=ROOT, check=True)


def copy_rust_licenses(dest):
    """License texts of every Rust crate in native/Cargo.lock, into dest/<crate>-<version>."""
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
        target = dest / f"{pkg['name']}-{pkg['version']}"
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


def copy_wsl_wheels():
    """The WSL wheels beside the program, for the fine solver's venv inside WSL."""
    shutil.copytree(wsl_wheels(), OUT / "wsl_wheels")
    shutil.copy2(ROOT / "requirements-wsl.txt", OUT / "requirements-wsl.txt")


def copy_wsl_licences(dest):
    """Licence texts of the WSL wheels, from inside each wheel, else from third-party-licenses/<name>/."""
    import zipfile
    wheels = WSL_WHEELS if any(WSL_WHEELS.glob("*.whl")) else wsl_wheels()
    missing = []
    for w in sorted(wheels.glob("*.whl")):
        with zipfile.ZipFile(w) as z:
            names = [n for n in z.namelist() if ".dist-info/" in n and Path(n).name.casefold().startswith(TEXT)
                     or ".dist-info/licenses/" in n and not n.endswith("/")]
            found = {Path(n).name: z.read(n) for n in names}
        name = w.name.split("-")[0]
        found = found or {str(rel): p.read_bytes() for rel, p in extra_texts(name).items()}
        if not found:
            missing.append(w.name)
        for n, data in found.items():
            (dest / name / n).parent.mkdir(parents=True, exist_ok=True)
            (dest / name / n).write_bytes(data)
    if missing:
        raise RuntimeError("WSL wheels without a licence text: " + ", ".join(missing) + ". Add it to third-party-licenses/")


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


def high_priority():
    """This process, and so the compiler and every program it starts, at High priority (user, 2026-12-16)."""
    if sys.platform != "win32":
        return
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    if not k.SetPriorityClass(k.GetCurrentProcess(), 0x80):                  # HIGH_PRIORITY_CLASS
        raise ctypes.WinError(ctypes.get_last_error())


def install(setup):
    """Install the built program over the one installed (same AppId and folder, so it upgrades in place). The installer closes
    the program if it is running."""
    if setup is None:
        print("No installer was made, so nothing was installed")
        return
    subprocess.run([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], check=True)
    print("Installed", setup.name)


def main(do_install=True):
    high_priority()
    collect_licences(ROOT / "build" / "licence-check")    # a missing text stops the build here, not after the compile
    native_module()
    cmd = [sys.executable, "-m", "nuitka", "--standalone", "--assume-yes-for-downloads", "--enable-plugin=pyside6",
           "--msvc=latest", f"--jobs={os.cpu_count() or 1}", "--windows-console-mode=attach", "--output-dir=build", "--output-filename=RCSTestRange.exe", "--windows-icon-from-ico=data/icon.ico",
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
    copy_gmsh()
    copy_wsl_wheels()
    collect_licences(OUT / "third-party-licenses")
    audit_bundle(OUT, OUT / "third-party-licenses")
    if quiet.run([OUT / "RCSTestRange.exe", "check"], cwd=OUT.parent):       # hidden, so no window appears
        sys.exit("The self-check failed")
    print("Built", OUT)
    setup = installer()
    if do_install:
        install(setup)


if __name__ == "__main__":
    if sys.argv[1:] == ["installer"]:
        installer()
    elif sys.argv[1:] == ["wsl-wheels"]:
        print("Linux wheels for WSL in", wsl_wheels())
    else:
        # By default a local build is installed over the installed program when it is done. --no-install builds only. A
        # build on GitHub (CI is set there) never installs.
        main(do_install="--no-install" not in sys.argv[1:] and not os.environ.get("CI"))
