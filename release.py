#!/usr/bin/env python3
"""Build the folder and the archive that go on a GX device: the driver with everything it needs, except Python,
dbus-python and PyGObject, which Venus OS ships.

    python3 release.py --ion-lan ../ion-lan/python

pip picks the dependencies for the Python that runs it, so run it with the Python version Venus OS has. The result is
dist/ion-venus-os/ and dist/ion-venus-os-<version>.tar.gz, which unpacks to /data/ion-venus-os on the GX device.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "ion-venus-os"
FILES = ("install.sh", "uninstall.sh", "config.example.ini", "README.md", "LICENSE")
SCRIPTS = ("install.sh", "uninstall.sh", "service/run", "service/log/run")
COMPILED = (".so", ".pyd", ".dylib")  # built for this computer, so they wouldn't run on a GX device


def version() -> str:
    text = (ROOT / "src" / "ion_venus_os" / "__init__.py").read_text(encoding="utf-8")
    found = re.search(r'__version__ = "([^"]+)"', text)
    if found is None:
        raise SystemExit("No __version__ in src/ion_venus_os/__init__.py")
    return found.group(1)


def build(ion_lan: str, out: Path) -> Path:
    """Build `out`/ion-venus-os and its archive, and return the archive's path."""
    folder = out / NAME
    if folder.exists():
        raise SystemExit(f"{folder} exists already. Remove it, or give another --out.")
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "src" / "ion_venus_os", folder / "ion_venus_os", ignore=ignore)
    shutil.copytree(ROOT / "ext" / "velib_python", folder / "ext" / "velib_python", ignore=ignore)
    shutil.copytree(ROOT / "service", folder / "service", ignore=ignore)
    for name in FILES:
        shutil.copy2(ROOT / name, folder / name)
    for name in SCRIPTS:
        os.chmod(folder / name, 0o755)

    lib = folder / "lib"
    pip = [sys.executable, "-m", "pip", "install", "--quiet", "--no-compile", "--disable-pip-version-check"]
    subprocess.run([*pip, "--target", str(lib), ion_lan], check=True)
    shutil.rmtree(lib / "bin", ignore_errors=True)  # httpx's command line, which the driver doesn't use
    compiled = sorted(str(path.relative_to(folder)) for path in lib.rglob("*") if path.suffix in COMPILED)
    if compiled:
        raise SystemExit(f"These files are compiled for this computer and wouldn't run on a GX device: {compiled}")
    packages = sorted(path.name[: -len(".dist-info")] for path in lib.glob("*.dist-info"))
    built = f"{NAME} {version()}, built with Python {sys.version.split()[0]}"
    (folder / "BUILD").write_text("\n".join([built, "lib/:", *packages]) + "\n", encoding="utf-8")
    return Path(shutil.make_archive(str(out / f"{NAME}-{version()}"), "gztar", root_dir=out, base_dir=NAME))


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the folder and the archive that go on a GX device.")
    parser.add_argument(
        "--ion-lan", default="ion-lan>=0.1,<0.2",
        help="where pip gets ion-lan: a version on PyPI, or the python folder of the ion-lan repository",
    )
    parser.add_argument("--out", type=Path, default=ROOT / "dist", help="the folder to build in (default: dist)")
    args = parser.parse_args()
    print(f"Built {build(args.ion_lan, args.out)}")


if __name__ == "__main__":
    main()
