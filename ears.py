import re
import time
from collections import deque
from contextlib import closing
from difflib import SequenceMatcher

import numpy as np

from listener import LEAD_IN_SECONDS, MIN_SPEECH_SECONDS, microphone_blocks

CHECK_SECONDS = 0.6
INTERRUPT_SECONDS = 0.16
INTERRUPT_LEAD_SECONDS = 0.7
KEEP_SECONDS = 15
OWN_TAIL_SECONDS = 0.5
OWN_WORDS_MATCH = 0.85
ECHO_WINDOW_SECONDS = 0.5
ECHO_SEARCH_SECONDS = 1.5
ECHO_TAPS = 400
ECHO_SHARE = 0.45
STOP_PHRASES = {"stop", "wait", "hold on", "hang on", "pause", "quiet", "shush"}
TAIL_SECONDS = 3
RETRY_SECONDS = 5
WAKE_MATCH = 0.8


def words_of(text):
    return re.findall(r"[a-z0-9']+", text.lower())


def is_phrase(words, phrase):
    if len(words) != len(phrase) or any(len(want) < 3 and word != want for word, want in zip(words, phrase)):
        return False
    return SequenceMatcher(None, " ".join(words), " ".join(phrase)).ratio() >= WAKE_MATCH


def halve(audio):
    return audio[: len(audio) // 2 * 2].reshape(-1, 2).mean(axis=1)


def echo_share(heard, played):
    heard, played = halve(heard), halve(played)
    if np.abs(played).max(initial=0) < 1e-4:
        return 0.0
    size = len(heard) + len(played)
    match = np.fft.irfft(np.fft.rfft(played, size) * np.conj(np.fft.rfft(heard, size)), size)[: len(played) - len(heard)]
    energy = np.cumsum(np.concatenate([[0], played**2]))
    energy = (energy[len(heard):] - energy[:-len(heard)])[: len(match)]
    likeness = np.abs(match) / np.sqrt(energy + energy.max() * 1e-3 + 1e-12)
    lags = {int(np.argmax(np.abs(match))), int(np.argmax(likeness))}
    return max(share_at(lag, heard, played) for lag in lags)


def share_at(lag, heard, played):
    padded = np.concatenate([np.zeros(ECHO_TAPS), played, np.zeros(ECHO_TAPS)])
    start = lag + ECHO_TAPS + ECHO_TAPS // 4
    paths = np.stack([padded[start - tap:start - tap + len(heard)] for tap in range(ECHO_TAPS)], axis=1)
    power = paths.T @ paths
    power += np.eye(ECHO_TAPS) * (np.trace(power) / ECHO_TAPS * 1e-3 + 1e-9)
    echo = paths @ np.linalg.solve(power, paths.T @ heard)
    return 1 - float(np.sum((heard - echo) ** 2) / (np.sum(heard**2) + 1e-12))


def strip_own_words(text, said):
    found = list(re.finditer(r"[a-z0-9']+", text.lower()))
    words, said = [match.group() for match in found], words_of(said)
    for size in range(min(len(words), len(said)), 1, -1):
        start = " ".join(words[:size])
        for i in range(len(said) - size + 1):
            if SequenceMatcher(None, start, " ".join(said[i:i + size])).ratio() >= OWN_WORDS_MATCH:
                return text[found[size - 1].end():].lstrip(" ,.!?-")
    return text


class Ears:
    def __init__(self, listener, microphone, wake_phrases, reply_seconds, speaker, send):
        self.listener = listener
        self.microphone = microphone
        self.wake_phrases = [words_of(phrase) for phrase in wake_phrases.split(",") if words_of(phrase)]
        self.reply_seconds = reply_seconds
        self.speaker = speaker
        self.send = send
        self.is_muted = False
        self.is_away = False
        self.is_hearing = False
        self.mode = "wake"
        self.waited = 0

    def blocks_in(self, seconds):
        return max(1, round(seconds * 16000 / self.listener.block_size))

    def needs_microphone(self):
        return not self.is_muted and not self.is_away and (bool(self.wake_phrases) or self.mode != "wake")

    def open_reply(self):
        self.waited = 0
        self.mode = "reply"
        self.send("listening")

    def close_reply(self):
        if self.mode == "reply" and not self.is_hearing:
            self.mode = "wake"
        if self.mode == "wake":
            self.send("idle")

    def find_wake(self, words):
        found = None
        for start in range(len(words)):
            if found and start >= found[1]:
                break
            for phrase in self.wake_phrases:
                if is_phrase(words[start:start + len(phrase)], phrase):
                    end = start + len(phrase)
                    found = (found[0], max(found[1], end)) if found else (start, end)
        return found

    def strip_wake(self, text, is_start_only):
        found = self.find_wake(words_of(text))
        if found is None or is_start_only and found[0] > 0:
            return text
        matches = list(re.finditer(r"[a-z0-9']+", text.lower()))
        return text[matches[found[1] - 1].end():].lstrip(" ,.!?-")

    def is_called(self, speech):
        tail = speech[-self.blocks_in(TAIL_SECONDS):]
        words = words_of(self.listener.transcribe(np.concatenate(tail), beam_size=1))
        return "wake" if self.find_wake(words) is not None else None

    def is_echo(self, speech):
        heard = np.concatenate(speech[-self.blocks_in(ECHO_WINDOW_SECONDS):])
        return echo_share(heard, self.speaker.recently_played(ECHO_SEARCH_SECONDS)) > ECHO_SHARE

    def run(self):
        has_failed = False
        while True:
            if not self.needs_microphone():
                time.sleep(0.05)
                continue
            try:
                with closing(microphone_blocks(self.microphone, self.listener.block_size)) as blocks:
                    self.listen(blocks)
                has_failed = False
            except Exception as error:
                self.is_hearing = False
                if not has_failed:
                    self.send("error", message=str(error))
                has_failed = True
                time.sleep(RETRY_SECONDS)

    def listen(self, blocks):
        lead_in = deque(maxlen=self.blocks_in(LEAD_IN_SECONDS))
        speech, spoken, quiet, unchecked, own_checks, reason = [], 0, 0, 0, 0, None
        echo_checks, voice_start, has_echo, own_tail = 0, None, False, 0
        for block in blocks:
            if not self.needs_microphone():
                break
            is_speech = self.listener.is_speech(block)

            if not speech:
                lead_in.append(block)
                if self.mode == "reply":
                    self.waited += 1
                    if self.waited > self.blocks_in(self.reply_seconds):
                        self.close_reply()
                own_tail -= 1
                if is_speech and own_tail < 0:
                    speech, spoken, quiet, unchecked, own_checks = list(lead_in), 1, 0, 0, 0
                    echo_checks, voice_start, has_echo = 0, None, False
                    reason = "reply" if self.mode == "reply" else None
                    self.is_hearing = reason is not None
                    lead_in.clear()
                continue

            speech.append(block)
            spoken += is_speech
            unchecked += 1
            quiet = 0 if is_speech else quiet + 1
            is_finished = quiet >= self.listener.pause_blocks
            if reason is None:
                extra = max(0, len(speech) - self.blocks_in(KEEP_SECONDS))
                speech = speech[extra:]
                if voice_start is not None:
                    voice_start = max(0, voice_start - extra)
                if is_speech and spoken % self.blocks_in(INTERRUPT_SECONDS) == 0:
                    if self.is_echo(speech):
                        own_checks, echo_checks = 0, echo_checks + 1
                        has_echo = has_echo or echo_checks >= 2
                        if echo_checks >= 3:
                            voice_start = None
                    else:
                        own_checks, echo_checks = own_checks + 1, 0
                        if voice_start is None:
                            voice_start = max(0, len(speech) - self.blocks_in(INTERRUPT_LEAD_SECONDS)) if has_echo else 0

            if reason is None and self.mode == "reply":
                if voice_start is None and has_echo:
                    speech, own_tail = [], self.blocks_in(OWN_TAIL_SECONDS)
                    lead_in.clear()
                    continue
                speech = speech[voice_start or 0:]
                reason, self.is_hearing = "reply", True
            elif reason is None and self.mode == "speaking":
                if own_checks >= 2:
                    own_checks = 0
                    speech = speech[voice_start:]
                    reason, self.is_hearing, self.mode = "interrupt", True, "reply"
                    self.speaker.stop()
                    self.send("listening")
            elif reason is None and spoken >= self.blocks_in(MIN_SPEECH_SECONDS):
                if is_finished or unchecked >= self.blocks_in(CHECK_SECONDS) and quiet < self.blocks_in(CHECK_SECONDS):
                    unchecked = 0
                    reason = self.is_called(speech)
                    if reason:
                        speech = speech[-self.blocks_in(TAIL_SECONDS):]
                        self.is_hearing, self.mode = True, "reply"
                        self.speaker.chime()
                        self.send("listening")

            if is_finished:
                if reason and spoken >= self.blocks_in(MIN_SPEECH_SECONDS):
                    self.finish(np.concatenate(speech), reason, has_echo)
                speech, reason, self.is_hearing = [], None, False
        self.is_hearing = False

    def finish(self, audio, reason, has_echo):
        text = self.listener.transcribe(audio)
        if has_echo and reason != "wake":
            text = strip_own_words(text, self.speaker.recently_said())
        is_false_alarm = reason == "wake" and self.find_wake(words_of(text)) is None
        text = self.strip_wake(text, is_start_only=reason != "wake")
        is_only_call = not text or " ".join(words_of(text)) in STOP_PHRASES
        if self.is_muted or self.is_away:
            self.mode = "wake"
        elif is_false_alarm:
            self.mode = "wake"
            self.send("idle")
        elif is_only_call and (reason != "reply" or has_echo):
            if reason == "interrupt":
                self.speaker.chime()
            self.open_reply()
        else:
            self.mode = "wake"
            if text:
                self.speaker.confirm()
            self.send("heard", text=text, now=time.strftime("%A %d %B %Y, %H:%M, UTC%z"))
