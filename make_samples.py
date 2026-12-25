import time
from pathlib import Path

import soundfile as sf
from kokoro_onnx import Kokoro

ROOT = Path(__file__).parent

TEXT = (
    "Ok! We've finished implementing that change. "
    "The settings page now saves as you type, and I fixed the bug where it forgot your theme. "
    "All the tests pass. Want me to double check anything, or go over a part again?"
)

VOICES = {
    "af_heart": "en-us",
    "af_bella": "en-us",
    "am_michael": "en-us",
    "am_fenrir": "en-us",
    "bf_emma": "en-gb",
    "bm_george": "en-gb",
}

kokoro = Kokoro(str(ROOT / "models/kokoro-v1.0.onnx"), str(ROOT / "models/voices-v1.0.bin"))
out = ROOT / "samples"
out.mkdir(exist_ok=True)

for voice, lang in VOICES.items():
    start = time.perf_counter()
    audio, rate = kokoro.create(TEXT, voice=voice, speed=1.0, lang=lang)
    took = time.perf_counter() - start
    sf.write(out / f"{voice}.wav", audio, rate)
    print(f"{voice}: {len(audio) / rate:.1f}s of audio, made in {took:.1f}s", flush=True)
