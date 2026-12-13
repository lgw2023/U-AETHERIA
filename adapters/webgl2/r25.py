"""R25 profiles on the unchanged R21 packet format."""

import numpy as np
from adapters.loco import r25_art
from . import r21, r20


class Model(r21.Model):
    def __init__(self, *args, study=False, art=None):
        super().__init__(*args)
        self.study = study
        if study:
            t = self.rig.renderer.tracks["torso"]
            plates = r25_art.ornament(t, art)
            self.spec["ornament"] = [
                self.image(name, im) for name, im in zip(("clean", "gold"), plates)
            ]
            self.spec["art"][r25_art.ORDER] = r25_art.SHA
        self.spec["artProfile"] = "r25-study" if study else "r25-nape"

    def hair(self, add, t, angle):
        super().hair(add, t, angle)
        q = np.interp(angle, t.curve[:, 1], t.curve[:, 0])
        if self.study and 45 < q < 90:
            k, u, rows = r25_art.arc(angle, q)
            images, xf, org = map(list, zip(*self.face[k : k + 2]))
            add(
                "arc",
                (70, 154, 205, 270),
                images,
                xf,
                u,
                q,
                self.lattice(*map(r20.strip, rows)),
                k,
                org=org,
            )
