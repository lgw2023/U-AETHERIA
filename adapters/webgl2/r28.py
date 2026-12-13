"""R28 optional front binding and loopback Studio."""

import os
from pathlib import Path
from functools import partial
from time import perf_counter
from adapters.loco.r28_speech import Speech
from . import r27, r28_mouth, r20_live


def bind(frame, values):
    head = next(l["base"] for l in frame["layers"] if l["id"] == "head")
    head["mouth28"] = values.get("mouth", [0, 0])


class Lease(r27.Lease):
    controller = Speech
    requests = Speech.commands

    def sample(self, msg):
        m = self.motion
        reply = None
        if msg.get("voice"):
            reply = (
                m.receive(msg["voice"], self.clock.generation)
                if self.ready()
                else "held"
            )
        start = perf_counter()
        data = super().sample(msg)
        if "channels" in data:
            bind(data["frame"], data["channels"])
            data.update(
                plan=m.plan,
                serial=m.serial if m.speaking else None,
                source=m.clip if m.speaking else None,
                position=m.position,
            )
        data.update(
            voiceReply=reply,
            poseAt=perf_counter() * 1000,
            evaluationMs=(perf_counter() - start) * 1000,
        )
        return data


class Front(r27.Front):
    page = "r28.html"
    lease = Lease
    face_atlas = staticmethod(r28_mouth.atlas)

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.spec.update(mouth28=r28_mouth.ART)
        self.local_assets = {
            "r28.css": (Path(__file__).with_name("r28.css").read_bytes(), "text/css"),
            "speech.mjs": (
                Path(__file__).with_name("speech.mjs").read_bytes(),
                "text/javascript",
            ),
        }
        for i in range(4):
            file = Path(os.environ["R28_AUDIO"]) / f"{i}.wav"
            if file.is_file():
                self.local_assets[file.name] = (file.read_bytes(), "audio/wav")


if __name__ == "__main__":
    args = r20_live.parse(r25=True)
    with r20_live.create(args, partial(Front, front=args.front)) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()
