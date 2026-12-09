"""Bake an OpenANI-1 gesture into a reusable VRM Animation clip."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "tools" / "openani_runtime"
TEMPLATE = RUNTIME / "vrma-rig.json"
BODY_SHA256 = "9a330733a98e15427b430688c38ff455b664f8596bc8fffde66400d9f8a0cb9d"
FPS = 30
GESTURES = ("heart", "heart-cheek", "heart-send", "wave", "wave-left", "wave-high", "wave-both", "hem")
BODY_URL = ("https://huggingface.co/howdeploy/OpenANI-1/resolve/"
            "8e2d10e43d4991cb364c48a1cedb2f8d77518f3b/openani-1-body.safetensors")
BODY_BYTES = 123_896_500


def glb(data: dict, binary: bytes = b"") -> bytes:
    def chunk(tag, content, pad):
        content += pad * (-len(content) % 4)
        return struct.pack("<I4s", len(content), tag) + content

    body = chunk(b"JSON", json.dumps(data, separators=(",", ":")).encode(), b" ")
    if binary:
        body += chunk(b"BIN\0", binary, b"\0")
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


def sample(weights: Path, skeleton: dict, bones: dict, gesture: str, duration: float,
           style: int, speech: Path | None, seed: int, timeout: int) -> list:
    with tempfile.TemporaryDirectory(prefix="shelter-openani-") as work:
        avatar = Path(work) / "canonical.glb"
        avatar.write_bytes(glb({
            **skeleton,
            "extensionsUsed": ["VRMC_vrm"],
            "extensions": {"VRMC_vrm": {"humanoid": {"humanBones": bones}}},
        }))
        frames = range(round(duration * FPS) + 1)
        conditioning = []
        if speech:
            audio = Path(work) / "speech.wav"
            shutil.copyfile(speech, audio)
            conditioning.append({"type": "speech", "wav_path": str(audio), "start_ms": 200})
        if gesture != "speech":
            conditioning.append({"type": "gesture", "name": gesture, "start_ms": 200,
                                 "duration_sec": max(2, duration - 1.2)})
        requests = [
            {"type": "init", "version": 1, "bones": list(bones)},
            *conditioning,
            *({"type": "sample", "time_ms": round(i * 1000 / FPS), "state": {}} for i in frames),
            {"type": "stop"},
        ]
        run = subprocess.run(
            [sys.executable, "-u", str(RUNTIME / "openani_producer.py"), "--model", str(weights.resolve()),
             "--hf-repo", "", "--avatar", str(avatar), "--device", "cpu", "--seed", str(seed),
             "--style", str(style)],
            input="".join(json.dumps(request) + "\n" for request in requests),
            encoding="utf-8", capture_output=True, timeout=timeout, check=False,
            env={**os.environ, "OMP_NUM_THREADS": "2", "MKL_NUM_THREADS": "2"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if run.returncode:
            raise RuntimeError(run.stderr.strip()[-1800:])
        messages = [json.loads(line) for line in run.stdout.splitlines()]
        if (not messages or messages[0].get("type") != "ready" or
                gesture != "speech" and gesture not in messages[0].get("gestures", [])):
            raise RuntimeError("The OpenANI-1 producer did not advertise the requested gesture")
        poses = [message["rotations"] for message in messages if message.get("type") == "pose"]
        if len(poses) != len(frames) or not poses[0]:
            raise RuntimeError("OpenANI-1 returned an incomplete pose sequence")
        return poses


def animation(skeleton: dict, bones: dict, poses: list, gesture: str, hips: list | None = None) -> bytes:
    buffers = bytearray()
    views, accessors, samplers, channels = [], [], [], []

    def store(values, count, shape, **bounds):
        data = struct.pack(f"<{len(values)}f", *values)
        views.append({"buffer": 0, "byteOffset": len(buffers), "byteLength": len(data)})
        buffers.extend(data)
        accessors.append({"bufferView": len(views) - 1, "componentType": 5126, "count": count, "type": shape, **bounds})
        return len(accessors) - 1

    frame_count = len(poses)
    end = (frame_count - 1) / FPS
    store([index / FPS for index in range(frame_count)], frame_count, "SCALAR", min=[0], max=[end])
    for name in sorted(poses[0]):
        if name not in bones:
            continue
        quaternions = [pose[name] for pose in poses]
        if any(len(q) != 4 or not all(math.isfinite(x) for x in q) or abs(math.hypot(*q) - 1) > .01 for q in quaternions):
            raise ValueError(f"Invalid rotation in {name}")
        output = store([x for q in quaternions for x in q], frame_count, "VEC4")
        channels.append({"sampler": len(samplers), "target": {"node": bones[name]["node"], "path": "rotation"}})
        samplers.append({"input": 0, "output": output, "interpolation": "LINEAR"})
    if hips is not None:
        output = store([x for point in hips for x in point], frame_count, "VEC3")
        channels.append({"sampler": len(samplers), "target": {"node": bones["hips"]["node"], "path": "translation"}})
        samplers.append({"input": 0, "output": output, "interpolation": "LINEAR"})
    if not channels:
        raise ValueError("No compatible humanoid tracks")
    return glb({
        **skeleton,
        "asset": {"version": "2.0", "generator": "Shelter / OpenANI-1"},
        "extensionsUsed": ["VRMC_vrm_animation"],
        "extensions": {"VRMC_vrm_animation": {"specVersion": "1.0", "humanoid": {"humanBones": bones}}},
        "animations": [{"name": gesture, "samplers": samplers, "channels": channels}],
        "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(buffers)}],
    }, bytes(buffers))


def bake(weights, gesture, duration=5, style=18, speech=None, seed=42, timeout=180):
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    bones = template["extensions"]["VRMC_vrm_animation"]["humanoid"]["humanBones"]
    skeleton = {name: template[name] for name in ("asset", "scene", "scenes", "nodes")}
    poses = sample(weights, skeleton, bones, gesture, duration, style, speech, seed, timeout)
    return animation(skeleton, bones, poses, gesture)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weights", type=Path, required=True, help="Verified OpenANI-1 body checkpoint")
    parser.add_argument("--gesture", choices=(*GESTURES, "speech"), default="heart")
    parser.add_argument("--duration", type=float, default=5)
    parser.add_argument("--style", type=int, default=18)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--speech", type=Path, help="Local WAV for speech-driven body motion")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 3 <= args.duration <= 20 or not 0 <= args.style <= 82:
        parser.error("Use a duration of 3–20 seconds and a style of 0–82")
    if args.gesture == "speech" and args.speech is None:
        parser.error("Speech-driven motion requires --speech")
    if args.speech is not None and not args.speech.is_file():
        parser.error("The WAV file does not exist")
    with args.weights.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != BODY_SHA256:
            parser.error("Use the official OpenANI-1 body weights at revision 8e2d10e")
    generated = bake(args.weights, args.gesture, args.duration, args.style, args.speech, args.seed)
    with args.output.open("xb") as file:
        file.write(generated)
    print(f"{args.output} · {len(generated):,} bytes")


if __name__ == "__main__":
    main()

