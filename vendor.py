#!/usr/bin/env python3
"""Rebuild the browser libraries and fonts Pulpit ships: `webapp_engine/static/vendor/`.

No page of the web app or of an export asks another host for anything: the libraries a page needs are
in the repository, served by the web app as `/static/vendor/…` and copied into every export as
`vendor/…` (`network.exporter.copy_shared_assets`). This script is the only writer of that folder.

    python vendor.py                  # rebuild every file from the versions pinned below
    python vendor.py --check          # rebuild in a temporary folder, report what differs, write nothing
    python vendor.py --update-fonts   # also ask Google Fonts again for the font files (a new font version)

To move to another version of a library: change its version in `PACKAGES`, run `python vendor.py`, look
at both maps and one chart page, commit the folder and `vendor.lock.json` together. No page names a
version, so nothing else changes.

Needs `npm` (already needed by the linters) and the network: registry.npmjs.org for the packages and
esbuild, fonts.googleapis.com / fonts.gstatic.com and raw.githubusercontent.com for the fonts and their
licence. Nothing of it is needed to run Pulpit.

What is written:

- the files a library publishes for the browser, as they are in its npm package (`COPIES`), but for two
  edits: the `sourceMappingURL` comment is removed (the maps are not shipped, and a browser with its
  developer tools open would ask for them) and the icon font's stylesheet names the woff2 file only;
- three.js as one minified module, and of its add-ons the ones the 3D map imports (found in
  `webapp_engine/map/js/`, with what they import in turn), as published;
- sigma, its entry points, graphology and @sigma/node-border built together as ES modules that share
  their common code (they came from esm.sh, which builds them the same way, with esbuild);
- the IBM Plex fonts as Google Fonts serves them (woff2, every subset of the weights the pages use) and
  a stylesheet naming the local files;
- each library's licence beside it, and `README.md`.

`vendor.lock.json` records each package's version and registry checksum, each font file's source and the
SHA-256 of every file written: a run that finds a different package behind a pinned version stops, and
`webapp_engine/tests_offline.py` checks the folder against the lock.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENDOR = ROOT / "webapp_engine" / "static" / "vendor"
LOCK = ROOT / "vendor.lock.json"
MAP_JS = ROOT / "webapp_engine" / "map" / "js"

# ── The versions ──────────────────────────────────────────────────────────────
# npm packages, exact versions. The last three are not asked for by any page: events and graphology-utils
# are what sigma and graphology import (built into their modules), @popperjs/core is inside Bootstrap's
# bundle (only its licence is copied).
PACKAGES: dict[str, str] = {
    "bootstrap": "5.3.9",
    "bootstrap-icons": "1.13.2",
    "chart.js": "4.6.3",
    "chartjs-plugin-zoom": "3.0.2",
    "chartjs-plugin-annotation": "3.1.0",
    "lottie-web": "5.13.0",
    "three": "0.188.0",
    "sigma": "4.1.3",
    "graphology": "0.26.0",
    "@sigma/node-border": "4.0.1",
    "events": "3.3.0",
    "graphology-utils": "2.5.2",
    "@popperjs/core": "2.11.8",
}
# The bundler that builds the sigma modules and minifies three.js. A different version may write different
# bytes for the same sources.
ESBUILD = "0.28.2"
ESBUILD_TARGET = "es2022"

# The fonts: the families, weights and styles the stylesheets use.
FONTS_QUERY = (
    "https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;700"
    "&family=IBM+Plex+Sans:wght@400;500;600;700"
    "&family=IBM+Plex+Serif:ital,wght@0,400;0,500;0,700;1,400&display=swap"
)
# Google Fonts answers by browser: this one is given woff2 files split by unicode-range.
FONTS_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
FONTS_LICENCE = "https://raw.githubusercontent.com/google/fonts/main/ofl/ibmplexsans/OFL.txt"
FONTS_CSS = "fonts/ibm-plex.css"

# ── What goes where ───────────────────────────────────────────────────────────
# (package, file in the package, file under vendor/), copied as published.
COPIES: tuple[tuple[str, str, str], ...] = (
    ("bootstrap", "dist/css/bootstrap.min.css", "bootstrap/bootstrap.min.css"),
    ("bootstrap", "dist/js/bootstrap.bundle.min.js", "bootstrap/bootstrap.bundle.min.js"),
    ("bootstrap", "LICENSE", "bootstrap/LICENSE"),
    ("@popperjs/core", "LICENSE.md", "bootstrap/LICENSE-popper.md"),
    ("bootstrap-icons", "font/bootstrap-icons.min.css", "bootstrap-icons/bootstrap-icons.min.css"),
    ("bootstrap-icons", "font/fonts/bootstrap-icons.woff2", "bootstrap-icons/fonts/bootstrap-icons.woff2"),
    ("bootstrap-icons", "LICENSE", "bootstrap-icons/LICENSE"),
    ("chart.js", "dist/chart.umd.min.js", "chartjs/chart.umd.min.js"),
    ("chart.js", "LICENSE.md", "chartjs/LICENSE.md"),
    ("chartjs-plugin-zoom", "dist/chartjs-plugin-zoom.min.js", "chartjs/chartjs-plugin-zoom.min.js"),
    ("chartjs-plugin-zoom", "LICENSE.md", "chartjs/LICENSE-plugin-zoom.md"),
    ("chartjs-plugin-annotation", "dist/chartjs-plugin-annotation.min.js", "chartjs/chartjs-plugin-annotation.min.js"),
    ("chartjs-plugin-annotation", "LICENSE.md", "chartjs/LICENSE-plugin-annotation.md"),
    ("lottie-web", "build/player/lottie_light.min.js", "lottie-web/lottie_light.min.js"),
    ("lottie-web", "LICENSE.md", "lottie-web/LICENSE.md"),
    ("three", "LICENSE", "three/LICENSE"),
    ("sigma", "LICENSE.txt", "sigma/LICENSE-sigma.txt"),
    ("graphology", "LICENSE.txt", "sigma/LICENSE-graphology.txt"),
    ("@sigma/node-border", "LICENSE.txt", "sigma/LICENSE-node-border.txt"),
    ("events", "LICENSE", "sigma/LICENSE-events"),
    ("graphology-utils", "LICENSE.txt", "sigma/LICENSE-graphology-utils.txt"),
)
# The woff file a browser without woff2 would ask for is not shipped: every browser that runs the pages
# (ES modules, import maps) reads woff2.
ICONS_CSS = "bootstrap-icons/bootstrap-icons.min.css"
ICONS_WOFF_FALLBACK = re.compile(r',\s*url\("fonts/bootstrap-icons\.woff\?[0-9a-f]+"\)\s*format\("woff"\)')
SOURCE_MAP_COMMENT = re.compile(r"\n?(?://[#@] sourceMappingURL=\S+|/\*[#@] sourceMappingURL=\S+ \*/)[ \t]*\n?\Z")

# three.js: the module the import map names, and the folder of its add-ons (`three/addons/` in the page).
THREE_MODULE = "three/three.module.min.js"
THREE_ADDONS = "three/addons"
THREE_ADDON_IMPORT = re.compile(r"""from\s+['"]three/addons/([^'"]+)['"]""")
# What a module imports: its import / export statements, which start a line (an example in a comment does not).
MODULE_IMPORT = re.compile(r"""^(?:import|export)\b(?:[^;'"]*?\bfrom)?\s*['"]([^'"]+)['"]""", re.M)

# The 2D map's modules: file under vendor/sigma/ → (what it exports, whether that has a default export).
# The page's import map gives each its name (`sigma`, `sigma/rendering`, `graphology`, …).
SIGMA_DIR = "sigma"
SIGMA_ENTRIES: dict[str, tuple[str, bool]] = {
    "sigma": ("sigma", True),
    "rendering": ("sigma/rendering", False),
    "utils": ("sigma/utils", False),
    "primitives": ("sigma/primitives", False),
    "graphology": ("graphology", True),
    "node-border": ("@sigma/node-border", False),
}

# README.md: library → (packages whose version it states, licence, what it is for).
LIBRARIES: tuple[tuple[str, tuple[str, ...], str, str], ...] = (
    ("bootstrap/", ("bootstrap", "@popperjs/core"), "MIT", "layout and components of every page"),
    ("bootstrap-icons/", ("bootstrap-icons",), "MIT", "the icon font"),
    ("chartjs/", ("chart.js", "chartjs-plugin-zoom", "chartjs-plugin-annotation"), "MIT", "the charts"),
    ("lottie-web/", ("lottie-web",), "MIT", "animated custom emoji (web app only, not copied into an export)"),
    ("three/", ("three",), "MIT", "the 3D map"),
    (
        "sigma/",
        ("sigma", "graphology", "@sigma/node-border", "events", "graphology-utils"),
        "MIT",
        "the 2D map",
    ),
)


def _run(cmd: list[str], cwd: Path) -> str:
    done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if done.returncode != 0:
        sys.exit(f"{' '.join(cmd)}\n{done.stdout}{done.stderr}")
    return done.stdout


def _tool(name: str, folder: Path | None = None) -> str:
    found = shutil.which(name, path=str(folder) if folder else None)
    if not found:
        sys.exit(f"{name} was not found: install Node.js (the linters need it too).")
    return found


def _fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": FONTS_USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write(out: Path, name: str, data: bytes) -> None:
    path = out / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


# ── npm ───────────────────────────────────────────────────────────────────────
def fetch_packages(work: Path, lock: dict) -> dict[str, dict[str, str]]:
    """Download and unpack every package of `PACKAGES` into `work/node_modules/`; return the lock's `npm` part.

    The registry's checksum of a version already in the lock must be the one recorded.
    """
    tarballs = work / "tarballs"
    tarballs.mkdir()
    specs = [f"{name}@{version}" for name, version in PACKAGES.items()]
    packed = json.loads(_run([_tool("npm"), "pack", "--json", "--silent", *specs], tarballs))
    recorded: dict[str, dict[str, str]] = {}
    for entry in packed:
        name, version, integrity = entry["name"], entry["version"], entry["integrity"]
        if PACKAGES.get(name) != version:
            sys.exit(f"npm gave {name}@{version}, not {PACKAGES.get(name)}")
        before = lock.get("npm", {}).get(name, {})
        if before.get("version") == version and before.get("integrity") != integrity:
            sys.exit(f"{name}@{version}: the registry's checksum is not the one in {LOCK.name}. Nothing written.")
        recorded[name] = {"version": version, "integrity": integrity}
        target = work / "node_modules" / name
        target.mkdir(parents=True)
        with tarfile.open(tarballs / entry["filename"]) as archive:
            members = [m for m in archive.getmembers() if m.name.startswith("package/")]
            for member in members:
                member.name = member.name[len("package/") :]
            archive.extractall(target, members=members, filter="data")
    if set(recorded) != set(PACKAGES):
        sys.exit(f"npm did not give: {sorted(set(PACKAGES) - set(recorded))}")
    return recorded


def install_esbuild(work: Path) -> str:
    tool = work / "tool"
    tool.mkdir()
    _run(
        [_tool("npm"), "install", "--prefix", ".", "--no-save", "--ignore-scripts", "--no-audit", "--no-fund"]
        + [f"esbuild@{ESBUILD}"],
        tool,
    )
    return _tool("esbuild", tool / "node_modules" / ".bin")


def copy_published(work: Path, out: Path) -> None:
    for package, source, target in COPIES:
        data = (work / "node_modules" / package / source).read_bytes()
        if target.endswith((".js", ".css")):
            text = SOURCE_MAP_COMMENT.sub("\n", data.decode("utf-8"))
            if target == ICONS_CSS:
                text, dropped = ICONS_WOFF_FALLBACK.subn("", text)
                if dropped != 1:
                    sys.exit(f"{source}: the woff fallback was not found where it used to be.")
            data = text.encode("utf-8")
        _write(out, target, data)


def three_addons() -> list[str]:
    """The add-ons the map scripts import (`three/addons/<path>`), sorted."""
    found: set[str] = set()
    for script in sorted(MAP_JS.glob("*.js")):
        found.update(THREE_ADDON_IMPORT.findall(script.read_text(encoding="utf-8")))
    return sorted(found)


def build_three(work: Path, out: Path, esbuild: str) -> None:
    entry = work / "three-entry.js"
    entry.write_text("export * from 'three';\n", encoding="utf-8")
    module = out / THREE_MODULE
    _run(
        [esbuild, str(entry), "--bundle", "--format=esm", "--minify", f"--target={ESBUILD_TARGET}"]
        + ["--legal-comments=none", "--log-level=warning", f"--outfile={module}"],
        work,
    )
    source = work / "node_modules" / "three" / "examples" / "jsm"
    pending, done = three_addons(), set()
    if not pending:
        sys.exit(f"No three.js add-on is imported under {MAP_JS}: has the 3D map moved?")
    while pending:
        name = pending.pop()
        if name in done:
            continue
        done.add(name)
        path = (source / name).resolve()
        if not path.is_relative_to(source.resolve()) or not path.is_file():
            sys.exit(f"three/addons/{name} is not a file of three@{PACKAGES['three']}")
        text = path.read_text(encoding="utf-8")
        imported = set(MODULE_IMPORT.findall(text))
        other = sorted(spec for spec in imported if not spec.startswith(".") and spec != "three")
        if other:
            sys.exit(f"three/addons/{name} imports {other}: the 3D page's import map only names three.")
        for relative in sorted(spec for spec in imported if spec.startswith(".")):
            pending.append((path.parent / relative).resolve().relative_to(source.resolve()).as_posix())
        _write(out, f"{THREE_ADDONS}/{name}", text.encode("utf-8"))


def build_sigma(work: Path, out: Path, esbuild: str) -> None:
    entries = work / "sigma-entries"
    entries.mkdir()
    points = []
    for name, (specifier, has_default) in SIGMA_ENTRIES.items():
        text = f"export * from '{specifier}';\n"
        if has_default:
            text += f"export {{ default }} from '{specifier}';\n"
        (entries / f"{name}.js").write_text(text, encoding="utf-8")
        points.append(f"{name}=sigma-entries/{name}.js")
    _run(
        [esbuild, *points, "--bundle", "--splitting", "--format=esm", "--minify", f"--target={ESBUILD_TARGET}"]
        + ["--legal-comments=none", "--log-level=warning", "--chunk-names=chunk-[hash]"]
        + [f"--outdir={out / SIGMA_DIR}"],
        work,
    )


# ── Fonts ─────────────────────────────────────────────────────────────────────
_FACE = re.compile(r"/\* ([a-z0-9-]+) \*/\s*@font-face\s*\{(.*?)\}", re.S)
_DECLARATION = re.compile(r"([a-z-]+):\s*([^;]+);")
_FACE_KEYS = ("font-family", "font-style", "font-weight", "font-stretch", "font-display", "unicode-range")


def ask_google_fonts() -> list[dict[str, str]]:
    """The faces Google Fonts serves for `FONTS_QUERY`, each with the URL of its file and a local file name."""
    css = _fetch(FONTS_QUERY).decode("utf-8")
    faces: list[dict[str, str]] = []
    for subset, body in _FACE.findall(css):
        face = {"subset": subset, **dict(_DECLARATION.findall(body))}
        source = re.search(r"url\((https://fonts\.gstatic\.com/[^)]+\.woff2)\)", face.pop("src", ""))
        if source is None or "font-family" not in face:
            sys.exit(f"Google Fonts' stylesheet is not as expected:\n{body}")
        face["source"] = source.group(1)
        faces.append(face)
    if css.count("@font-face") != len(faces) or not faces:
        sys.exit("Google Fonts' stylesheet is not as expected: a face was not read.")
    # One file can serve several weights (a variable font): it is named after all of them.
    weights: dict[str, list[str]] = {}
    for face in faces:
        weights.setdefault(face["source"], []).append(face["font-weight"])
    for face in faces:
        family = face["font-family"].strip("'\"").lower().replace(" ", "-")
        served = sorted(set(weights[face["source"]]), key=int)
        weight = served[0] if len(served) == 1 else f"{served[0]}-{served[-1]}"
        italic = "-italic" if face["font-style"] == "italic" else ""
        face["file"] = f"{family}-{weight}{italic}-{face['subset']}.woff2"
    return faces


def build_fonts(out: Path, faces: list[dict[str, str]]) -> None:
    lines = [
        "/* IBM Plex Sans, Mono and Serif, as Google Fonts serves them: one file per unicode-range subset,",
        "   so a browser reads only the subsets a page uses. Written by vendor.py. Licence: OFL.txt. */",
    ]
    written: set[str] = set()
    for face in faces:
        if face["file"] not in written:
            written.add(face["file"])
            _write(out, f"fonts/{face['file']}", _fetch(face["source"]))
        lines.append(f"/* {face['subset']} */")
        lines.append("@font-face {")
        lines.extend(f"  {key}: {face[key]};" for key in _FACE_KEYS[:5] if key in face)
        lines.append(f"  src: url({face['file']}) format('woff2');")
        lines.append(f"  unicode-range: {face['unicode-range']};")
        lines.append("}")
    _write(out, FONTS_CSS, ("\n".join(lines) + "\n").encode("utf-8"))
    _write(out, "fonts/OFL.txt", _fetch(FONTS_LICENCE))


# ── The folder ────────────────────────────────────────────────────────────────
def readme(faces: list[dict[str, str]]) -> str:
    rows = [
        "| Folder | Library and version | Licence | Used for |",
        "|:--|:--|:--|:--|",
    ]
    for folder, packages, licence, purpose in LIBRARIES:
        versions = ", ".join(f"{name} {PACKAGES[name]}" for name in packages)
        rows.append(f"| `{folder}` | {versions} | {licence} | {purpose} |")
    families = sorted({face["font-family"].strip("'\"") for face in faces})
    releases = sorted({face["source"].split("/")[-2] for face in faces})
    subsets = sorted({face["subset"] for face in faces})
    rows.append(
        f"| `fonts/` | {', '.join(families)} (Google Fonts {', '.join(releases)}; subsets: {', '.join(subsets)}) "
        "| SIL OFL 1.1 | the typefaces |"
    )
    return (
        "# Third-party libraries and fonts\n\n"
        "The browser libraries and the fonts the pages use, so that no page asks another host for anything.\n"
        "Each is the work of its authors, under the licence beside it. The files are the ones the libraries\n"
        "publish, minified; sigma, graphology and @sigma/node-border are built together into the modules of\n"
        "`sigma/`, three.js into one module.\n\n" + "\n".join(rows) + "\n\n"
        "Written by Pulpit's `vendor.py`, which names each version and rebuilds every file: do not edit by hand.\n"
    )


def build(out: Path, lock: dict, update_fonts: bool) -> dict:
    """Write the whole folder into *out* (empty) and return the new lock."""
    with tempfile.TemporaryDirectory(prefix="pulpit-vendor-") as tmp:
        work = Path(tmp)
        npm = fetch_packages(work, lock)
        esbuild = install_esbuild(work)
        copy_published(work, out)
        build_three(work, out, esbuild)
        build_sigma(work, out, esbuild)
    faces = lock.get("fonts") if not update_fonts else None
    if not faces:
        faces = ask_google_fonts()
    build_fonts(out, faces)
    _write(out, "README.md", readme(faces).encode("utf-8"))
    files = {p.relative_to(out).as_posix(): _sha256(p.read_bytes()) for p in sorted(out.rglob("*")) if p.is_file()}
    return {"esbuild": ESBUILD, "files": files, "fonts": faces, "npm": npm}


def differences(new: dict, old: dict) -> list[str]:
    lines = []
    for name in sorted(set(new["files"]) | set(old.get("files", {}))):
        before, after = old.get("files", {}).get(name), new["files"].get(name)
        if before != after:
            lines.append(f"{'new' if before is None else 'gone' if after is None else 'changed'}: {name}")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="Rebuild in a temporary folder and compare; write nothing")
    parser.add_argument("--update-fonts", action="store_true", help="Ask Google Fonts again for the font files")
    args = parser.parse_args()

    lock = json.loads(LOCK.read_text(encoding="utf-8")) if LOCK.exists() else {}
    with tempfile.TemporaryDirectory(prefix="pulpit-vendor-out-") as tmp:
        out = Path(tmp) / "vendor"
        out.mkdir()
        new = build(out, lock, args.update_fonts)
        changed = differences(new, lock)
        on_disk = {p.relative_to(VENDOR).as_posix(): _sha256(p.read_bytes()) for p in VENDOR.rglob("*") if p.is_file()}
        stale = sorted(name for name in set(on_disk) | set(new["files"]) if on_disk.get(name) != new["files"].get(name))
        for line in changed:
            print(line)
        if args.check:
            for name in stale:
                print(f"not as rebuilt: {VENDOR.relative_to(ROOT).as_posix()}/{name}")
            print(
                f"{len(new['files'])} files rebuilt, {len(changed)} differ from {LOCK.name}, {len(stale)} from the folder"
            )
            return 1 if (changed or stale) else 0
        # Copied beside its place and swapped in: an interrupted run leaves the folder it found.
        incoming = VENDOR.with_name(VENDOR.name + ".incoming")
        if incoming.exists():
            shutil.rmtree(incoming)
        shutil.copytree(out, incoming)
        if VENDOR.exists():
            shutil.rmtree(VENDOR)
        incoming.rename(VENDOR)
    LOCK.write_text(json.dumps(new, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    size = sum(p.stat().st_size for p in VENDOR.rglob("*") if p.is_file())
    print(
        f"{len(new['files'])} files, {size / 1e6:.2f} MB in {VENDOR.relative_to(ROOT).as_posix()}; {len(changed)} changed"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
