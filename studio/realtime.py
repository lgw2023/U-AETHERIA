"""Pose time sampling and generation-scoped frame delivery."""
from dataclasses import dataclass

from .pose import pose_frame, runtime_value
from .recipe import require


@dataclass(frozen=True)
class Ticket:
    generation: int
    sequence: int


class FrameGate:
    """One owner issues tickets and accepts only the current, newest completion."""

    def __init__(self):
        self.generation = 0
        self.sequence = 0
        self.pending = None
        self.running = False

    def start(self):
        self.stop()
        self.running = True

    def stop(self):
        self.generation += 1
        self.pending = None
        self.running = False

    def issue(self):
        if not self.running:
            return None
        self.sequence += 1
        self.pending = Ticket(self.generation, self.sequence)
        return self.pending

    def accept(self, ticket):
        if ticket is None or not self.running or self.pending is not ticket:
            return False
        self.pending = None
        return True


class Timeline:
    """Sample independent piecewise-linear parameter tracks in seconds."""

    def __init__(self, recipe, geometry, tracks):
        self.recipe = recipe
        self.geometry = geometry
        checked = {}
        for name, keys in sorted(tracks.items()):
            require(name in recipe["parameters"] and keys, f"invalid track: {name}")
            low, high = recipe["parameters"][name]["range"]
            last = -1
            for time, value in keys:
                runtime_value(time, "key time")
                runtime_value(value, name)
                require(time > last and time >= 0 and low <= value <= high, f"invalid track key: {name}")
                last = time
            require(keys[0] == (0, 0) or keys[0] == [0, 0], f"track must start at neutral: {name}")
            checked[name] = tuple(tuple(key) for key in keys)
        self.tracks = checked

    def sample(self, time, *, mesh_targets=False):
        runtime_value(time, "time")
        require(time >= 0, "negative pose time")
        values = {}
        for name, keys in self.tracks.items():
            value = keys[-1][1]
            for (start, a), (end, b) in zip(keys, keys[1:]):
                if time <= end:
                    value = a + (b - a) * (time - start) / (end - start)
                    break
            values[name] = value
        return pose_frame(self.recipe, self.geometry["joint_order"], self.geometry["parts"],
                          values, time=time, mesh_targets=mesh_targets)
