import argparse
import hashlib
import shutil
import subprocess
import sys
import urllib.request
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODELS = ROOT / "models"
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
PYTHON_VERSION = (3, 12)
PLUGIN = "voice-panel@voice-panel-local"
KOKORO = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
WHISPER = "https://huggingface.co/Systran/faster-whisper-small.en/resolve/d1d751a5f8271d482d14ca55d9e2deeebbae577f"
DOWNLOADS = [
    ("kokoro-v1.0.onnx", KOKORO, "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"),
    ("voices-v1.0.bin", KOKORO, "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"),
    ("small.en/config.json", WHISPER, "666a9605530ac1f61fa8177f3702b4dacec9966749e42610839fcc32661d5fae"),
    ("small.en/model.bin", WHISPER, "62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a"),
    ("small.en/tokenizer.json", WHISPER, "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df"),
    ("small.en/vocabulary.txt", WHISPER, "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf"),
]
SOUND_CHECK = """
import numpy as np, sounddevice as sd
from quick_ini import QuickIni
from listener import find_microphone
from speaker import find_speaker
QuickIni.load_file("config.ini", template=True)
microphone = find_microphone(QuickIni.get_value("microphone", "default"))
speaker = find_speaker(QuickIni.get_value("speaker", "default"))
print("  Speaker:   ", sd.query_devices(speaker)["name"])
print("  Microphone:", sd.query_devices(microphone)["name"])
audio = sd.rec(16000, 16000, 1, device=microphone, blocking=True)
if not np.abs(audio).max():
    print("  The microphone is completely silent. Check that it is on and that this terminal may use it.")
"""


def step(text):
    print(f"\n{text}", flush=True)


def run(*command):
    subprocess.run([str(part) for part in command], cwd=ROOT, check=True)


def check_python(is_any_allowed):
    version = sys.version.split()[0]
    if sys.version_info[:2] != PYTHON_VERSION:
        if not is_any_allowed:
            raise RuntimeError(
                f"This needs Python 3.12, and this is {version}. To try it anyway, at your own risk, add --any-python"
            )
        print(f"Warning: only tested on Python 3.12, and this is {version}. It may not install or work.")
    if PYTHON.exists():
        code = "import sys; print(*sys.version_info[:2], sep='.')"
        existing = subprocess.run([PYTHON, "-c", code], capture_output=True, text=True, check=True).stdout.strip()
        if existing != "{}.{}".format(*sys.version_info):
            raise RuntimeError(f"The .venv folder was made with Python {existing}. Delete it, then run setup again.")


def install_packages():
    if not PYTHON.exists():
        venv.create(VENV, with_pip=True)
    packages = (ROOT / "requirements.txt").read_text().splitlines()
    if sys.platform != "darwin" and not shutil.which("nvidia-smi"):
        print("  No NVIDIA card found, skipping its 1 GB of files.")
        packages = [line for line in packages if not line.startswith("nvidia")]
    run(PYTHON, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *packages)


def checksum(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while block := file.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def download(name, source, expected):
    target = MODELS / name
    if target.exists() and checksum(target) == expected:
        print(f"  {name}: already here")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    with urllib.request.urlopen(f"{source}/{target.name}", timeout=60) as reply, open(partial, "wb") as file:
        size, done, shown = int(reply.headers.get("Content-Length") or 0), 0, -1
        while block := reply.read(1 << 20):
            file.write(block)
            done += len(block)
            percent = done * 100 // size if size else 0
            if percent // 10 > shown:
                shown = percent // 10
                print(f"\r  {name}: {percent}%", end="", flush=True)
    print()
    if checksum(partial) != expected:
        partial.unlink()
        raise RuntimeError(f"{name} did not download correctly. Run setup again.")
    partial.replace(target)


def check_helper():
    result = subprocess.run(
        [PYTHON, "main.py"], cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=180
    )
    if '"ready"' not in result.stdout:
        raise RuntimeError(f"The voice did not start:\n{result.stderr[-2000:]}")
    print("  Speech works.")
    run(PYTHON, "-c", SOUND_CHECK)


def register_plugin():
    claude = shutil.which("claude")
    if not claude:
        raise RuntimeError("Claude Code was not found. Install it, sign in, then run setup again.")
    run(claude, "plugin", "marketplace", "add", ROOT)
    run(claude, "plugin", "install", PLUGIN)


def main():
    parser = argparse.ArgumentParser(description="Set up the voice panel.")
    parser.add_argument("--any-python", action="store_true", help="skip the Python 3.12 check, at your own risk")
    check_python(parser.parse_args().any_python)
    step("1/4 Installing Python packages. This can take a few minutes.")
    install_packages()
    step("2/4 Getting the speech models, about 840 MB.")
    for item in DOWNLOADS:
        download(*item)
    step("3/4 Checking speech, speaker and microphone.")
    check_helper()
    step("4/4 Adding the plugin to Claude Code.")
    register_plugin()
    step("All set. Start Claude Code and type /voice-panel")


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)
    try:
        main()
    except subprocess.CalledProcessError:
        sys.exit("\nSetup stopped: that step failed. The reason is shown above.")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f"\nSetup stopped: {error}")
