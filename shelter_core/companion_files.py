"""Explicit phone drop folders; never expose or run arbitrary host files."""
import base64
import hashlib
import itertools
import os
import re
import stat
import tempfile
import threading
from pathlib import Path

MAX_BYTES = 16 * 1024 * 1024
_INCOMING = threading.BoundedSemaphore(3)
_COMMIT = threading.Lock()


def folder(root, kind):
    target = Path(root)
    base = target.parent.resolve() / target.name
    path = base / kind
    base.mkdir(parents=True, exist_ok=True)
    if base.resolve() != base or getattr(base.lstat(), "st_file_attributes", 0) & 1024:
        raise ValueError("Shared directory cannot be redirected")
    path.mkdir(exist_ok=True)
    if path.resolve() != path or path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 1024:
        raise ValueError("Shared directory cannot be redirected")
    return path


def filename(name):
    if (not isinstance(name, str) or not 1 <= len(name) <= 120 or len(name.encode("utf-8")) > 220
            or name[0] in ". " or name[-1] in ". "
            or any(ord(c) < 32 or ord(c) == 127 or c in '<>:"/\\\\|?*' for c in name)
            or re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])",
                            name.split(".", 1)[0].rstrip())):
        raise ValueError("Unsupported file name")
    return name


def from_header(value):
    if not value or len(value) > 400:
        raise ValueError("Missing or invalid file name")
    try:
        return filename(base64.b64decode(value, altchars=b"-_", validate=True).decode("utf-8"))
    except (ValueError, UnicodeError) as error:
        raise ValueError("Unsupported file name") from error


def _entry(path):
    try:
        name = filename(path.name)
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 1024 or info.st_size > MAX_BYTES):
            return None
        file_id = hashlib.sha256(f"{name}\\0{info.st_mtime_ns}\\0{info.st_size}".encode()).hexdigest()
        return {"id": file_id, "name": name, "bytes": info.st_size}, info
    except (OSError, ValueError):
        return None


def outgoing(root):
    path = folder(root, "outbox")
    items = sorted(itertools.islice(path.iterdir(), 500), key=lambda p: p.name.casefold())
    return [entry[0] for entry in filter(None, map(_entry, items))][:100]


def open_outgoing(root, file_id):
    if not re.fullmatch("[a-f0-9]{64}", file_id or ""):
        raise ValueError("File not found")
    path = folder(root, "outbox")
    for item in itertools.islice(path.iterdir(), 500):
        entry = _entry(item)
        if entry is None or entry[0]["id"] != file_id:
            continue
        fd = os.open(item, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
        file = os.fdopen(fd, "rb")
        actual = os.fstat(file.fileno())
        expected = entry[1]
        if (actual.st_dev, actual.st_ino, actual.st_size, actual.st_mtime_ns) != (
                expected.st_dev, expected.st_ino, expected.st_size, expected.st_mtime_ns):
            file.close()
            raise ValueError("File changed; refresh the list")
        return file, actual.st_size
    raise ValueError("File not found")


def receive(root, name, size, source):
    name = filename(name)
    if type(size) is not int or not 0 <= size <= MAX_BYTES:
        raise ValueError("File is too large")
    if not _INCOMING.acquire(blocking=False):
        raise ValueError("Слишком много одновременных передач.")
    try:
        return _receive(root, name, size, source)
    finally:
        _INCOMING.release()


def _receive(root, name, size, source):
    path = folder(root, "inbox")
    fd, tmp = tempfile.mkstemp(prefix=".incoming-", dir=path)
    try:
        with os.fdopen(fd, "wb") as target:
            remaining = size
            while remaining:
                data = source.read(min(remaining, 65536))
                if not data:
                    raise ValueError("Transfer interrupted")
                target.write(data)
                remaining -= len(data)
        with _COMMIT:
            saved = []
            for item in itertools.islice(path.iterdir(), 260):
                if not item.name.startswith("."):
                    saved.append(item.lstat().st_size)
            if len(saved) >= 256 or sum(saved) + size > 128 * 1024 * 1024:
                raise ValueError("Папка приёма заполнена. Освободите место на ПК.")
            try:
                os.link(tmp, path / name)
            except FileExistsError as error:
                raise ValueError("Файл с таким именем уже есть на ПК.") from error
    finally:
        os.unlink(tmp)
    return {"name": name, "bytes": size}
