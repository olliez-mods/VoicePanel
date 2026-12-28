import os
import platform
import queue
import sys
import sysconfig
from collections import deque
from pathlib import Path

CUDA_BIN = Path(sysconfig.get_path("purelib")) / "nvidia" / "cublas" / "bin"
os.environ["PATH"] = f"{CUDA_BIN}{os.pathsep}{os.environ['PATH']}"

import numpy as np
import sounddevice as sd
from ctranslate2 import get_cuda_device_count
from faster_whisper import WhisperModel
from silero_vad_lite import SileroVAD

RATE = 16000
LEAD_IN_SECONDS = 0.4
MIN_SPEECH_SECONDS = 0.25
COMPUTE_TYPES = {"cuda": "int8_float16", "mps": "float16", "cpu": "int8"}


def find_microphone(name):
    if name.lower() == "default":
        return sd.default.device[0]
    for index, device in enumerate(sd.query_devices()):
        if device["max_input_channels"] and name.lower() in device["name"].lower():
            return index
    raise ValueError(f"No microphone matching '{name}'")


def microphone_blocks(device, size):
    blocks = queue.Queue()

    def on_audio(data, frames, time, status):
        blocks.put(data[:, 0].copy())

    with sd.InputStream(RATE, size, device, 1, "float32", callback=on_audio):
        while True:
            try:
                yield blocks.get(timeout=3)
            except queue.Empty:
                raise RuntimeError("No audio from the microphone. Is it switched on?") from None


def load_whisper(model, device):
    whisper = WhisperModel(model, device=device, compute_type=COMPUTE_TYPES[device])
    list(whisper.transcribe(np.zeros(RATE, dtype=np.float32), language="en")[0])
    return whisper


def find_whisper(model, device):
    if device != "auto":
        return load_whisper(model, device)
    is_apple_silicon = sys.platform == "darwin" and platform.machine() == "arm64"
    graphics = "cuda" if get_cuda_device_count() else "mps" if is_apple_silicon else None
    if graphics:
        try:
            return load_whisper(model, graphics)
        except Exception as error:
            print(f"Whisper can't use {graphics}, using cpu: {error}", file=sys.stderr)
    return load_whisper(model, "cpu")


class Listener:
    def __init__(self, model, device, vocabulary, pause_seconds, threshold):
        self.whisper = find_whisper(model, device)
        self.vad = SileroVAD(RATE)
        self.block_size = self.vad.window_size_samples
        self.vocabulary = vocabulary
        self.pause_blocks = self._blocks(pause_seconds)
        self.threshold = threshold
        self.transcribe(np.zeros(RATE, dtype=np.float32))

    def _blocks(self, seconds):
        return max(1, round(seconds * RATE / self.block_size))

    def utterances(self, blocks):
        lead_in = deque(maxlen=self._blocks(LEAD_IN_SECONDS))
        speech, spoken, quiet = [], 0, 0
        for block in blocks:
            is_speech = self.is_speech(block)
            if not speech:
                lead_in.append(block)
                if is_speech:
                    speech, spoken, quiet = list(lead_in), 1, 0
                    lead_in.clear()
                continue
            speech.append(block)
            spoken += is_speech
            quiet = 0 if is_speech else quiet + 1
            if quiet >= self.pause_blocks:
                if spoken >= self._blocks(MIN_SPEECH_SECONDS):
                    yield np.concatenate(speech)
                speech = []

    def is_speech(self, block):
        return self.vad.process(block.tobytes()) >= self.threshold

    def transcribe(self, audio, beam_size=5):
        segments, _ = self.whisper.transcribe(
            audio, language="en", beam_size=beam_size, hotwords=self.vocabulary, condition_on_previous_text=False
        )
        return " ".join(segment.text.strip() for segment in segments)
