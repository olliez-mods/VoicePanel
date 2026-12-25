import re
import time
from pathlib import Path

import numpy as np
import sounddevice as sd
from kokoro_onnx import Kokoro

MODELS = Path(__file__).parent / "models"
RATE = 24000
MIC_RATE = 16000
SOUND_RATE = 48000


def find_speaker(name):
    if name.lower() == "default":
        return sd.default.device[1]
    for index, device in enumerate(sd.query_devices()):
        if device["max_output_channels"] and name.lower() in device["name"].lower():
            return index
    raise ValueError(f"No speaker matching '{name}'")


def split_sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


def soft_note(pitch, seconds, volume=0.16):
    t = np.arange(int(SOUND_RATE * seconds)) / SOUND_RATE
    fade = np.sin(np.pi * np.minimum(t / seconds, 1)) ** 2
    return volume * fade * np.sin(2 * np.pi * pitch * t)


def silence(seconds):
    return np.zeros(int(SOUND_RATE * seconds))


LISTENING_SOUND = np.concatenate([soft_note(587, 0.13), silence(0.04), soft_note(587, 0.13), silence(0.05)])
HEARD_SOUND = np.concatenate([soft_note(440, 0.2), silence(0.05)])


class Speaker:
    def __init__(self, voice, speed, device):
        self.kokoro = Kokoro(str(MODELS / "kokoro-v1.0.onnx"), str(MODELS / "voices-v1.0.bin"))
        self.voice = voice
        self.speed = speed
        self.device = device
        self.lang = "en-gb" if voice.startswith("b") else "en-us"
        self.played = []
        self.said = []

    def play(self, audio, rate=RATE):
        size = int(len(audio) * MIC_RATE / rate)
        heard = np.interp(np.arange(size) * rate / MIC_RATE, np.arange(len(audio)), audio).astype(np.float32)
        self.played = self.played[-7:] + [(time.monotonic(), heard)]
        sd.play(audio, rate, device=self.device)

    def recently_played(self, seconds):
        size = int(seconds * MIC_RATE)
        start = time.monotonic() - seconds
        recent = np.zeros(size, dtype=np.float32)
        for began, audio in list(self.played):
            offset = int((began - start) * MIC_RATE)
            first, last = max(offset, 0), min(offset + len(audio), size)
            if last > first:
                recent[first:last] = audio[first - offset:last - offset]
        return recent

    def say(self, text, is_cancelled):
        for sentence in split_sentences(text):
            audio, _ = self.kokoro.create(sentence, voice=self.voice, speed=self.speed, lang=self.lang)
            sd.wait()
            if is_cancelled():
                return
            self.said = self.said[-1:] + [sentence]
            self.play(audio)
        sd.wait()

    def recently_said(self):
        return " ".join(self.said)

    def stop(self):
        sd.stop()
        if self.played:
            began, audio = self.played[-1]
            self.played[-1] = (began, audio[: int((time.monotonic() - began) * MIC_RATE)])

    def chime(self):
        self.play(LISTENING_SOUND.astype(np.float32), SOUND_RATE)
        sd.wait()

    def confirm(self):
        self.play(HEARD_SOUND.astype(np.float32), SOUND_RATE)
