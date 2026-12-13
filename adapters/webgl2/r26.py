"""R26 keeps the frozen R21 packet and R25 frontal projection."""

from adapters.loco import r26_art
from .r25_live import LiveModel, Lease
from . import r26_arm
from adapters.loco import r26_motion


class Turn(LiveModel):
    page = "r26-turn.html"

    def __init__(self, *args, front, art):
        super().__init__(*args, front=front, study=True, art=art)
        self.spec.update(
            turn26=True,
            artProfile="r26-turn",
            hardware26=dict(
                brooch="C03.Charm.Pin",
                pendant="C03.Charm.Drop",
                hinge=[[121, 110], [68, 99]],
                depth=5,
            ),
        )
        plates = r26_art.side_plates(self.rig.renderer.tracks["torso"])
        self.spec["ornament"].extend(
            self.image(n, t) for n, t in zip(("S05.cloth", "S05.hardware"), plates)
        )


class MotionLease(Lease):
    controller = r26_motion.Motion
    requests = r26_motion.Motion.commands

    def __init__(self, views, model):
        super().__init__(views, model)
        self.motion = self.controller(model.clips)

    def trigger(self, *args):
        return self.motion.request_clip(*args)

    def sample(self, msg):
        data = super().sample(msg)
        if "channels" in data:
            data["motion"] = self.motion.label()
            r26_arm.apply(self.model, data["frame"], data["channels"])
        if data.get("retired"):
            self.motion.cancel(True)
        return data


class Front(LiveModel):
    page = "r26.html"
    lease = MotionLease

    def __init__(self, *args, front, psd, motions):
        super().__init__(*args, front=front)
        self.clips = r26_motion.library(motions)
        self.spec["art"].update(dict(r26_motion.CLIPS), WaveLPSD=r26_motion.ART)
        r26_arm.register(self, psd)
