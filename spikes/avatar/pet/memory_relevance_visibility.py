"""Measure an uninterrupted interval on the two synthetic A28 windows."""
from contextlib import contextmanager
import json
import os
import subprocess
from threading import Event, Lock, Thread
import time


class VisiblePeriod:
    def __init__(self, probe, pet_window, memory_window):
        self.command = [probe, str(pet_window), str(memory_window)]
        self.lock = Lock()
        self.since = self.latest = None
        self.epoch = 0
        self.error = None

    def read(self):
        with self.lock:
            if self.error:
                raise RuntimeError("window geometry observer failed") from self.error
            if self.since is None:
                return None
            return self.latest - self.since

    def observe(self, stream, stop):
        try:
            while not stop.is_set():
                try:
                    result = subprocess.run(self.command, capture_output=True, text=True, timeout=5)
                    code, detail = result.returncode, result.stderr
                except subprocess.TimeoutExpired:
                    code, detail = 124, "geometry observation timed out"

                now = time.monotonic()
                with self.lock:
                    if code:
                        self.since = None
                    elif self.since is None or now - self.latest >= 5:
                        self.since = now
                        self.epoch += 1
                    self.latest = now
                    print(json.dumps(dict(time=time.time(), monotonic=now, epoch=self.epoch,
                                          code=code, geometry=detail)), file=stream, flush=True)
                stop.wait(.9)
        except Exception as exc:
            with self.lock:
                self.error = exc

    @contextmanager
    def recording(self, output):
        assert os.environ.get("AETHERIA_VISIBLE_DISPLAY_ID"), "select the owned display"
        stop = Event()
        with (output/"geometry.jsonl").open("x") as stream:
            worker = Thread(target=self.observe, args=(stream,stop))
            worker.start()
            try:
                yield self
            finally:
                stop.set()
                worker.join()


def reposition(pet, visible, frame, memory, act):
    """Move only this renderer's two windows and test their real geometry."""
    for offset in range(pet.window()["screens"]):
        if offset:
            pet.window("move", "move")
        if subprocess.run([visible, str(frame)], capture_output=True).returncode:
            continue
        for screen in range(pet.window()["screens"]):
            assert act(pet, "measure", screen=screen)["window"] == memory
            if not subprocess.run([visible,str(frame),str(memory)], capture_output=True).returncode:
                return
