"""The bundle that release.py builds, and its install scripts, run in a folder that stands in for a GX device."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import urllib.parse
import urllib.request
from importlib import metadata
from pathlib import Path

import pytest

from ion_venus_os import __version__

REPOSITORY = Path(__file__).resolve().parent.parent


def installed_from() -> str | None:
    """The folder pip installed ion-lan from, such as a clone of ion-lan-python, as its direct_url.json records it
    (PEP 610); None when it came from anywhere else."""
    try:
        found = json.loads(metadata.distribution("ion-lan").read_text("direct_url.json") or "{}")
    except metadata.PackageNotFoundError:  # importable, from PYTHONPATH say, but not installed
        return None
    url = urllib.parse.urlparse(found.get("url", ""))
    if url.scheme != "file" or "dir_info" not in found:
        return None
    return urllib.request.url2pathname(url.path)


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """release.py's folder, with the ion-lan the tests run with, from the folder pip installed it from."""
    ion_lan = installed_from()
    if ion_lan is None:
        pytest.skip("ion-lan wasn't installed from a folder, such as a clone of ion-lan-python, for release.py")
    if subprocess.run([sys.executable, "-m", "pip", "--version"], capture_output=True).returncode != 0:
        pytest.skip("pip isn't installed for this Python")
    out = tmp_path_factory.mktemp("release")
    built = subprocess.run([sys.executable, str(REPOSITORY / "release.py"), "--ion-lan", ion_lan, "--out",
                            str(out)], capture_output=True, text=True, timeout=300)
    assert built.returncode == 0, built.stdout + built.stderr
    return out / "ion-venus-os"


def test_the_bundle_holds_what_the_device_needs(bundle: Path) -> None:
    for name in ("ion_venus_os/__main__.py", "ext/velib_python/vedbus.py", "ext/velib_python/LICENSE",
                 "lib/ion_lan/__init__.py", "lib/httpx/__init__.py", "config.example.ini", "LICENSE", "BUILD"):
        assert (bundle / name).is_file(), name
    for name in ("install.sh", "uninstall.sh", "service/run", "service/log/run"):
        assert os.stat(bundle / name).st_mode & stat.S_IXUSR, f"{name} isn't executable"
    assert not (bundle / "lib" / "bin").exists() and not list(bundle.rglob("__pycache__"))
    assert not (bundle / "tests").exists()  # Victron's localsettings is for the tests only
    with tarfile.open(bundle.parent / f"ion-venus-os-{__version__}.tar.gz") as archive:  # named for the version
        names = archive.getnames()
    assert "ion-venus-os/service/run" in names and all(name.startswith("ion-venus-os") for name in names)
    built = (bundle / "BUILD").read_text(encoding="utf-8").splitlines()
    assert built[0].startswith(f"ion-venus-os {__version__}, built with Python ")
    assert f"ion_lan-{metadata.version('ion-lan')}" in built and metadata.version("ion-lan").startswith("0.3.")


def test_it_needs_nothing_but_python(bundle: Path) -> None:
    """With site-packages left out (-S), only the standard library and the bundle can be imported."""
    path = os.pathsep.join([str(bundle / "lib"), str(bundle), str(bundle / "ext" / "velib_python")])
    environment = {"PATH": os.environ["PATH"], "PYTHONPATH": path}
    imports = "import ion_venus_os.reader, ion_venus_os.paths, ion_lan, httpx; print('ok')"
    ran = subprocess.run([sys.executable, "-S", "-c", imports], env=environment, capture_output=True, text=True)
    assert ran.stdout == "ok\n", ran.stderr
    check = [sys.executable, "-S", "-m", "ion_venus_os", "--check", str(bundle / "config.example.ini")]
    ran = subprocess.run(check, env=environment, capture_output=True, text=True)
    assert ran.returncode == 0 and "the configuration is good" in ran.stdout, ran.stderr


def run(script: Path, root: Path) -> subprocess.CompletedProcess[str]:
    """A script of the bundle, run with POSIX sh, as Venus OS's busybox would run it, in `root`."""
    environment = {"PATH": os.environ["PATH"], "ROOT": str(root)}
    return subprocess.run(["/bin/sh", str(script)], env=environment, capture_output=True, text=True, timeout=60)


def test_install_and_uninstall(bundle: Path, tmp_path: Path) -> None:
    root = tmp_path / "gx"
    folder = root / "data" / "ion-venus-os"
    shutil.copytree(bundle, folder, symlinks=True)
    (root / "service").mkdir()
    rc = root / "data" / "rc.local"
    link = f"ln -sfn {folder}/service {root}/service/ion-venus-os"

    refused = run(folder / "install.sh", root)
    assert refused.returncode != 0 and "config.ini" in refused.stderr

    shutil.copy(folder / "config.example.ini", folder / "config.ini")
    rc.write_text("#!/bin/sh\necho hello\n", encoding="utf-8")
    rc.chmod(0o755)
    for _ in range(2):  # a second install changes nothing
        installed = run(folder / "install.sh", root)
        assert installed.returncode == 0, installed.stdout + installed.stderr
    assert os.readlink(root / "service" / "ion-venus-os") == f"{folder}/service"
    assert rc.read_text(encoding="utf-8") == f"#!/bin/sh\necho hello\n{link}\n"
    assert stat.S_IMODE(os.stat(folder / "config.ini").st_mode) == 0o600

    uninstalled = run(folder / "uninstall.sh", root)
    assert uninstalled.returncode == 0, uninstalled.stdout + uninstalled.stderr
    assert not os.path.lexists(root / "service" / "ion-venus-os")
    assert rc.read_text(encoding="utf-8") == "#!/bin/sh\necho hello\n"
    assert stat.S_IMODE(os.stat(rc).st_mode) == 0o755
    assert (folder / "config.ini").is_file()  # the folder and its configuration stay


def test_install_makes_rc_local_when_there_is_none(bundle: Path, tmp_path: Path) -> None:
    root = tmp_path / "gx"
    folder = root / "data" / "ion-venus-os"
    shutil.copytree(bundle, folder, symlinks=True)
    (root / "service").mkdir()
    shutil.copy(folder / "config.example.ini", folder / "config.ini")
    installed = run(folder / "install.sh", root)
    assert installed.returncode == 0, installed.stdout + installed.stderr
    rc = root / "data" / "rc.local"
    assert rc.read_text(encoding="utf-8").startswith("#!/bin/sh\n")
    assert stat.S_IMODE(os.stat(rc).st_mode) == 0o755
