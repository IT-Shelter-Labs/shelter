"""Build the native helpers or publish the Windows desktop launcher."""
import argparse
import filecmp
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent.parent

def publish(source, destination):
    destination.parent.mkdir(exist_ok=True)
    if destination.is_file() and filecmp.cmp(source, destination, shallow=False):
        print(destination)
        return
    with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".tmp", delete=False) as file:
        temporary = Path(file.name)
    try:
        shutil.copy2(source, temporary)
        temporary.replace(destination)
    except PermissionError as error:
        raise SystemExit(f"Закройте Shelter через меню трея и повторите сборку: {destination.name}") from error
    finally:
        temporary.unlink(missing_ok=True)
    print(destination)

def build_helper(name):
    directory = ROOT / name
    target = directory / "target"
    subprocess.run(["cargo", "build", "--release", "--locked", "--target-dir", str(target),
                    "--manifest-path", str(directory / "Cargo.toml")], check=True, cwd=ROOT)
    return target / "release"

def publish_desktop():
    if os.name != "nt":
        return
    directory = ROOT / "app/src-tauri"
    metadata = subprocess.check_output(
        ["cargo", "metadata", "--locked", "--no-deps", "--format-version", "1"],
        text=True, encoding="utf-8", cwd=directory,
    )
    target = Path(json.loads(metadata)["target_directory"])
    if triple := os.environ.get("CARGO_BUILD_TARGET"):
        target /= Path(triple).stem
    publish(target / "release/Jarvis.exe", ROOT / "bin/Shelter.exe")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish-desktop", action="store_true")
    if parser.parse_args().publish_desktop:
        publish_desktop()
        return
    output = build_helper("native")
    name = "jarvis_native.dll" if os.name == "nt" else "libjarvis_native.so"
    publish(output / name, ROOT / "bin" / name)
    if os.name == "nt":
        build_helper("hud")

if __name__ == "__main__":
    main()
