"""Select a system Node.js or install a verified runtime for Discord voice."""
from functools import lru_cache
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile

from shelter_core.paths import ROOT_PATH

VERSION = "24.22.3"
MIN_VERSION = (24, 17, 0)
RUNTIMES = ROOT_PATH / "runtime" / "discord-node"
DISTRIBUTIONS = {
    ("win32", "x64"): ("win-x64.zip", "e612af99f626ab415ea225af6bce5c971feb448cb5cae250bb1c3fa50c5f7d9f"),
    ("win32", "arm64"): ("win-arm64.zip", "b3cc74a295b39d4f273271e96f58c06dd2b35757ca12abec64c7d0598b434f14"),
    ("linux", "x64"): ("linux-x64.tar.xz", "4f2b175a6d53a5c617a80dba2676238a0688cef28c6da4eba35c7d844e66fcfb"),
    ("linux", "arm64"): ("linux-arm64.tar.xz", "6e51a2ada00f0011cc266f65d98922b403d7ad88f809ca2aa615a5fe1ce6e86c"),
}


def distribution():
    native = os.environ.get("PROCESSOR_ARCHITEW6432") if sys.platform == "win32" else None
    machine = (native or platform.machine()).lower()
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(machine)
    return DISTRIBUTIONS.get((sys.platform, arch))


def _folder(asset):
    return "node-v" + VERSION + "-" + asset.removesuffix(".zip").removesuffix(".tar.xz")


def _node(folder):
    return folder / ("node.exe" if os.name == "nt" else "bin/node")


@lru_cache(maxsize=8)
def _checked_version(path, modified):
    try:
        result = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=4, check=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return tuple(int(part) for part in result.stdout.strip().removeprefix("v").split("."))
    except (OSError, ValueError, subprocess.SubprocessError):
        return ()


def _version(path):
    try:
        return _checked_version(str(path), path.stat().st_mtime_ns)
    except OSError:
        return ()


def npm_command(node):
    directory = Path(node).parent
    local = directory / "node_modules" / "npm" / "bin" / "npm-cli.js"
    bundled = directory.parent / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js"
    for path in (local, bundled):
        if path.is_file():
            return [str(node), str(path)]
    if os.name != "nt":
        external = shutil.which("npm")
        if external:
            return [external]
    return None


def node_info():
    system = shutil.which("node")
    system_version = _version(Path(system)) if system else ()
    if system_version >= MIN_VERSION and npm_command(system):
        return system, ".".join(map(str, system_version))
    dist = distribution()
    if dist:
        managed = _node(RUNTIMES / _folder(dist[0]))
        version = _version(managed)
        if version >= MIN_VERSION and npm_command(managed):
            return str(managed), ".".join(map(str, version))
    return None, ".".join(map(str, system_version))


def _unpack(archive, staging, folder):
    from shelter_core.setup_tool import _safe_extract

    if archive.suffix == ".zip":
        _safe_extract(str(archive), staging)
        return
    with tarfile.open(archive, "r:xz") as package:
        members = []
        for member in package.getmembers():
            if (member.name in (f"{folder}/bin/node", f"{folder}/LICENSE")
                    or member.name.startswith(f"{folder}/lib/node_modules/npm/")):
                target = (staging / member.name).resolve()
                if not target.is_relative_to(staging) or not (member.isfile() or member.isdir()):
                    raise RuntimeError("Не удалось безопасно распаковать Node.js.")
                members.append(member)
        package.extractall(staging, members=members)


def ensure_npm():
    from shelter_core import setup_tool

    node, _ = node_info()
    if node:
        return
    dist = distribution()
    if not dist:
        raise RuntimeError("Для этой платформы установите Node.js 24.17 или новее вместе с npm.")
    asset, expected = dist
    folder = _folder(asset)
    basename = "node-v" + VERSION + "-" + asset
    RUNTIMES.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="download-", dir=RUNTIMES) as path:
        staging = Path(path).resolve()
        archive = staging / basename
        setup_tool.download("discord-node", f"https://nodejs.org/dist/v{VERSION}/{basename}",
                            str(archive), attempts=2)
        with archive.open("rb") as content:
            if hashlib.file_digest(content, "sha256").hexdigest() != expected:
                raise RuntimeError("Архив Node.js не прошёл проверку SHA-256.")
        setup_tool.emit(component="discord-node", stage="extract")
        _unpack(archive, staging, folder)
        source = staging / folder
        if _version(_node(source)) < MIN_VERSION or not npm_command(_node(source)):
            raise RuntimeError("В архиве Node.js отсутствует рабочая среда или npm.")
        destination = RUNTIMES / folder
        if destination.exists():
            backup = Path(tempfile.mkdtemp(prefix="previous-", dir=RUNTIMES)) / folder
            destination.rename(backup)
        source.rename(destination)
