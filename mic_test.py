import time

import sounddevice as sd
from quick_ini import QuickIni

from listener import RATE, Listener, find_microphone, microphone_blocks

if not QuickIni.load_file("config.ini", template=True):
    print(f"Could not load config: {QuickIni.get_last_error()}\nFalling back to default settings")

microphone = find_microphone(QuickIni.get_value("microphone", "default"))

print("Loading Whisper...")
listener = Listener(
    QuickIni.get_value("whisper_model", "models/small.en"),
    QuickIni.get_value("whisper_device", "auto"),
    QuickIni.get_value("vocabulary", ""),
    float(QuickIni.get_value("pause_seconds", 0.8)),
    float(QuickIni.get_value("speech_threshold", 0.5)),
)

print(f"Listening on {sd.query_devices(microphone)['name']}. Press Ctrl+C to stop.\n")
try:
    for audio in listener.utterances(microphone_blocks(microphone, listener.block_size)):
        start = time.perf_counter()
        text = listener.transcribe(audio)
        took = time.perf_counter() - start
        print(f"{text or '(no words)'}   [{len(audio) / RATE:.1f}s of audio, {took:.2f}s to transcribe]")
except RuntimeError as error:
    print(error)
except KeyboardInterrupt:
    print("Stopped.")
