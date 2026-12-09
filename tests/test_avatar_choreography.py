import json
import struct
import unittest

from shelter_core import avatar_choreography


class AvatarChoreographyTests(unittest.TestCase):
    def test_flip_exports_rotation_and_jump_tracks(self):
        clip = avatar_choreography.bake("Сделай сальто назад", 3, {})
        self.assertEqual(clip[:4], b"glTF")
        length = struct.unpack_from("<I", clip, 12)[0]
        document = json.loads(clip[20:20 + length])
        channels = document["animations"][0]["channels"]
        hip = document["extensions"]["VRMC_vrm_animation"]["humanoid"]["humanBones"]["hips"]["node"]
        self.assertTrue(any(channel["target"] == {"node": hip, "path": "translation"} for channel in channels))
        self.assertTrue(any(channel["target"] == {"node": hip, "path": "rotation"} for channel in channels))

    def test_invalid_keyframes_cannot_create_clips(self):
        for frames in (
            [{"time": 0}, {"time": 1, "rotations": {"outside": [0, 0, 0]}}],
            [{"time": 0}, {"time": 1, "lift": float("inf")}],
            [{"time": 0}, {"time": 0}, {"time": 1}],
        ):
            with self.subTest(frames=frames), self.assertRaises(ValueError):
                avatar_choreography.bake("", 3, {}, frames)
