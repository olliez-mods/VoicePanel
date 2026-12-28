import os
import sys
import tempfile
import threading
import time
from pathlib import Path

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

POLL_SECONDS = 0.1
FREE_POLLS = 10
FOLDER = Path(tempfile.gettempdir())


class Floor:
    def __init__(self, on_change):
        self.on_change = on_change
        self.lock = open(FOLDER / "voice-panel-floor.lock", "w")
        self.claimed_by = FOLDER / "voice-panel-floor.txt"
        self.me = str(os.getpid())
        self.is_mine = False
        self.is_claiming = True
        self.free_polls = 0

    def claim(self):
        self.claimed_by.write_text(self.me)
        self.is_claiming = True

    def wait(self):
        while self.is_claiming and not self.is_mine:
            time.sleep(0.02)
        return self.is_mine

    def last_claim(self):
        try:
            return self.claimed_by.read_text()
        except OSError:
            return ""

    def try_lock(self):
        try:
            if sys.platform == "win32":
                msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def unlock(self):
        if sys.platform == "win32":
            msvcrt.locking(self.lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(self.lock, fcntl.LOCK_UN)

    def update(self):
        claim = self.last_claim()
        if self.is_mine:
            if claim not in ("", self.me):
                self.is_mine = False
                self.on_change(False)
                self.unlock()
        elif self.try_lock():
            self.free_polls += 1
            if claim == self.me or self.free_polls >= FREE_POLLS:
                self.claimed_by.write_text(self.me)
                self.free_polls = 0
                self.is_mine = True
                self.on_change(True)
                self.is_claiming = False
            else:
                self.unlock()
        else:
            self.free_polls = 0
            if self.is_claiming and claim not in ("", self.me):
                self.is_claiming = False
                self.on_change(False)

    def run(self):
        while True:
            try:
                self.update()
            except OSError:
                pass
            time.sleep(POLL_SECONDS)

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()
