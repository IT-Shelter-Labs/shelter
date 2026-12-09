"""Install verified optional VRMs as editable Shelter characters."""
import hashlib
import json
from pathlib import Path
import tempfile
import time
import urllib.request

from shelter_core import import_avatars, personas


_catalog = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
MODELS = {model["id"]: model for model in _catalog["models"]}


def _id(model):
    return "download-" + model["sha256"][:20]


def listing():
    return [{**model, "installed": bool(personas.get(_id(model)))}
            for model in MODELS.values()]


def verify(path, model):
    if path.stat().st_size != model["bytes"]:
        raise ValueError("Размер VRM не совпадает с каталогом")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != model["sha256"]:
            raise ValueError("Контрольная сумма VRM не совпадает с каталогом")
        stream.seek(0)
        import_avatars.inspect_vrm(stream, model["bytes"])


def _fetch(path, model):
    request = urllib.request.Request(_catalog["base"] + model["asset"], headers={"User-Agent": "Shelter Avatar Catalog"})
    deadline = time.monotonic() + 85
    remaining = model["bytes"]
    with urllib.request.urlopen(request, timeout=15) as response, path.open("xb") as target:
        while chunk := response.read(min(128 * 1024, remaining + 1)):
            remaining -= len(chunk)
            if remaining < 0:
                raise ValueError("Размер VRM превышает размер в каталоге")
            if time.monotonic() > deadline:
                raise TimeoutError("Загрузка VRM не завершилась вовремя")
            target.write(chunk)


def install(model_id):
    model = MODELS.get(model_id)
    if model is None:
        raise ValueError("Такой модели нет в каталоге")
    identity = _id(model)
    existing = personas.get(identity)
    if existing:
        return personas.public(existing)

    with tempfile.TemporaryDirectory(prefix="shelter-catalog-") as directory:
        local = Path(personas.ROOT, "models", "avatars", model["local"])
        if not local.is_file():
            local = Path(directory, model["asset"])
            _fetch(local, model)
        verify(local, model)
        voice = personas.public(personas.get("anime"))["voice"]
        name, address = model["name"], "хозяин"
        profile = {"id": identity, "name": name, "aliases": [name.lower()], "address": address, "gender": "f",
                   "voice": voice, **personas.character_lines(name, "f", address), "avatar": {
            "type": "vrm", "model": str(local), "fps": model["fps"],
            "credit": model["author"], "source": model["source"],
        }}
        preview = Path(directory, "portrait.png")
        try:
            import_avatars._thumbnail(local, preview)
        except (IndexError, KeyError, TypeError, ValueError):
            pass
        if preview.is_file():
            profile["avatar"]["preview"] = str(preview)
        with personas._storage_lock:
            return personas.public(personas.get(identity) or personas.save(profile))
