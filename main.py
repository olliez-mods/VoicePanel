import json
import queue
import sys
import threading
import time

from quick_ini import QuickIni

from ears import Ears
from floor import Floor
from listener import Listener, find_microphone
from speaker import Speaker, find_speaker


def send(event, **fields):
    print(json.dumps({"event": event, **fields}), flush=True)


def on_floor(is_mine):
    global round_number
    ears.is_away = not is_mine
    if is_mine:
        send("here")
        return
    round_number += 1
    speaker.stop()
    ears.mode = "wake"
    send("away")


def read_messages():
    global round_number
    for line in sys.stdin:
        message = json.loads(line)
        if message.get("claim"):
            floor.claim()
            continue
        if "mute" in message:
            ears.is_muted = message["mute"]
            if ears.is_muted:
                round_number += 1
                speaker.stop()
        messages.put((round_number, message))
    messages.put(None)


def handle(number, message):
    def is_cancelled():
        return number != round_number or ears.mode != "speaking"

    if not floor.wait():
        return
    if not message.get("say"):
        ears.close_reply()
        return
    while ears.is_hearing:
        time.sleep(0.05)
    if number != round_number:
        ears.close_reply()
        return
    ears.mode = "speaking"
    send("speaking")
    speaker.say(message["say"], is_cancelled)
    if is_cancelled() and ears.mode != "speaking":
        return
    if message.get("listen") and reply_seconds > 0 and messages.empty() and not is_cancelled():
        speaker.chime()
        ears.open_reply()
    else:
        ears.mode = "wake"
        send("idle")


sys.stdin.reconfigure(encoding="utf-8")
messages = queue.Queue()
round_number = 0

if not QuickIni.load_file("config.ini", template=True):
    print(f"Could not load config: {QuickIni.get_last_error()}", file=sys.stderr)

reply_seconds = float(QuickIni.get_value("listen_seconds", 10))
microphone = find_microphone(QuickIni.get_value("microphone", "default"))
speaker = Speaker(
    QuickIni.get_value("voice", "af_heart"),
    float(QuickIni.get_value("voice_speed", 1.0)),
    find_speaker(QuickIni.get_value("speaker", "default")),
)
listener = Listener(
    QuickIni.get_value("whisper_model", "models/small.en"),
    QuickIni.get_value("whisper_device", "auto"),
    QuickIni.get_value("vocabulary", ""),
    float(QuickIni.get_value("pause_seconds", 0.8)),
    float(QuickIni.get_value("speech_threshold", 0.5)),
)
wake_phrases = str(QuickIni.get_value("wake_phrase", "hey claude") or "")
ears = Ears(
    listener,
    microphone,
    wake_phrases,
    reply_seconds,
    speaker,
    send,
)
ears.is_away = True
floor = Floor(on_floor)
threading.Thread(target=read_messages, daemon=True).start()
threading.Thread(target=ears.run, daemon=True).start()
send("ready", wake=wake_phrases.split(",")[0].strip())
floor.start()

while (item := messages.get()) is not None:
    try:
        handle(*item)
    except Exception as error:
        send("error", message=str(error))
