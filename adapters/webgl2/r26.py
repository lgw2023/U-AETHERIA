"""R26 keeps the frozen R21 packet and R25 frontal projection."""

from adapters.loco import r26_art
from .r25_live import LiveModel


class Turn(LiveModel):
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
