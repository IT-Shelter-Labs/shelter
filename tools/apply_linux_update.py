"""Apply a verified Shelter Linux archive to an existing installation."""

from pathlib import Path, PurePosixPath
import os
import shutil
import stat
import sys
import tarfile
import tempfile

ROOT_FILES = {
    "app_version.py", "main.py", "setup_tool.py", "config.public.yaml",
    "shelter-desktop", "LICENSE", "THIRD_PARTY.md", "requirements.txt",
    "requirements-lock.windows.txt", "requirements-optional.txt", "requirements-tts.txt",
}
PACKAGE_DIRS = {"shelter_core", "personas", "minecraft", "discord_voice", "games", "plugins", "tools"}
PRESERVED_DIRS = {"data", "models", "logs", "runtime", "node_modules", "__pycache__", ".git"}
EXTRA_FILES = {"app/src/lib/builtinModels.json", "bin/libjarvis_native.so"}
MAX_CONTENT = 768 * 1024 * 1024
REQUIRED = {"shelter-desktop", "shelter_core/main.py", "config.public.yaml", "tools/apply_linux_update.py"}


def bundled(path):
    return (
        path.as_posix() in EXTRA_FILES
        or (len(path.parts) == 1 and path.name in ROOT_FILES)
        or (len(path.parts) > 1 and path.parts[0] in PACKAGE_DIRS
            and not any(part in PRESERVED_DIRS or part.startswith(".") for part in path.parts))
    )


def unpack(archive, destination, version):
    prefix = f"Shelter-{version}"
    seen = set()
    total = 0
    with tarfile.open(archive, "r|gz") as package:
        for member in package:
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts or "\\" in member.name or not path.parts or path.parts[0] != prefix:
                raise ValueError("Недопустимый путь в архиве обновления")
            if member.isdir():
                continue
            if not member.isfile():
                raise ValueError("Архив обновления должен содержать обычные файлы")
            relative = PurePosixPath(*path.parts[1:])
            if not relative.parts or relative in seen:
                raise ValueError("Повторяющийся файл в архиве обновления")
            seen.add(relative)
            total += member.size
            if total > MAX_CONTENT or len(seen) > 20000:
                raise ValueError("Архив обновления слишком большой")
            if bundled(relative):
                target = destination.joinpath(*relative.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with package.extractfile(member) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
                target.chmod(0o755 if relative.as_posix() in {"shelter-desktop", "bin/libjarvis_native.so"} else 0o644)


def check_destination(root, relative):
    target = root
    for part in relative.parts:
        target /= part
        if target.is_symlink():
            raise ValueError(f"В каталоге установки обнаружена ссылка: {relative}")
    if target.exists() and not target.is_file():
        raise ValueError(f"Файл обновления занят другой папкой: {relative}")
    return target


def replace_files(root, staged, backup):
    files = [p.relative_to(staged) for p in staged.rglob("*") if p.is_file()]
    missing = REQUIRED - {path.as_posix() for path in files}
    if missing:
        raise ValueError("В архиве отсутствуют файлы Shelter: " + ", ".join(sorted(missing)))
    # Replace the launcher last so an interrupted run can still start the old UI.
    files.sort(key=lambda p: (p.name == "shelter-desktop", p.as_posix()))
    entries = [(relative, check_destination(root, relative)) for relative in files]
    moved = []
    try:
        for relative, target in entries:
            target.parent.mkdir(parents=True, exist_ok=True)
            previous = backup / relative
            if target.is_file():
                previous.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, previous)
            moved.append((target, previous))
            os.replace(staged / relative, target)
    except BaseException:
        for target, previous in reversed(moved):
            if previous.is_file():
                os.replace(previous, target)
            else:
                target.unlink(missing_ok=True)
        raise


def apply_archive(root, archive, version):
    root = root.resolve(strict=True)
    if not (root / "shelter").is_file() or not (root / "shelter-desktop").is_file():
        raise ValueError("Выберите установленный Shelter")
    with tempfile.TemporaryDirectory(prefix=".shelter-install-", dir=root) as temporary:
        stage = Path(temporary) / "files"
        stage.mkdir()
        unpack(archive, stage, version)
        replace_files(root, stage, Path(temporary) / "backup")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("Usage: apply_linux_update.py ROOT ARCHIVE VERSION")
    try:
        apply_archive(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
    except (OSError, ValueError, tarfile.TarError) as error:
        raise SystemExit(str(error)) from None
