"""Compile described or explicitly authored humanoid keyframes to VRMA."""
import json
import math
import re

from tools import bake_openani as engine


_ARMS_DOWN = {"leftUpperArm": [0, 0, -76], "rightUpperArm": [0, 0, 76]}
_BONES = ("hips", "spine", "chest", "neck", "head", "leftUpperArm", "rightUpperArm",
          "leftLowerArm", "rightLowerArm", "leftHand", "rightHand", "leftUpperLeg",
          "rightUpperLeg", "leftLowerLeg", "rightLowerLeg", "leftFoot", "rightFoot")


def _flip(backward):
    sign = -1 if backward else 1
    legs = ("leftUpperLeg", "rightUpperLeg", "leftLowerLeg", "rightLowerLeg")
    return [
        {"time": time, "lift": lift, "rotations": {**_ARMS_DOWN,
            "hips": [sign * spin, 0, 0],
            **{bone: [angle, 0, 0] for bone, angle in zip(legs, (thigh, thigh, knee, knee))}}}
        for time, lift, spin, thigh, knee in (
            (0, 0, 0, 0, 0), (.19, -.10, 0, -38, 70), (.31, .06, 0, -7, 12),
            (.44, .53, 88, -63, 101), (.56, .64, 183, -72, 114),
            (.67, .49, 276, -58, 92), (.79, .04, 360, -14, 29),
            (.87, -.08, 360, -27, 49), (1, 0, 360, 0, 0))
    ]


def _describe(text, config):
    from shelter_core import llm, llm_connections

    cfg = {**llm_connections.resolve(config.get("llm") or {}, "task"),
           "temperature": .25, "max_tokens": 2700, "think": False}
    system = """Create humanoid motion keyframes for an avatar in VRM coordinates (+Y up, +Z forward).
Return JSON only with {"frames":[{"time":0,"lift":0,"rotations":{"leftUpperArm":[0,0,-76],"rightUpperArm":[0,0,76]}}, ...]}.
Use 3 to 14 strictly increasing normalized times from 0 to 1. lift is vertical hip height change in metres, [-0.32,1.3].
rotations are absolute XYZ local Euler degrees from a T-pose, not changes from the previous keyframe.
Left hand starts on +X, and right on -X. Lower arms by Z=-76 left and +76 right for a standing posture.
Positive hip X pitches forward, negative hip Y turns left. For continuous spins use intermediate values.
Supply neutral begin/end, anticipation and recovery. Do not copy dialogue to the animation. No text, code or actions outside animation.
Possible bones: """ + ", ".join(_BONES)
    result = "".join(llm._provider(cfg)([{"role": "system", "content": system},
        {"role": "user", "content": text}], cfg, 28)).strip()
    result = re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$", "", result, flags=re.I)
    try:
        return json.loads(result)["frames"]
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError("Модель не вернула ключевые кадры. Опишите темп, начало и конец движения.") from error


def _number(value, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError("Недопустимый угол, высота или время ключевого кадра")
    return value


def _prepare(frames):
    if not isinstance(frames, list) or not 2 <= len(frames) <= 24:
        raise ValueError("Движение должно содержать от 2 до 24 ключевых кадров")
    previous = -1
    rotations = dict(_ARMS_DOWN)
    prepared = []
    for frame in frames:
        if not isinstance(frame, dict) or set(frame) - {"time", "lift", "rotations"}:
            raise ValueError("Ключевой кадр должен содержать время, высоту и повороты")
        time = _number(frame.get("time"), 0, 1)
        lift = _number(frame.get("lift", 0), -.32, 1.3)
        patch = frame.get("rotations", {})
        if time <= previous or not isinstance(patch, dict) or set(patch) - set(_BONES):
            raise ValueError("Неверный порядок кадров или неизвестная кость")
        for name, angles in patch.items():
            if not isinstance(angles, list) or len(angles) != 3:
                raise ValueError("На каждую кость нужны три угла X/Y/Z")
            rotations[name] = [_number(a, -720 if name == "hips" else -175, 720 if name == "hips" else 175) for a in angles]
        prepared.append((time, lift, rotations.copy()))
        previous = time
    if prepared[0][0] != 0 or prepared[-1][0] != 1:
        raise ValueError("Первый кадр должен начинаться с 0, а последний заканчиваться на 1")
    return prepared


def _quaternion(angles):
    (a, b, c) = (math.radians(x) / 2 for x in angles)
    x, y, z = (math.sin(a), math.sin(b), math.sin(c))
    A, B, C = (math.cos(a), math.cos(b), math.cos(c))
    return [x*B*C+A*y*z, A*y*C-x*B*z, A*B*z+x*y*C, A*B*C-x*y*z]


def bake(text, duration, config, frames=None):
    if frames is None:
        if not isinstance(text, str) or not 3 <= len(text.strip()) <= 500:
            raise ValueError("Опишите движение в 3–500 символах")
        flip = re.fullmatch(r"(?:(?:сделай|выполни|покажи)\s+)?(?:переднее\s+|заднее\s+)?сальто(?:\s+(?:впер[её]д|назад))?[.!]?", text.strip(), re.I)
        frames = _flip(bool(re.search(r"заднее|назад", text, re.I))) if flip else _describe(text, config)
    keys = _prepare(frames)
    template = json.loads(engine.TEMPLATE.read_text(encoding="utf-8"))
    bones = template["extensions"]["VRMC_vrm_animation"]["humanoid"]["humanBones"]
    skeleton = {name: template[name] for name in ("asset", "scene", "scenes", "nodes")}
    pelvis = skeleton["nodes"][bones["hips"]["node"]]["translation"]
    poses, hips = [], []
    names = {name for _, _, rotations in keys for name in rotations}
    count = round(duration * engine.FPS)
    current = 0
    for frame in range(count + 1):
        time = frame / count
        while current < len(keys) - 2 and time > keys[current + 1][0]:
            current += 1
        start, end = keys[current:current + 2]
        mix = (time - start[0]) / (end[0] - start[0])
        mix = mix * mix * (3 - 2 * mix)
        poses.append({name: _quaternion([a + (b - a) * mix for a, b in zip(
            start[2].get(name, (0, 0, 0)), end[2].get(name, (0, 0, 0)))]) for name in names})
        hips.append([pelvis[0], pelvis[1] + start[1] + (end[1] - start[1]) * mix, pelvis[2]])
    return engine.animation(skeleton, bones, poses, "Shelter choreography", hips=hips)
