import os
import re
import threading
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
import sounddevice as sd
from kokoro_onnx import Kokoro

MODELS = Path(__file__).parent / "models"
RATE = 24000
MIC_RATE = 16000
SOUND_RATE = 48000
FADE_SECONDS = 0.02
END_SILENCE_SECONDS = 0.1
MAX_THREADS = 4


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


def load_kokoro():
    options = ort.SessionOptions()
    options.intra_op_num_threads = min(MAX_THREADS, os.cpu_count() or 1)
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    session = ort.InferenceSession(str(MODELS / "kokoro-v1.0.onnx"), options, providers=["CPUExecutionProvider"])
    return Kokoro.from_session(session, str(MODELS / "voices-v1.0.bin"))


class Playback:
    def __init__(self, audio, rate, device):
        self.audio = audio
        self.position = 0
        self.rate = rate
        self.is_stopping = False
        self.silent_frames = 0
        self.is_done = threading.Event()
        self.closing = threading.Lock()
        self.stream = sd.OutputStream(
            rate, device=device, channels=1, dtype="float32", callback=self.fill, finished_callback=self.is_done.set
        )
        self.stream.start()

    def fill(self, out, frames, *_):
        out[:] = 0
        if self.silent_frames:
            self.silent_frames += frames
            if self.silent_frames > self.rate * END_SILENCE_SECONDS:
                raise sd.CallbackStop
            return
        is_last = self.is_stopping
        block = self.audio[self.position:self.position + frames]
        self.position += len(block)
        if is_last:
            block = block[:int(self.rate * FADE_SECONDS)]
            block = block * np.linspace(1, 0, len(block))
        out[:len(block), 0] = block
        if is_last or self.position >= len(self.audio):
            self.silent_frames = 1

    def stop(self):
        self.is_stopping = True

    def wait(self):
        self.is_done.wait()
        with self.closing:
            self.stream.close()


class Speaker:
    def __init__(self, voice, speed, device):
        self.kokoro = load_kokoro()
        self.voice = voice
        self.speed = speed
        self.device = device
        self.lang = "en-gb" if voice.startswith("b") else "en-us"
        self.playback = None
        self.played = []
        self.said = []

    def wait(self):
        if self.playback:
            self.playback.wait()

    def play(self, audio, rate=RATE):
        if self.playback:
            self.playback.stop()
            self.playback.wait()
        size = int(len(audio) * MIC_RATE / rate)
        heard = np.interp(np.arange(size) * rate / MIC_RATE, np.arange(len(audio)), audio).astype(np.float32)
        self.played = self.played[-7:] + [(time.monotonic(), heard)]
        self.playback = Playback(audio, rate, self.device)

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
            self.wait()
            if is_cancelled():
                return
            self.said = self.said[-1:] + [sentence]
            self.play(audio)
        self.wait()

    def recently_said(self):
        return " ".join(self.said)

    def stop(self):
        if not self.playback:
            return
        self.playback.stop()
        began, audio = self.played[-1]
        sent = self.playback.position / self.playback.rate + FADE_SECONDS
        self.played[-1] = (began, audio[: int(sent * MIC_RATE)])

    def chime(self):
        self.play(LISTENING_SOUND.astype(np.float32), SOUND_RATE)
        self.wait()

    def confirm(self):
        self.play(HEARD_SOUND.astype(np.float32), SOUND_RATE)
