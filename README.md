# Voice panel

Talk with Claude Code out loud, hands-free. It tells you when work is finished, answers questions, and passes on what you ask for. You can interrupt it by speaking.

Speech runs on your own computer. The talking is done by Claude Haiku through your Claude Code sign-in, so there is no API key, but it does count towards your plan.

## What you need

- Windows, or a Mac with Apple Silicon (not yet tried on a real Mac)
- [Claude Code](https://claude.com/claude-code), signed in. Built and tested on version 2.1.358
- [Python 3.12](https://www.python.org/downloads/)
- A microphone, and ideally a headset
- About 1.5 GB of disk space, or 2.5 GB with an NVIDIA card

An NVIDIA card makes it quicker to understand you, but isn't needed.

## Setup

Put this folder where you want to keep it, open a terminal in it, and run:

    py -3.12 setup.py          (Windows)
    python3.12 setup.py        (Mac)

This installs the packages, downloads the speech models, checks your sound and adds the plugin to Claude Code. It is safe to run again if something goes wrong.

Only Python 3.12 is tested, so setup stops on any other version. To try another one at your own risk, add `--any-python`.

On a Mac, allow the terminal to use the microphone when asked.

Claude Code uses the plugin straight from this folder. If you move the folder, delete `.venv` and run setup again.

## Using it

| Do this | To |
| --- | --- |
| `/voice-panel` | turn the voice on in this session |
| `/voice-panel off` | turn it off |
| `/voice-mute` | mute or unmute it |
| Say "hey Claude" | start talking. "Yo Claude", "Claude wake up" and "wake up Claude" work too |
| Just talk | reply after it speaks, or interrupt it |
| Say "by the way..." | ask a side question without disturbing the work |
| Say "slash context" | run a slash command |

You can answer permission requests and questions out loud. Plans still need approving on screen.

If several sessions have the voice on, only the one you last typed in talks and listens.

## Settings

The first run creates `config.ini`, with a comment above each setting: microphone, speaker, voice, wake phrases, and how long a pause means you've finished. Turn the voice off and on to use your changes.

## If something is wrong

- **It doesn't hear you:** run `mic_test.py` with the Python in `.venv` to see what it picks up, and set `microphone` in `config.ini` to part of your microphone's name.
- **It cuts you off while you think:** raise `pause_seconds`.
- **It ignores you when you interrupt:** turn the speakers down or use a headset. Loud speakers can drown you out.
- **`/voice-panel` isn't there:** run `/reload-plugins` or restart Claude Code.
