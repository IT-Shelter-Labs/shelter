"""Exercise the actual voice loop with synthetic recognizer output and no microphone."""
import json
import queue
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from shelter_core import asr, main, voice
from shelter_core.audio import LISTENING


class HotkeyOnceTests(unittest.TestCase):
    def dialogue(self, entries, *, once=True, follow_up=12, commands=None):
        events, stop, now = queue.Queue(), threading.Event(), [100.0]
        state = SimpleNamespace(text="")
        flags = (voice.ARM, voice.RESUME, voice.STOP_LISTENING, voice.HOTKEY_GUARD,
                 voice.HEARING, LISTENING, voice.THINKING, voice.SPEAKING)
        for flag in flags:
            flag.clear()
            self.addCleanup(flag.clear)
        voice.CONFIRMATIONS.clear()
        self.addCleanup(voice.CONFIRMATIONS.clear)

        class Recognizer:
            def __init__(self, *args): pass
            def Reset(self): pass
            def AcceptWaveform(self, pcm): return state.text is not None
            def Result(self): return json.dumps({"text": state.text})

        steps = iter(entries)
        class Input:
            def get(self, timeout):
                entry = next(steps, None)
                if entry is None:
                    stop.set()
                    raise queue.Empty
                text, seconds, hook = entry
                now[0] += seconds
                if hook:
                    hook()
                state.text = text
                return np.full(voice.CHUNK, 0.1, dtype=np.float32)

        fake = SimpleNamespace(Model=lambda path: None, KaldiRecognizer=Recognizer, SetLogLevel=lambda n: None)
        config = {"wake": {"model_path": "unused", "words": ["джарвис"], "vad": False,
                           "follow_up": follow_up, "hotkey_once": once},
                  "asr": {"engine": "vosk"}, "llm": {"enabled": False}, "commands": commands or []}
        voice.ARM.set()
        with patch.dict("sys.modules", {"vosk": fake}), patch.object(asr, "load", return_value=None), \
                patch.object(voice.time, "monotonic", side_effect=lambda: now[0]), patch.object(voice, "_save_speech_levels"):
            voice.listen(SimpleNamespace(vosk_queue=Input(), sample_rate=16000), config, events, stop)
        return list(events.queue)

    def test_hotkey_spends_only_one_command_even_if_reply_tries_to_resume(self):
        def try_resume():
            main._resume_dialogue()
            self.assertFalse(LISTENING.is_set())
            voice.RESUME.set()   # simulate a stale worker signal as well

        got = self.dialogue([("пауза", 1, None), ("", 1, try_resume), ("продолжи", 1, None),
                             ("джарвис продолжи", 1, None), ("какая погода", 1, None)])
        asks = [data for kind, data in got if kind == "ask"]
        self.assertEqual(asks, ["пауза", "продолжи", "какая погода"])

    def test_scenarios_do_not_keep_one_shot_window_open(self):
        cmd = {"description": "Пример", "keywords": ["начни"], "keep_listening": True}
        got = self.dialogue([("начни", 1, None), ("случайная фраза", 1, None),
                             ("", 1, voice.ARM.set), ("следующая просьба", 1, None)], commands=[cmd])
        accepted = [data for kind, data in got if kind == "command"]
        self.assertEqual(len(accepted), 1)
        self.assertFalse(accepted[0]["keep_listening"])
        self.assertTrue(cmd["keep_listening"])
        self.assertEqual([data for kind, data in got if kind == "ask"], ["следующая просьба"])

    def test_confirmation_needs_another_press_or_name(self):
        cmd = {"description": "Подтверждение", "keywords": ["проверь"], "confirm": "Точно?"}
        got = self.dialogue([("проверь", 1, None), ("да", 1, None),
                             ("", 1, lambda: self.assertTrue(voice.CONFIRMATIONS.active())),
                             ("джарвис да", 1, None), ("случайная фраза", 1, None)], commands=[cmd])
        self.assertEqual([kind for kind, _ in got], ["wake", "confirm", "command"])
        self.assertIn("ещё раз", got[1][1]["text"])
        self.assertTrue(got[2][1]["_confirmed"])

    def test_silence_and_cancel_disarm_the_hotkey(self):
        got = self.dialogue([("", 13, None), ("продолжи", 1, None),
                             ("", 1, voice.ARM.set), ("стоп", 1, None), ("продолжи", 1, None)], follow_up=0)
        self.assertEqual([kind for kind, _ in got],
                         ["wake", "listen_timeout", "wake", "interrupt", "listen_timeout"])

    def test_long_utterance_is_not_cut_off_by_the_silence_deadline(self):
        got = self.dialogue([(None, 8, None), ("длинная просьба", 7, None), ("продолжи", 1, None)])
        self.assertEqual([data for kind, data in got if kind == "ask"], ["длинная просьба"])

    def test_original_conversation_mode_still_works(self):
        got = self.dialogue([("пауза", 1, None), ("продолжи", 1, None)], once=False)
        self.assertEqual([data for kind, data in got if kind == "ask"], ["пауза", "продолжи"])
